"""The job that the customer approved on Fullshift's page. This robot takes it over by itself, between two tries.

The check-in (`station.brains`) says which job there is and which version. The whole of it comes once. What somebody
wrote or changed at this robot is never overwritten in silence: the page shows both, and a person chooses. Lessons
stay with their job: another job starts without them, and finds its own again when it comes back.
"""

import base64
import hashlib
import hmac
import tempfile
import json
import re
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

from . import fullshift
from .files import Trouble, read_json, slug, write_json
from .jobfile import LISTS, MOST, NAME, PHOTO, JobFile

FILE = ".approved.json"  # which job the Office wants here, which one is here, and what the Office was told about it
NEW = ".approved-new.json"  # the whole of the newest one
ASIDE = "jobs"  # the folders of jobs that this robot does not do now


# A controller may still have an unexpired permit on disk if a full disk
# prevents saving a revocation. Stop renewal in this process regardless.
# A new process must pair/check in and qualify before it can work.
_unwritten_stops = set()


def _stop_write_failed(folder):
    _unwritten_stops.add(Path(folder).resolve())


def heard(folder, job):
    """Serialize check-in headers with publication so a stale poll cannot clear a hold."""
    from .files import lock

    if isinstance(job, dict):
        try:
            with lock(Path(folder)):
                _heard(folder, job)
        except (OSError, Trouble):
            if job.get("protocol") == 2:
                _stop_write_failed(folder)
            raise


def _heard(folder, job):
    if (
        isinstance(job, dict)
        and re.fullmatch(r"job-[0-9a-f]{16}", str(job.get("id")))
        and type(job.get("version")) is int
    ):
        seen = _seen(folder)
        if job.get("protocol") == 2:
            sequence = job.get("sequence")
            if (
                type(sequence) is not int
                or sequence < seen.get("sequence", 1)
                or (sequence == seen.get("sequence") and seen.get("hold"))
            ):
                return
            if sequence == seen.get("sequence") and seen.get("want") != _key(job):
                _save(folder, denied=True, hold=True)
                return
            marker = Path(folder) / ".managed-job"
            if not marker.exists():
                write_json(marker, {"protocol": 2}, private=True)
            _save(
                folder,
                secure=True,
                sequence=sequence,
                hold=job.get("held") is not False,
                want=[job["id"], job["version"]],
            )
        elif not seen.get("secure"):
            want = seen.get("want")
            if not want or want[0] != job["id"] or want[1] <= job["version"]:
                _save(folder, want=[job["id"], job["version"]])


def take(robot):
    """Fetch what is new, use it if nobody loses anything by that, and tell the Office what this robot has now."""
    if _seen(robot.home).get("secure"):
        return sync(robot)
    want = _seen(robot.home).get("want")
    if not want:
        return
    if want not in (_key(_have(robot)), _key(_new(robot))):
        new = _ask(robot)
        if not new or _key(new) != want:
            return
        write_json(robot.home / NEW, new, private=True)
    with robot.lock:
        if waiting(robot) and _free(robot) and not _changed(robot):
            _use(robot)
    now = _now(robot)
    if now != _seen(robot.home).get("told"):
        _ask(robot)
        _save(robot.home, told=now)


def waiting(robot):
    """The approved job that this robot does not do yet, or None."""
    new = _new(robot)
    return new if new and _key(new) == _seen(robot.home).get("want") and _key(new) != _key(_have(robot)) else None


def choose(robot, use):
    """A person at the robot decides between the approved job and the one that was written here."""
    with robot.lock:
        new = waiting(robot)
        if not new:
            raise Trouble("There is no other job to choose.")
        if not use:
            return _save(robot.home, kept=_key(new))
        if not _free(robot):
            raise Trouble("First say whether the last try was right, and wait until the robot rests.")
        if _seen(robot.home).get("secure"):
            return activate(robot, _seen(robot.home)["pending"])
        _aside(robot, slug(robot.job.read()["title"], "job") + time.strftime("-%Y%m%d-%H%M%S"))
        _use(robot)


def shown(robot):
    """What the page says about it."""
    have, new = _have(robot), waiting(robot)
    if not have and not new:
        return None
    return dict(
        {k: have[k] for k in ("version", "by", "at")} if have else {},
        changed=_changed(robot),
        new=new
        and dict(
            {k: new[k] for k in ("version", "by", "at", "words")},
            photos=len(new["photos"]),
            kept=_seen(robot.home).get("kept") == _key(new),
        ),
    )


# ------------------------------------------------------------ inside


def _free(robot):
    """Never during a try or a batch. A try that somebody still has to judge gets a quarter of an hour, for the lesson that comes with it."""
    if (
        robot.phase != "ready"
        or robot.now
        or getattr(getattr(robot, "front", None), "now", False)
        or getattr(getattr(robot, "batch", None), "running", False)
    ):
        return False
    last = (robot.tries() or [{}])[-1]
    return (
        "right" in last
        or (last.get("batch") and last.get("went") in ("right", "wrong", "nothing"))
        or time.time() - last.get("at", 0) > 900
    )


def _use(robot):
    new, have = _new(robot), _have(robot)
    lists = lambda job: {
        key: job.read()[key] for key in LISTS
    }  # the lessons, and the rules for when something goes wrong
    kept, before = lists(robot.job), robot.home / ASIDE / new["id"]
    if not have or have["id"] != new["id"]:
        if have:
            _aside(robot, have["id"])
        kept = lists(JobFile(before)) if before.is_dir() else dict.fromkeys(LISTS, [])
    words = {**dict.fromkeys(MOST, ""), **new["words"]}
    robot.job.replace({**words, **kept}, {name: base64.b64decode(data) for name, data in new["photos"].items()})
    _save(robot.home, have=dict({k: new[k] for k in ("id", "version", "by", "at")}, mark=_mark(robot.job)), kept=None)


def _aside(robot, name):
    there = robot.home / ASIDE / name
    shutil.rmtree(there, ignore_errors=True)
    shutil.copytree(robot.job.home, there, ignore=shutil.ignore_patterns(".*"))


def _mark(job):
    """A managed example's name distinguishes a right outcome from a wrong one."""
    read = job.read()
    parts = [json.dumps([read[key] for key in MOST]).encode()] + [
        (name.encode() + b"\0" if job.home.name.startswith("approved-") else b"") + job.photo(name).read_bytes()
        for name in read["photos"]
    ]
    return hashlib.sha256(b"\0".join(hashlib.sha256(part).digest() for part in parts)).hexdigest()


def _changed(robot):
    """Whether somebody wrote the job here, or changed the approved one."""
    have = _have(robot)
    return have["mark"] != _mark(robot.job) if have else any(robot.job.read().values())


def _now(robot):
    have = _have(robot)
    return have and dict(id=have["id"], version=have["version"], changed=_changed(robot))


def _ask(robot):
    """Tell the Office what is here. It answers with the whole job when that is another one."""
    there = fullshift.link(SimpleNamespace(home=robot.home))
    status, reply = (
        fullshift.ask("POST", "/robot/job", there["key"], {"have": _now(robot)}, timeout=30) if there else (0, {})
    )
    if status != 200:
        raise Trouble("The Office did not give the job.")
    new = reply.get("job")
    try:
        if new and not (
            isinstance(new["id"], str)
            and isinstance(new["by"], str)
            and type(new["version"]) is int
            and type(new["at"]) in (int, float)
            and all(len(text) <= MOST[key] for key, text in new["words"].items())
            and all(
                NAME.fullmatch(name)
                and len(data) < PHOTO
                and base64.b64decode(data, validate=True).startswith(b"\xff\xd8")
                for name, data in new["photos"].items()
            )
        ):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):  # only words and JPEG photos under our own names come in
        raise Trouble("The approved job is not described completely.") from None
    return new


def _key(job):
    return [job["id"], job["version"]] if job else None


def _new(robot):
    seen = _seen(robot.home)
    if seen.get("secure"):
        return (seen.get("pending") or {}).get("job")
    return read_json(robot.home / NEW)


def _have(robot):
    return _seen(robot.home).get("have")


def _seen(folder):
    return read_json(Path(folder) / FILE) or {}


def _save(folder, **change):
    from .files import lock

    try:
        with lock(Path(folder)):
            seen = _seen(folder)
            if {**seen, **change} != seen:
                write_json(Path(folder) / FILE, {**seen, **change}, private=True)
    except (OSError, Trouble):
        if change.get("denied") or change.get("hold"):
            _stop_write_failed(folder)
        raise


# Protocol 2. The paired transport authenticates the Office. The MAC binds the
# whole response (including images) to that one session, even while staged.
def verified(robot, envelope):
    from . import rules, setups

    link = fullshift.link(robot)
    try:
        payload = envelope["payload"]
        mac = hmac.new(link["key"].encode(), payload.encode(), "sha256").hexdigest()
        if not hmac.compare_digest(mac, envelope["mac"]):
            raise ValueError
        doc = json.loads(payload)
        job = doc["job"]
        now = time.time() * 1000
        if not (
            doc["protocol"] == 2
            and doc["installation"] == link["job"]
            and isinstance(doc["site"], str) and doc["site"].strip()
            and type(doc["issued"]) is int and type(doc["expires"]) is int
            and doc["issued"] <= now + 3000
            and now < doc["expires"] <= doc["issued"] + 60000
            and type(doc["sequence"]) is int
            and doc["sequence"] >= 1
            and re.fullmatch("[a-f0-9]{64}", doc["material"])
            and re.fullmatch("job-[0-9a-f]{16}", job["id"])
            and type(job["version"]) is int
            and job["version"] > 0
            and job["by"].strip()
            and type(job["at"]) is int
            and type(job["people"]) is list and len(job["people"]) <= 2
            and all(isinstance(p, str) and len(p) <= 160 for p in job["people"])
            and all(job["words"][k].strip() for k in ("title", "do", "right", "over", "round"))
            and all(isinstance(v, str) and len(v) <= MOST[k] for k, v in job["words"].items())
            and all(
                NAME.fullmatch(name)
                and len(data) < PHOTO
                and base64.b64decode(data, validate=True).startswith(b"\xff\xd8")
                for name, data in job["photos"].items()
            )
        ):
            raise ValueError
        agent = doc["agent"]
        criteria = doc["criteria"]

        def positive(k):
            return type(criteria[k]) in (int, float) and 0 < criteria[k] < 1e10

        if not (
            doc["setup"] in setups.SETUPS
            and doc["setup"] != "own"
            and set(agent) == {"name", "model", "kind", "url"}
            and all(isinstance(s, str) for s in agent.values())
            and all(agent[k].strip() for k in ["name", "kind", "url"])
            and all(positive(k) for k in ["units", "windowHours", "shiftHours", "shifts", "independentPercent"])
            and 95 <= criteria["independentPercent"] <= 100
            and criteria["acceptance"].strip()
            and criteria["unit"].strip()
            and all(
                type(criteria[k]) in (int, float) and 0 <= criteria[k] < 1e10
                for k in ["maxHelp", "maxEscapes", "maxRejects"]
            )
            and re.fullmatch("[a-f0-9]{64}", criteria["evidenceRevision"])
        ):
            raise ValueError
        policy = job["policy"]
        if not isinstance(policy["conflicts"], list) or set(policy["rules"]) != {"site", "job"}:
            raise ValueError
        selected = {}
        for level in policy["rules"].values():
            if not isinstance(level, list) or len(level) > rules.RULES:
                raise ValueError
            for line in level:
                if not isinstance(line, str) or rules.refuse(line):
                    raise ValueError
                rule = rules.read(line)
                if rule.word not in ("Dropped", "Missed", "Slow") or rule.more:
                    raise ValueError
                if rule.word == "Slow":
                    if not re.fullmatch(r"[1-9]\d? minutes", rule.which):
                        raise ValueError
                elif rule.which:
                    raise ValueError
                if rule.do not in ("stop", "ask") and not (rule.word == "Dropped" and rule.do == "set it aside"):
                    raise ValueError
                if rule.tell != (("manager",) if rule.do == "stop" else ("here",)):
                    raise ValueError
                if rule.do == "stop" and (not job["people"] or not job["people"][0].strip()):
                    raise ValueError
                if selected.setdefault(rule.word, line) != line:
                    raise ValueError
        return doc
    except (TypeError, AttributeError, ValueError, KeyError):
        raise Trouble(
            "The assignment is incomplete, expired or belongs to another installation. Reconnect to Fullshift."
        ) from None


def opened(folder):
    # One atomic pointer in the same file as the version and receipt. A crash
    # before publication leaves either the old job or an unused directory.
    seen = _seen(folder)
    name = (seen.get("have") or {}).get("generation")
    return JobFile(Path(folder) / (name if name and re.fullmatch(r"approved-[\w-]+", name) else "job"))


def activate(robot, pending):
    seen = _seen(robot.home)
    doc = verified(robot, pending)
    job = doc["job"]
    if seen.get("hold") or not _free(robot) or doc["sequence"] != seen["sequence"] or _key(job) != seen["want"]:
        raise Trouble("Wait for a current assignment and an idle robot.")
    old = robot.job.read()
    same = (_have(robot) or {}).get("id") == job["id"]
    prior = seen.get("lessons", {}).get(job["id"])
    if not same and prior and re.fullmatch(r"approved-[\w-]+", prior):
        previous = JobFile(robot.home / prior).read()
        old["lessons"] = previous["lessons"]
        old["trouble"] = previous["trouble"]
        same = True
    if job["policy"]["conflicts"]:
        raise Trouble("Ask the site to resolve the conflicting rules before starting.")
    stage = JobFile(tempfile.mkdtemp(prefix="approved-", dir=robot.home))
    stage.replace(
        {**job["words"], **{k: old[k] if same else [] for k in LISTS}},
        {k: base64.b64decode(v) for k, v in job["photos"].items()},
    )
    if any(stage.read()[k] != v for k, v in job["words"].items()):
        raise Trouble("The job contains a heading or formatting that changes its meaning.")
    have = {k: job[k] for k in ("id", "version", "by", "at")}
    have.update(generation=stage.home.name, mark=_mark(stage), sequence=doc["sequence"], material=doc["material"])
    from .files import lock

    with lock(robot.home):
        if _seen(robot.home) != seen:
            raise Trouble("The assignment changed. Check it again.")
        history = seen.get("lessons", {})
        if _have(robot):
            history[_have(robot)["id"]] = robot.job.home.name
        _save(robot.home, have=have, active=pending, pending=None, kept=None, lessons=history)
        robot.job = stage


def sync(robot):
    link = fullshift.link(robot)
    seen = _seen(robot.home)
    if not link:
        raise Trouble("Connect to Fullshift again.")
    if seen.get("hold"):
        return
    status, response = fullshift.ask(
        "POST",
        "/robot/job",
        link["key"],
        dict(have=_now(robot), protocol=2, **({"receipt": seen["receipt"]} if seen.get("receipt") else {})),
        timeout=6,
    )
    if status != 200:
        _save(robot.home, denied=True)
        raise Trouble("The Office has put this installation on hold.")
    doc = verified(robot, response)
    job, seq = doc["job"], doc["sequence"]
    packet = {**response, "job": job}
    from .files import lock

    # A newer check-in may have arrived while downloading. Serialize the
    # sequence comparison with publication, never with a network wait.
    with robot.lock, lock(robot.home):
        state = _seen(robot.home)
        if state.get("hold") or seq < state["sequence"] or (seq == state["sequence"] and _key(job) != state["want"]):
            return
        # A renewal may change only the lease. Compare pending as well as
        # active versions, including equipment, criteria and agent identity.
        for previous in (state.get("pending"), state.get("active")):
            if not previous:
                continue
            prior = json.loads(previous["payload"])
            if prior["site"] != doc["site"] or prior["issued"] > doc["issued"]:
                raise Trouble("The site or version does not match this robot.")
            if prior["sequence"] == seq and any(
                prior.get(k) != doc.get(k) for k in (set(prior) | set(doc)) - {"issued", "expires"}
            ):
                _save(robot.home, denied=True, receipt=dict(sequence=seq, status="blocked"))
                raise Trouble("The same assignment changed. Ask the site to approve a new version.")
        old = state.get("active")
        if old:
            before = json.loads(old["payload"])
            if (
                seq > before["sequence"]
                and job["id"] == before["job"]["id"]
                and job["version"] <= before["job"]["version"]
            ) or (seq == before["sequence"] and before["job"] != job):
                raise Trouble("The same version arrived with different contents.")
        _save(robot.home, sequence=seq, want=_key(job), denied=False)
        if _key(_have(robot)) == _key(job):
            _save(robot.home, active=packet)
            if doc["material"] != _have(robot).get("material"):
                _save(robot.home, denied=True, receipt=dict(sequence=seq, status="blocked"))
                raise Trouble("The assigned equipment or agent changed. Ask Fullshift to approve a new job version.")
        else:
            _save(robot.home, pending=packet)
            if _free(robot) and not _changed(robot):
                activate(robot, packet)
        status = "conflict" if _changed(robot) else "pending" if waiting(robot) else "active"
        if (
            job["policy"]["conflicts"]
            or status == "active"
            and getattr(robot, "qualified_material", None) != doc["material"]
        ):
            status = "blocked"
        receipt = dict(sequence=seq, status=status)
        _save(robot.home, receipt=receipt)
        report = _now(robot)
    # A guided check may wait indefinitely before starting the usual poller.
    # Send changes immediately outside the robot lock. A reply never authorizes
    # work directly. A newer packet is fetched and validated on the next poll.
    if receipt != seen.get("receipt"):
        code, _ = fullshift.ask(
            "POST", "/robot/job", link["key"], dict(have=report, protocol=2, receipt=receipt), timeout=6
        )
        if code != 200:
            _save(robot.home, denied=True)
            raise Trouble("Check the installation and its approval with Fullshift.")


def required(robot):
    seen = _seen(robot.home)
    if not seen.get("secure"):
        return []
    active = seen.get("active")
    if not active:
        return []
    # Display remains available offline. Before movement the original packet
    # and its expiry are checked again by permit().
    return list(json.loads(active["payload"])["job"]["policy"]["rules"].values())


def permit(robot, brain=None, continuing=False):
    from . import brains

    if Path(robot.home).resolve() in _unwritten_stops:
        raise Trouble("Station could not save a stop. Check the disk, reopen Station and confirm the job.")
    seen = _seen(robot.home)
    if not seen.get("secure"):
        if ((robot.home / FILE).exists() and not seen or (robot.home / ".managed-job").exists()
                or robot.job.home.name.startswith("approved-")):
            raise Trouble("The approved assignment cannot be read.")
        return {}
    if seen.get("hold") or seen.get("denied") or not seen.get("active"):
        raise Trouble("Work is on hold. Reconnect and check the approved job.")
    doc = verified(robot, seen["active"])
    have = seen["have"]
    if (
        doc["sequence"] != have["sequence"]
        or _key(have) != _key(doc["job"])
        or have["material"] != doc["material"]
        or not continuing
        and seen["sequence"] != doc["sequence"]
        or _changed(robot)
    ):
        raise Trouble("Review the pending job and local changes before starting.")
    job = doc["job"]
    local = robot.job.read()
    if (
        set(local["photos"]) != set(job["photos"])
        or any(local[k] != job["words"].get(k, "") for k in MOST)
        or any(robot.job.photo(k).read_bytes() != base64.b64decode(v) for k, v in job["photos"].items())
    ):
        raise Trouble("The instructions or examples changed. Review the approved version.")
    if job["policy"]["conflicts"]:
        raise Trouble(job["policy"]["conflicts"][0])
    if not getattr(robot, "desk", None) or isinstance(brain, (brains.Movement, brains.Boss)):
        raise Trouble("This controller cannot enforce the approved rules.")
    row = read_json(robot.home / brains.FILE) or {}
    if doc["setup"] != brains.told(robot.home) or any(row.get(k) != v for k, v in doc["agent"].items()):
        raise Trouble("The setup or agent changed. Ask Fullshift to qualify this version.")
    if not getattr(robot, "practice", None) or getattr(robot, "qualified_material", None) != doc["material"]:
        raise Trouble("This job and equipment need a qualified installation check before use.")
    return dict(job=have["id"], version=have["version"], sequence=doc["sequence"], material=doc["material"])
