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
from urllib.parse import urlsplit

from . import retention, runs
from .api import every, offer, part_of_state
from .files import Trouble, now, picture_in, read_json, write_json

# The trial on this computer. Later it will be https://tryblueprint.io/api/fleet, which cannot take these photos yet.
ADDRESS = (os.environ.get("FULLSHIFT_ADDRESS") or "http://127.0.0.1:8750/api/fleet").rstrip("/")


class Away(Exception):
    """Fullshift did not answer. Everything waits here and goes later."""


class Busy(Away):
    """Fullshift cannot take this one now, or somebody else answered in its place. The next one may still go."""

    def __init__(self, words, status=None):
        super().__init__(words)
        self.status = status


def ask(method, path, key, body=None, timeout=90):
    """One call. → (status, answer) when Fullshift itself says something about the call.

    A server in between, another program or an older website says other things, and then nothing here is given up for good:
    only Fullshift's own words refuse a job, and only `connected: false` ends the connection.
    """
    target = urlsplit(ADDRESS)
    if target.scheme != "https" and target.hostname != "127.0.0.1":
        raise Trouble("Fullshift's address has to begin with https.")
    client = (http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection)(target.hostname, target.port, timeout=timeout)
    try:
        client.request(method, target.path + path, None if body is None else json.dumps(body), {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        reply = client.getresponse()
        status, data = reply.status, reply.read()
    except (OSError, http.client.HTTPException) as problem:
        raise Away(type(problem).__name__) from None
    finally:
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
    """{"key", "id"} of this station at Fullshift, or None."""
    saved = read_json(_file(station)) or {}
    key = saved.get("key")
    if not key:
        return None
    shifts = {"shifts": True, "job": saved.get("job")} if saved.get("shifts") else {}
    return {"key": key, "id": key.split(".")[0], **shifts}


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
    if status != 200 or not re.fullmatch(r"[0-9a-f]{64}\.[A-Za-z0-9_-]{43}", str(answer.get("token"))):
        raise Trouble("This code does not work any more. Ask Fullshift for a new one.")
    options = {}
    if answer.get("shifts") is True and re.fullmatch("FS-[A-F0-9]{12}", str(answer.get("job"))):
        options = {"shifts": True, "job": answer["job"]}
    if managed and options.get("job") != managed:
        raise Trouble("This code belongs to another job. Ask for the code for this station.")
    if options and type(answer.get("retention")) is int and 1 <= answer["retention"] <= 3650:
        with station.edit() as facts:
            facts["v2_retention"] = answer["retention"]
    write_json(_file(station), {"key": answer["token"], **options}, private=True)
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
    facts, there = facts or station.facts, link(station)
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


def _photos(station, one, when=None):
    """A run's photos as the calls want them. A file that is gone, or that nobody can read, is left out, and Fullshift will say it is missing."""
    if retention.due(one):
        return []
    out = []
    for shot in one["photos"]:
        path = when in (None, shot["when"]) and picture_in(station.home / "runs" / one["run"], shot["file"])
        try:
            jpeg = path and base64.b64encode(path.read_bytes()).decode()
        except OSError:
            jpeg = None
        if jpeg:
            out.append({**({"when": shot["when"]} if when is None else {}), "camera": shot["camera"], "at": shot["at"], "jpeg": jpeg})
    return out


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
        status, answer = ask("PUT", f"/setups/{sent['number']}", key, {
            "job": {"title": job["title"], "finished": job["proof"], **({"not_counted": job["reject"]} if job.get("reject") else {})},
            "before": _photos(station, here["practice"], "before"),
            "finished": _photos(station, here["practice"], "after"), "unfinished": []})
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
    return [one for one in runs.work(station) if not one.get("kept") and not one.get("refused") and not retention.due(one)]


def _number(station, there):
    return max([one["sent"]["number"] for one in runs.work(station) if (one.get("sent") or {}).get("to") == there["id"]], default=0) + 1


def _send_job(station, there, one):
    """One job. Its number is written down before it goes, so that it never counts twice."""
    sent = one.get("sent")
    if not sent or sent["to"] != there["id"]:
        with_ = one["setup"] if one["setup"]["to"] == there["id"] else passed(station)
        sent = {"to": there["id"], "number": _number(station, there), "setup": with_["number"]}
        runs.edit(station, one["run"], lambda value: value.update(sent=sent))
    photos = _photos(station, one)
    # Freeze the extension on first upload. A retry must be byte-for-byte
    # compatible even if the office has upgraded or restarted since then.
    if one.get("timing") and "with_timing" not in one and one.get("v2_job"):
        share = station.memory.get("send_timing") == there["id"]
        one = runs.edit(station, one["run"], lambda value: value.update(with_timing=share))
    if (one.get("timing") or {}).get("source") == "stopped" and not one.get("with_timing"):
        # Older receivers have no interrupted outcome. Never send a failed
        # job to one as a candidate success.
        runs.untell(station, one)
        runs.edit(station, one["run"], lambda value: value.update(refused="The program stopped this job."))
        return
    status, answer = ask("PUT", f"/jobs/{sent['number']}", there["key"], {
        **({"timing": one["timing"]} if one.get("with_timing") else {}),
        "setup": sent["setup"], "started": one["started"], "ended": one["ended"], "photos": photos,
        **{key: one[key] for key in ("unwatched", "unseen") if one.get(key)}})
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
    elif {hashlib.sha256(base64.b64decode(shot["jpeg"])).hexdigest() for shot in photos} - set(answer.get("kept") or []):
        raise Busy("Fullshift does not have every photo yet")
    else:
        runs.edit(station, one["run"], lambda value: value.update(kept=now(), answer=answer["answer"], because=answer["because"]))


def _ask_again(station, there):
    """The jobs Fullshift has, but has not marked yet. A few at a time, and each in its turn: the oldest may wait for long."""
    memory = station.memory
    if time.monotonic() < memory.get("ask_at", 0):
        return
    memory["ask_at"], last = time.monotonic() + 15, memory.get("asked", "")
    waiting = [one for one in runs.work(station) if one.get("answer") == "waiting" and one["sent"]["to"] == there["id"]]
    for one in sorted(waiting, key=lambda one: (one["run"] <= last, one["run"]))[:5]:
        memory["asked"] = one["run"]
        status, answer = ask("GET", f"/jobs/{one['sent']['number']}", there["key"])
        if status == 200 and (answer["answer"], answer["because"]) != (one["answer"], one["because"]):
            runs.edit(station, one["run"], lambda value: value.update(answer=answer["answer"], because=answer["because"]))
        elif status == 404:                                                 # it is not there after all: it goes once more
            runs.edit(station, one["run"], lambda value: value.update(kept=None, answer=None))


@every(2)
def outbox(station):
    """Send what Fullshift does not have yet, oldest first, one at a time. When it cannot be reached, wait a little longer each time.

    One job that does not go does not hold up the rest. After three in a row the trouble is not with the job.
    """
    there, memory = link(station), station.memory
    if not there or time.monotonic() < memory.get("later", 0):
        return
    went, row, problem = False, 0, None
    try:
        ready = _send_setup(station, there["key"])
        for one in unsent(station):
            if ready or one["setup"]["to"] == there["id"]:
                try:
                    _send_job(station, there, one)
                    went, row = True, 0
                except Exception as trouble:
                    if isinstance(trouble, Away) and not isinstance(trouble, Busy):
                        raise
                    row, problem = row + 1, trouble
                    if row == 3:
                        raise
                    if not isinstance(trouble, Busy):                       # nobody thought of this one
                        from .server import log                             # here, because that part is made of this one
                        log(traceback.format_exc())
        _ask_again(station, there)
    except Away as trouble:
        went, problem = False, trouble
    if problem:
        memory["tries"] = memory.get("tries", 0) + 1
        memory["later"] = time.monotonic() + min(60, 2 ** memory["tries"])
    else:
        memory["tries"] = 0
    memory["away"] = memory.get("away") or now() if problem and not went else None


# ---------------------------------------------------------------- what the page shows

@part_of_state("fullshift")
def state(station):
    here, there, target = setup(station), link(station), urlsplit(ADDRESS)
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
        from .enrollment import waiting
        status.update(installing=waiting(station), managed=True, onsite=target.scheme == "https", retention=station.facts.get("v2_retention"))
    return {**status, "connected": bool(there), "unsent": len(unsent(station)), "away": away if there and station.memory.get("tries", 0) > 1 else None,
            "page": f"{target.scheme}://{target.netloc}/" + (f"jobs#/jobs/{there['job']}/station" if private else f"?cell={there['id']}" if there else ""),
            "setup": {"number": sent.get("number"), "ready": sent.get("ready"), "because": sent.get("because", ""), "longest_pause_s": (here["practice"] or {}).get("longest_pause_s", 0),
                      "took_s": round(runs.moment(here["practice"]["ended"]) - runs.moment(here["practice"]["started"])) if here["practice"] else 0,
                      **{kind: here[kind] and runs.pictures(here[kind]) for kind in ("practice", "mistake")}}}


@part_of_state("step")
def step(station):
    """What comes next, in one word: the page shows that screen."""
    facts, here = station.facts, setup(station)
    ready = (here["sent"] or {}).get("ready")
    if station.memory.get("inspection") and station.cameras(facts):
        return "hardware"
    if here.get("profile") and station.cameras(facts) and facts.get("job"):
        return "watch"
    return "cameras" if not station.cameras(facts) else "job" if not facts.get("job") else "practice" if not here["practice"] \
        else "connect" if not link(station) else "watch" if ready else "failed" if ready is False else "testing"
