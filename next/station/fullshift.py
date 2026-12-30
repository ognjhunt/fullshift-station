"""What goes to Fullshift, and what comes back: this station's setup, and every job with its photos.

Station retries unacknowledged jobs in order. Managed photos expire under the site's agreement, even offline.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit

from . import retention, runs
from .api import every, offer, part_of_state
from .files import Trouble, lock, now, picture_in, read_json, write_json

# A program from Fullshift's Office has its address beside it. Without one this is the trial on this computer.
GIVEN = os.environ.get("FULLSHIFT_ADDRESS") or (read_json(Path(__file__).resolve().parent.parent / "office.json") or {}).get("address")
ADDRESS = (GIVEN or "http://127.0.0.1:8750/api/fleet").rstrip("/")


class Away(Exception):
    """Fullshift did not answer. Everything waits here and goes later."""

    clock = False                                                           # whether this computer's own date is why


class Busy(Away):
    """Fullshift cannot take this one now, or somebody else answered in its place. The next one may still go."""

    def __init__(self, words, status=None):
        super().__init__(words)
        self.status = status


silent = False  # whether the last call got no answer at all


def ask(method, path, key, body=None, timeout=90, *, batch=None):
    """One call. → (status, answer) when Fullshift itself says something about the call.

    A server in between, another program or an older website says other things, and then nothing here is given up for good:
    only Fullshift's own words refuse a job, and only `connected: false` ends the connection.
    """
    global silent
    target = urlsplit(ADDRESS)
    if target.scheme != "https" and target.hostname != "127.0.0.1":
        raise Trouble("Fullshift's address has to begin with https.")
    # Only consecutive calls in one outbox turn can share a connection.
    # Always bind it to this address, credential and timeout.
    peer = target, key, timeout
    client = batch.pop(peer, None) if batch is not None else None
    if client is None:
        connect = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        client = connect(target.hostname, target.port, timeout=timeout)
    try:
        headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
        # Older Offices reject unknown JSON fields. Advertise support without
        # causing a rejected stop report or a second check-in.
        if method == "POST" and path == "/robot":
            headers["X-Fullshift-Protocol"] = "2"
        client.request(method, target.path + path, None if body is None else json.dumps(body), headers)
        reply = client.getresponse()
        status, data = reply.status, reply.read()
        silent = False
        if batch is not None and status == 200 and not reply.will_close:
            batch[peer] = client
            client = None
    except (OSError, http.client.HTTPException) as problem:
        silent, away = True, Away(type(problem).__name__)
        away.clock = getattr(problem, "verify_code", 0) in (9, 10)          # OpenSSL: its certificate is not valid yet, or not any more
        raise away from None
    finally:
        if client is not None:
            client.close()
    try:
        answer = json.loads(data)
    except ValueError:
        answer = None
    said = isinstance(answer, dict) and (status == 200 or status == 401 and answer.get("connected") is False
                                         or status in (400, 409, 413) and answer.get("error") or status == 404 and answer.get("error") and method == "GET")
    if not said:                                            # a hotel's or a company's sign-in page says 200 to everything
        raise Busy(f"HTTP {status}", status)
    return status, answer


# ---------------------------------------------------------------- the connection

def _file(station):
    return station.home / ".fullshift.json"                                # readable by this user only, and never served to the page


def link(station):
    """{"key", "id"} of this station at Fullshift, or None. A key is shown to no other Office than the one it is for."""
    saved = read_json(_file(station)) or {}
    key = saved.get("key")
    if not key or saved.get("office") not in (None, ADDRESS):
        return None
    shifts = {"shifts": True, "job": saved.get("job")} if saved.get("shifts") else {}
    return {"key": key, "id": saved.get("id") or key.split(".")[0], **shifts}


def keep(station, key, answer):
    """From now on this computer is the one of that robot."""
    options = {}
    if answer.get("shifts") is True and re.fullmatch("FS-[A-F0-9]{12}", str(answer.get("job"))):
        options = {"shifts": True, "job": answer["job"]}
    if ADDRESS.startswith("https:"):                                        # an Office on this computer has another port every day
        options["office"] = ADDRESS
    write_json(_file(station), {"key": key, "id": answer["id"], **options}, private=True)


@offer("fullshift.connect")
def connect(station, body):
    """Trade the code from Fullshift for this station's own key."""
    code = re.sub(r"[\s-]", "", str(body.get("code") or "")).upper()
    if not re.fullmatch("[A-F0-9]{16}", code):
        raise Trouble("The code has 16 letters and numbers.")
    managed = os.environ.get("FULLSHIFT_MANAGED_JOB")
    try:
        status, answer = ask("POST", "/pair", code, {"job": managed} if managed else {})
    except Away as problem:
        if getattr(problem, "status", None) != 401:
            raise Trouble("Fullshift does not answer. Check the internet connection, then try again.") from None
        status, answer = 401, {}
    return accept(station, managed, status, answer)


def accept(station, managed, status, answer):
    token = str(answer.get("token"))
    if status != 200 or not re.fullmatch(r"[0-9a-f]{64}\.[A-Za-z0-9_-]{43}", token):
        raise Trouble("This code does not work any more. Ask Fullshift for a new one.")
    if managed and not (answer.get("shifts") is True and answer.get("job") == managed):
        raise Trouble("This code belongs to another job. Ask for the code for this station.")
    return begin(station, token, {**answer, "id": token.split(".")[0]})


def begin(station, key, answer):
    """The station takes over what Fullshift says about its job."""
    if answer.get("shifts") is True and type(answer.get("retention")) is int and 1 <= answer["retention"] <= 3650:
        with station.edit() as facts:
            facts["v2_retention"] = answer["retention"]
    keep(station, key, answer)
    station.memory.pop("shift_end", None)
    station.memory.update(later=0, away=None)
    from . import hardware
    hardware.assign(station, answer.get("hardware"))
    if answer.get("inspectSetup") or answer.get("oneTest"):
        from . import qualification
        qualification.assign(station, link(station), answer)
    station.note("The station was connected to Fullshift.")
    return {}


def _disconnected(station):
    from . import hardware
    hardware.assign(station, None)
    write_json(_file(station), {}, private=True)
    station.note("Fullshift does not know this station any more.")
    raise Away("disconnected")


# ---------------------------------------------------------------- the setup

def setup(station, facts=None):
    """The example photos that fit the cameras and the job as they are now, and what Fullshift made of them."""
    return _setup(station, facts or station.facts, link(station))


def _setup(station, facts, there):
    out = {kind: runs.example(station, kind, facts) for kind in ("practice", "mistake")}
    made_of = [facts.get("job"), station.views(facts), *(out[kind] and out[kind]["run"] for kind in out), there and there["id"]]
    approved = station.memory.get("one_test")
    if (there and approved and approved["link"] == there["id"] and
            approved["hardware"] == (station.memory.get("kit") or {}).get("id")):
        return {**out, "made_of": made_of, "profile": True, "next": approved["setup"]+1,
                "sent": {"number":approved["setup"], "made_of":made_of, "there":True,
                         "ready":True, "because":"Approved setup. Verify the work in the unpaid test."}}
    sent = facts.get("setups") or []
    return {**out, "made_of": made_of, "sent": next((one for one in sent if one["made_of"] == made_of), None),
            "next": max([one["number"] for one in sent if one["made_of"][-1] == made_of[-1]], default=0) + 1}


def passed(station):
    """The setup a job is watched with: {"to", "number"}. Nothing is watched without one."""
    there = link(station)
    if there and there.get("shifts") and station.memory.get("shift_end", 0) <= time.time():
        raise Trouble("Start monitoring in Fullshift before recording work.")
    one = setup(station)["sent"]
    if not (one and one["ready"]):
        raise Trouble("Fullshift has to try the example photos first.")
    return {"to": one["made_of"][-1], "number": one["number"]}


def _remember(station, sent):
    """Keep what is known about one setup. There is one line for each cameras-job-photos that was ever sent, so going back to an old job is free."""
    with station.edit() as facts:
        facts["setups"] = [one for one in facts.get("setups") or [] if one["made_of"] != sent["made_of"]] + [sent]


class _Digests(set):
    """Unique bytes for office acknowledgement, plus their order for local evidence reconciliation."""

    def __init__(self):
        super().__init__()
        self.uploaded = []


def _photos(station, one, when=None):
    """A run's photos as the calls want them. A file that is gone, or that nobody can read, is left out, and Fullshift will say it is missing."""
    out, digests = [], _Digests()
    if retention.due(one):
        return out, digests
    for shot in one["photos"]:
        path = when in (None, shot["when"]) and picture_in(station.home / "runs" / one["run"], shot["file"])
        try:
            data = path and path.read_bytes()
        except OSError:
            data = None
        if data:
            if when is None:
                # Check the bytes actually sent, even if the file has changed since capture.
                actual = hashlib.sha256(data).hexdigest()
                digests.add(actual)
                digests.uploaded.append(actual)
            jpeg = base64.b64encode(data).decode("ascii")
            out.append({**({"when": shot["when"]} if when is None else {}), "camera": shot["camera"], "at": shot["at"], "jpeg": jpeg})
    return out, digests


def _send_setup(station, key):
    """The setup as it is now, under a number of its own. True once Fullshift has passed it."""
    here, job = setup(station), station.job()
    if here.get("profile"):
        return True
    if not here["practice"]:
        return False
    sent = here["sent"] or {"number": here["next"], "made_of": here["made_of"], "there": False, "ready": None, "because": ""}
    if sent["ready"] is not None:
        return sent["ready"]
    if not here["sent"]:
        _remember(station, sent)                                            # the number first, so that a call cut short is repeated under the same one
    if sent["there"]:
        status, answer = ask("GET", f"/setups/{sent['number']}", key)
    else:
        def shots(moment):
            photos, _ = _photos(station, here["practice"], moment)
            return photos

        status, answer = ask("PUT", f"/setups/{sent['number']}", key, {
            "job": {"title": job["title"], "finished": job["proof"], **({"not_counted": job["reject"]} if job.get("reject") else {})},
            "before": shots("before"),
            "finished": shots("after"), "unfinished": []})
    if status == 401:
        _disconnected(station)
    elif status == 409 and answer.get("next"):
        _remember(station, {**sent, "number": answer["next"]})
    elif status == 404:
        _remember(station, {**sent, "there": False})
    elif status != 200:                                                     # it would be refused again
        _remember(station, {**sent, "ready": False, "because": answer.get("error") or "Fullshift did not take the example photos."})
    else:
        new = {**sent, "there": True, "ready": answer["ready"], "because": answer["because"]}
        if new != sent:
            _remember(station, new)
        if answer["ready"] is not None:
            station.note(f"Fullshift tried the example photos: {'they show it.' if answer['ready'] else answer['because']}")
        return bool(answer["ready"])
    return False


# ---------------------------------------------------------------- the jobs

def unsent(station):
    return runs.indexed(station, lambda rows: [row[2] for row in rows.pending if not retention.due(row[2])], lambda rows: rows.pending)


def queued(station):
    return runs.indexed(station, lambda rows: rows.pending_count())


def progress(station, there):
    """A heartbeat reports both counts from one snapshot without walking the history."""
    return runs.indexed(station, lambda rows: {"queued": rows.pending_count(), "last": rows.numbers.get(there["id"], (0,))[-1]})


def _number(station, there):
    # A permanent reservation under the station lock cannot wait for the next
    # background sweep to notice an import or a correction in an older folder.
    return runs.indexed(station, lambda rows: rows.numbers.get(there["id"], (0,))[-1] + 1, "all")


def _unchanged(station, there, one):
    """Under the station lock, check the recording and its destination across a slow operation."""
    if link(station) != there:
        raise Away("the connection changed")
    # Dict equality treats 1, 1.0 and True alike. Only integer expiry
    # times and job numbers count. Compare the actual JSON types as well.
    current = runs.read(station, one["run"])
    return json.dumps(current, sort_keys=True) == json.dumps(one, sort_keys=True)


def _send_job(station, there, one, batch=None):
    """One job. Its number is written down before it goes, so that it never counts twice."""
    with lock(station.home):
        # An earlier item in the queue may have taken minutes to send.
        if not _unchanged(station, there, one) or one.get("kept") or one.get("refused") or retention.due(one):
            return
        sent = one.get("sent")
        changes = {}
        if not sent or sent["to"] != there["id"]:
            with_ = one["setup"] if one["setup"]["to"] == there["id"] else passed(station)
            sent = {"to": there["id"], "number": _number(station, there), "setup": with_["number"]}
            changes["sent"] = sent
        # Freeze both the number and timing extension in one durable write before the first upload.
        if one.get("timing") and "with_timing" not in one and one.get("v2_job"):
            changes["with_timing"] = station.memory.get("send_timing") == there["id"]
        if changes:
            one = runs.edit(station, one["run"], lambda value: value.update(changes))
        if (one.get("timing") or {}).get("source") == "stopped" and not one.get("with_timing"):
            # Older receivers have no interrupted outcome. Never send a failed
            # job to one as a candidate success.
            runs.untell(station, one)
            runs.edit(station, one["run"], lambda value: value.update(refused="The program stopped this job."))
            return
    photos, digests = _photos(station, one)
    with lock(station.home):
        if not _unchanged(station, there, one) or retention.due(one):
            return
    status, answer = ask("PUT", f"/jobs/{sent['number']}", there["key"], {
        **({"timing": one["timing"]} if one.get("with_timing") else {}),
        "setup": sent["setup"], "started": one["started"], "ended": one["ended"], "photos": photos,
        **{key: one[key] for key in ("unwatched", "unseen") if one.get(key)}}, batch=batch)
    with lock(station.home):
        if _unchanged(station, there, one):
            _receipt(station, one, sent, status, answer, digests)


def same_evidence(one, answer):
    """Confirm the office names this attempt and the complete set of original files, including repeats."""
    sent = one.get("sent") or {}
    hashes, kept = [shot.get("sha256") for shot in one["photos"]], answer.get("kept")
    return bool(hashes and isinstance(kept, list) and len(hashes) == len(kept)
                and all(isinstance(h, str) and h for h in hashes + kept) and sorted(hashes) == sorted(kept)
                and all(type(answer[k]) is int and answer[k] == sent.get("number")
                        for k in ("number", "job") if k in answer)
                and ("helped" not in answer or type(answer["helped"]) is bool))


def decision(one, answer):
    """A corrected assistance flag can change a measure without changing the verdict."""
    helped = answer.get("helped", one.get("office_helped"))
    return dict(answer=answer["answer"], because=answer["because"],
                office_helped=helped if type(helped) is bool else None)


def _receipt(station, one, sent, status, answer, digests):
    if status == 401:
        _disconnected(station)
    elif status == 409 and answer.get("next"):                              # the number was used for something else, by an earlier copy of this folder
        runs.edit(station, one["run"], lambda value: value["sent"].update(number=answer["next"]))
        raise Away("again, under the next number")
    elif status == 409:                                                     # it does not know that setup: the job goes with the one of now
        with station.edit() as facts:
            for known in facts.get("setups") or []:
                if known["number"] == sent["setup"]:
                    known.update(there=False, ready=None)
        runs.edit(station, one["run"], lambda value: value.update(sent=None, setup={"to": None}))
        raise Away("the setup goes first")
    elif status != 200:                                                     # it would be refused again. Its number stays empty there, so the shift shows it
        runs.untell(station, one)                                           # nor do the times that go with it arrive
        runs.edit(station, one["run"], lambda value: value.update(refused=str(answer.get("error") or "Fullshift did not take this job.")))
    elif digests - set(answer.get("kept") or []):
        raise Busy("Fullshift does not have every photo yet")
    else:
        exact = same_evidence(one, answer) and digests.uploaded == [p.get("sha256") for p in one["photos"]]
        receipt = runs.evidence_id(one) if exact else None
        runs.edit(station, one["run"], lambda value: value.update(
            kept=now(), receipt=receipt, **decision(one, answer)))


def _ask_again(station, there, batch=None):
    """The jobs Fullshift has, but has not marked yet. A few at a time, and each in its turn: the oldest may wait for long."""
    memory = station.memory
    if time.monotonic() < memory.get("ask_at", 0):
        return
    memory["ask_at"], last = time.monotonic() + 15, memory.get("asked", "")
    # Most turns have no work. Check files for pending answers directly. The independent
    # history sweep and change notices also discover newly pending records.
    waiting = runs.indexed(station, lambda rows: [row[2] for row in rows.awaiting if row[2]["sent"]["to"] == there["id"]],
                           lambda rows: rows.awaiting)
    for one in sorted(waiting, key=lambda one: (one["run"] <= last, one["run"]))[:5]:
        memory["asked"] = one["run"]
        status, answer = ask("GET", f"/jobs/{one['sent']['number']}", there["key"], batch=batch)
        if status == 200:
            change = decision(one, answer)
            if not same_evidence(one, answer):
                # Older receivers can still display an answer without a complete manifest.
                change["receipt"] = None
            if all(one.get(k) == value for k, value in change.items()):
                continue
        elif status == 404:                  # only a still-waiting job may need a retry
            change = {"kept": None, "answer": None, "receipt": None, "office_helped": None}
        else:
            continue
        with lock(station.home):
            if _unchanged(station, there, one):
                runs.edit(station, one["run"], lambda value: value.update(change))


def _probe_only(previous, destination, outage, pending):
    """The same service and failed batch. Never defer photos in their last five minutes."""
    if previous != (destination, outage, tuple(x["run"] for x in pending[:3])):
        return False
    cutoff = time.time() + 300
    return all("v2_until" not in x or (type(x["v2_until"]) is int and x["v2_until"] > cutoff)
               for x in pending)


@every(2)
def outbox(station):
    """Send what Fullshift does not have yet, oldest first, one at a time. When it cannot be reached, wait a little longer each time.

    One job that does not go does not hold up the rest. After three in a row the trouble is not with the job.
    """
    there, memory = link(station), station.memory
    if not there or time.monotonic() < memory.get("later", 0):
        return
    batch = {}
    went, row, problem = False, 0, None
    outage = memory.get("unreachable") if there.get("shifts") else None
    previous = memory.pop("failed_uploads", None)
    unavailable = []
    try:
        ready = _send_setup(station, there["key"])
        pending = unsent(station)
        for one in pending:
            if ready or one["setup"]["to"] == there["id"]:
                try:
                    _send_job(station, there, one, batch)
                    went, row = True, 0
                except Exception as trouble:
                    if isinstance(trouble, Away) and not isinstance(trouble, Busy):
                        raise
                    row, problem = row + 1, trouble
                    if (outage and not went and memory.get("unreachable") == outage
                            and isinstance(trouble, Busy) and trouble.status in (502, 503, 504)):
                        # Only after three unavailable uploads AND a failed check-in.
                        # Probe with the oldest on the next retry. The marker is consumed
                        # once so a partially recovered service keeps seeing later jobs.
                        unavailable.append(one["run"])
                        if len(unavailable) == 3:
                            memory["failed_uploads"] = there["id"], outage, tuple(unavailable)
                        elif row == 1 and previous and _probe_only(previous, there["id"], outage, pending):
                            raise
                    if row == 3:
                        raise
                    if not isinstance(trouble, Busy):                       # nobody thought of this one
                        from .server import log                             # here, because that part is made of this one
                        log(traceback.format_exc())
        _ask_again(station, there, batch)
    except Away as trouble:
        went, problem = False, trouble
    finally:
        for connection in batch.values():
            connection.close()
    if problem:
        memory["tries"] = memory.get("tries", 0) + 1
        memory["later"] = time.monotonic() + min(60, 2 ** min(memory["tries"], 6))
    else:
        memory["tries"] = 0
    memory["away"] = memory.get("away") or now() if problem and not went else None


# ---------------------------------------------------------------- what the page shows

def page_inputs(station, facts=None):
    """One screen's setup and connection. Never kept between requests or used to authorize work."""
    facts, there = facts or station.facts, link(station)
    return facts, there, _setup(station, facts, there)


@part_of_state("fullshift")
def state(station, inputs=None):
    facts, there, here = inputs or page_inputs(station)
    target = urlsplit(ADDRESS)
    sent, away = here["sent"] or {}, station.memory.get("away")
    private = bool(there and there.get("shifts"))
    status = {"scheduled": private, "monitoring": private and station.memory.get("shift_end", 0) > time.time(),
              "offline": bool(station.memory.get("unreachable"))} if private else {}
    if private:
        from .checkin import setup_test
        test = setup_test(station, there)
        if test:
            status["setupTest"] = test
    if os.environ.get("FULLSHIFT_MANAGED_JOB"):
        status.update(managed=True, onsite=target.scheme == "https", retention=facts.get("v2_retention"))
    return {**status, "connected": bool(there), "unsent": queued(station), "away": away if there and station.memory.get("tries", 0) > 1 else None,
            "page": f"{target.scheme}://{target.netloc}/" + (f"jobs#/jobs/{there['job']}/station" if private else f"?cell={there['id']}" if there else ""),
            "setup": {"number": sent.get("number"), "ready": sent.get("ready"), "because": sent.get("because", ""), "longest_pause_s": (here["practice"] or {}).get("longest_pause_s", 0),
                      "took_s": round(runs.moment(here["practice"]["ended"]) - runs.moment(here["practice"]["started"])) if here["practice"] else 0,
                      **{kind: here[kind] and runs.pictures(here[kind]) for kind in ("practice", "mistake")}}}


@part_of_state("step")
def step(station, inputs=None):
    """What comes next, in one word: the page shows that screen."""
    facts, there, here = inputs or page_inputs(station)
    ready = (here["sent"] or {}).get("ready")
    if station.memory.get("inspection") and station.cameras(facts):
        return "hardware"
    if here.get("profile") and station.cameras(facts) and facts.get("job"):
        return "watch"
    return "cameras" if not station.cameras(facts) else "job" if not facts.get("job") else "practice" if not here["practice"] \
        else "connect" if not there else "watch" if ready else "failed" if ready is False else "testing"
