"""The job that the customer approved on Fullshift's page. This robot takes it over by itself, between two tries.

The check-in (`station.brains`) says which job there is and which version. The whole of it comes once. What somebody
wrote or changed at this robot is never overwritten in silence: the page shows both, and a person chooses. Lessons
stay with their job: another job starts without them, and finds its own again when it comes back.
"""

import base64
import hashlib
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


def heard(folder, job):
    """The Office said at a check-in which job is approved."""
    if isinstance(job, dict) and re.fullmatch(r"job-[0-9a-f]{16}", str(job.get("id"))) and type(job.get("version")) is int:
        _save(folder, want=[job["id"], job["version"]])


def take(robot):
    """Fetch what is new, use it if nobody loses anything by that, and tell the Office what this robot has now."""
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
    return new if new and _key(new) != _key(_have(robot)) else None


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
        _aside(robot, slug(robot.job.read()["title"], "job") + time.strftime("-%Y%m%d-%H%M%S"))
        _use(robot)


def shown(robot):
    """What the page says about it."""
    have, new = _have(robot), waiting(robot)
    if not have and not new:
        return None
    return dict({k: have[k] for k in ("version", "by", "at")} if have else {}, changed=_changed(robot),
                new=new and dict({k: new[k] for k in ("version", "by", "at", "words")}, photos=len(new["photos"]),
                                 kept=_seen(robot.home).get("kept") == _key(new)))


# ------------------------------------------------------------ inside

def _free(robot):
    """Never during a try or a batch. A try that somebody still has to judge gets a quarter of an hour, for the lesson that comes with it."""
    if robot.phase != "ready" or robot.now or getattr(getattr(robot, "batch", None), "running", False):
        return False
    last = (robot.tries() or [{}])[-1]
    return "right" in last or time.time() - last.get("at", 0) > 900


def _use(robot):
    new, have = _new(robot), _have(robot)
    lists = lambda job: {key: job.read()[key] for key in LISTS}  # the lessons, and the rules for when something goes wrong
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
    """The words and photos as they are. A lesson is no change: it comes from working."""
    read = job.read()
    parts = [json.dumps([read[key] for key in MOST]).encode()] + [job.photo(name).read_bytes() for name in read["photos"]]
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
    status, reply = fullshift.ask("POST", "/robot/job", there["key"], {"have": _now(robot)}, timeout=30) if there else (0, {})
    if status != 200:
        raise Trouble("The Office did not give the job.")
    new = reply.get("job")
    try:
        if new and not (isinstance(new["id"], str) and isinstance(new["by"], str) and type(new["version"]) is int and type(new["at"]) in (int, float)
                        and all(len(text) <= MOST[key] for key, text in new["words"].items())
                        and all(NAME.fullmatch(name) and len(data) < PHOTO and base64.b64decode(data, validate=True).startswith(b"\xff\xd8")
                                for name, data in new["photos"].items())):
            raise ValueError
    except (KeyError, TypeError, ValueError, AttributeError):  # only words and JPEG photos under our own names come in
        raise Trouble("The approved job is not described completely.") from None
    return new


def _key(job):
    return [job["id"], job["version"]] if job else None


def _new(robot):
    return read_json(robot.home / NEW)


def _have(robot):
    return _seen(robot.home).get("have")


def _seen(folder):
    return read_json(Path(folder) / FILE) or {}


def _save(folder, **change):
    seen = _seen(folder)
    if {**seen, **change} != seen:
        write_json(Path(folder) / FILE, {**seen, **change}, private=True)
