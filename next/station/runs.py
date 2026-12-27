"""The photos of one run: from before, while something moved, and after. Station takes them. What they show, Fullshift says.

Three kinds: the practice run a person said is finished, one with a mistake, and work.
"""
import hashlib
import json
import os
import shutil
import time
from datetime import datetime, timezone

from . import api, retention, timing
from .api import every, offer, part_of_state
from .files import Trouble, fresh, inside, is_picture, lock, now, read_json, when, write_bytes, write_json

KINDS, MOMENTS = ("practice", "mistake", "work"), ("before", "during", "after")
MOST = 2_900_000                                   # bytes in one photo, which is what Fullshift takes; a camera's picture is about a tenth of that
LOST = 40                                          # seconds without a look, and nobody was watching
SHOWN = 40                                         # so many of the newest jobs the page shows
DAYS = 2                                           # then a job that is sent and marked moves out of the way
ANSWERS = ("finished", "not finished", "can't tell", "not a job", "waiting", "refused")


def folder(station, run):
    path = inside(station.home / "runs", run)
    if not (path / "run.json").is_file():
        raise Trouble("That run is not here any more.")
    return path


def read(station, run):
    value = read_json(folder(station, run) / "run.json")
    if not isinstance(value, dict):
        raise Trouble("That run's file is damaged. Its photos are still in the folder.")
    return value


def edit(station, run, change):
    """Change one run's file: `edit(station, run, lambda one: one.update(state="finished"))`."""
    with lock(station.home):
        value = read(station, run)
        change(value)
        write_json(folder(station, run) / "run.json", value)
        news(station)
    return value


def sound(value, name):
    """Whether every part of Station, and the page, can work with this run. One that is damaged must not take the others with it."""
    try:
        json.dumps(value, allow_nan=False, ensure_ascii=False).encode()    # what this refuses, a browser cannot read
        over, sent = value["state"] == "finished", value.get("sent")
        return bool(value["run"] == name and value["kind"] in KINDS and when(value["started"]) and value["job"]["id"] and isinstance(value["views"], dict)
                    and all(isinstance(shot[key], str) for shot in value["photos"] for key in ("when", "camera", "file", "at"))
                    and (not over or when(value["ended"]) and when(value["finished_at"])) and (value["kind"] != "work" or "to" in value["setup"])
                    and (not sent or "to" in sent and "setup" in sent and isinstance(sent["number"], int)))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def news(station):
    """The page looks at the time of this file."""
    (station.home / "runs" / ".changed").touch()


_kept = {}                                         # run.json files already read: path → (mark, value)


def everything(station):
    """Every run in the folder, oldest first. A file that did not change is not read again."""
    top = station.home / "runs"
    out, read_before, here = [], _kept.setdefault(str(top), {}), set()
    try:
        folders = [one for one in os.scandir(str(top)) if one.is_dir()]
    except OSError:
        folders = []
    for one in folders:
        path = os.path.join(one.path, "run.json")
        try:
            stat = os.stat(path)
        except OSError:
            continue
        here.add(path)
        mark, known = (stat.st_mtime_ns, stat.st_size), read_before.get(path)
        if not known or known[0] != mark:
            value = read_json(path)
            known = read_before[path] = (mark, value, sound(value, one.name))
        value = known[1]
        if known[2]:
            out.append(value)
    for path in set(list(read_before)) - here:
        read_before.pop(path, None)
    return sorted(out, key=lambda one: (moment(one.get("ended") or one["started"]), one["run"]))


def moment(text):
    at = when(text)
    return at.timestamp() if at else 0.0


def stamp(at):
    """Seconds since 1970, the way this computer writes a time."""
    return datetime.fromtimestamp(at, timezone.utc).astimezone().isoformat(timespec="seconds")


def work(station):
    """The jobs that were watched from beginning to end, oldest first."""
    return [one for one in everything(station) if one["kind"] == "work" and one["state"] == "finished"]


def example(station, kind, facts):
    """The newest practice run or mistake that fits the cameras and the job as they are now."""
    since = moment(facts.get("photos_since")) if facts.get("photos_since") else 0.0
    return next((one for one in reversed(everything(station)) if one["kind"] == kind and not retention.due(one) and one["state"] == "finished" and one["views"] == station.views(facts)
                 and one["job"]["id"] == (facts.get("job") or {}).get("id") and moment(one["finished_at"]) > since), None)


@offer("run.start")
def start(station, body):
    """Something started to move, or somebody presses the button for a photo."""
    from .fullshift import passed                  # here, because that part is made of this one
    facts, kind = station.facts, body.get("kind")
    if kind not in KINDS:
        raise Trouble("A run is practice, a mistake or work.")
    if not facts.get("job"):
        raise Trouble("Say what the job is first.")
    value = {**retention.policy(facts), "kind": kind, "state": "running", "started": now(), "job": facts["job"], "views": station.views(facts), "tab": body.get("tab"), "photos": []}
    # The camera detector can see movement while the last idle report
    # expires. Only allow its short local buffer, never a robot timestamp.
    movement = body.get("movement")
    if type(movement) is int and 0 <= time.time()*1000 - movement <= (timing.TTL + 1)*1000:
        value["started"] = timing.iso(movement)
    if kind == "work":
        if value["tab"]:
            look(station, {"tab": value["tab"]})     # this window saw it begin
        value["setup"] = passed(station)
    with lock(station.home):
        home = fresh(station.home / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S"))
        home.mkdir(parents=True)
        try:
            write_json(home / "run.json", {"run": home.name, **value})
        except OSError:
            shutil.rmtree(home, ignore_errors=True)
            raise
        news(station)
    return {"run": home.name}


@offer("run.photo")
def photo(station, body):
    """One photo of a run: from before, during or after, and by which camera."""
    data, at, camera, path = body.get("data"), body.get("when"), str(body.get("camera") or ""), folder(station, body.get("run", ""))
    if not isinstance(data, (bytes, bytearray)) or len(data) > MOST or is_picture(data) != ".jpg":
        raise Trouble("Station takes JPEG photos of up to 3 MB.")
    if at not in MOMENTS or camera not in read(station, body["run"])["views"]:
        raise Trouble("Say which camera took the photo, and whether it is from before, during or after.")

    def add(value):
        if retention.due(value) or value["state"] != "running":
            raise Trouble("That run is over.")
        same = sum(one["when"] == at and one["camera"] == camera for one in value["photos"])
        file = f"{at}-{camera}{'-' + str(same + 1) if same else ''}.jpg"
        write_bytes(inside(path, file), bytes(data))
        value["photos"].append({"when": at, "camera": camera, "file": file, "at": body.get("at") if when(body.get("at")) else now(), "sha256": hashlib.sha256(data).hexdigest()})
    edit(station, body["run"], add)
    return {}


@offer("run.finish")
def finish(station, body):
    """It is over. Work goes to Fullshift. The other two become this station's examples.

    `kind`: a practice run that did not end well is as good an example of a mistake as one made on purpose.
    `unseen`: the cameras that did not show the whole job any more.
    """
    value, kind = read(station, body.get("run", "")), body.get("kind")
    if kind and (value["kind"] == "work" or kind not in ("practice", "mistake")):
        raise Trouble("Only a practice run can turn out to be a mistake.")
    if value["kind"] != "work" and not {one["camera"] for one in value["photos"] if one["when"] == "after"} >= set(value["views"]):
        raise Trouble("A camera gave no photo. Check that all of them are on, then try again.")

    def end(one):
        if one["kind"] == "work" and one["state"] != "running":
            raise Trouble("The page was away for a while in the middle of it.")
        ended = body.get("ended") if when(body.get("ended")) else now()
        one.update(state="finished", kind=kind or one["kind"], ended=max(ended, one["started"], key=moment), finished_at=datetime.now().astimezone().isoformat())
        if body.get("signal"):
            following = timing.finish(station, one, body["signal"])
            # Never reuse an image of the next job to finish this one. Keep
            # the record, but make a gap explicit if the camera was too slow.
            invalid = {shot["camera"] for shot in one["photos"] if
                       (shot["when"] == "before" and moment(shot["at"]) > moment(one["started"])) or
                       (shot["when"] == "after" and (moment(shot["at"]) < moment(one["ended"]) or
                        (following is not None and moment(shot["at"]) >= following/1000)))}
            if invalid:
                one["unseen"] = sorted(invalid)
            if one["kind"] == "practice" and (invalid or one["timing"]["source"] == "stopped"):
                raise Trouble("This example stopped or missed a camera view. Try the practice run again.")
        else:
            one["timing"] = {"source": "camera"}
        if body.get("unseen"):
            one["unseen"] = [camera for camera in one["views"] if camera in body["unseen"] or camera in one.get("unseen", [])]
        if one["kind"] == "practice":              # how long this robot stands still in the middle of a job
            one["longest_pause_s"] = round(max([float(pause) for pause in body.get("pauses") or []], default=0.0), 1)
        if one["kind"] == "work":
            one["unwatched"] = untold(station)
            if one.get("v2_job"):
                # A terminal refusal or an offline expiry must still leave a sequence gap for Fullshift.
                from .fullshift import _number
                to = one["setup"]["to"]
                one["sent"] = {"to": to, "number": _number(station, {"id": to}), "setup": one["setup"]["number"]}
    with lock(station.home):
        value = edit(station, value["run"], end)
        if value.get("unwatched"):
            write_json(station.home / "runs" / ".unwatched.json", [])      # after the job has them: told twice does no harm
    if value["kind"] != "work":
        station.note("The photos of a finished one were taken." if value["kind"] == "practice" else "The photos of one with a mistake were taken.")
    return {}


@offer("run.drop")
def drop(station, body):
    """Nobody saw how it ended, or it could not be saved. Its photos go away again, and the next job tells that nobody watched
    since it began. `began` is for work that did not even get a run. What is finished stays, and the answer says so."""
    began = [moment(body["began"])] if when(body.get("began")) else []
    with lock(station.home):
        if body.get("run") or not began:
            value = read(station, body.get("run", ""))
            if value["state"] == "finished":
                return {"kept": True}
            shutil.rmtree(folder(station, value["run"]))
            news(station)
            if value["kind"] != "work":
                return {}
            began.append(moment(value["started"]))
        watch = station.memory.get("watch")
        lost(station, min(began))
        gap(station)                               # at once, because this window goes on watching
        if watch:
            station.memory["watch"] = watch
    return {}


@offer("setup.again")
def again(station, body):
    """New example photos, from the beginning."""
    with station.edit() as facts:
        facts["photos_since"] = datetime.now().astimezone().isoformat()
    station.note("The example photos are taken again.")
    return {}


# ---------------------------------------------------------------- who is watching

def alive(tab):
    """Whether the page window with this id is still open."""
    return bool(tab and api.running and time.monotonic() - api.running.pages.get(tab, -1e9) < LOST)


@offer("watch.look")
def look(station, body):
    """This window really looked at the work in the last seconds. One window watches; another takes over once it is gone.

    It counts the clock on the wall, because a sleeping computer stops every other one.

    `since`: from then until now no camera showed the work, so nobody watched, however short that was.
    """
    tab, memory = str(body.get("tab") or ""), station.memory
    with lock(station.home):
        last = memory.get("watch")
        going = bool(last and time.time() - last["last"] < LOST)
        if going and last["tab"] != tab and alive(last["tab"]):
            return {"mine": False}
        if last and last["tab"] == tab and when(body.get("since")):            # when another window watched meanwhile, that one saw it
            lost(station, moment(body["since"]))
        if not going or last["tab"] != tab:
            for one in everything(station):        # what another window left in the middle
                if one["kind"] == "work" and one["state"] == "running" and one.get("tab") != tab:
                    stop(station, one)
        if not going or not memory.get("watch") or last.get("gone") and stamp(watched_until(station)) != now():
            gap(station)
        memory["watch"] = {"tab": tab, "last": time.time()}
        if isinstance(body.get("hidden"), list):
            memory["watch"]["hidden"] = [role for role in station.views(station.facts) if role in body["hidden"]][:6]
            memory["watch"]["fault"] = body.get("fault") is True
        watched_until(station, time.time())
    return {"mine": True}


@part_of_state("watch")
def watched(station):
    """The window that watches. None when nobody does."""
    last = station.memory.get("watch")
    return {"tab": last["tab"]} if last and time.time() - last["last"] < LOST and alive(last["tab"]) else None


def watched_until(station, at=None):
    """The last time somebody watched, in seconds since 1970, or 0. It is the time of an empty file, which can be set even when the disk is full."""
    path = station.home / "runs" / ".watched"
    if at is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        os.utime(str(path), (at, at))
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def untold(station):
    """The times nobody watched that no finished job has told yet. The next one to finish takes them all."""
    found = read_json(station.home / "runs" / ".unwatched.json")
    return [{"from": one["from"], "to": one["to"]} for one in (found if isinstance(found, list) else []) if isinstance(one, dict) and when(one.get("from")) and when(one.get("to"))]


def tell(station, *times):
    """Leave these for the next job that finishes. Fullshift makes one of two that overlap."""
    with lock(station.home):
        write_json(station.home / "runs" / ".unwatched.json", [*untold(station), *times][-1000:])


def untell(station, one):
    """Fullshift did not take this job, and so not what it told."""
    if one.get("unwatched"):
        tell(station, *one["unwatched"])


def gap(station):
    """Nobody watched from the last time somebody did until now. Written down first: what cannot be written now is still true the next time."""
    tell(station, {"from": stamp(watched_until(station)), "to": now()})
    watched_until(station, time.time())


def lost(station, since):
    """A job began then, and nobody saw how it ended. So nobody watched since then, and nobody watches now."""
    station.memory.pop("watch", None)
    watched_until(station, min(since, watched_until(station)))


def stop(station, one):
    """This run is not sent, because nobody saw how it ended."""
    with lock(station.home):
        if read(station, one["run"])["state"] != "running":
            return
        edit(station, one["run"], lambda value: value.update(state="stopped"))
        watch = station.memory.get("watch")
        if one["kind"] == "work" and not (watch and watch["tab"] != one.get("tab")):           # what another window has seen since then stays
            lost(station, moment(one["started"]))


def closed(station, tab, since=None):
    """This window is gone. If it was the one that watched, it saw the work until now, or until `since`."""
    for one in everything(station):
        if one["state"] == "running" and one.get("tab") == tab:
            stop(station, one)
    with lock(station.home):
        last = station.memory.get("watch")
        if last and last["tab"] == tab:
            last["gone"] = True                    # so the next one tells the time between, however short it was
            watched_until(station, moment(since) if when(since) else time.time())


@every(10)
def settle(station):
    """A window that broke does not say goodbye, and a damaged file does not say that it is one."""
    for one in everything(station):
        if one["state"] == "running" and not alive(one.get("tab")) and time.time() - moment(one["started"]) > LOST:
            stop(station, one)
    for path, (_, _, good) in list(_kept.get(str(station.home / "runs"), {}).items()):
        if not good:
            put_away(station, os.path.basename(os.path.dirname(path)))


def put_away(station, run):
    """Nobody can read this run's file any more, so it is never sent. Its photos are kept, and its time counts as one nobody watched."""
    with lock(station.home):
        home = inside(station.home / "runs", run)
        try:
            began, files = datetime.strptime(run[:15], "%Y%m%d-%H%M%S").timestamp(), [one.stat().st_mtime for one in home.iterdir()]
        except (ValueError, OSError):              # this folder is not one of Station's
            return
        value = read_json(home / "run.json")
        if not (home / "run.json").is_file() or sound(value, run):
            return
        if not (isinstance(value, dict) and value.get("kind") in ("practice", "mistake")):
            tell(station, {"from": stamp(began), "to": stamp(max([began + 1, *(at for at in files if at < began + 86400)]))})
        target = fresh(station.home / "older" / run)
        target.parent.mkdir(exist_ok=True)
        os.replace(str(home), str(target))
        news(station)
    station.note(f"One file was damaged, so what it says does not count. Its photos are in the folder older/{target.name}.")


@every(600)
def tidy(station):
    """Station looks through its runs all the time, so there must not be too many. What is done moves to the folder "older" after two days,
    with its photos. What Fullshift does not have, or has not marked, stays, and so do the examples and the newest jobs."""
    done = {one["run"] for one in work(station)[:-SHOWN] if one.get("kept") and answer(one) not in ("waiting", "refused")}
    for one in everything(station):
        if (one["run"] in done or one["state"] == "stopped") and moment(one.get("ended") or one["started"]) < time.time() - DAYS * 86400:
            with lock(station.home):
                target = fresh(station.home / "older" / one["run"])
                target.parent.mkdir(exist_ok=True)
                os.replace(str(folder(station, one["run"])), str(target))
                news(station)


# ---------------------------------------------------------------- what the page shows

@part_of_state("today")
def today(station):
    out, day = dict.fromkeys(ANSWERS, 0), when(now()).date()
    for one in work(station):
        if when(one["started"]).date() == day:
            out[answer(one)] += 1
    return out


def answer(one):
    said = "refused" if one.get("refused") else one.get("answer") or "waiting"
    return said if said in ANSWERS else "can't tell"                       # a word that only a newer Fullshift knows


@part_of_state("recent")
def recent(station, most=SHOWN):
    """The newest jobs, newest first, with their photos and what Fullshift said."""
    return [{"run": one["run"], "started": one["started"], "timing": one.get("timing", {}).get("source"), "answer": answer(one), "because": one.get("refused") or one.get("because") or "",
             "photos": pictures(one)} for one in reversed(work(station)[-most:])]


def pictures(one):
    if retention.due(one):
        return []
    return [{"when": shot["when"], "camera": shot["camera"], "at": shot["at"], "path": f"runs/{one['run']}/{shot['file']}"} for shot in one["photos"]]
