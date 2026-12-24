"""What the robot and its software say, whatever they are, turned into the one format of outbox.py.

watch/sources.json lists where to look: a robot's own controller on the network (robots.py), or something the robot's
software already saves (ADAPTERS below). Everything is only ever read. The outbox needs no entry: it is always read.

    [{"id": "arm", "from": "ur", "host": "192.168.0.10"},
     {"id": "runs", "from": "lerobot", "path": "/home/me/data/packing"},
     {"id": "line", "from": "table", "path": "C:/logs/cycles.csv", "columns": {"attempt": "Cycle", "ended": "Time", "claim": "Result"},
      "words": {"claim": {"OK": "done", "NG": "failed"}}, "time": "%d.%m.%Y %H:%M:%S"}]

Three rules. What is not said stays unknown: silence is never read as idle, stopped or fine. What the software says about its
own work is a claim. And one unlucky read is not trouble, because most of these files are being written while they are read.
"""
import copy
import csv
import heapq
import json
import os
import re
import sqlite3
import struct
import threading
from collections import defaultdict
from contextlib import closing, suppress
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import common
import outbox
from common import clock, moment, plain_id, since, spoken, stamp, words
from kinds import KINDS

EVERY = 5                     # seconds between two looks at the same source
FRESH = 90                    # seconds: older than this is not what the robot is doing now. controller.py uses the same limit
REST = 60                     # seconds of anything but running after which the wait for a finished unit begins again
SAMPLE = 30                   # seconds between two lines in robot.csv while nothing changes
DAY = 24 * 3600
TOLD = 15 * 60                # seconds a happening is repeated to the engine, so that one missed look does not lose it
AGAIN = 2 * 60                # seconds of silence after which the same words are a new happening, and not the same one said again
REASONS = ("protective_stop", "emergency_stop", "safety_fault", "hardware", "software", "unknown")
WORDS = {"fault": "it has stopped with a fault", "by hand": "somebody has it in manual", "running": "it is working",
         "idle": "it is not working right now", "unknown": "it is doing something Station has no word for"}
HEADER = "at,state,down,assisted\n"
ALIGNMENT = ("alignment", "calibration", "reprojection", "hand-eye", "camera pose")     # how a measured camera error may be called


def _robots():
    import robots             # only when a controller is really asked
    return robots


# ------------------------------------------------------------------------------------------------ the list

def validate(listed, root=None):
    """The list as it may be saved. Raises ValueError with what to change. With `root`, every path must be there too."""
    if not isinstance(listed, list) or len(listed) > 32 or not all(isinstance(one, dict) for one in listed):
        raise ValueError("sources.json is a list of up to 32 sources, each in { }.")
    names = set()
    for one in listed:
        if plain_id(one.get("id")) in names:
            raise ValueError(f"Two sources are called {one['id']}. Give each its own name.")
        names.add(one["id"])
        try:
            _check(one, root)
        except ValueError as problem:
            raise ValueError(f"{one['id']}: {problem}") from None
    return listed


def _check(one, root):
    kind = one.get("from")
    if kind == "outbox" and "path" not in one:               # Station's own folder, which is read in any case
        return
    if not isinstance(kind, str) or kind not in ADAPTERS:
        readers = _robots()
        if not isinstance(kind, str) or kind not in {**readers.READERS, **readers.OTHERS}:
            raise ValueError(f'"from" is one of: {", ".join([*ADAPTERS, *readers.READERS])}.')
        readers.check(one)                                   # for the robots it cannot ask, this says what to do instead
        return
    _, is_folder, more = ADAPTERS[kind]
    unknown = set(one) - {"id", "from", "path", "since", *more}
    if unknown:
        raise ValueError(f"{', '.join(sorted(map(str, unknown)))} means nothing here. A {kind} source takes: path"
                         + "".join(f", {name}" for name in more) + ".")
    if not isinstance(one.get("path"), str) or not one["path"].strip():
        raise ValueError('"path" says where the files are.')
    if one.get("since") is not None:
        try:
            moment(one["since"]).timestamp()
        except (ValueError, OverflowError, OSError):
            raise ValueError('"since" is a time such as "2026-12-24T09:00:00Z". What is older is not read.') from None
    if "action" in one and (not isinstance(one["action"], str) or not one["action"].startswith("/")):
        raise ValueError('"action" is the name of a ROS action, such as "/stack_cubes".')
    if kind == "table":
        _check_table(one)
    if root is not None:
        path = _path(root, one)
        if not (path.is_dir() if is_folder else path.is_file()):
            raise ValueError(f"There is no {'folder' if is_folder else 'file'} at {path}.")


def _path(root, one):
    """A full path stays as it is. Any other is inside Station's own data folder."""
    return Path(root, os.path.expanduser(one["path"]))


def load(root):
    return validate(common.read(Path(root) / "watch" / "sources.json", []))


def save(root, listed, now):
    """Check and save the list. What a new source held before it was connected is history, and is not read as new work."""
    listed = [one if one.get("from") not in ADAPTERS or one.get("from") == "outbox" or one.get("since") else {**one, "since": stamp(now)}
              for one in validate(listed, root)]
    common.write(Path(root) / "watch" / "sources.json", listed)
    return listed


# ------------------------------------------------------------------------------------------------ what robot software saves
# Each adapter gets (path, source, its own memory, since when in seconds, now) and returns (events, things a person should know).

def _at(seconds):
    return stamp(datetime.fromtimestamp(seconds, timezone.utc))


def _event(event, attempt, at, sure=True, **more):
    """One start or end. When the software kept no time of its own, the time is Station's, and the event says so."""
    out, left = outbox.tidy({"event": event, "attempt": attempt, "at": at, **more})
    if left:
        raise ValueError(left[0])
    return out if sure else {**out, "clock": "station"}


def _from(mine, after):
    """The day before the last look is always looked over again: files copied from another computer keep their old times."""
    return max(after, mine.get("through", 0) - DAY)


def _each(items, mine, after, now, take, settle=0):
    """Go once through saved things [(name, when it last changed, thing)], and again through one that changed since."""
    events, notes, seen, this = [], [], mine.setdefault("seen", {}), now.timestamp()
    first = _from(mine, after)
    for name, changed, thing in items:
        age = this - changed
        if changed < first or seen.get(name) == changed or 0 <= age < settle:
            continue
        try:
            events += take(thing, changed)
        except Exception as problem:                         # one damaged file never hides the others
            if 0 <= age < 60:
                continue                                     # still being written: look again next time
            notes.append(f"{words(name, 80)} could not be read and was left out: {_what(problem)}")
        seen[name] = changed
    mine["through"] = this
    mine["seen"] = {name: changed for name, changed in seen.items() if changed >= this - DAY}
    return sorted(events, key=lambda event: event["at"]), notes


def _what(problem):
    return words(f"it has no {problem}" if isinstance(problem, KeyError) else str(problem) or type(problem).__name__, 400)


def _lerobot(path, source, mine, after, now):
    """LeRobot v2.1 and v3, one dataset or a folder of them. One more episode in meta/info.json is one attempt that ended.

    LeRobot keeps no clock time and no result, and an episode that is recorded again leaves no trace. So the times here are
    those of the file, and the number of episodes is not the number of attempts.
    """
    events, notes, first, sets = [], [], "sets" not in mine, mine.setdefault("sets", {})
    not_ours = "so they are not counted as work done here."
    folders = [path] if (path / "meta" / "info.json").is_file() else sorted(path.iterdir())
    for folder in folders:
        file = folder / "meta" / "info.json"
        if not file.is_file():
            continue
        changed, old = file.stat().st_mtime, sets.get(folder.name)
        if old and old["changed"] == changed:
            continue
        info = common.parse(file.read_text(encoding="utf-8"))  # rewritten in place after every episode, so it can be half there
        count, frames, fps = int(info["total_episodes"]), int(info["total_frames"]), float(info["fps"])
        if old is None:
            old = {"count": count if first else 0, "frames": 0, "again": 1}
            if not first and (folder / ".cache").exists():
                old["count"] = count
                notes.append(f"{words(folder.name, 80)} was downloaded with its {count} episodes, {not_ours}")
        elif count < old["count"]:
            old = {"count": 0, "frames": 0, "again": old["again"] + 1}
        if count - old["count"] > 5000:                      # no robot does that between two looks. A damaged number can be any size
            notes.append(f"{words(folder.name, 80)} grew by {count - old['count']} episodes at once, {not_ours}")
            old["count"] = count
        new = range(old["count"], count)
        for number in new:
            attempt = f"{folder.name}{'-again-%d' % old['again'] if old['again'] > 1 else ''}-episode-{number}"
            saved = folder / "data" / f"chunk-{number // 1000:03d}" / f"episode_{number:06d}.parquet"
            ended = saved.stat().st_mtime if saved.is_file() else changed        # v2.1 has a file for each episode
            if len(new) == 1 and fps > 0 and frames > old["frames"]:
                events.append(_event("start", attempt, _at(ended - (frames - old["frames"]) / fps), sure=False))
            events.append(_event("end", attempt, _at(ended), sure=False))
        sets[folder.name] = {"count": count, "frames": frames, "again": old["again"], "changed": changed}
    return events, notes


def _runs(path, source, mine, after, now):
    """runs/<id>/run.json, as monitor.py reads them. Rehearsals and tests are not work."""
    def take(file, changed):
        run = common.read(file)
        if run.get("kind", "work") != "work":
            return []
        state, more = run["state"], {"order": run.get("order")}
        if state not in ("running", "finished", "stopped"):
            raise ValueError(f"its state is {words(state, 40)}, not running, finished or stopped")
        began = run.get("started") or (_at(changed) if state == "running" else None)
        out = [_event("start", run["run"], began, sure=bool(run.get("started")), **more)] if began else []
        if state != "running":
            out.append(_event("end", run["run"], run["ended"], claim="done" if state == "finished" else "stopped", **more))
        return out
    return _each(((file.parent.name, file.stat().st_mtime, file) for file in path.glob("*/run.json")), mine, after, now, take)


RESULTS = {"success": "done", "successes": "done", "failure": "failed", "failures": "failed", "failed": "failed"}


def _folders(path, source, mine, after, now):
    """success/ and failure/ folders, with or without a folder for each day, such as DROID writes.

    DROID records into failure/ and moves the attempt when it worked. So one that changed in the last minute has to wait.
    """
    first = _from(mine, after) - DAY

    def newest(entry):
        changed = entry.stat().st_mtime
        if entry.is_dir() and changed >= first:              # looking into every old one, every time, would take too long
            changed = max([changed] + [inner.stat().st_mtime for inner in entry.iterdir()])
        return changed

    def items():
        for folder in path.iterdir():
            claim = RESULTS.get(folder.name.lower())
            if not claim or not folder.is_dir():
                continue
            for entry in folder.iterdir():
                day = re.fullmatch(r"\d{4}-\d\d-\d\d", entry.name) and entry.is_dir()
                if day and entry.name < _at(first - DAY)[:10]:
                    continue
                for one in entry.iterdir() if day else [entry]:
                    if not one.name.startswith(".") and one.name.lower() not in ("thumbs.db", "desktop.ini"):
                        yield f"{folder.name}/{one.name}", newest(one), (one, claim)
    return _each(items(), mine, after, now, settle=60, take=lambda found, changed: [
        _event("end", found[0].name if found[0].is_dir() else found[0].stem, _at(changed), claim=found[1])])


def _bags(path, source, mine, after, now):
    """A folder of ROS 2 bags. A bag is read once it is closed: metadata.yaml is written last.

    Each bag is one attempt, unless "action" names the ROS action whose goals are the attempts.
    """
    def items():
        for one in [path, *path.iterdir()]:
            if (one / "metadata.yaml").is_file():
                yield one.name, (one / "metadata.yaml").stat().st_mtime, one
            elif one.is_file() and one.suffix == ".mcap" and not (path / "metadata.yaml").is_file():
                yield one.name, one.stat().st_mtime, one
            elif one != path and one.is_dir():
                parts = [inner.stat().st_mtime for inner in one.iterdir() if inner.suffix in (".mcap", ".db3")]
                if parts and max(parts) < now.timestamp() - 600:
                    yield one.name, max(parts), None

    def take(one, changed):
        if one is None:
            raise ValueError("this bag was never closed, so what is in it is not known. ros2 bag reindex can repair a copy of it")
        bag = _bag(one) if one.is_dir() else dict(_mcap(one), files=[one], custom={}, actions=[])
        if source.get("action"):
            if not bag["files"] or source["action"] not in bag["actions"]:
                raise ValueError(f"no goals of {source['action']} can be read in it. It has: "
                                 + (", ".join(bag["actions"]) or "no actions") + ("" if bag["files"] else ", and its files are packed"))
            return [event for file in bag["files"] for event in _goals(file, source["action"])]
        attempt, order = bag["custom"].get("attempt") or (one.name if one.is_dir() else one.stem), bag["custom"].get("order")
        if bag["start"] < 1_577_836_800 * 10**9:             # recorded with a simulator's clock, which starts at zero
            return [_event("end", attempt, _at(changed), sure=False, order=order)]
        return [_event(event, attempt, _at(bag[event] / 1e9), order=order) for event in ("start", "end")]
    return _each(items(), mine, after, now, take)


def _bag(folder):
    """Start and end in nanoseconds since 1970, the files, and what `ros2 bag record --custom-data` was given."""
    text = (folder / "metadata.yaml").read_text(encoding="utf-8")
    one = lambda pattern: re.search(pattern, text, re.M)
    start, length = one(r"^  starting_time:\s*\n\s+nanoseconds_since_epoch: (\d+)"), one(r"^  duration:\s*\n\s+nanoseconds: (\d+)")
    if not start or not length:
        raise ValueError("its metadata.yaml has no times")
    custom = one(r"^  custom_data:[ \t]*\n((?:    .+\n?)+)")
    custom = re.findall(r"^    ([^:\n]+): (.*)$", custom[1], re.M) if custom else []
    return {"start": int(start[1]), "end": int(start[1]) + int(length[1]),
            "files": sorted(file for file in folder.iterdir() if file.suffix in (".db3", ".mcap")),
            "custom": {key.strip("'\" "): value.strip("'\" ") for key, value in custom},
            "actions": sorted(set(re.findall(r"^ +(?:- )?name: (/\S+)/_action/status$", text, re.M)))}


def _mcap(path):
    """Start and end from the summary at the end of an MCAP file. Nothing has to be unpacked for it."""
    magic = b"\x89MCAP0\r\n"
    with path.open("rb") as file:
        size = file.seek(0, 2)
        file.seek(max(0, size - 37))
        tail = file.read()
        if len(tail) < 37 or tail[-8:] != magic or tail[0] != 2:
            raise ValueError("this recording was never closed")
        start = struct.unpack_from("<Q", tail, 9)[0]
        file.seek(start)
        data, i = file.read(min(size - 37 - start, 16 << 20)) if start else b"", 0
    while i + 9 <= len(data):
        length = int.from_bytes(data[i + 1:i + 9], "little")
        if data[i] == 0x0B:                                  # the Statistics record
            begin, end = struct.unpack_from("<QQ", data, i + 9 + 26)
            return {"start": begin, "end": end}
        i += 9 + length
    raise ValueError("this recording has no summary")


def _goals(path, action):
    """The goals of one ROS action in a bag. "Succeeded" is what the robot says of itself."""
    if path.suffix != ".db3":
        raise ValueError("goals can only be read from db3 bags. Let ROS write the outbox instead, with the ros2 writer in outbox.py")
    events, before = [], {}
    # immutable: take no lock. The bag is closed, and a lock could hold up whoever else is reading it.
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        for at, data in db.execute(
                "SELECT m.timestamp, m.data FROM messages m JOIN topics t ON t.id = m.topic_id WHERE t.name = ? "
                "AND t.type = 'action_msgs/msg/GoalStatusArray' ORDER BY m.timestamp", (action + "/_action/status",)):
            order, i = "<" if data[1] & 1 else ">", 8
            for _ in range(struct.unpack_from(order + "I", data, 4)[0]):
                goal, i = data[i:i + 16].hex(), (i + 16 + 3) // 4 * 4
                status, i = data[i + 8], i + 9
                over = {4: "done", 5: "stopped", 6: "failed"}.get(status)        # succeeded, cancelled, aborted
                if goal not in before and not over:          # one that is over when first seen ended before this recording
                    events.append(_event("start", goal, _at(at / 1e9)))
                elif over and before.get(goal) is False:
                    events.append(_event("end", goal, _at(at / 1e9), claim=over))
                before[goal] = bool(over)
    return events


def _tree(path, source, mine, after, now):
    """The SQLite log of BehaviorTree.CPP, as Nav2 and many MoveIt projects write it. One run of the whole tree is one attempt.

    The log is open in the robot's program while it is read. That program ends itself when it finds its log locked, so no lock
    may be taken: immutable. What was written in the last two seconds is left for the next look, because it may be half there.
    """
    events = []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        newest = db.execute("SELECT MAX(timestamp) FROM Transitions").fetchone()[0]
        if newest and newest < 1_577_836_800 * 10**6:
            raise ValueError("this log has no clock times in it. Let the robot's software write the outbox instead")
        rows = db.execute(
            "SELECT t.timestamp, t.state FROM Transitions t "
            "JOIN (SELECT session_id, MIN(node_uid) AS top FROM Nodes GROUP BY session_id) n "
            "ON n.session_id = t.session_id AND n.top = t.node_uid WHERE t.timestamp > ? AND t.timestamp < ? ORDER BY t.timestamp",
            (mine.get("upto", int(after * 1e6)), int((now.timestamp() - 2) * 1e6))).fetchall()
    for at, state in rows:
        mine["upto"] = at
        if state == 1:
            mine["open"] = at
        elif mine.get("open") is None and state not in (2, 3):
            continue                                         # back to rest after an end that was already written down
        began = mine["open"] if mine.get("open") is not None else at
        attempt = f"{source['id']}-{datetime.fromtimestamp(began // 10**6, timezone.utc):%Y%m%d-%H%M%S}-{began // 1000 % 1000:03d}"
        if state == 1:
            events.append(_event("start", attempt, _at(at / 1e6)))
        else:
            events.append(_event("end", attempt, _at(at / 1e6), claim={2: "done", 3: "failed"}.get(state, "stopped")))
            mine["open"] = None
    return events, []


COLUMNS = ("attempt", "order", "started", "ended", "claim", "at", "event", "state", "reason", "code")


def _check_table(one):
    columns, table, form = one.get("columns"), one.get("words", {}), one.get("time")
    if not isinstance(columns, dict) or not all(key in COLUMNS and isinstance(name, str) for key, name in columns.items()):
        raise ValueError(f'"columns" says which column of the log is which. It may name: {", ".join(COLUMNS)}.')
    if sum(key in columns for key in ("ended", "event", "state")) != 1:
        raise ValueError('"columns" needs exactly one of: "ended" (a line for each finished attempt), "event" (a line for each start '
                         'and end) or "state" (a line each time the robot changes).')
    if ("attempt" not in columns and "state" not in columns) or ("at" not in columns and "ended" not in columns):
        raise ValueError('"columns" needs "attempt" with "ended" or "event", and "at" with "event" or "state".')
    ours = {"event": ("start", "end"), "state": outbox.STATES, "claim": outbox.CLAIMS}
    if not isinstance(table, dict) or not all(key in ours and isinstance(said, dict) for key, said in table.items()):
        raise ValueError('"words" says what the log\'s own words mean, such as {"claim": {"OK": "done", "NG": "failed"}}.')
    for key, said in table.items():
        wrong = [word for word in said.values() if word not in ours[key]]
        if wrong:
            raise ValueError(f'"words" for {key} may only mean: {", ".join(ours[key])}.')
    if form is not None:
        try:
            datetime.strptime(datetime(2026, 11, 23, 13, 14, 15, tzinfo=timezone.utc).strftime(form), form)
            ok = "%" in form
        except (TypeError, ValueError):
            ok = False
        if not ok:
            raise ValueError('"time" shows how the log writes a time, such as "%d.%m.%Y %H:%M:%S".')


def _table(path, source, mine, after, now):
    """Any log with one line per happening: a CSV with a line of headings, or one JSON object per line."""
    events, columns = [], source["columns"]
    lines, notes = outbox.new_lines(path, mine)
    if path.suffix.lower() in (".jsonl", ".ndjson", ".json"):
        rows = map(common.parse, filter(str.strip, lines))     # map goes on after a bad line, a generator would end there
    else:
        if mine["top"] and lines:
            mine["names"], lines = lines[0], lines[1:]
        names = mine.get("names", "")
        mark = max(",;\t|", key=names.count)
        names = next(csv.reader([names], delimiter=mark), [])
        missing = [name for name in columns.values() if name not in names]
        if missing and names:
            raise ValueError(f"the log has no column called {', '.join(missing)}. It has: {words(', '.join(names))}")
        rows = map(lambda row: dict(zip(names, row)), csv.reader(lines, delimiter=mark))
    bad = 0
    while True:
        try:
            row = next(rows)
            got = {field: (row[name] if isinstance(row[name], str) else json.dumps(row[name])).strip()
                   for field, name in columns.items() if row.get(name) not in (None, "")}
            for field, said in source.get("words", {}).items():
                if field in got and got[field] not in said:
                    notes.append(f'"{words(got[field], 40)}" is not in the table of words for {field}, so it was left out.')
                got[field] = said.get(got.get(field))
            for field in ("at", "started", "ended"):
                if got.get(field):
                    got[field] = _table_time(got[field], source.get("time"))
            events += _happened(got, after)
        except StopIteration:
            break
        except (ValueError, KeyError, AttributeError, OverflowError, OSError, RecursionError, csv.Error) as problem:
            bad += 1
            sample = _what(problem)
    if bad:
        notes.append(f"{bad} line{'s' if bad > 1 else ''} could not be used. The last one: {sample}")
    return events, list(dict.fromkeys(notes))


def _table_time(text, form):
    if form:
        return stamp(datetime.strptime(text, form))
    return outbox.when(float(text) if re.fullmatch(r"\d{10,13}(\.\d+)?", text) else text)


def _happened(got, after):
    """One line of a table as events. A line whose word means nothing to us says nothing."""
    last = got.get("ended") or got.get("at")
    if last and moment(last).timestamp() < after:
        return []
    more = {"order": got.get("order")}
    if got.get("ended"):
        began = [_event("start", got["attempt"], got["started"], **more)] if got.get("started") else []
        return began + [_event("end", got["attempt"], got["ended"], claim=got.get("claim"), **more)]
    if got.get("event"):
        return [_event(got["event"], got["attempt"], got.get("at"), claim=got.get("claim"), **more)]
    if got.get("state"):
        return [outbox.tidy({"event": "state", **{key: got.get(key) for key in ("at", "state", "reason", "code")}})[0]]
    return []


# name: (how to read it, is the path a folder, which settings it takes besides the path)
def _outbox(path, source, mine, after, now):
    """A file of Station's own lines that the robot's program writes on another computer, seen through a shared folder."""
    return outbox.one_file(path, mine)


def _here(source):
    """Station's own outbox folder needs no entry in the list, so an entry for it says nothing."""
    return source["from"] == "outbox" and "path" not in source


def _name(source):
    return f"outbox/{source['id']}" if source["from"] == "outbox" else source["id"]


ADAPTERS = {"outbox": (_outbox, False, ()), "lerobot": (_lerobot, True, ()), "ros2-bag": (_bags, True, ("action",)), "folders": (_folders, True, ()),
            "behaviour-tree": (_tree, False, ()), "table": (_table, False, ("columns", "words", "time")), "runs": (_runs, True, ())}


# ------------------------------------------------------------------------------------------------ one look at everything

def poll(root, now, memory, secrets=None):
    """Read whatever is due. `memory` is a plain dict the caller keeps between calls. `secrets` is watch/secrets.json unless given.

    Returns {"events": what is new, in the one format, "robot": robot(memory, now), "problems": [{"part", "seen"}]}. A problem
    is said when it is found, and not again within the hour. What goes on being wrong is in signals().
    """
    root, problems, rows = Path(root), [], []
    table = root / "watch" / "robot.csv"
    for part in ("outbox", "sources", "voices", "beats", "clocks", "help", "attempts", "news", "measures", "said"):
        memory.setdefault(part, {})
    try:
        if memory.get("list") and not (root / "watch" / "sources.json").exists():
            raise ValueError("sources.json is gone. To stop reading every source, save an empty list instead.")
        memory["list"], memory["list wrong"] = load(root), None
    except (OSError, ValueError) as problem:                 # somebody is changing it right now: go on with the last good list
        memory["list wrong"] = words(problem)
        problems.append({"part": "sources.json", "seen": words(problem)})
    listed = [one for one in memory.get("list", []) if not _here(one)]
    listed += _own(root, listed, memory.setdefault("began", stamp(now)))
    known = set(map(outbox.writer, memory["outbox"])) | {_name(one) for one in listed if (memory["sources"].get(one["id"]) or {}).get("read")}
    steady = lambda event: event["event"] == "alive" and event["by"] in known
    told, wrong = outbox.read(root, memory["outbox"])
    problems += wrong
    _forget(memory, {name for one in listed for name in (one["id"], _name(one))} | set(map(outbox.writer, memory["outbox"])))
    _set_back(memory, now)
    writers = defaultdict(list)
    for event in told:
        writers[event["by"]].append(event)
        if steady(event):
            memory["beats"][event["by"]] = stamp(now)        # it goes on saying so, and from now on its silence means something
    feeds, asked = list(writers.values()), []
    for source in listed:
        mine = memory["sources"].setdefault(source["id"], {"first": stamp(now), "last": None, "failed": 0})
        if mine["last"] and 0 <= since(mine["last"], now) < EVERY:
            continue
        mine["last"] = stamp(now)
        try:
            if source["from"] in ADAPTERS:
                events, notes = _look(root, source, mine, now)
                feeds.append(events)
                memory["beats"].update({event["by"]: stamp(now) for event in events if steady(event)})
                problems += [{"part": source["id"], "seen": note} for note in notes]
            else:
                reading = _ask(root, source, mine, now, secrets)
                asked.append((source["id"], reading))
                if reading and reading["state"] == "unknown":
                    raise ValueError(reading["says"])        # it answers, and nobody can make anything of it: that has to be seen
            mine["failed"] = 0
        except Exception as problem:                         # one source going wrong never takes the others down with it
            mine["failed"], mine["seen"] = mine["failed"] + 1, _what(problem)
            if mine["failed"] == 3:
                problems.append({"part": source["id"], "seen": f"This source cannot be read: {mine['seen']}"})
    try:
        if not memory.get("csv") or moment(memory["csv"]["at"]) > now:
            memory["csv"] = _mend(table, now)
    except OSError:
        memory["csv"] = None                                 # locked for a moment: no line this time, and a gap stays a gap
    for feed in feeds:
        for event in feed:
            _dated(memory, event, now, event["by"] in known)
    events = []
    for event in heapq.merge(*feeds, key=lambda event: event["at"]):             # each writer's own order is kept
        if _take(memory, event, now, problems):
            events.append(event)
        _sample(memory, rows, moment(event["at"]), now)
    for by, reading in asked:
        if reading:
            _heard(memory, by, stamp(now), reading, now)
    _sample(memory, rows, now, now, spoke=any(reading for _, reading in asked))
    try:
        if rows:
            _add(table, rows)
    except OSError as problem:
        memory["csv"] = None
        why = _what(problem.strerror or problem)
        problems.append({"part": "watch/robot.csv", "seen": f"The robot's state could not be written down: {why}"})
    memory["polled"] = stamp(now)
    return {"events": events, "robot": robot(memory, now), "problems": _once(memory["said"], problems, now)}


def _own(root, listed, began):
    """Station's own record of attempts (MONITOR.md) in this folder. The count and the reports read it, so the watch does too.

    It may appear with the first unit already in it, so what counts as new is what ended since the watch began here.
    """
    taken = {_path(root, one).resolve() for one in listed if one["from"] in ADAPTERS and not _here(one)}
    names, out = {one["id"] for one in listed}, []
    if (root / "runs").is_dir() and (root / "runs").resolve() not in taken and "runs" not in names:
        out.append({"id": "runs", "from": "runs", "path": "runs", "since": began})
    file = root / "attempts.csv"
    if file.is_file() and file.resolve() not in taken and "attempts.csv" not in names:
        with suppress(OSError, ValueError, csv.Error), file.open(encoding="utf-8-sig", errors="replace", newline="") as lines:
            top = next(csv.reader(lines), [])
            out.append({"id": "attempts.csv", "from": "table", "path": "attempts.csv", "since": began,
                        "columns": {field: field for field in ("attempt", "order", "started", "ended") if field in top}})
    return [one for one in out if one["from"] == "runs" or {"attempt", "ended"} <= set(one["columns"])]


_LATE = {}                    # looks that have not come back


def _look(root, source, mine, now, patience=10):
    """One adapter's turn. Its memory is only kept when the whole look worked, so that a half-read file is read again.

    The look runs beside us, because a network folder whose cable is out can hold a program for ever. Then this one source is
    given up until that look comes back, and the watch goes on.
    """
    path, kept, done = _path(root, source), copy.deepcopy(mine.get("read", {})), []
    after = moment(source.get("since") or mine["first"]).timestamp()
    if after > now.timestamp() + 120:
        raise ValueError('"since" is still to come, so nothing would be read. Take it out and save the list again.')

    def work():
        try:
            if not path.exists():
                raise ValueError(f"{path} is not there. Is its disk or network folder connected?")
            done.append((ADAPTERS[source["from"]][0](path, source, kept, after, now), None))
        except Exception as problem:
            done.append((None, problem))
    if not (str(path) in _LATE and _LATE[str(path)].is_alive()):
        _LATE[str(path)] = threading.Thread(target=work, daemon=True)
        _LATE[str(path)].start()
        _LATE[str(path)].join(patience)
    if not done:
        raise ValueError(f"{path} does not answer. Is its disk or network folder connected?")
    found, problem = done[0]
    if problem:
        raise problem
    mine["read"] = kept
    return [{**event, "by": _name(source)} for event in found[0]], found[1]


def _ask(root, source, mine, now, secrets):
    """One reading from a robot's controller, or None while it does not answer."""
    readers, mine["silent"] = _robots(), None
    if secrets is None:
        secrets = common.read(root / "watch" / "secrets.json", {})
    try:
        return readers.reading(source, now, secrets=secrets)
    except readers.Silent as problem:
        mine["silent"] = _what(problem)
        return None


def _forget(memory, names):
    """What was taken off the list, or deleted, is not waited for."""
    for part in ("sources", "voices", "beats", "clocks", "help"):
        for gone in set(memory[part]) - names:
            del memory[part][gone]


def _set_back(memory, now):
    """After this computer's clock ran ahead and was set right: a word heard "later than now" has no age, and is not fresh."""
    ahead = lambda at: since(at, now) < -120
    for by in [by for by, one in memory["voices"].items() if ahead(one["at"])]:
        del memory["voices"][by]
    for by, at in memory["beats"].items():
        memory["beats"][by] = stamp(now) if ahead(at) else at                    # waited for from now on
    for mine in memory["sources"].values():
        mine["first"] = stamp(now) if ahead(mine["first"]) else mine["first"]


def _once(said, problems, now):
    """Only what was not said within the hour, and at most five things about one source: a wrong log is wrong in every line."""
    out = []
    for text in [text for text, at in said.items() if not 0 <= since(at, now) < 3600]:
        del said[text]
    for one in problems:
        text = f"{one['part']}: {one['seen']}"
        if text not in said and sum(old.startswith(f"{one['part']}: ") for old in said) < 5:
            said[text] = stamp(now)
            out.append(one)
    return out


def _dated(memory, event, now, known):
    """Give an event with no usable time Station's own, and say so. Notice a writer whose clock is wrong."""
    clocks, by = memory["clocks"], event["by"]
    if event["at"] is None:
        event.update(at=stamp(now), clock="station")
        return
    ahead = -since(event["at"], now)
    # These two are written at the moment they happen, so one that is new since the last look cannot be older than that look.
    prompt = known and event["event"] in ("alive", "state") and memory.get("polled")
    behind = since(event["at"], moment(memory["polled"])) if prompt else 0
    if ahead > 120:
        event.update(at=stamp(now), clock="station")
        clocks[by] = int(ahead)
    elif behind > 60:
        clocks[by] = -int(behind)
    elif prompt or clocks.get(by, 0) > 0:
        clocks.pop(by, None)


def _take(memory, event, now, problems):
    """Remember what one event says. True when it says something new."""
    by, kind, at = event["by"], event["event"], event["at"]
    if by in memory["beats"]:
        memory["beats"][by] = stamp(now)
    if by in memory["voices"] and kind != "state":
        memory["voices"][by]["at"] = at                      # the writer is still there, so what it said last still stands
    if kind in ("start", "end"):
        old = memory["attempts"].get(event["attempt"])
        if old and kind == "start" and old["ended"] and old["ended"] < at:
            problems.append({"part": by, "seen": f"The name {words(event['attempt'], 60)} was used for two attempts. The second is "
                                                 "not counted. Every attempt needs a name that is never used again."})
            return False
        new = _fold(memory["attempts"], event)
        for name in list(memory["attempts"])[:-200]:         # the older ones are in the day's log
            del memory["attempts"][name]
        return new
    if kind == "state":
        _heard(memory, by, at, event, now)
        if memory["voices"][by]["again"] >= 3 and _fresh(at, now):
            memory["beats"][by] = stamp(now)                 # it repeats itself while nothing changes, which is as good as "alive"
    elif kind == "help":
        memory["help"].pop(by, None)
        if event["on"]:
            memory["help"][by] = at
    elif kind == "change":
        was = f" from {event['from']}" if event.get("from") else ""
        _tell(memory, "changed", event["what"], f"The {event['what']} changed{was} to {event['to']}.", at, now)
    elif kind == "problem":
        _tell(memory, event["kind"], by, f"The robot's software wrote: \"{event['seen']}\"", at, now)
    elif kind == "measure" and event.get("limit") is not None:
        key = " ".join(filter(None, (by, event["name"], event.get("camera"))))
        over = memory["measures"].pop(key, {}).get("over", 0)
        memory["measures"][key] = {**event, "over": over + 1 if event["value"] > event["limit"] else 0}
        for old in list(memory["measures"])[:-50]:
            del memory["measures"][old]
    return True


def _tell(memory, kind, part, seen, at, now):
    """Keep a happening long enough for the engine to see it. What is more than a day old is history."""
    if since(at, now) > DAY:
        return
    key = f"{kind} {part}"
    old = memory["news"].pop(key, None)
    if old and abs(since(old["told"], now)) < AGAIN:
        at = old["at"]                                       # said again and again: one happening, from the first time
    memory["news"][key] = {"kind": kind, "part": part, "seen": seen, "at": at, "told": stamp(now)}
    for old in list(memory["news"])[:-50]:
        del memory["news"][old]


def _heard(memory, by, at, said, now):
    """What one voice says the robot is doing, from a controller's reading or from a state line."""
    old = memory["voices"].get(by) or {}
    state = said.get("state") if said.get("state") in WORDS else "unknown"
    same = old.get("state") == state and old.get("reason") == said.get("reason") and 0 <= since(old["at"], moment(at)) < FRESH
    program = said.get("program") and words(said["program"], 80)
    if program and old.get("program") and program != old["program"]:
        _tell(memory, "changed", "program", f"The robot's program changed from {old['program']} to {program}.", at, now)
    memory["voices"][by] = {
        "state": state, "reason": said.get("reason") and words(said["reason"], 200),
        "code": said.get("code") and words(said["code"], 60), "says": said.get("says") and words(said["says"], 200),
        "pose": said.get("pose"), "program": program or old.get("program"),
        "since": old["since"] if same else at, "at": at, "again": old.get("again", 0) + 1 if same else 0,
        "good": old.get("good") if state == "fault" else at}  # the last time it was heard without a fault


# ------------------------------------------------------------------------------------------------ robot.csv

def _sample(memory, rows, at, now, spoke=True):
    """One line for controller.py, stamped with when the robot spoke. If nothing `spoke` just now, only a change is written."""
    at = min(at, now)
    heard = robot(memory, at)
    if not heard["fresh"] or heard["state"] == "unknown" or memory["csv"] is None:
        return
    if heard["state"] == "running":
        work = memory.get("working")
        rested = work and work.get("rest") and since(work["rest"], at) >= REST
        begun = work["since"] if work and not rested and abs(since(work["last"], at)) < 600 else stamp(at)
        memory["working"] = {"since": begun, "last": stamp(at)}
    elif memory.get("working"):
        memory["working"].setdefault("rest", stamp(at))
    word = "calibration" if heard["state"] == "by hand" else heard["state"]
    row = f"{word},{int(word == 'fault')},{int(bool(memory['help']))}"
    last = memory["csv"]
    if last and (stamp(at) <= last["at"] or (row == last["row"] and (not spoke or since(last["at"], at) < SAMPLE))):
        return                                               # controller.py refuses a file whose times go back or disagree
    memory["csv"] = {"at": stamp(at), "row": row}
    rows.append(f"{stamp(at)},{row}\n")


def _add(path, rows):
    """Add lines in one go, behind the last whole one. One unfinished line, or one out of order, and the whole file is refused.

    A power cut leaves half a line. A restart reads the last events again, and their lines are here already.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab+") as file:
        size = file.seek(0, 2)
        file.seek(max(0, size - 4096))
        *whole, torn = file.read().split(b"\n")
        if torn:
            file.truncate(size - len(torn))
        last = whole[-1].split(b",")[0].decode("ascii", "replace") if whole else None
        rows = [row for row in rows if last in (None, "at") or row.split(",")[0] > last]
        file.write("".join(([] if whole else [HEADER]) + rows).encode())
        file.flush()
        os.fsync(file.fileno())


def _mend(path, now):
    """The last line of robot.csv, after taking out any that lie in the future: the clock was wrong when they were written."""
    if not path.is_file():
        return {}
    raw = path.read_bytes()
    size = raw.rfind(b"\n") + 1
    lines, last = raw[:size].split(b"\n")[:-1], {}
    while len(lines) > 1 and not last:
        at, _, row = lines[-1].decode("utf-8", "replace").strip().partition(",")
        try:
            last = {"at": stamp(moment(at)), "row": row} if moment(at) <= now else {}
        except ValueError:
            pass
        if not last:
            size -= len(lines.pop()) + 1
    if size < len(raw):
        with path.open("rb+") as file:
            file.truncate(size)
    return last


# ------------------------------------------------------------------------------------------------ what it all says

def _fresh(at, now):
    return bool(at) and -120 < since(at, now) < FRESH


def robot(memory, now):
    """What the robot is doing now, by its own word. Where several speak for it, the most serious one is heard.

    "state" is "unknown" as soon as there is no fresh word, so that an old "running" can never be taken for a new one.
    """
    voices = memory.get("voices", {})
    fresh = [(list(WORDS).index(one["state"]), by) for by, one in voices.items() if _fresh(one["at"], now)]
    out = {**dict.fromkeys(("reason", "code", "since", "at", "pose", "by")), "state": "unknown", "fresh": bool(fresh)}
    if fresh:
        by = min(fresh)[1]
        return {**out, **{key: voices[by][key] for key in ("state", "reason", "code", "since", "at", "pose")}, "by": by,
                "says": _says(voices[by])}
    if not voices:
        return {**out, "says": "Nothing here says what the robot is doing."}
    by = max(voices, key=lambda name: voices[name]["at"])
    return {**out, "at": voices[by]["at"], "by": by,
            "says": f"No word from the robot since {clock(voices[by]['at'])}. The last was that {WORDS[voices[by]['state']]}."}


def _says(one):
    if one["says"]:
        return one["says"]
    why = [one["reason"].replace("_", " ")] if one["reason"] else []
    why += [f"code {one['code']}"] if one["code"] else []
    return f"The robot says that {WORDS[one['state']]}" + (f" ({', '.join(why)})" if why else "") + "."


def _fold(table, event):
    """Add one start or end to the table of attempts. True when it changed something.

    The first line wins. Where two lines disagree the answer is neither of them, and "unclear" names what they disagree on.
    """
    one = table.setdefault(event["attempt"], {**dict.fromkeys(("order", "started", "ended", "claim")), "from": event.get("by")})
    before = dict(one)
    edge = "started" if event["event"] == "start" else "ended"
    one[edge] = one[edge] or event["at"]
    for field in ("order", "claim"):
        said, unclear = event.get(field), one.get("unclear", [])
        if said and field not in unclear and one[field] not in (None, said):
            one.update({field: None, "unclear": unclear + [field]})
        elif said and field not in unclear:
            one[field] = said
    return one != before


def attempts(root, memory):
    """{attempt: {"order", "started", "ended", "claim", "from"}} of the last days, from watch/log and from the memory.

    One that started and never ended is here with "ended": None. Several recorders drop those without a word. "unclear" is
    there only when lines disagreed: it names what they disagreed about, and that is then None.
    """
    table = {}
    for day in sorted((Path(root) / "watch" / "log").glob("*.jsonl"))[-3:]:
        for event in common.lines(day):
            if event.get("event") in ("start", "end") and event.get("attempt") and event.get("at"):
                _fold(table, event)
    for name, one in memory.get("attempts", {}).items():
        table[name] = {**table.get(name, {}), **{key: value for key, value in one.items() if value or name not in table}}
    return table


def _signal(kind, part, on, seen, at, last_good=None, **numbers):
    return {"kind": kind, "part": part, "on": on, "seen": seen, "at": at, "last_good": last_good, "evidence": [],
            "numbers": numbers}


def signals(memory, now, pace=None):
    """What the robot and its software show to be wrong, as contract signals. `on` is None wherever it cannot be told.

    `pace` is the usual number of seconds for one unit, said by a person. It is used until five units have shown it.
    A change or a told problem is a happening, not a condition: it is repeated for a quarter of an hour and never taken back.
    """
    out, voices, sources = [], memory.get("voices", {}), memory.get("sources", {})
    for by, one in sorted(voices.items()):
        heard = _fresh(one["at"], now) and one["state"] != "unknown"
        seen = _says(one) if _fresh(one["at"], now) else f"No word on what the robot is doing since {clock(one['at'])}."
        reason = one["reason"] if one["reason"] in REASONS else "unknown"
        stopped, by_hand = (one["state"] == word if heard else None for word in ("fault", "by hand"))
        out.append(_signal("robot_stopped", by, stopped, seen, one["since"] if stopped else one["at"], one["good"], **(
            {"reason": reason, "code": one["code"]} if stopped else {})))
        out.append(_signal("robot_by_hand", by, by_hand, seen, one["since"] if by_hand else one["at"]))
    out += _silent(memory, voices, sources, now) + _broken(memory, sources, now) + _pace(memory, now, pace)
    for by, off in sorted(memory.get("clocks", {}).items()):
        out.append(_signal("clock_wrong", by, True, f"Its times are {spoken(abs(off))} " + (
            "ahead of this computer's clock." if off > 0 else "behind this computer's clock, or it writes its lines long after.")
            + " Let both computers set their clocks from the internet.", stamp(now), seconds=off))
    for one in memory.get("measures", {}).values():
        age, over = since(one["at"], now), one["over"] >= 3
        if abs(age) < DAY:
            unit = one.get("unit")
            kind = "slow_answer" if (unit or "s").lower() in ("ms", "s", "sec", "seconds", "milliseconds") else "other"
            if one.get("camera") and one["name"].lower().startswith(ALIGNMENT):
                # The robot's own check of where a camera is. Each one is made on purpose, so one over the limit is enough.
                off = abs(one["value"]) > one["limit"]
                out.append(_signal("camera_moved", one["camera"], off, f"The robot's software measured the {one['camera']} camera {one['value']:g}{' ' + unit if unit else ''} "
                                   f"off. Its limit is {one['limit']:g}.", one["at"], value=one["value"], limit=one["limit"]))
                continue
            seen = (f"{one['name']} is {one['value']:g}{' ' + unit if unit else ''}. Its limit is {one['limit']:g}"
                    + (", and it was over it three times in a row." if over else "."))
            out.append(_signal(kind, " ".join(filter(None, (one["name"], one.get("camera")))), over if abs(age) < 600 else None,
                               seen, one["at"], value=one["value"], limit=one["limit"]))
    for one in memory.get("news", {}).values():
        if abs(since(one["told"], now)) < TOLD:
            good = one["at"] if one["kind"] == "changed" else None               # what was made before a change is as good as ever
            out.append(dict(_signal(one["kind"], one["part"], True, one["seen"], one["at"], good), happened=True))
    return out


def _silent(memory, voices, sources, now):
    """A controller has to answer. A writer is only missed when it used to write all the time: others write when something happens."""
    out = []
    for source in memory.get("list", []):
        mine = sources.get(source["id"])
        if source["from"] in ADAPTERS or source["from"] == "outbox" or not mine:
            continue
        last = voices.get(source["id"], {}).get("at")
        quiet = since(last or mine["first"], now)
        why = f" {mine['silent']}" if mine.get("silent") else ""
        out.append(_signal("robot_silent", source["id"], True if quiet >= FRESH else False if last else None,
                           f"No answer from the robot's controller for {spoken(quiet)}.{why}" if quiet >= FRESH or not last else
                           "The robot's controller answers.", last or mine["first"], last))
    for by in sorted(name for name in {*voices, *memory.get("beats", {})} if name.startswith("outbox/")):
        beat = memory.get("beats", {}).get(by)
        quiet = since(beat or voices[by]["at"], now)
        on = quiet >= FRESH if beat else None if quiet >= FRESH else False
        out.append(_signal("robot_silent", by, on, (
            "The robot's software writes." if on is False else f"The robot's software has written nothing for {spoken(quiet)}." + (
                "" if beat else " It only writes when something happens, so this may be normal.")), beat or voices[by]["at"], beat))
    return out


def _broken(memory, sources, now):
    """A source counts as broken after three failed looks in a row. One unlucky read is None: cannot tell."""
    def one(part, failed, why):
        return _signal("source_broken", part, failed >= 3 or (None if failed else False),
                       f"It cannot be read: {why}" if failed else "It can be read.", stamp(now))
    # A controller that is silent has a signal of its own, so here it is only "cannot tell".
    out = [one(name, 1 if mine.get("silent") else mine["failed"], mine.get("silent") or mine.get("seen"))
           for name, mine in sorted(sources.items()) if mine["last"]]
    out += [one(outbox.writer(name), max(mine.get("failed", 0), mine.get("bad", 0)),
                "the file cannot be opened." if mine.get("failed") else "its last lines were not in the form Station reads.")
            for name, mine in sorted(memory.get("outbox", {}).items())]
    return out + [one("sources.json", 3 if memory.get("list wrong") else 0, memory.get("list wrong"))]


def _pace(memory, now, pace):
    """Is an attempt stuck, and does work get finished? Measured against this station's own last twenty units."""
    # What lies ahead was written while this computer's clock was wrong. It would look like the newest for hours.
    table = {name: one for name, one in memory.get("attempts", {}).items()
             if since(max(filter(None, (one["started"], one["ended"]))), now) > -120}
    known, out = list(table.values()), []
    ended = sorted(moment(one["ended"]) for one in known if one["ended"])
    gaps = [seconds for seconds in ((b - a).total_seconds() for a, b in zip(ended, ended[1:])) if seconds][-20:]
    took = [seconds for seconds in ((moment(one["ended"]) - moment(one["started"])).total_seconds() for one in sorted(
        (one for one in known if one["started"] and one["ended"]), key=lambda one: one["ended"])) if seconds > 0][-20:]
    usual, gap = median(took) if len(took) >= 5 else pace, median(gaps) if len(gaps) >= 5 else pace
    limit = lambda normal: max(3 * normal, normal + 120)
    beats = memory.get("beats", {})
    for by in sorted({one["from"] for one in known if one["started"]}):
        newest = max((name for name, one in table.items() if one["from"] == by and one["started"]),
                     key=lambda name: table[name]["started"])
        started, shown = table[newest]["started"], words(newest, 60)
        going = since(started, now)
        if table[newest]["ended"]:
            on, seen = False, "No attempt is open."
        elif not usual or going > DAY:                       # a day later nobody is still at it: the recorder lost its end
            on, seen = None, f"Attempt {shown} began {spoken(going)} ago and has no end. What is usual here is not known yet."
        elif by in beats and not _fresh(beats[by], now):
            on, seen = None, f"Attempt {shown} began {spoken(going)} ago, and the software that began it has gone quiet."
        else:
            on, seen = going > limit(usual), f"Attempt {shown} began {spoken(going)} ago. One usually takes {spoken(usual)}."
        out.append(_signal("attempt_stuck", by, on, seen, started, attempt=newest, seconds=int(going)))
    if memory.get("attempts") or memory.get("voices"):
        work, heard = memory.get("working"), robot(memory, now)
        last = ended[-1] if ended else None
        if not heard["fresh"] or heard["state"] == "unknown":
            on, seen, at = None, "Nothing says whether the robot is working, so whether work is missing cannot be told.", stamp(now)
        elif not work or abs(since(work["last"], now)) > 60:
            on, seen, at = False, "The robot does not say that it is working.", heard["at"]
        else:
            begun = max(last, moment(work["since"])) if last else moment(work["since"])
            quiet, at = since(begun, now), stamp(begun)
            seen = f"The robot says it is working, and nothing has been finished for {spoken(quiet)}."
            on = quiet > limit(gap) if gap else None
            seen += f" Usually something is every {spoken(gap)}." if gap else " What is usual here is not known yet."
        out.append(_signal("no_work_done", None, on, seen, at, stamp(last) if last else None))
    return out


# ------------------------------------------------------------------------------------------------ connecting one

def test(source, now, root=".", secrets=None):
    """Read one source once, keep nothing, and say what a person should see: {"ok", "says", "sample"}."""
    asked = {}
    try:
        validate([source], root)
        kind = source["from"]
        if kind not in ADAPTERS:
            reading = _ask(Path(root), source, asked, now, secrets)
            return {"ok": bool(reading) and reading["state"] != "unknown",
                    "says": words(reading["says"] if reading else asked["silent"], 400),
                    "sample": reading and {key: reading.get(key) for key in ("state", "reason", "code", "program")}}
        if _here(source):
            events, notes = outbox.read(root, {})
            notes = [f"{one['part']}: {one['seen']}" for one in notes]
        else:
            # From the beginning, and two minutes ahead: there is no next look to leave the newest file for.
            events, notes = _look(root, {**source, "since": "2000-01-01T00:00:00Z"}, {"read": {"sets": {}}}, now + timedelta(minutes=2))
            if kind == "ros2-bag" and not source.get("action"):
                bags = _path(root, source).glob("**/metadata.yaml")
                actions = sorted({name for file in bags for name in _bag(file.parent)["actions"]})
                if actions:
                    notes.append(f'Each bag counts as one attempt. To count goals instead, set "action" to one of: {", ".join(actions)}.')
    except Exception as problem:
        return {"ok": False, "says": _what(problem), "sample": None}
    ends = [event for event in events if event["event"] == "end"]
    if ends:
        says = f"Found {len(ends)} finished attempt{'' if len(ends) == 1 else 's'}, the last one {words(ends[-1]['attempt'], 60)}."
    elif events:
        says = f"Found {len(events)} line{'' if len(events) == 1 else 's'}, and no finished attempt yet."
    else:
        says = "" if notes else "Nothing in there yet."
    return {"ok": bool(events) or not notes, "says": words(" ".join([says] + notes), 600), "sample": events[-1] if events else None}
