"""What went wrong, who had it, what was fixed and what proved it. One folder per incident, only ever added to.

An incident is a list of things that happened, one line each in incidents/<id>/events.jsonl. Where it stands is worked out
from those lines every time, so the record and the state can never disagree and nothing is rewritten.

Four things are kept apart on purpose, because mixing them is how bad work gets counted:
- somebody HAS it            (they answered the message),
- somebody says it is FIXED  (a claim),
- fresh evidence PROVES it   (Station's checks, all newer than the fix; one failure and they all start again),
- work may COUNT again       (a named person says so, for the kinds that need a person).
None of them starts, stops or resets a robot. That stays with its own controls and the person standing there.
"""
import copy
import contextlib
import os
import re
import stat
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import common
from common import moment, stamp, words
from kinds import CHECKS, KINDS, LEVELS, TOGETHER

# What may happen in an incident: the fields each line must have, and whether only a person can say it.
EVENTS = {
    "opened": ("kind", "seen"),
    "seen again": ("seen",),                    # the same trouble, or another sign with the same cause
    "looked": ("cause", "why"),                 # the agent's or a person's reading of the evidence
    "level": ("level", "why"),
    "told": ("person", "channel"),
    "has it": ("person",),
    "cannot": ("person",),
    "note": ("text",),
    "access": ("state",),                       # asked, agreed, refused, arrived
    "fixed": ("what",),                         # said to be fixed, or seen to have cleared by itself
    "check": ("check", "passed"),
    "released": ("person",),
    "false alarm": ("person", "why"),
    "closed": ("why",),
    "reopened": ("why",),
}
ONLY_A_PERSON = ("has it", "released", "false alarm")
CLOSED = "closed"
STEPS = ("noticed", "someone has it", "waiting for access", "checking", "waiting for release", CLOSED)


def folder(root, incident):
    return Path(root) / "incidents" / common.plain_id(incident)


def open_incident(root, kind, now, seen, part=None, last_good=None, by="Station", who="station", level=None, evidence=(),
                  reason=None, numbers=None, shows=None, began=None):
    """Start a record. `last_good` is the last moment the evidence was known to be sound: work after it is held. Where nobody
    knows it, work is held from `began`, the first sign of it, which can be minutes before it counted as trouble.

    `shows` is what this station is able to show, when some of the usual proof cannot exist here (a cell with no camera has
    no fresh picture). It can only leave things out of the usual list, and it is written down with the incident.
    """
    if kind not in KINDS:
        raise ValueError(f"No such kind of trouble: {kind}. Use one of: {', '.join(sorted(KINDS))}.")
    if last_good and moment(last_good) > now:
        raise ValueError("The last good moment cannot be in the future.")
    base = f"{now.astimezone():%Y%m%d-%H%M}-{kind.replace('_', '-')}"[:52]
    name, count = base, 1
    while not _mine(folder(root, name)):
        count += 1
        name = f"{base}-{count}"
    _append(folder(root, name) / "events.jsonl", {
        "at": stamp(now), "event": "opened", "who": who, "by": words(by, 60), "kind": kind, "seen": words(seen),
        "part": words(part, 60) if part else None, "last_good": stamp(moment(last_good)) if last_good else None,
        "began": stamp(min(moment(began), now)) if began else None,
        "level": level if level in LEVELS else KINDS[kind]["level"], "reason": reason, "numbers": numbers or {},
        "needs": [one for one in needs(kind, reason) if shows is None or one in shows],
        "evidence": [str(one) for one in evidence]})
    return name


def _mine(place):
    """Take this name, unless it is taken. Two programs may open trouble in the same minute: the one that makes the folder has it."""
    if place / "events.jsonl" in _unwritten:
        return False
    try:
        place.mkdir(parents=True)
    except FileExistsError:
        return False
    except OSError:                                          # a full disk. Then the watch keeps the record in memory
        if not _watching[place.parent.absolute()]:
            raise
    return True


_guard = threading.RLock()
_watching = Counter()                                        # only a watch still running here can retry and call people
_unwritten = {}                                              # path: lines that the disk would not take


@contextlib.contextmanager
def watching(root):
    """A standalone turn or a running watch, including the time between its turns."""
    folder = (Path(root) / "incidents").absolute()
    with _guard:
        _watching[folder] += 1
    try:
        yield
    finally:
        with _guard:
            _watching[folder] -= 1
            if not _watching[folder]:
                del _watching[folder]


def _append(path, line):
    """Write one line. In the watch a line that the disk refuses is kept in memory, counts like any other, and is written as soon as
    there is room: a full disk must never be the reason that nobody hears of a fire. Any other program is told that it failed."""
    with _guard:
        if not _watching[path.parent.parent.absolute()]:
            if path in _unwritten:
                catch_up(path)
                if path in _unwritten:
                    raise OSError("Earlier changes still cannot be saved.")
            common.append(path, line)
            return
        _unwritten.setdefault(path, []).append(line)
        catch_up(path)


def catch_up(*paths):
    """Write what the disk would not take before. The watch does it at every turn. What it still will not take stays for the next."""
    with _guard:
        for path in paths or list(_unwritten):
            with contextlib.suppress(OSError):
                while _unwritten[path]:
                    common.append(path, _unwritten[path][0])
                    _unwritten[path].pop(0)
                del _unwritten[path]


def add(root, incident, event, now, who="station", by="Station", **fields):
    """Write one thing that happened. Raises ValueError with what to do when it is not allowed to have happened."""
    if event not in EVENTS or event == "opened":
        raise ValueError(f"No such event: {event}. Use one of: {', '.join(name for name in EVENTS if name != 'opened')}.")
    missing = [name for name in EVENTS[event] if fields.get(name) in (None, "")]
    if missing:
        raise ValueError(f'"{event}" also needs: {", ".join(missing)}.')
    if who not in ("station", "agent", "person"):
        raise ValueError("who is station, agent or person.")
    if event in ONLY_A_PERSON and who != "person":
        raise ValueError(f'Only a person can say "{event}".')
    current = load(root, incident)
    if current is None:
        raise ValueError(f"No incident called {incident}.")
    if current["step"] == CLOSED and event not in ("reopened", "note", "told"):
        raise ValueError("This incident is closed. Reopen it first, or open a new one.")
    if event == "level":
        if fields["level"] not in LEVELS:
            raise ValueError(f"A level is one of: {', '.join(LEVELS)}.")
        if who != "person" and LEVELS.index(fields["level"]) > LEVELS.index(current["level"]):
            raise ValueError("Only a person can make an incident less urgent.")
    if event == "check" and fields["check"] not in current["needs"]:
        raise ValueError(f"This incident is waiting for: {', '.join(current['needs']) or 'nothing'}.")
    if event == "check" and who == "agent":
        raise ValueError("Station works the checks out from fresh evidence, or a person says so. An agent's word is a note.")
    if event == "closed" and who == "agent":
        raise ValueError("An agent cannot close trouble. Station closes it once everything is shown, or a person releases it.")
    if event == "released" and current["missing"]:
        raise ValueError("Not yet. Still to be shown: " + "; ".join(current["missing"]) + ".")
    line = {"at": stamp(now), "event": event, "who": who, "by": words(by, 60)}
    for key, value in fields.items():
        line[key] = words(value) if isinstance(value, str) else value
    _append(folder(root, incident) / "events.jsonl", line)
    if event in ("check", "fixed") and KINDS[current["kind"]]["release"] == "station":
        after = load(root, incident)
        if after["step"] == "waiting for release":           # nothing here needs a person: the evidence closes it
            _append(folder(root, incident) / "events.jsonl",
                    {"at": stamp(now), "event": "closed", "who": "station", "by": "Station", "why": "every check passed"})
    return load(root, incident)


def _readable(name, events, written):
    """What can be read of the lines. A power cut or a hand may have spoiled one: that costs what was spoiled in it and nothing else.
    A fire whose level is misspelt is still a fire, and must still call people. So is one whose first line is gone: the folder's name says
    what it was."""
    out, called = [], re.fullmatch(r"\d{8}-\d{4}-(.+?)(?:-\d+)?", name)
    called = called and next((kind for kind in KINDS if kind.replace("_", "-") == called[1]), None)
    events = [{key: value for key, value in one.items() if _fits(key, value)} for one in events if isinstance(one, dict)]
    if called and (events or written) and not any(one.get("event") == "opened" for one in events[:1]):
        events.insert(0, {"event": "opened", "who": "station", "by": "Station", "seen": "The line that said what was seen is damaged."})
    for one in events:
        if one.get("event") not in EVENTS or not out and one["event"] != "opened":
            continue
        if not out and one.get("kind") not in KINDS:
            one["kind"] = called or "other"
        if not common.dated(one.get("at")) and not out:      # the folder's name says to the minute when it began
            one["at"] = written
            with contextlib.suppress(ValueError):
                one["at"] = stamp(datetime.strptime(name[:13], "%Y%m%d-%H%M").astimezone())
        if common.dated(one.get("at")) and not (out and [field for field in EVENTS[one["event"]] if one.get(field) in (None, "")]):
            out.append(one)
    return out


SHAPES = {"evidence": list, "needs": list, "numbers": dict, "passed": bool, "trouble": bool, "own": bool, "loud": bool}


def _fits(key, value):
    """Can this be read as what it should be? Everything that has no shape of its own is text, or nothing."""
    if value is None:
        return True
    if key in ("last_good", "began", "ahead"):
        return bool(common.dated(value))
    if key == "level":
        return isinstance(value, str) and value in LEVELS
    return isinstance(value, SHAPES.get(key, str)) and (key not in ("evidence", "needs") or all(isinstance(one, str) for one in value))


def fold(name, events, written=None):
    """Where an incident stands, worked out from its lines. The only place that decides it. `written` is when the file was last changed."""
    events = _readable(name, events, written)
    if not events or events[0].get("kind") not in KINDS:
        return None
    first = events[0]
    kind = KINDS[first["kind"]]
    now = dict(id=name, kind=first["kind"], title=kind["title"], part=first.get("part"), seen=first.get("seen") or "",
               level=first.get("level") or kind["level"], opened=first["at"], last_good=first.get("last_good"),
               since=first["at"], spells=[],                 # when it came back, where it did; the times before that it was open and over
               doubt=first.get("last_good") or first.get("began") or first["at"], earlier=[], ahead=None,
               reason=first.get("reason"), numbers=first.get("numbers") or {}, found_by=first.get("who"),
               evidence=list(first.get("evidence") or []), also=[], owner=None, access=None, cause=None, fixed=None,
               back=None,                                    # when it last came back, or was seen not to be fixed
               claimed=None, unheld=None,                    # who said it was fixed; the same once it is seen that it is not
               checks={}, failed_fixes=0, last_failure=None, told=[], answers=[], again=0, released=None, closed=None, why=None,
               needs=[one for one in needs(first["kind"], first.get("reason")) if one in first.get("needs", CHECKS)], help="none", clocks={"noticed": first["at"]})
    clocks = now["clocks"]
    for one in events[1:]:
        event, at = one["event"], one["at"]
        if event == "seen again":
            now["also"].append(dict({key: one.get(key) for key in ("at", "kind", "part", "seen", "last_good", "own")},
                                    doubt=min(filter(None, (one.get("last_good"), one.get("began"))), default=at)))
            now["ahead"] = max(filter(None, (now["ahead"], one.get("ahead"))), default=None)
            now["evidence"] += one.get("evidence") or []
            if one.get("last_good") and (now["last_good"] or first["at"]) > one["last_good"]:
                now["last_good"] = one["last_good"]
            now["doubt"] = min(now["doubt"], now["also"][-1]["doubt"])      # this sign reaches further back: so does the doubt
            if one.get("trouble") and now["fixed"]:          # it came back while the fix was being checked
                now["unheld"] = now["claimed"] and dict(now["claimed"], seen=at)
                now.update(back=at, fixed=None, checks={}, failed_fixes=now["failed_fixes"] + (now["fixed"]["who"] != "station"),
                           again=now["again"] + (now["fixed"]["who"] == "station"))
        elif event == "looked":
            now["cause"] = {key: one.get(key) for key in ("at", "who", "by", "cause", "why", "basis", "next_look", "message")}
        elif event == "level":
            now["level"] = one["level"]
        elif event == "told":
            now["told"].append({"person": one["person"], "channel": one["channel"], "at": at, "kind": one.get("kind"),
                                "loud": one.get("loud") is not False})
            clocks.setdefault("told", at)
        elif event == "has it":
            now.update(owner={"person": one["person"], "at": at}, unheld=None)
            clocks.setdefault("answered", at)
            now["answers"].append({"person": one["person"], "word": "has it", "at": at})
        elif event == "cannot":
            now["answers"].append({"person": one["person"], "word": "cannot", "at": at})
            if now["owner"] and now["owner"]["person"] == one["person"]:
                now["owner"] = None
        elif event == "access":
            now["access"] = {"state": one["state"], "at": at, "for": one.get("for")}
            if one["state"] == "asked":
                clocks.setdefault("access asked", at)
            if one["state"] == "arrived":
                clocks["arrived"] = at
                now["help"] = "at the robot"
        elif event == "fixed":
            now.update(fixed={"at": at, "by": one.get("by"), "who": one.get("who"), "what": one["what"]}, checks={}, unheld=None,
                       claimed={"person": one.get("person") or one.get("by"), "at": at} if one.get("who") == "person" else None)
            clocks["fixed"] = at
            if one.get("help") in ("remote", "at the robot"):
                now["help"] = "at the robot" if "at the robot" in (now["help"], one["help"]) else "remote"
        elif event == "check":
            if one["passed"]:
                now["checks"][one["check"]] = {"at": at, "by": one.get("by"), "says": one.get("says")}
            else:                                            # one failure and every earlier pass is worth nothing
                now["evidence"] += one.get("evidence") or []
                if one.get("who") == "station":              # whoever says so themselves need not be told
                    now["unheld"] = now["claimed"] and dict(now["claimed"], seen=at)
                now.update(back=at, checks={}, fixed=None, failed_fixes=now["failed_fixes"] + 1,
                           last_failure={"check": one["check"], "at": at, "says": one.get("says"), "who": one.get("who")})
        elif event == "released":
            now["released"] = {"person": one["person"], "at": at}
            now.update(closed=at, why="released")
        elif event == "false alarm":
            now.update(closed=at, why="false alarm", cause={"at": at, "who": "person", "by": one["person"],
                                                            "cause": "nothing was wrong", "why": one["why"]})
        elif event == "closed":
            now.update(closed=at, why=one["why"])
        elif event == "reopened":
            # In between it was shown to be over. So this is a new time: who had it, why it was and what it holds begin again.
            doubt = now["closed"] or at                      # with no better word, everything since it was last shown to be right
            if now["closed"]:
                now["earlier"] += [(first, _until(now), title) for first, title in _doubts(now)]
                now["spells"].append((now["since"], now["closed"]))
            now["also"] = [dict(each, past=True) for each in now["also"]]
            now.update(back=at, closed=None, why=None, released=None, fixed=None, claimed=None, unheld=None, owner=None, cause=None, access=None, ahead=None,
                       last_failure=None, checks={}, again=now["again"] + 1, since=at, seen=one.get("seen") or one["why"],
                       last_good=one.get("last_good"), doubt=one.get("last_good") or one.get("began") or doubt)
    clocks["back"] = now["closed"]
    now["missing"] = [name for name in now["needs"] if name not in now["checks"]]
    now["step"] = (CLOSED if now["closed"] else
                   "waiting for release" if now["fixed"] and not now["missing"] else
                   "checking" if now["fixed"] else
                   "waiting for access" if (now["access"] or {}).get("state") in ("asked", "agreed") else
                   "someone has it" if now["owner"] else "noticed")
    now["events"] = events
    return now


def needs(kind, reason=None):
    """What has to be shown, newer than the fix, before work counts again. A stop with a serious reason needs more."""
    listed = KINDS[kind]["needs"]
    return list(listed.get(reason, listed[None]) if isinstance(listed, dict) else listed)


def _doubts(one):
    """From when on this trouble throws doubt on finished work, and the name of what does: [(moment, title)].

    A jam throws none, but the protective stop that turned out to be part of it does. "Nothing was wrong" is said about one trouble:
    what else had joined it still holds. So does what had been trouble of its own before it was joined ("own"): nothing wrong with the
    bench does not put back the camera that had moved half an hour earlier."""
    holds, nothing = KINDS[one["kind"]]["hold"], one["why"] == "false alarm"
    if holds and not nothing:
        return [(one["doubt"], one["title"])]
    return [(each["doubt"], KINDS[each["kind"]]["title"]) for each in one["also"] if KINDS.get(each["kind"], {}).get("hold")
            and not each.get("past") and not (nothing and (each["kind"], each["part"]) == (one["kind"], one["part"]))
            and not (nothing and not each["own"] and one["kind"] in (each["kind"], TOGETHER.get(each["kind"])))]


def _until(one):
    """When its hold ends. Work that was made before this computer's clock was put back carries later times than the end of the trouble."""
    return max(one["closed"], one["ahead"] or "") if one["closed"] else None


def spells(one, end):
    """When it was open, as [(from, until)]. What came back was over in between, and nobody waited then."""
    return [*((moment(first), moment(last)) for first, last in one.get("spells", ())),
            (moment(one.get("since") or one["opened"]), moment(one["closed"]) if one["closed"] else end)]


def load(root, incident):
    path = folder(root, incident) / "events.jsonl"
    return copy.deepcopy(_stands(str(path), incident, time.time_ns() - 1_000_000_000))


def _timeline(path, name, version, raw):
    """Fold each version once. Callers must copy before making any changes."""
    written = stamp(datetime.fromtimestamp(version[0] / 1e9, timezone.utc)) if version[0] else None
    events = common.line_records(raw) if raw is not None else common.lines(path)
    return fold(name, events, written)


# Bound both the number of remembered incidents and the size of their inputs.
# Long exceptional logs must not displace the ordinary short records.
_short = lru_cache(maxsize=12288)(_timeline)
_long = lru_cache(maxsize=256)(_timeline)


def _stands(path, name, settled, *, require_all=False):
    if _unwritten:
        with _guard:
            waiting = _unwritten.get(Path(path))
            if waiting:
                # Never store a temporary failure or read across catch_up's handoff.
                try:
                    earlier = common.lines(path)
                except OSError:
                    # A newly opened alert is complete in memory. An update to an
                    # older incident cannot stand in for its missing history.
                    if require_all or waiting[0]["event"] != "opened":
                        raise
                    earlier = []
                return fold(name, earlier + waiting)
    try:
        info = os.stat(path)
    except FileNotFoundError:
        if require_all and os.path.lexists(path):
            raise
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"Cannot read the incident record for {name}.")
    # Creation time on Windows cannot distinguish edits. On a coarse volume
    # or in the current clock tick, compare the actual lines as well.
    version = info.st_mtime_ns, info.st_size, info.st_dev, info.st_ino, info.st_ctime_ns
    if info.st_size > 32768:
        return _timeline(path, name, version, None)
    raw = None
    if os.name != "posix" or not info.st_ino or info.st_ctime_ns >= settled or not info.st_ctime_ns % 1_000_000:
        with open(path, "rb", buffering=0) as source:
            raw = source.read()
        if len(raw) != info.st_size:
            return _timeline(path, name, version, raw)
    read = _short if info.st_size <= 2048 else _long
    return read(path, name, version, raw)


def every(root, still_open=False, *, require_all=False):
    """Newest first. The alert loop must still see readable dangers if another incident is inaccessible."""
    return [copy.deepcopy(one) if still_open else dict(one) for one in _all(root, require_all=require_all)
            if not (still_open and one["step"] == CLOSED)]


def check_open(root):
    """Readiness needs a complete history. Keep showing any readable danger even if another file failed."""
    try:
        return every(root, still_open=True, require_all=True), None
    except OSError as problem:
        return every(root, still_open=True), f"The record of trouble cannot be read: {words(problem, 200)}"


def _names(base, require_all):
    try:
        entries = os.scandir(base)
    except FileNotFoundError:
        if require_all and os.path.lexists(base):
            raise
        return
    with entries as listing:
        for entry in listing:
            if not common.NAME.fullmatch(entry.name):
                continue
            try:
                if entry.is_dir():
                    yield entry.name
                elif require_all and entry.is_symlink():
                    entry.stat()  # A broken link is not an empty history.
            except OSError:
                if require_all:
                    raise


def _all(root, *, require_all=False):
    base = Path(root) / "incidents"
    names = set()
    try:
        names.update(_names(base, require_all))
    except OSError:
        # The watch can still call for help from the lines it could not save.
        if require_all:
            raise
    with _guard:
        names |= {path.parent.name for path in _unwritten if path.parent.parent == base}
    settled, items = time.time_ns() - 1_000_000_000, []
    # Only plain incident names can appear between these fixed path components.
    prefix, suffix = str(base) + os.sep, os.sep + "events.jsonl"
    for name in names:
        try:
            one = _stands(prefix + name + suffix, name, settled, require_all=require_all)
        except OSError:
            # The alert loop still needs to see every readable danger. A count
            # cannot safely leave out a possible hold, even on a temporary error.
            if require_all:
                raise
            continue
        if one:
            items.append(one)
    items.sort(key=lambda one: (one["opened"], one["id"]), reverse=True)
    return items


def join(root, child, parent, now, why="one cause"):
    """Two records turn out to be one trouble. The smaller one closes into the larger, which takes over its doubt."""
    small = load(root, child)
    # Cameras are looked at one after another: what began just before is only the first of them to say the same thing.
    own = (now - moment(small["since"])).total_seconds() > 600
    add(root, parent, "seen again", now, kind=small["kind"], part=small["part"], seen=small["seen"], evidence=small["evidence"],
        last_good=small["last_good"], began=small["doubt"], ahead=small["ahead"], own=own)
    for each in small["also"]:                               # and what had joined the smaller one, or it would be forgotten here
        if each["kind"] != small["kind"] and not each.get("past") and KINDS.get(each["kind"], {}).get("hold"):
            add(root, parent, "seen again", now, kind=each["kind"], part=each["part"], seen=each["seen"], began=each["doubt"], own=own)
    add(root, child, "closed", now, why=f"part of {parent}: {why}")


def has_hold(one):
    """Whether this incident has any hold, including one inherited from a joined incident."""
    return bool(one["earlier"] or _current_doubts(one))


def _current_doubts(one):
    return [] if (one["why"] or "").startswith("part of ") else _doubts(one)


def held(root):
    """The stretches of time whose finished work cannot be trusted yet: [(from, until or None, incident)].

    It starts at the last good evidence, not at the moment somebody noticed: what was finished in between was made by a
    station that may already have been wrong. It ends when the work was released, and those units stay held after that until
    each is settled by a person, by a fresh check, or by the site's own receipt.

    Trouble that was shown to be over and came back holds twice: what was made in between is not in doubt.
    """
    out = []
    for one in _all(root, require_all=True):
        out += [(moment(first), moment(last), dict(one, title=title)) for first, last, title in one["earlier"]]
        doubts = _current_doubts(one)
        if doubts:
            first, title = min(doubts, key=lambda each: moment(each[0]))
            out.append((moment(first), moment(_until(one)) if one["closed"] else None, dict(one, title=title)))
    return out


def touching(stretches, first, last):
    """Only the stretches that reach into this time. Whoever asks about many units of one day asks only about these."""
    return [one for one in stretches if one[0] < last and (one[1] is None or one[1] >= first)]


def is_held(stretches, ended, answered=None, person=False):
    """Is one finished unit held? Settled by a person, or answered again after the trouble was over, it is not.

    `answered` is when the newest thing that the answer rests on was seen. An answer that only came late rests on pictures from
    the time of the trouble, and is worth no more than they are."""
    if person:
        return None
    ended = ended.replace(microsecond=0)                     # the record of a trouble keeps whole seconds
    for start, until, incident in stretches:
        if start < ended and (until is None or ended <= until):
            if until is None or answered is None or answered <= until:
                return incident["id"]
    return None


UNCLEAR = "The site's own list cannot be read here, so nobody knows what it says of this one"
SITE_SAYS = {"accepted": "delivered", "rejected": "not delivered"}


def site_word(said, attempt, order=None):
    """What the site's list says of one unit: "accepted", "rejected", "unclear", or None when it says nothing. `said` is what
    monitor.site_list gives, or a plain {attempt: word}."""
    return said.get(attempt) or ("unclear" if not getattr(said, "whole", True) or order and str(order) in getattr(said, "open", ()) else None)


def counts(stretches, ended, said, answered=None, person=False, helped=False, receipt=None):
    """What one finished unit counts as right now, and why it waits for a person when it does: ("delivered", None), ("not delivered",
    None) or ("cannot tell", "Held: ..."). The page, the count and the reports all ask here, and the shift sheet and the desktop
    app follow the same order, so that one unit never has two states.

    `said` is the answer that stands, a person's word included. `ended` may be None: then nobody can say that it was made in doubt.
    """
    site, known = SITE_SAYS.get(receipt), said in ("delivered", "not delivered")
    if receipt == "unclear" and not person:
        return "cannot tell", UNCLEAR
    if site and known and site != said:
        return "cannot tell", f"The site's record says {site} and Station's answer says {said}"
    if site:
        return site, None
    name = ended and is_held(stretches, ended, answered, person)
    if name:
        return "cannot tell", "Held: " + next(one["title"] for *_, one in stretches if one["id"] == name)
    if helped and said == "delivered" and not person:
        return "cannot tell", "A person finished it. The site decides whether it counts"
    return said if known else "cannot tell", None


# ------------------------------------------------------------------------------------------------ who could fix it, and when

HANDS = ("nobody", "look", "wipe", "plug", "move camera", "clear", "reset", "repair")


def ways(incident, site, people, now):
    """How this could be put right, soonest first: [{"way","who","from","why"}], and the ways that are closed with the reason.

    Station cannot send anybody anywhere. This is so that nobody is woken for something that cannot move until morning, and
    so that a visit is only asked for when nothing nearer will do.
    """
    kind, site = KINDS[incident["kind"]], site or {}
    out = []

    def way(name, who, at, why):
        out.append({"way": name, "who": who, "from": stamp(at) if at else None, "why": why})

    def on_duty(role, may=None):
        best = None
        for person in people or []:
            if role in person.get("roles", []) and (may is None or may in person.get("may", [])):
                at = common.opens(person.get("hours") or "always", now)
                if at and (best is None or at < best[0]):
                    best = (at, person["id"])
        return best

    hands = kind["hands"]
    if kind["remote"] and incident.get("reason") not in ("emergency_stop", "protective_stop", "safety_fault", "hardware"):
        for role in ("operator", "engineer"):
            helper = on_duty(role)
            if helper:
                way("from afar", helper[1], helper[0], "without touching the cell")
                break
    if hands != "nobody":
        on_site = on_duty("floor", hands)
        if on_site:
            way("someone on site", on_site[1], on_site[0], f"they may {hands} by the site's own rules")
        else:
            way("someone on site", None, None, f"nobody on the site's list may {hands}")
        operator = on_duty("operator")
        if operator:
            door = common.opens(site["visits"], max(operator[0], now)) if site.get("visits") else None
            if door is None:
                way("the operator visits", operator[1], None, "the site's visiting hours are not written down")
            else:
                ready = max(door, now + timedelta(minutes=int(site.get("travel_min") or 0) + int(site.get("notice_min") or 0)))
                ready = common.opens(site["visits"], ready) or ready
                way("the operator visits", operator[1], ready,
                    "needs an escort" if site.get("escort") else "the operator can let themselves in")
    if hands == "repair" or incident["failed_fixes"] >= 2:
        engineer = on_duty("engineer")
        way("the robot's maker or service", engineer[1] if engineer else None, engineer[0] if engineer else None,
            "two fixes have not held" if incident["failed_fixes"] >= 2 else "it needs repair")
    return sorted(out, key=lambda one: (one["from"] is None, one["from"] or ""))


def first_help(incident, site, people, now):
    """The first moment anybody could do something about it, or None when nobody listed ever could."""
    times = [one["from"] for one in ways(incident, site, people, now) if one["from"]]
    return times[0] if times else None


# ------------------------------------------------------------------------------------------------ in words

def line(incident, now):
    """One line for a list."""
    part = f" ({incident['part']})" if incident["part"] else ""
    age = common.spoken(common.since(incident["since"], now))
    if incident["step"] == CLOSED:
        lasted = common.spoken(common.since(incident["opened"], moment(incident["closed"])))
        return f"{incident['title']}{part}: over after {lasted}, {incident['why']}"
    return f"{incident['title']}{part}: {incident['step']}, {age} so far"


def tell(incident, now, site=None, people=None, names=True):
    """The whole story in plain text, for an agent or a person who has just arrived. Without `names` it does not say who has it."""
    kind = KINDS[incident["kind"]]
    out = [f"{incident['title']}" + (f", {incident['part']}" if incident["part"] else "") + f"  [{incident['id']}]",
           f"Seen {common.clock(incident['since'])}: {incident['seen']}",
           *([f"It came back {incident['again']} time{'s'[:incident['again'] - 1]}. First seen {common.clock(incident['opened'])}."]
             if incident["spells"] else []),
           "Last good evidence: " + (common.clock(incident["last_good"]) if incident["last_good"] else "not known"),
           f"Now: {incident['step']}" + (f", {incident['owner']['person'] if names else 'somebody'} has it" if incident["owner"] else "")]
    if incident["cause"]:
        out.append(f"Likely cause, by {incident['cause']['by']}: {incident['cause']['cause']}. {incident['cause']['why']}")
    if incident["failed_fixes"]:
        out.append(f"Fixes that did not hold: {incident['failed_fixes']}")
    if incident["step"] != CLOSED:
        out.append("What to do: " + kind["do"])
        out.append("Careful: " + kind["dont"])
        if incident["needs"]:
            out.append("Before work counts again:")
            for name in incident["needs"]:
                passed = incident["checks"].get(name)
                out.append(f"  [{'x' if passed else ' '}] {name}")
            out.append("Then " + ("a named person says work may count again." if kind["release"] == "person"
                                  else "Station closes it by itself."))
        if people is not None:
            out.append("Who could help, soonest first:")
            for one in ways(incident, site, people, now):
                when = "not possible" if not one["from"] else "now" if moment(one["from"]) <= now else "from " + common.clock(one["from"])
                out.append(f"  {one['way']}: {when} ({one['why']})")
    return "\n".join(out)
