"""The watch: look at everything, decide what counts as trouble, tell the right person, prove that it is over, write it down.

    tick(root, now, io, memory)    one turn. It is all the watch ever does, and it is the same on a real night and in a replay.
    run(root)                      a turn every few seconds, for as long as this computer is on

One turn, in this order:
  1. was this computer itself away?           5. try to prove the fixes
  2. read the robot and its software          6. the hourly round, the round before the shift, the sheet at its end
  3. look at the cameras that are due         7. let the agent read what is new, while the rules carry on
  4. turn signs into incidents                8. tell people, take their answers, and save what was learned

Everything it touches outside itself comes in through `io` (real() below), so that a whole night can be tried in seconds and
no test reaches a robot, a phone or the internet. It never moves, stops, starts or resets anything, and it has no way to.
"""
import contextlib
import csv
import hashlib
import json
import os
import queue
import re
import shutil
import stat
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from io import StringIO
from pathlib import Path
from types import SimpleNamespace

import camera_watch
import cameras
import channels
import common
import incidents
import judging
import kinds
import oncall
import people
import proof
import rounds
import setups
import share
import signs
import sources
import work
from common import moment, since, spoken, stamp, words

LOOK = 60                    # seconds between two looks at a camera during a shift
AWAY = 5 * 60                # seconds without a turn before this computer counts as having been away
READING = 60                 # seconds a message may wait for the agent's reading. Danger never waits
SETTLE = 4 * 3600            # seconds back that units are read again on every turn
KEPT = timedelta(days=2)     # from its beginning on, a shift can be counted again in full: sources.attempts reads three days of its log


# ------------------------------------------------------------------------------------------------ the outside world

def real(root, pairing=lambda: None):
    """Everything the watch reaches outside its own folder. `pairing` gives the website connection that the desktop app keeps, if any."""
    later, exports = Later(), {}
    return SimpleNamespace(
        beside=True, cameras=lambda: cameras.load(root), look=cameras.look, poll=sources.poll, signals=sources.signals, attempts=sources.attempts,
        records=lambda since_: records(root, since_), receipts=lambda: receipts(root, exports), review=lambda: review(root), online=lambda: online(root), free=lambda: shutil.disk_usage(root),
        later=later.start, done=later.done, ask=oncall.look_into, health=oncall.health, tell=people.tell, answers=people.answers, alive=people.alive,
        ready=ready, stills=judging.stills, judge=oncall.judge, save=save, page=page, share=lambda root, now, found: share.send_watch(root, now, pairing(), found))


class Later:
    """Slow things (an agent, a phone service) run beside the turns, so that one of them can never hold up the watch."""

    def __init__(self):
        self.finished, self.going = queue.Queue(), set()

    def start(self, key, work_, *args):
        if key in self.going:
            return False
        self.going.add(key)

        def go():
            try:
                self.finished.put((key, work_(*args), None))
            except (Exception, SystemExit) as problem:       # the watch goes on whatever happened in there
                self.finished.put((key, None, words(problem)))
        threading.Thread(target=go, name=f"fullshift {key}", daemon=True).start()
        return True

    def done(self):
        out = []
        while not self.finished.empty():
            one = self.finished.get()
            self.going.discard(one[0])
            out.append(one)
        return out


def older(root):
    """The older half of Station: jobs, setups, answers and the count."""
    return common.reader(root)


def ready(root):
    """The job in words, once this station is ready for work: set up, arm check and rehearsal."""
    station = older(root)
    look = station.latest_station()
    job = (look or {}).get("job")
    return job if job and all(value == "done" for value in station.steps(look).values()) else None


def save(root, answer):
    """Save one unit's answer the way an agent does. Its words belong on the page, not in the watch's window."""
    try:
        older(root).record(answer, show=False)
    except SystemExit as refusal:
        raise ValueError(str(refusal)) from None


def page(root):
    """The page of the answers, made again. It goes through every answer there is, so the watch has it done beside its turns."""
    older(root).page()


def records(root, since_):
    """The answers that stand, from the station's own records: [{"attempt","result","ended","answered","by_person","person","kind"}]."""
    station = older(root)
    saved, counted = station.everything(f"{since_:%Y%m%dT%H%M%SZ}", with_days=False)
    out = []
    for one in saved:
        ended = station.instant(one)
        if one["id"] in counted and ended:
            facts = one.get("facts") or {}
            kind = station.kind_of(one)                      # the bad case tests the check itself, so there only its own answer says anything
            out.append({"id": one["id"], "attempt": one.get("attempt"), "kind": kind,
                        "result": one.get("verdict") if kind == "test" else station.outcome(one),
                        "ended": moment(ended), "answered": common.dated(station.rests_on(one)), "person": bool(one.get("decision")),
                        "by_person": facts.get("finished_by") == "person", "job": (one.get("job") or {}).get("id"), "order": facts.get("order")})
    return out


def receipts(root, recent=None):
    """What the site itself says about each attempt (monitor.site_list). Empty when there is no such file."""
    path = common.export_file(root, "orders.csv")
    if path is None:
        if recent is not None:
            recent.pop("orders.csv", None)
        return {}
    import monitor
    return monitor.read_site_list(path, recent)


def review(root):
    """What the station's own camera review says, where one was set up (CAMERAS.md): a sign, or None when there is no review here.

    It keeps its own record, holds and steps. The watch only makes sure that somebody is called about it.
    """
    if not (Path(root) / camera_watch.DATABASE).is_file():
        return None
    with camera_watch.session(Path(root)) as (_, state):
        job = state["baseline"]["job"]
    now = common.utcnow()                                    # the desktop app scans too, and the review refuses a clock that went back
    state = camera_watch.scan(Path(root), job, now)
    if not state["incident"]:
        return sign("camera_review", now, "It has nothing open.", None if camera_watch.unavailable(state) else False)
    step = camera_watch.next_action(state)
    return sign("camera_review", now, "It found: " + ", ".join(state["incident"]["causes"]) + ". Next: "
                + {**camera_watch.ACTIONS, "assess": "Choose remote review or a visit", "observe": "Wait for fresh readings", "running": "Wait until the robot reports work"}[step] + ".")


def online(root):
    """(is the internet there, seconds this computer's clock is off or None). Asks only the places somebody set up here."""
    places = channels.places(root)
    if not places:
        return None, None
    for host, port in places[:3]:
        there, off = channels.reach(host, port)
        if there:
            return True, off
    return False, None


# ------------------------------------------------------------------------------------------------ one turn

def tick(root, now, io, memory):
    """One turn. `memory` is a dict that is saved between turns. Returns what the page and the desktop app show (watch/now.json)."""
    with incidents.watching(root):
        return _tick(Path(root), now, io, memory)


def _tick(root, now, io, memory):
    incidents.catch_up()
    last = memory.get("last")
    back = _set_back(memory, now)
    site, problems = rounds.site_of(root, memory)
    if back:
        guard(problems, "the clock", lambda: _doubt_from(root, now, moment(last)))
    if memory.get("started again"):
        problems.append(memory.pop("started again"))
    shift = rounds.shift_at(site, now)
    on, watching = shift["state"] == "on", shift["state"] != "off"
    seen = memory.setdefault("seen", {"looks": {}, "robot": {}, "computer": [], "answered": {}})
    found = []

    away = since(memory.get("last"), now)
    if away is not None and away > AWAY and rounds.shift_time(site, moment(memory["last"]), now) > AWAY:      # by day it may sleep
        found.append(sign("station_was_off", now, f"This computer was off or asleep for {spoken(away)}.", last_good=memory["last"], once=True))

    # the robot and its software
    feeds = memory.setdefault("feeds", {})
    keys = guard(problems, "the keys", lambda: common.read(root / "watch" / "secrets.json", {}), {}) or {}
    polled = guard(problems, "the sources", lambda: io.poll(root, now, feeds, keys), {"events": [], "robot": {}, "problems": []})
    problems += [f"{one['part']}: {words(one['seen'], 200)}" for one in polled["problems"]]      # a line nobody can read may have been a unit
    guard(problems, "the log of the day", lambda: work.log(root, polled["events"], now))
    robot = seen["robot"] = polled["robot"] or {}
    well = robot.get("fresh") and robot.get("state") not in ("fault", "unknown", None)
    memory["robot well"] = (memory.get("robot well") or stamp(now)) if well else None
    for event in polled["events"]:
        if event.get("event") == "change":
            guard(problems, "a change", lambda: setups.change(root, moment(event["at"]), {event["what"]: event["to"]}, event.get("by") or "the robot's software"))
    found += guard(problems, "the sources' signs", lambda: io.signals(feeds, now), [])

    # somebody may be hurt: that is told before a slow camera is waited for
    urgent, found = [one for one in found if one["on"] and kinds.KINDS.get(one["kind"], {}).get("level") == "danger"], [
        one for one in found if not one["on"] or kinds.KINDS.get(one["kind"], {}).get("level") != "danger"]
    early = guard(problems, "the signs of danger", lambda: signs.settle(root, urgent, now, memory, watching=watching), []) if urgent else []
    if any(one["level"] == "danger" for one in incidents.every(root, still_open=True)):
        guard(problems, "calling people", lambda: call_people(root, now, io, memory, site, shift, {}, [], only="danger"))

    # the cameras
    listed = guard(problems, "the cameras", io.cameras, [])
    due = [one for one in listed if watching and long_ago(memory.setdefault("looked", {}).get(one["id"]), now) >= LOOK - 2]
    for camera in due:
        memory["looked"][camera["id"]] = stamp(now)
    for camera, look, problem in look_at(root, due, now, robot, io):
        if problem:
            problems.append(f"camera {camera['id']}: {problem}")
        if look:
            found += look["signals"]
            behind = look.get("behind")
            if behind or f"clock_wrong|{camera['id']}" in memory.get("signs", {}):
                says = (f"Every new picture from the {camera['id']} camera is {spoken(behind)} old by its file. The computer that saves "
                        "them probably has a clock that is behind.") if behind else "Its pictures have the right time."
                found.append(sign("clock_wrong", now, says, bool(behind), part=camera["id"]))
            seen["looks"][camera["id"]] = (seen["looks"].get(camera["id"], []) + [brief(look)])[-10:]
    for name in set(seen["looks"]) - {one["id"] for one in listed}:
        del seen["looks"][name]
    reviewed = guard(problems, "the camera review", io.review)
    found += [reviewed] if reviewed else []

    # the units
    attempts = guard(problems, "the attempts", lambda: io.attempts(root, feeds), {})
    begin = min([now - timedelta(seconds=SETTLE)] + ([shift["start"]] if on else []))
    units = guard(problems, "the records", lambda: units_since(root, begin, now, io, attempts), [])
    usual = usual_for(root, now, io, attempts, memory, problems)
    found += guard(problems, "the bad case", lambda: missed(root, now, units, io), [])
    if on:
        found += guard(problems, "what the units show", lambda: work.signals([one for one in units if one["kind"] == "work"], now, usual), [])
    found += station_signs(root, now, io, memory, seen, problems, watching, bool(listed))

    # While somebody is putting something right the robot stands still on purpose. That is not a second trouble.
    if robot.get("state") != "running" and any(one["owner"] and one["step"] != "waiting for release" for one in incidents.every(root, still_open=True)):
        found = [dict(one, on=None) if one["on"] and one["kind"] in ("attempt_stuck", "no_work_done", "robot_by_hand") else one for one in found]

    # A robot that says "fault" or "in manual" has said why its attempt does not end.
    if robot.get("fresh") and robot.get("state") in ("fault", "by hand"):
        found = [dict(one, on=None) if one["on"] and one["kind"] == "attempt_stuck" else one for one in found]

    # signs into incidents
    has_work = bool(attempts) or bool(units)
    fixed_cameras = [one["id"] for one in listed if one.get("mount") == "fixed" and seen["looks"].get(one["id"]) and one.get("marks")]
    shows = proof.able(listed, bool(feeds.get("voices")), has_work)
    touched = guard(problems, "the signs", lambda: signs.settle(root, loudest(or_the_bench(found, fixed_cameras)), now, memory, watching=watching, shows=shows,
                                                                fixed_cameras=fixed_cameras), [])
    touched = [*early, *(touched or [])]

    # proof
    view = dict(seen, **{"approved": {one["id"]: one.get("approved") for one in listed}, "fixed cameras": fixed_cameras,
                         "blind": [one["id"] for one in listed if not one.get("marks")], "robot well since": memory["robot well"],
                         "started": [one["started"] for one in attempts.values() if one.get("started")],
                         "units": units, "setup": (setups.every(root) or [None])[-1], "agent well at": memory.get("agent", {}).get("well")})
    memory.setdefault("signs", {})
    for one in incidents.every(root, still_open=True):
        clear = [each.get("clear") for each in memory["signs"].values() if each.get("incident") == one["id"]]
        for check, passed, says in proof.look_for(one, dict(view, clear=clear), now):
            after = guard(problems, "a proof", lambda: incidents.add(root, one["id"], "check", now, check=check, passed=passed, says=says))
            if not passed or not after or after["step"] == incidents.CLOSED:
                break

    # the rounds and the sheet
    late = [one["at"] for one in polled["events"] if one.get("event") == "end"]
    guard(problems, "the rounds", lambda: do_rounds(root, now, site, shift, memory, dict(seen), listed, bool(feeds.get("voices")),
                                                    units, late, io, attempts, problems))

    # the shift so far, for the page and the website
    if shift["state"] != "on" or now <= shift["start"]:
        memory["so far"] = None
    elif long_ago((memory.get("so far") or {}).get("at"), now) >= 60:
        facts = guard(problems, "the shift so far", lambda: facts_of(root, now, shift, site, memory, io, attempts))
        memory["so far"] = {"at": stamp(now), "shift": stamp(shift["start"]), "facts": facts} if facts else None

    # the agent, then people
    reading = guard(problems, "the agent", lambda: ask_agent(root, now, io, memory, listed, touched, problems, units), {})
    answered = [one["attempt"] for one in units if one["id"]]
    unseen = guard(problems, "checking units", lambda: judging.turn(
        root, now, io, memory, attempts, listed, common.read(root / "watch" / "agent.json") and oncall.settings(root), on, answered))
    problems += [unseen] if unseen else []
    memory["unlooked"] = [stamp(one["ended"]) for one in units if one["id"] is None and one["result"] is None][-20:]
    guard(problems, "calling people", lambda: call_people(root, now, io, memory, site, shift, reading, problems))

    guard(problems, "the page", lambda: keep_page(root, io, memory))

    memory["last"] = stamp(now)
    memory["problems"] = problems[-20:]
    out = summary(root, now, shift, seen, listed, memory, problems)
    guard(problems, "what the page shows", lambda: common.write(root / "watch" / "now.json", out))
    guard(problems, "the memory of the watch", lambda: common.write(root / "watch" / "state.json", memory, indent=None))
    # It tells the website what was just found, when somebody agreed to that. A full disk may have kept it from being written.
    guard(problems, "the website", lambda: io.later("website", io.share, root, now, out))
    return out


def look_at(root, due, now, robot, io):
    """Look at the cameras that are due: [(camera, look or None, problem or None)]. Side by side when they are real ones, because each
    one that hangs takes several seconds, and one dead network switch takes them all at once."""
    def one(camera):
        try:
            return camera, io.look(root, camera, now, robot=robot), None
        except Exception as problem:                         # one camera going wrong never takes the others with it
            return camera, None, words(problem, 200)
    if len(due) < 2 or not getattr(io, "beside", False):
        return [one(camera) for camera in due]
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(one, due))


def long_ago(at, now):
    """Seconds since a written time. No time at all, or one that is still to come, is as long ago as can be."""
    gone = since(at, now)
    return 1e9 if gone is None or gone < 0 else gone


def order_revision(root, kept):
    """Restoring an export can preserve both length and modified time. Only
    regenerate the report for a different list or a change in readability."""
    previous = kept.pop("orders", None)
    path = common.export_file(root, "orders.csv")
    if path is None:
        return None
    try:
        info = path.stat()
        if not stat.S_ISREG(info.st_mode):
            return "unreadable"
        version = common.settled_version(info)
        if version and isinstance(previous, dict) and previous.get("version") == version and previous.get("digest"):
            kept["orders"] = previous
            return previous["digest"]
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(256 * 1024), b""):
                digest.update(block)
    except OSError:
        return "unreadable"
    result = digest.hexdigest()
    if version:
        kept["orders"] = dict(version=version, digest=result)
    return result


def keep_page(root, io, memory):
    """Make the page again when the watch saved an answer, when other work is held than before, and when the site's list is a new one."""
    kept = memory.setdefault("page", {})
    rests = [(first, until, one["id"]) for first, until, one in incidents.held(root)], order_revision(root, kept)
    rests = hashlib.sha256(repr(rests).encode()).hexdigest()[:16]
    if kept.get("rests on") != rests:
        kept.update({"owed": True, "rests on": rests})
    # "making" is left from an earlier run when the program ended before the page was done.
    if (kept.get("owed") or kept.get("making")) and (root / "records").is_dir() and io.later("page", io.page, root):
        kept.update(owed=False, making=True)


def _doubt_from(root, now, last):
    """The clock went back from `last`. Open trouble whose doubt begins "later than now" would hold nothing that is made until then: it began
    before now, whatever the clock said. And what was made before carries times up to `last`, which may lie after the end of the trouble."""
    ahead = stamp(last) if last - now <= timedelta(days=1) else None         # a clock that was a year ahead would hold a year of work
    for one in incidents.every(root, still_open=True):
        for kind in dict.fromkeys([one["kind"], *(each["kind"] for each in one["also"] if not each.get("past"))]):
            if incidents.KINDS.get(kind, {}).get("hold"):
                incidents.add(root, one["id"], "seen again", now, kind=kind, part=one["part"] if kind == one["kind"] else None, began=stamp(now),
                              ahead=ahead, seen="This computer's clock was set back. Work is held from this moment too.")


def _set_back(memory, now):
    """This computer's clock was set back. What the watch remembers from the hour that comes again would keep it waiting: it counts as now.
    True when that is so."""
    last = memory.get("last")
    if not last or moment(last) <= now + timedelta(seconds=5):
        return False
    last = moment(last)

    def back(value):
        if isinstance(value, dict):
            return {key: back(one) for key, one in value.items()}
        if isinstance(value, list):
            return [back(one) for one in value]
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", value) and now < moment(value) <= last:
            return stamp(now)
        return value
    for part in set(memory) - {"feeds", "rounds", "usual"}:  # the sources look after their own, and a shift ends when it ends
        memory[part] = back(memory[part])
    return True


def guard(problems, what, do, instead=None):
    """One part going wrong is written down and never takes the others with it: a broken file must not silence a fire."""
    try:
        return do()
    except Exception as problem:
        problems.append(f"{what}: {words(problem, 200)}")
        return instead


def sign(kind, now, seen, on=True, part=None, last_good=None, once=False, **numbers):
    return {"kind": kind, "part": part, "on": on, "seen": seen, "at": stamp(now), "last_good": last_good, "evidence": [], "numbers": numbers, "once": once}


def loudest(found):
    """One sign for each thing. A picture may say that a camera is in place while the robot's own check says that it is off: then it is off."""
    out = {}
    for one in found:
        key = (one["kind"], one["part"])
        if key not in out or (one["on"] and not out[key]["on"]) or (out[key]["on"] is None and one["on"] is False):
            out[key] = one
    return list(out.values())


def brief(look):
    """What the watch remembers of one look: the kinds it saw and the kinds it looked for and did not see."""
    return {"at": look["at"], "age_s": look.get("age_s"), "answer": look.get("answer"), "shift": look.get("shift"),
            "picture": look.get("picture"),
            "says": next((one["seen"] for one in look["signals"] if one["on"]), None) or next((one["seen"] for one in look["signals"] if one["on"] is None), None),
            "on": [one["kind"] for one in look["signals"] if one["on"]], "off": [one["kind"] for one in look["signals"] if one["on"] is False]}


# ------------------------------------------------------------------------------------------------ units

def or_the_bench(found, fixed):
    """One fixed camera has moved and another finds its landmarks in places that do not fit together. A pushed bench does that where only a
    part of the view stands on it. So whoever goes there looks at the bench before they turn a camera that was right."""
    asked = [one for one in found if one["kind"] == "camera_moved" and one.get("part") in fixed]
    others = [one["part"] for one in asked if one["on"] is None and (one.get("numbers") or {}).get("elsewhere")]
    if not others or not any(one["on"] for one in asked):
        return found
    return [dict(one, seen=f"{one['seen']} What the {others[0]} camera sees has shifted too, so it may be the bench that moved. Look at the bench's floor "
                 "marks first.") if one in asked and one["on"] else one for one in found]


def units_since(root, begin, now, io, attempts):
    """Every unit since a moment, once each, oldest first: what Station answered, what the site said, and what nobody answered.

    The site's own receipt is the last word on a unit. A person's word comes next, then the agent's answer. Where the site and
    Station say opposite things the unit is "disputed", and counts for nothing until somebody has settled it. An attempt that
    ended and that nobody checked is there too, unsettled: leaving it out would make the shift look better than it is known to be.
    """
    receipts_, out, known = io.receipts(), [], set()
    stretches = incidents.held(root)
    for one in io.records(begin - timedelta(hours=1)):
        began = attempts.get(one["attempt"]) or {}
        receipt = incidents.site_word(receipts_, one["attempt"], one.get("order") or one["attempt"])
        result = incidents.SITE_SAYS.get(receipt, one["result"])
        unclear, settled = receipt == "unclear" and not one["person"], receipt in incidents.SITE_SAYS or one["person"]
        known.add(one["attempt"])
        if one["ended"] >= begin:
            out.append(dict(one, result=result, started=moment(began["started"]) if began.get("started") else None,
                            disputed=unclear or one["result"] in ("delivered", "not delivered") and one["result"] != result,
                            held=incidents.is_held(stretches, one["ended"], one["answered"], settled) if one["kind"] == "work" else None))
    for name, one in attempts.items():
        if one.get("ended") and name not in known and begin <= moment(one["ended"]) <= now:
            receipt = incidents.site_word(receipts_, name, one.get("order") or name)
            out.append({"id": None, "attempt": name, "kind": "work", "result": incidents.SITE_SAYS.get(receipt),
                        "started": moment(one["started"]) if one.get("started") else None, "ended": moment(one["ended"]), "by_person": False,
                        "person": False, "held": None if receipt in incidents.SITE_SAYS else incidents.is_held(stretches, moment(one["ended"]))})
    return sorted(out, key=lambda one: one["ended"])


def missed(root, now, units, io):
    """The newest deliberately bad case came out as delivered, with work made here: then nobody knows what the other answers are worth,
    back to the last bad case that was caught. That may have been days ago. While other trouble is waiting for a bad case anyway, it fails
    that proof, and is no trouble of its own."""
    cases = [one for one in units if one["kind"] == "test" and one["result"] in ("delivered", "not delivered")]
    if not cases or any("bad case" in one["needs"] and one["kind"] != "agent_wrong" for one in incidents.every(root, still_open=True)):
        return []
    wrong, month, good = cases[-1]["result"] == "delivered", now - timedelta(days=31), None
    if wrong:
        made = [one for one in io.records(month) if one["ended"] < cases[-1]["ended"]]
        good = max((one["ended"] for one in made if one["kind"] == "test" and one["result"] == "not delivered"), default=month)
        if not any(one["kind"] == "work" and one["ended"] > good for one in made):
            return []
    return [sign("agent_wrong", cases[-1]["ended"], "A deliberately bad case came out as delivered.", wrong, last_good=good and stamp(good))]


def usual_for(root, now, io, attempts, memory, problems):
    """The first steady units on this setup, worked out once and then kept. A new setup starts its own normal."""
    setup = (setups.every(root) or [None])[-1]
    name = setup["id"] if setup else "s0"
    kept = memory.get("usual") or {}
    if kept.get("setup") == name and kept.get("normal"):
        return kept["normal"]
    if kept.get("setup") == name and (since(kept.get("tried"), now) or 0) < 3600:
        return None
    begin = moment(setup["at"]) if setup else now - timedelta(days=30)
    units = guard(problems, "its own normal", lambda: units_since(root, begin, now, io, attempts), [])
    normal = work.normal([one for one in units if one["kind"] == "work"])
    memory["usual"] = {"setup": name, "tried": stamp(now), "normal": normal}
    return normal


# ------------------------------------------------------------------------------------------------ this computer

def station_signs(root, now, io, memory, seen, problems, watching, looking):
    """Disk, internet, clock and agent. What Station cannot say about itself is that it is off: something outside has to."""
    kept, out = memory.setdefault("computer", {}), []
    if long_ago(kept.get("disk at"), now) >= 300:
        space = guard(problems, "the disk", io.free)
        if space:
            low = space.free < max(5 * 10**9, 0.05 * space.total) and space.free < 50 * 10**9
            kept.update({"disk at": stamp(now), "disk": f"{space.free // 10**9} GB left"})
            out.append(sign("disk_low", now, f"Only {space.free // 10**9} GB are left on this computer's disk.", low))
    if long_ago(kept.get("net at"), now) >= 120:
        there, off = guard(problems, "the internet", io.online, (None, None))
        kept.update({"net at": stamp(now), "net": there, "clock": off})
        out.append(sign("no_internet", now, "This computer cannot reach any of the places it needs outside.", None if there is None else not there))
        if off is not None:
            out.append(sign("clock_wrong", now, f"This computer's clock is off by {spoken(abs(off))}.", abs(off) > 60))
    agent = memory.get("agent", {})
    seen["computer"] = [("disk", rounds.PASSED if kept.get("disk") else rounds.UNCHECKED, kept.get("disk") or "Not read yet.")]
    if any(key.startswith("disk_low|") and not one.get("clear") for key, one in memory.get("signs", {}).items()):
        seen["computer"][0] = ("disk", rounds.FAILED, kept["disk"])
    if kept.get("net") is not None:
        seen["computer"].append(("internet", rounds.PASSED if kept["net"] else rounds.FAILED, "It is there." if kept["net"] else "Not reachable."))
    if agent.get("tried"):
        well = agent.get("well") == agent["tried"]
        out.append(sign("agent_cannot_run", now, "The agent answers." if well else f"The agent did not answer: {agent.get('says') or 'no reason given'}", not well))
        seen["computer"].append(("agent", rounds.PASSED if well else rounds.FAILED, "It passed its own small test." if well else agent.get("says") or "It did not answer."))
    return out


# ------------------------------------------------------------------------------------------------ rounds

def do_rounds(root, now, site, shift, memory, seen, listed, robot_there, units, late, io, attempts, problems):
    done = memory.setdefault("rounds", {})
    if shift["state"] == "before" and done.get("ready") != stamp(shift["start"]) and shift["start"] - now <= timedelta(minutes=site.get("ready_min", rounds.READY)) - timedelta(minutes=3):
        # Three minutes in, so that every camera has been looked at more than once.
        who = guard(problems, "the list of people", lambda: people.reachable(people.load(root), shift["start"]),
                    {"ok": False, "say": "The list of people could not be read."})
        rounds.write(root, now, "before the shift", shift, rounds.before_shift(
            root, seen, now, listed, robot_there, (rounds.PASSED if who["ok"] else rounds.FAILED, who["say"] or "Somebody can be reached all through the shift.")))
        done["ready"] = stamp(shift["start"])
    # Some software writes its units down long after. When that is after the shift sheet, the next sheet puts it right.
    for one in done.get("owed", []):
        if one.get("written") and any(one["shift"] <= at < one["end"] for at in late):
            one["late"] = stamp(now)
    if shift["state"] == "on":
        if done.get("shift") != stamp(shift["start"]):
            done.update(shift=stamp(shift["start"]), end=stamp(shift["end"]), hour=stamp(shift["start"]), sheet=None)
            done["owed"] = ([one for one in done.get("owed", []) if one["shift"] != done["shift"]] + [{"shift": done["shift"], "end": done["end"]}])[-14:]
        if (since(done["hour"], now) or 0) >= 3600:
            rounds.write(root, now, "hourly", shift, rounds.look_round(seen, now, listed, robot_there))
            done["hour"] = stamp(moment(done["hour"]) + timedelta(hours=int(since(done["hour"], now) // 3600)))
    # Every shift that was watched gets its sheet, also when the next one follows at once or this computer was off when it ended. It is
    # looked at again each hour while the log of the attempts still holds that shift: a unit settled in the morning corrects the sheet.
    for one in done.get("owed", []):
        wait = timedelta(minutes=rounds.AFTER)
        soon = one.get("late") and now >= moment(one["late"]) + wait
        if now < moment(one["end"]) + wait or not soon and long_ago(one.get("tried"), now) < (3600 if one.get("written") else 60):
            continue
        one["tried"] = stamp(now)
        over = {"start": moment(one["shift"]), "end": moment(one["end"]), "state": "over"}
        path = guard(problems, "the shift sheet", lambda: write_sheet(root, now, over, site, memory, io, attempts)[1])
        if path:
            one.update(written=True, late=None)
            if one["shift"] == max(each["shift"] for each in done["owed"] if each.get("written")):
                done["sheet"] = path.relative_to(root).as_posix()
            if now >= over["end"] + timedelta(hours=1):
                guard(problems, "units nobody looked at", lambda: nobody_looked(root, now, over, io, memory, attempts))
    done["owed"] = [one for one in done.get("owed", []) if not (one.get("written") and now >= moment(one["shift"]) + KEPT)]


def nobody_looked(root, now, shift, io, memory, attempts):
    """Where the agent checks the units, write down each one that it had no picture for and nobody else has answered since, as "cannot
    tell". The shift sheet counts it anyway. Without this the page, the count and the website would show fewer units than were made."""
    job = (memory.get("judging") or {}).get("job")
    if not job or not (oncall.settings(root) or {}).get("checks_units"):
        return
    # Not one whose pictures still wait for the agent. An answer that anybody has given, also one without a time of day, or in this very
    # moment, stays as it is ("unless_answered").
    waiting = memory["judging"].get("open") or {}
    left = [one for one in units_since(root, shift["start"], now, io, attempts)
            if one["id"] is None and one["attempt"] not in waiting and shift["start"] <= one["ended"] < min(shift["end"], now - timedelta(hours=1))]

    def write():
        wrong = []
        # A station may change its job within a shift. What it was working on when, its looks say. What was made before the first is no work of it.
        looks = sorted((moment(look["recorded_utc"]), look["job"]["id"]) for look in older(root).all_stations()
                       if common.dated(look.get("recorded_utc")) and (look.get("job") or {}).get("id"))
        for one in left:
            then = [name for at, name in looks if at <= one["ended"]][-1:] if looks else [job["id"]]
            if not then:
                continue
            facts = {"started": one["started"] and stamp(one["started"]), "order": attempts[one["attempt"]].get("order")}
            try:
                io.save(root, {"job": then[0], "attempt": one["attempt"], "kind": "work", "source": "the robot's own log", "verdict": "cannot tell",
                               "ended": stamp(one["ended"]), "because": ["There was no picture of its end, and nobody has looked at it since."],
                               "facts": {key: value for key, value in facts.items() if value}, "checked_by": "nobody", "unless_answered": True})
            except (OSError, ValueError) as problem:         # that one only: the others are still written down
                wrong.append(str(problem))
        if wrong:
            raise ValueError(wrong[0])
    if left:
        io.later("nobody looked", write)


def facts_of(root, now, shift, site, memory, io, attempts):
    start, end = shift["start"], min(shift["end"], now)
    units = [one for one in units_since(root, start, now, io, attempts) if one["kind"] == "work" and start <= one["ended"] < shift["end"]]
    events = work.still_helped(root, start) + work.logged(root, start, end)
    help_known = bool(site.get("help_recorded")) or any(one.get("event") == "help" for one in events) or any(
        one.get("shift") == stamp(start) for one in common.lines(Path(root) / "watch" / "help.jsonl"))
    events += [dict(one, event="help", by="hand") for one in common.lines(Path(root) / "watch" / "help.jsonl") if one.get("on") is not None]
    return work.shift(start, shift["end"], now, samples(root, start, end), units, sorted(events, key=lambda one: one["at"]), incidents.every(root),
                      rounds.planned(root, site, start, shift["end"]), help_known, site.get("units_needed"))


def samples(root, start, end):
    """What the robot said about itself: [(when, state)], from Station's own readers or from a controller.csv the site keeps."""
    for path in (Path(root) / "watch" / "robot.csv", Path(root) / "controller.csv"):
        out = []
        if path.is_file():
            with path.open(encoding="utf-8-sig", newline="") as file:
                for row in csv.DictReader(file):
                    try:
                        at = moment(row["at"])
                    except (KeyError, TypeError, ValueError):
                        continue                             # the line being written this moment
                    if start - timedelta(seconds=work.STALE) <= at < end:
                        out.append((at, row.get("state") or "unknown"))
        if out:
            return out
    return []


def write_sheet(root, now, shift, site, memory, io, attempts):
    return rounds.sheet(root, shift, now, facts_of(root, now, shift, site, memory, io, attempts), setups.every(root),
                        common.lines(Path(root) / "watch" / "checks.jsonl"))


# ------------------------------------------------------------------------------------------------ the agent

def ask_agent(root, now, io, memory, listed, touched, problems, units=()):
    """Start the agent on what is new, and take in what it has finished. Returns the incidents whose message may still wait for it."""
    kept = memory.setdefault("agent", {})
    chosen = guard(problems, "watch/agent.json", lambda: oncall.settings(root))
    for key, answer, problem in guard(problems, "what ran beside the watch", io.done, []):
        what, _, name = key.partition(" ")
        if what == "website":
            memory["website"] = problem
        elif what == "page":
            memory.setdefault("page", {}).update(making=False, **({"owed": True} if problem else {}))
            problems += [f"the page: {problem}"] if problem else []
        elif what == "health":
            kept.update(tried=stamp(now), says=problem or answer)
            if not problem:
                kept["well"] = stamp(now)
        elif what in ("job", "still", "unit"):
            answered = [one["attempt"] for one in units if one["id"]]
            wrong = guard(problems, f"the answer for {name or 'the job'}", lambda: judging.take_in(
                root, memory, what, name, answer, problem, io.save, (chosen or {}).get("agent") or "agent", answered))
            if what == "unit" and not wrong:
                memory.setdefault("page", {})["owed"] = True
            if wrong:
                problems.append(f"the agent, on {name}: {wrong}" if name else f"checking units: {wrong}")
        elif what == "nobody":
            memory.setdefault("page", {})["owed"] = True
            problems += [f"units nobody looked at: {problem}"] if problem else []
        elif what == "look":
            kept.get("reading", {}).pop(name, None)
            one = incidents.load(root, name)
            if answer and one and one["step"] != incidents.CLOSED:
                guard(problems, "the agent's answer", lambda: oncall.write_down(root, one, answer, now, (chosen or {}).get("agent") or "agent"))
            elif problem:
                kept["failed"] = kept.get("failed", 0) + 1
                problems.append(f"the agent: {problem}")
                kept["tried"], kept["says"] = stamp(now), problem
    if not chosen:
        return {}
    today = str(now.date())
    if kept.get("day") != today:
        kept.update(day=today, runs=0)
    if long_ago(kept.get("asked"), now) > (24 * 3600 if kept.get("well") == kept.get("tried") else 3600):
        if io.later("health", io.health, chosen):            # once a day, and every hour while it is not well
            kept["asked"] = stamp(now)
    for name in touched:
        one = incidents.load(root, name)
        if one["step"] == incidents.CLOSED or one["level"] == "record" or kept["runs"] >= chosen["a_day"]:
            continue
        evidence = guard(problems, "the pictures for the agent", lambda: [(label, path) for camera in listed for label, path in cameras.evidence(root, camera, one, now)][:8], [])
        if io.later(f"look {name}", io.ask, root, one, evidence, facts_for(root, one, memory, now), now, chosen):
            kept["runs"] += 1
            kept.setdefault("reading", {})[name] = stamp(now)
    return {name: at for name, at in kept.get("reading", {}).items() if (since(at, now) or 0) < READING}


def facts_for(root, one, memory, now):
    """What the agent is told beside the pictures. No names, no order numbers."""
    robot, out = memory["seen"]["robot"], []
    out.append(f"The robot: {robot.get('says') or robot.get('state')}" if robot.get("fresh") else "Nothing fresh is known from the robot.")
    for name, looks in memory["seen"]["looks"].items():
        out.append(f"Camera {name}: " + (looks[-1]["says"] or "nothing wrong with its picture") if looks else f"Camera {name}: not seen yet")
    setup = (setups.every(root) or [None])[-1]
    if setup:
        out.append(f"Last change, {common.clock(setup['at'])}, {spoken(since(setup['at'], now))} ago: {setups.says(setup)}")
    before = [each for each in incidents.every(root) if each["kind"] == one["kind"] and each["part"] == one["part"] and each["id"] != one["id"] and each["closed"]]
    for each in before[:3]:
        out.append(f"The same trouble {spoken(since(each['opened'], now))} ago: " + (f"cause {each['cause']['cause']}, " if each["cause"] else "")
                   + (f"put right by: {each['fixed']['what']}" if each["fixed"] else f"over: {each['why']}"))
    out += [f"Also seen: {each['seen']}" for each in one["also"][-5:]]
    return out


# ------------------------------------------------------------------------------------------------ people

def call_people(root, now, io, memory, site, shift, reading, problems, only=None):
    """Take in answers, then send what is due. people.py decides who and when; this only carries it out. `only` is one level."""
    book, kept = people.load(root), memory.setdefault("people", {})
    if book.get("problem"):
        problems.append(f"the list of people: {words(book['problem'], 200)}")
    for one in guard(problems, "the answers", lambda: io.answers(root, kept, now), []) if only is None else ():
        guard(problems, "an answer", lambda: take_answer(root, one, now, memory))
    for person in book["people"]:                            # another window may have heard the answer to a test alert
        if common.dated(person.get("drilled")) and since(person["drilled"], now) < 86400:
            seen_ = memory["seen"]["answered"]
            seen_[person["id"]] = max(seen_.get(person["id"], ""), person["drilled"])
    stop = next((until for first, until in rounds.planned(root, site, now - timedelta(seconds=1), now + timedelta(seconds=1)) if first <= now), None)
    kept["stop"] = {"from": stamp(now), "until": stamp(until_(root, site, now))} if stop else None
    recent = [one for one in incidents.every(root) if not one["closed"] or since(one["closed"], now) < 2 * 3600]
    for one in sorted(recent, key=lambda one: (kinds.LEVELS.index(one["level"]), one["opened"])):       # danger first, then the oldest
        if only and (one["level"] != only or one["closed"]) or one["id"] in reading and one["level"] != "danger" and not one["told"]:
            continue                                         # the agent is reading it, for a minute at most
        ready = for_people(one, site, book, now, memory.get("unlooked") or ())
        state = (kept.get("incidents") or {}).get(one["id"])
        if state:                                            # "I cannot", said at the station itself, counts like one sent from a phone
            for answer in one["answers"][state.get("read", 0):]:
                if answer["word"] == "cannot" and answer["person"] not in state["cannot"]:
                    people.cannot(kept, one["id"], answer["person"])
            state["read"] = len(one["answers"])
        sends = guard(problems, "who to tell", lambda: people.plan(ready, book, now, kept), [])
        if sends:
            better = {send["person"]: one["cause"]["message"] for send in sends} if (one["cause"] or {}).get("message") else None
            told, failed = guard(problems, "a message", lambda: io.tell(root, ready, sends, book, site, now, kept, better), ([], []))
            for line in told:
                incidents.add(root, one["id"], "told", now, person=line["person"], channel=line["channel"], kind=line["kind"], loud=line.get("loud", True))
            problems += [f"{line['person']} by {line['channel']}: {line['why']}" for line in failed]
    if only is None:
        guard(problems, "the switch outside", lambda: io.alive(root, kept, now))


def until_(root, site, now):
    """When the planned stop that is on right now ends."""
    return max(until for first, until in rounds.planned(root, site, now - timedelta(seconds=1), now + timedelta(days=1)) if first <= now)


def for_people(one, site, book, now, unlooked=()):
    """An incident as people.plan reads it. Trouble that is said to be over is no longer urgent.

    `unlooked` is when each finished unit ended that nobody has looked at. The agent takes a few minutes for one. After ten nobody is
    going to, and then the proof that "the next unit is good" waits for a person as well."""
    kind = kinds.KINDS[one["kind"]]
    # Over when it was noticed, and still news: that unit is on its way out. The alarm of this computer reached nobody for sure.
    unheard = one["kind"] in kinds.OVER_ALREADY and not one["owner"] and not one["claimed"]
    proving = one["step"] in ("checking", "waiting for release") and not unheard
    # Danger is over only when a person says so. Then nobody is rung again unless something is seen of it once more.
    level = "today" if proving and (one["level"] == "now" or one["level"] == "danger" and one["claimed"]) else one["level"]
    nobody = proving and any(moment(one["fixed"]["at"]) < moment(at) < now - timedelta(minutes=10) for at in unlooked)
    person_only = all(name == "cause written down" or name not in proof.PROOFS or name == "next unit good" and nobody for name in one["missing"])
    return dict(one, level=level, waits=one["fixed"]["at"] if proving and person_only else None, needs_role=kind["first"],
                help_only_from=incidents.first_help(one, site, (book or {}).get("people"), now), matters_by=None)


def take_answer(root, answer, now, memory):
    """What a person sent back. "Mine" and "cannot" are about who has it. "Fixed" is a claim, and starts the proof."""
    one, by = incidents.load(root, answer["incident"]), answer["person"]
    memory["seen"]["answered"][by] = stamp(now)              # it came from their phone, so they can be reached
    if not one or one["step"] == incidents.CLOSED:
        return
    if answer["word"] == "mine":
        incidents.add(root, one["id"], "has it", now, who="person", by=by, person=by)
    elif answer["word"] == "cannot":
        incidents.add(root, one["id"], "cannot", now, who="person", by=by, person=by)
    elif answer["word"] == "fixed":
        incidents.add(root, one["id"], "fixed", now, who="person", by=by, what=answer.get("text") or "They say it is fixed.")
    elif answer.get("text"):
        incidents.add(root, one["id"], "note", now, who="person", by=by, text=answer["text"])


# ------------------------------------------------------------------------------------------------ what the page shows

def summary(root, now, shift, seen, listed, memory, problems):
    checks = common.lines(Path(root) / "watch" / "checks.jsonl")
    return {"at": stamp(now), "shift": {key: stamp(value) if hasattr(value, "year") else value for key, value in shift.items()},
            "robot": {key: seen["robot"].get(key) for key in ("state", "reason", "since", "says", "fresh")},
            "cameras": [{"id": one["id"], "view": one.get("view"),
                         **{key: (seen["looks"].get(one["id"]) or [{}])[-1].get(key) for key in ("on", "answer", "says", "at")}} for one in listed],
            "incidents": [{key: one[key] for key in ("id", "kind", "title", "part", "level", "step", "opened", "owner", "seen", "missing")}
                          for one in incidents.every(root, still_open=True)],
            "last round": checks[-1] if checks else None, "due": rounds.due(root, now, checks), "agent": {key: memory.get("agent", {}).get(key) for key in ("well", "tried", "says", "runs")},
            "sheet": memory.get("rounds", {}).get("sheet"), "so far": memory.get("so far"), "stop": memory.get("people", {}).get("stop"),
            "problems": problems + ([f"the website: {memory['website']}"] if memory.get("website") else [])}


# ------------------------------------------------------------------------------------------------ running it

@contextmanager
def only_one(root):
    """The desktop app and a terminal may both be open. Only one of them keeps the watch; the lock goes when its program ends."""
    try:
        file = common.locked(Path(root) / "watch" / "lock")
    except BlockingIOError:
        raise ValueError("The watch is already running for this folder, in another window or in the Station app.") from None
    try:
        yield
    finally:
        file.close()


AGAIN = "What the watch remembers was damaged, so it started again. The records are whole. Somebody may be told once more of what is still open."


def remembered(root):
    """What the last run knew (state.json). Damaged by a power cut, only this starts again: the records are safe."""
    try:
        memory = common.read(Path(root) / "watch" / "state.json", {}) or {}
        return memory if isinstance(memory, dict) else {"started again": f"state.json: {AGAIN}"}
    except (ValueError, OSError):
        return {"started again": f"state.json: {AGAIN}"}


def run(root, every=10, turns=None, say=print, io=None, stop=None):
    """Keep the watch until it is stopped. A turn that fails is written down, and the next one comes all the same."""
    root = Path(root)
    with only_one(root), incidents.watching(root):
        io, memory, failed = io or real(root), remembered(root), 0
        while turns is None or turns > 0:
            began = time.monotonic()
            try:
                now_ = tick(root, common.utcnow(), io, memory)
                failed = 0
                line = json.dumps([[one["title"], one["part"], one["step"]] for one in now_["incidents"]])
                if line != memory.get("shown"):
                    memory["shown"] = line
                    say(f"{common.clock(now_['at'])}  " + ("; ".join(f"{one['title']} ({one['step']})" for one in now_["incidents"]) or "nothing is open"))
            except Exception as problem:
                failed += 1
                say(f"{common.clock(common.utcnow())}  this turn failed: {words(problem)}")
                with contextlib.suppress(OSError):           # the disk may be what is wrong
                    common.append(root / "watch" / "failures.jsonl", {"at": stamp(common.utcnow()), "problem": words(problem)})
                if failed == 3 and not isinstance(problem, OSError):      # something it remembers may be what trips it every time
                    memory.clear()
                    memory["started again"] = f"state.json: {AGAIN}"
            turns = None if turns is None else turns - 1
            if turns != 0:
                wait = max(1.0, every - (time.monotonic() - began))
                if stop.wait(wait) if stop else time.sleep(wait):
                    break


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else ".")
