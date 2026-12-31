"""The photos of one run: from before, while something moved, and after. Station takes them. What they show, Fullshift says.

Three kinds: the practice run a person said is finished, one with a mistake, and work.
"""
import hashlib
import os
import shutil
import time
from contextlib import contextmanager
from datetime import datetime, timezone

from . import api, retention, timing
from .api import every, offer, part_of_state
from .files import Trouble, check_page, fresh, inside, is_picture, load, lock, now, read_json, when, write_bytes, write_json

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


def _record(path, run):
    try:
        data = path.read_bytes()
        value = load(data.decode("utf-8-sig"))
    except (OSError, ValueError):
        value = None
    if not isinstance(value, dict) or value.get("run") != run:
        raise Trouble("That run's file is damaged. Its photos are still in the folder.")
    return value, data


def read(station, run):
    return _record(folder(station, run) / "run.json", run)[0]


@contextmanager
def _editing(station, run):
    """Use the same locked folder for a photo and its record. Recheck both before replacing the record."""
    with lock(station.home):
        path = folder(station, run)
        record = path / "run.json"
        value, original = _record(record, run)
        yield path, value
        # A different application may have made a correction during a slow
        # write. Even the file size and modification time can be identical.
        if folder(station, run) != path or record.read_bytes() != original:
            raise Trouble("That run changed while Station was saving it. Check the run before continuing.")
        write_json(record, value)
        news(station, run)


def edit(station, run, change):
    """Change one run's file: `edit(station, run, lambda one: one.update(state="finished"))`."""
    with _editing(station, run) as (_, value):
        change(value)
    return value


def _dates(value, name):
    """Validate the record and reuse the parsed dates for sorting and daily totals."""
    try:
        over, sent = value["state"] == "finished", value.get("sent")
        started = when(value["started"])
        ended = when(value["ended"]) if value.get("ended") else None
        if (value["run"] == name and value["kind"] in KINDS and started and value["job"]["id"] and isinstance(value["views"], dict)
                and all(isinstance(shot[key], str) for group in (value["photos"], value.get("withheld", ()))
                        for shot in group for key in ("when", "camera", "file", "at"))
                and (not over or ended and (value["finished_at"] == value["ended"] or when(value["finished_at"])))
                and (value["kind"] != "work" or isinstance(value["setup"], dict) and "to" in value["setup"])
                and (value.get("timing") is None or isinstance(value["timing"], dict))
                and (not sent or "to" in sent and "setup" in sent and type(sent["number"]) is int)):
            at = ended if value.get("ended") else started
            return at.timestamp() if at else 0, started.date()
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError, RecursionError):
        pass
    return None


def sound(value, name):
    """A damaged run must not take the others with it."""
    try:
        check_page(value)
    except (TypeError, ValueError, OverflowError, RecursionError):
        return False
    return _dates(value, name) is not None


def news(station, name=None):
    station.runs.notify(name)


class HistoryUnavailable(Trouble):
    """The disk could not be checked. Never treat this as an empty or damaged run."""


def indexed(station, select, check=None):
    try:
        return station.runs.read(_dates, answer, select, check)
    except OSError as error:
        raise HistoryUnavailable("Station cannot read the run history. Check the disk and folder access. Station will retry.") from error


def revision(station):
    """What wakes a browser, including an edited explanation, midnight or expiring pictures."""
    return indexed(station, lambda rows: rows.mark(when(now()).date()), lambda rows: rows.work[-SHOWN:])


@every(1)
def reconcile(station):
    """Also catch in-place edits to old files by other programs without a change notice."""
    indexed(station, lambda rows: None, "sweep")


def everything(station):
    """An explicit inventory checks every file. Page polls use the shared index instead."""
    return indexed(station, lambda rows: [row[2] for row in sorted(row for _, row in rows.entries.values() if row)], "all")


def moment(text):
    at = when(text)
    return at.timestamp() if at else 0.0


def stamp(at):
    """Seconds since 1970, the way this computer writes a time."""
    return datetime.fromtimestamp(at, timezone.utc).astimezone().isoformat(timespec="seconds")


def work(station):
    """The jobs that were watched from beginning to end, oldest first."""
    return indexed(station, lambda rows: [row[2] for row in rows.work], "all")


def example(station, kind, facts):
    """The newest practice run or mistake that fits the cameras and the job as they are now."""
    since = moment(facts.get("photos_since")) if facts.get("photos_since") else 0.0
    # A setup can authorize recording. Verify its own evidence on every use.
    examples = indexed(station, lambda rows: [row[2] for row in rows.examples.get(kind, ())], lambda rows: rows.examples.get(kind, ()))
    return next((one for one in reversed(examples) if not retention.due(one) and one["state"] == "finished" and one["views"] == station.views(facts)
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
    views = station.views(facts)
    if "views" in body and body["views"] != views:
        raise Trouble("The selected cameras changed. Wait for the new views and start again.")
    # A tray change and the next camera start can be in the same second.
    started = datetime.now().astimezone().isoformat(timespec="milliseconds") if kind == "work" and station.memory.get("kit") else now()
    value = {**retention.policy(facts), "kind": kind, "state": "running", "started": started, "job": facts["job"], "views": views, "tab": body.get("tab"), "photos": []}
    # The camera detector can see movement while the last idle report
    # expires. Only allow its short local buffer, never a robot timestamp.
    movement = body.get("movement")
    if type(movement) is int and 0 <= time.time()*1000 - movement <= (timing.TTL + 1)*1000:
        value["started"] = timing.iso(movement)
    if kind == "work":
        if value["tab"]:
            look(station, {"tab": value["tab"]})     # this window saw it begin
        value["setup"] = passed(station)
        from . import operations
        value["production"] = operations.capture(station, facts, value["setup"]["to"])
    with lock(station.home):
        # Setup validation can take time. A second window may have saved
        # different views while it ran.
        if station.views() != views or station.facts.get("job") != facts["job"]:
            raise Trouble("The selected cameras changed. Wait for the new views and start again.")
        home = fresh(station.home / "runs" / datetime.now().strftime("%Y%m%d-%H%M%S"))
        home.mkdir(parents=True)
        try:
            write_json(home / "run.json", {"run": home.name, **value})
        except OSError:
            shutil.rmtree(home, ignore_errors=True)
            raise
        news(station, home.name)
    return {"run": home.name}


def _photo_path(folder, value, at, camera):
    # An earlier picture may be missing on disk, or an interrupted save may
    # have left a file without a record. Reserve both sets of names. A role
    # like "side-2" can also collide with the second picture of "side".
    used = {shot["file"] for group in (value["photos"], value.get("withheld", ())) for shot in group}
    stem = f"{at}-{camera}"
    number = 1
    while True:
        name = f"{stem}.jpg" if number == 1 else f"{stem}-{number}.jpg"
        if name not in used:
            target = folder / name
            # The run folder was resolved under lock. A new picture must be
            # its direct child, with no redirection through a link.
            if target.parent != folder or target.resolve() != target:
                raise Trouble("That file is not part of this run.")
            try:
                target.lstat()
            except FileNotFoundError:
                return target
        number += 1


@offer("run.photo")
def photo(station, body):
    """One photo of a run: from before, during or after, and by which camera."""
    data, at, camera = body.get("data"), body.get("when"), str(body.get("camera") or "")
    if not isinstance(data, (bytes, bytearray)) or len(data) > MOST or is_picture(data) != ".jpg":
        raise Trouble("Station takes JPEG photos of up to 3 MB.")

    data = bytes(data)
    with _editing(station, body.get("run", "")) as (path, value):
        if at not in MOMENTS or camera not in value["views"]:
            raise Trouble("Say which camera took the photo, and whether it is from before, during or after.")
        if retention.due(value) or value["state"] != "running":
            raise Trouble("That run is over.")
        target = _photo_path(path, value, at, camera)
        write_bytes(target, data)
        value["photos"].append({"when": at, "camera": camera, "file": target.name, "at": body.get("at") if when(body.get("at")) else now(), "sha256": hashlib.sha256(data).hexdigest()})
    return {}


def _check_window(one, ready, following):
    """Preserve late files under the same retention policy, outside the evidence and upload lists."""
    start, end = moment(one["started"]), moment(one["ended"])
    valid, invalid = [], set()
    for shot in one["photos"]:
        at = moment(shot["at"])
        if one["timing"]["source"] == "camera":
            # A camera determines its own movement times. Only the tray
            # boundaries are known, so never infer a matching robot job.
            belongs = (ready is None or at >= ready/1000) and (following is None or at < following/1000)
        elif shot["when"] == "before":
            belongs = at <= start and (ready is None or at >= ready/1000)
        elif shot["when"] == "after":
            belongs = at >= end and (following is None or at < following/1000)
        else:
            belongs = start <= at <= end
        if belongs:
            valid.append(shot)
        else:
            invalid.add(shot["camera"])
            one.setdefault("withheld", []).append(shot)
    if invalid:
        one.update(photos=valid, unseen=sorted(invalid))
    return invalid


@offer("run.finish")
def finish(station, body):
    """It is over. Work goes to Fullshift. The other two become this station's examples.

    `kind`: a practice run that did not finish may be stored separately.
    `unseen`: the cameras that did not show the whole job any more.
    """
    def end(one):
        kind = body.get("kind")
        if kind and (one["kind"] == "work" or kind not in ("practice", "mistake")):
            raise Trouble("Only a practice run can turn out to be a mistake.")
        if one["kind"] != "work" and not {shot["camera"] for shot in one["photos"] if shot["when"] == "after"} >= set(one["views"]):
            raise Trouble("A camera gave no photo. Check that all of them are on, then try again.")
        if one["kind"] == "work" and one["state"] != "running":
            raise Trouble("The page was away for a while in the middle of it.")
        ended = body.get("ended") if when(body.get("ended")) else now()
        one.update(state="finished", kind=kind or one["kind"], ended=max(ended, one["started"], key=moment), finished_at=datetime.now().astimezone().isoformat())
        if body.get("signal"):
            ready, following = timing.finish(station, one, body["signal"])
            invalid = _check_window(one, ready, following)
            if one["kind"] == "practice" and (invalid or one["timing"]["source"] == "stopped"):
                raise Trouble("This example stopped or missed a camera view. Try the practice run again.")
        else:
            one["timing"] = {"source": "camera"}
            if one["kind"] == "work" and one["photos"] and station.memory.get("kit"):
                ready, following = timing.camera_window(station, round(moment(one["started"])*1000))
                if ready is not None or following is not None:
                    _check_window(one, ready, following)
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
        value = edit(station, body.get("run", ""), end)
        if value.get("unwatched"):
            write_json(station.home / "runs" / ".unwatched.json", [])      # after the job has them: told twice does no harm
    if value["kind"] != "work":
        station.note("The photos of a finished one were taken." if value["kind"] == "practice" else "The photos of one with a mistake were taken.")
    else:
        # Wake only after the durable commit and outside the station lock.
        # The periodic turn still handles recovery, setup and pending answers.
        app = api.running
        if app and app.station is station and time.monotonic() >= station.memory.get("later", 0):
            app.upload.set()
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
            news(station, value["run"])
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


def report_delays(station, delayed):
    """The tab batches intervals over 500 ms. A delay alone is not a camera failure or a verdict."""
    if not isinstance(delayed, dict):
        return
    count, worst = delayed.get("count"), delayed.get("worst")
    if type(count) is int and 0 < count < 2**53 and type(worst) is int and 500 < worst < 2**53:
        station.note("Camera sampling was delayed.", intervals=count, longest_ms=worst)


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
        # A reload can cancel page.bye. A new tab taking over a dead one can then
        # attest only to the previous confirmed look, even within the watch timeout.
        if (not going or not memory.get("watch")
                or (last.get("gone") or last["tab"] != tab) and stamp(watched_until(station)) != now()):
            gap(station)
        memory["watch"] = {"tab": tab, "last": time.time()}
        if isinstance(body.get("hidden"), list):
            memory["watch"]["hidden"] = [role for role in station.views(station.facts) if role in body["hidden"]][:6]
            memory["watch"]["fault"] = body.get("fault") is True
        watched_until(station, time.time())
        report_delays(station, body.get("delayed"))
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
    try:
        found = read_json(station.home / "runs" / ".unwatched.json", require_read=True)
    except FileNotFoundError:
        return []
    return [{"from": one["from"], "to": one["to"]} for one in (found if isinstance(found, list) else []) if isinstance(one, dict) and when(one.get("from")) and when(one.get("to"))]


def tell(station, *times):
    """Leave these for the next job that finishes. Fullshift makes one of two that overlap."""
    with lock(station.home):
        # The first heartbeat after sleep and the camera recovering can
        # describe the very same interval. Preserve every distinct range.
        waiting = untold(station)
        before = len(waiting)
        for interval in times:
            if not waiting or waiting[-1] != interval:
                waiting.append(interval)
        if len(waiting) != before:
            write_json(station.home / "runs" / ".unwatched.json", waiting[-1000:])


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


def closed(station, tab, since=None, delayed=None):
    """This window is gone. If it was the one that watched, it saw the work until now, or until `since`."""
    for one in everything(station):
        if one["state"] == "running" and one.get("tab") == tab:
            stop(station, one)
    with lock(station.home):
        last = station.memory.get("watch")
        if last and last["tab"] == tab:
            report_delays(station, delayed)
            last["gone"] = True                    # so the next one tells the time between, however short it was
            watched_until(station, moment(since) if when(since) else time.time())


@every(10)
def settle(station):
    """A window that broke does not say goodbye, and a damaged file does not say that it is one."""
    running, damaged = indexed(station, lambda rows: ([row[2] for row in rows.running], tuple(rows.damaged)), lambda rows: rows.running)
    for one in running:
        if one["state"] == "running" and not alive(one.get("tab")) and time.time() - moment(one["started"]) > LOST:
            stop(station, one)
    for name in damaged:
        put_away(station, name)


def put_away(station, run):
    """Nobody can read this run's file any more, so it is never sent. Its photos are kept, and its time counts as one nobody watched."""
    with lock(station.home):
        home = inside(station.home / "runs", run)
        try:
            began, files = datetime.strptime(run[:15], "%Y%m%d-%H%M%S").timestamp(), [one.stat().st_mtime for one in home.iterdir()]
        except (ValueError, OSError):              # this folder is not one of Station's
            return
        value = read_json(home / "run.json", require_read=True)
        if not (home / "run.json").is_file() or sound(value, run):
            return
        if not (isinstance(value, dict) and value.get("kind") in ("practice", "mistake")):
            tell(station, {"from": stamp(began), "to": stamp(max([began + 1, *(at for at in files if at < began + 86400)]))})
        target = fresh(station.home / "older" / run)
        target.parent.mkdir(exist_ok=True)
        os.replace(str(home), str(target))
        news(station, run)
    station.note(f"One file was damaged, so what it says does not count. Its photos are in the folder older/{target.name}.")


@every(600)
def tidy(station):
    """Station looks through its runs all the time, so there must not be too many. What is done moves to the folder "older" after two days,
    with its photos. What Fullshift does not have, or has not marked, stays, and so do the examples and the newest jobs."""
    all_runs = everything(station)
    finished = [one for one in all_runs if one["kind"] == "work" and one["state"] == "finished"]
    done = {one["run"] for one in finished[:-SHOWN] if one.get("kept") and answer(one) not in ("waiting", "refused")}
    for one in all_runs:
        if (one["run"] in done or one["state"] == "stopped") and moment(one.get("ended") or one["started"]) < time.time() - DAYS * 86400:
            with lock(station.home):
                if read(station, one["run"]) != one:  # a correction or a retry won the lock
                    continue
                target = fresh(station.home / "older" / one["run"])
                target.parent.mkdir(exist_ok=True)
                os.replace(str(folder(station, one["run"])), str(target))
                news(station, one["run"])


# ---------------------------------------------------------------- what the page shows

@part_of_state("today")
def today(station):
    out, day = dict.fromkeys(ANSWERS, 0), when(now()).date()
    out.update(indexed(station, lambda rows: dict(rows.days.get(day, {}))))
    return out


def evidence_id(one):
    """Bind the local receipt to the exact attachment list, attempt and destination, even after expiry."""
    return timing.digest("work-receipt-1", one["run"], one["sent"], one["views"], one["started"], one["ended"],
                         [[shot.get(k) for k in ("camera", "when", "at", "file", "sha256")] for shot in one["photos"]])


def answer(one):
    said = "refused" if one.get("refused") else one.get("answer") or "waiting"
    return said if said in ANSWERS else "can't tell"                       # a word that only a newer Fullshift knows


@part_of_state("recent")
def recent(station, most=SHOWN):
    """The newest jobs, newest first, with their photos and what Fullshift said."""
    return [{"run": one["run"], "started": one["started"], "timing": (one.get("timing") or {}).get("source"), "answer": answer(one), "because": one.get("refused") or one.get("because") or "",
             "photos": pictures(one)} for one in indexed(station, lambda rows: [row[2] for row in reversed(rows.work[-most:])])]


def pictures(one):
    if retention.due(one):
        return []
    return [{"when": shot["when"], "camera": shot["camera"], "at": shot["at"], "path": f"runs/{one['run']}/{shot['file']}"} for shot in one["photos"]]
