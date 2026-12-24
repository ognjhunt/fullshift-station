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
import json
import os
import queue
import re
import runpy
import shutil
import socket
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


# ------------------------------------------------------------------------------------------------ the outside world

def real(root, pairing=lambda: None):
    """Everything the watch reaches outside its own folder. `pairing` gives the website connection that the desktop app keeps, if any."""
    later = Later()
    return SimpleNamespace(
        beside=True, cameras=lambda: cameras.load(root), look=cameras.look, poll=sources.poll, signals=sources.signals, attempts=sources.attempts,
        records=lambda since_: records(root, since_), receipts=lambda: receipts(root), review=lambda: review(root), online=lambda: online(root), free=lambda: shutil.disk_usage(root),
        later=later.start, done=later.done, ask=oncall.look_into, health=oncall.health, tell=people.tell, answers=people.answers, alive=people.alive,
        ready=ready, stills=judging.stills, judge=oncall.judge, save=save, share=lambda root, now: share.send_watch(root, now, pairing()))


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
    return SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("fullshift")), init_globals={"STATION_DATA_ROOT": Path(root)}))


def ready(root):
    """The job in words, once this station is ready for work: set up, arm check, rehearsal, and a bad case that was caught."""
    station = older(root)
    look = station.latest_station()
    job = (look or {}).get("job")
    return job if job and all(value == "done" for value in station.steps(look).values()) else None


def save(root, answer):
    """Save one unit's answer the way an agent does. Its words belong on the page, not in the watch's window."""
    try:
        with contextlib.redirect_stdout(StringIO()):
            older(root).record(answer)
    except SystemExit as refusal:
        raise ValueError(str(refusal)) from None


def records(root, since_):
    """The answers that stand, from the station's own records: [{"attempt","result","ended","answered","by_person","person","kind"}]."""
    station = older(root)
    saved, counted = station.everything(f"{since_:%Y%m%dT%H%M%SZ}")
    out = []
    for one in saved:
        ended = station.instant(one)
        if one["id"] in counted and ended:
            facts = one.get("facts") or {}
            out.append({"id": one["id"], "attempt": one.get("attempt"), "kind": station.kind_of(one), "result": station.outcome(one),
                        "ended": moment(ended), "answered": moment(one["recorded_utc"]), "person": bool(one.get("decision")),
                        "by_person": facts.get("finished_by") == "person", "job": (one.get("job") or {}).get("id")})
    return out


def receipts(root):
    """What the site itself says about each attempt: {attempt: "accepted" or "rejected"}. Empty when there is no such file."""
    path = Path(root) / "orders.csv"
    if not path.is_file():
        return {}
    import monitor
    return {row["attempt"]: row["status"] for row in monitor.rows(path, "day order status attempt")
            if row["attempt"] and row["status"] in ("accepted", "rejected")}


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
        try:
            with socket.create_connection((host, port), timeout=5):
                return True, None
        except OSError:
            continue
    return False, None


# ------------------------------------------------------------------------------------------------ one turn

def tick(root, now, io, memory):
    """One turn. `memory` is a dict that is saved between turns. Returns what the page and the desktop app show (watch/now.json)."""
    root, incidents.in_the_watch = Path(root), True
    incidents.catch_up()
    _set_back(memory, now)
    site, problems = rounds.site_of(root, memory)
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
    shows = proof.able(listed, bool(feeds.get("voices") or robot), has_work)
    touched = guard(problems, "the signs", lambda: signs.settle(root, loudest(found), now, memory, watching=watching, shows=shows, fixed_cameras=fixed_cameras), [])
    touched = [*early, *(touched or [])]

    # proof
    view = dict(seen, **{"approved": {one["id"]: one.get("approved") for one in listed}, "fixed cameras": fixed_cameras,
                         "robot well since": memory["robot well"], "started": [one["started"] for one in attempts.values() if one.get("started")],
                         "units": units, "setup": (setups.every(root) or [None])[-1], "agent well at": memory.get("agent", {}).get("well")})
    memory.setdefault("signs", {})
    for one in incidents.every(root, still_open=True):
        clear = [each.get("clear") for each in memory["signs"].values() if each.get("incident") == one["id"]]
        for check, passed, says in proof.look_for(one, dict(view, clear=clear), now):
            after = guard(problems, "a proof", lambda: incidents.add(root, one["id"], "check", now, check=check, passed=passed, says=says))
            if not passed or not after or after["step"] == incidents.CLOSED:
                break

    # the rounds and the sheet
    guard(problems, "the rounds", lambda: do_rounds(root, now, site, shift, memory, dict(seen), listed, bool(feeds.get("voices") or robot), units, io, attempts, problems))

    # the shift so far, for the page and the website
    if shift["state"] != "on" or now <= shift["start"]:
        memory["so far"] = None
    elif long_ago((memory.get("so far") or {}).get("at"), now) >= 60:
        facts = guard(problems, "the shift so far", lambda: facts_of(root, now, shift, site, memory, io, attempts))
        memory["so far"] = {"at": stamp(now), "shift": stamp(shift["start"]), "facts": facts} if facts else None

    # the agent, then people
    reading = guard(problems, "the agent", lambda: ask_agent(root, now, io, memory, listed, touched, problems), {})
    guard(problems, "checking units", lambda: judging.turn(root, now, io, memory, attempts, listed, common.read(root / "watch" / "agent.json") and oncall.settings(root), on,
                                                           [one["attempt"] for one in units if one["id"]]))
    guard(problems, "calling people", lambda: call_people(root, now, io, memory, site, shift, reading, problems))

    memory["last"] = stamp(now)
    memory["problems"] = problems[-20:]
    out = summary(root, now, shift, seen, listed, memory, problems)
    guard(problems, "what the page shows", lambda: common.write(root / "watch" / "now.json", out))
    guard(problems, "the memory of the watch", lambda: common.write(root / "watch" / "state.json", memory, indent=None))
    # It tells the website what was just written, when somebody agreed to that.
    guard(problems, "the website", lambda: io.later("website", io.share, root, now))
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


def _set_back(memory, now):
    """This computer's clock was set back. What the watch remembers from the hour that comes again would keep it waiting: it counts as now."""
    last = memory.get("last")
    if not last or moment(last) <= now + timedelta(seconds=5):
        return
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
    return {"at": look["at"], "answer": look.get("answer"), "shift": look.get("shift"), "picture": look.get("picture"),
            "says": next((one["seen"] for one in look["signals"] if one["on"]), None) or next((one["seen"] for one in look["signals"] if one["on"] is None), None),
            "on": [one["kind"] for one in look["signals"] if one["on"]], "off": [one["kind"] for one in look["signals"] if one["on"] is False]}


# ------------------------------------------------------------------------------------------------ units

def units_since(root, begin, now, io, attempts):
    """Every unit since a moment, once each, oldest first: what Station answered, what the site said, and what nobody answered.

    The site's own receipt is the last word on a unit. A person's word comes next, then the agent's answer. An attempt that
    ended and that nobody checked is there too, unsettled: leaving it out would make the shift look better than it is known to be.
    """
    receipts_, out, known = io.receipts(), [], set()
    stretches = incidents.held(root)
    for one in io.records(begin - timedelta(hours=1)):
        began = attempts.get(one["attempt"]) or {}
        receipt = receipts_.get(one["attempt"])
        result = {"accepted": "delivered", "rejected": "not delivered"}.get(receipt, one["result"])
        settled = bool(receipt) or one["person"]
        known.add(one["attempt"])
        if one["ended"] >= begin:
            out.append(dict(one, result=result, started=moment(began["started"]) if began.get("started") else None,
                            held=incidents.is_held(stretches, one["ended"], one["answered"], settled) if one["kind"] == "work" else None))
    for name, one in attempts.items():
        if one.get("ended") and name not in known and begin <= moment(one["ended"]) <= now:
            receipt = receipts_.get(name)
            out.append({"id": None, "attempt": name, "kind": "work", "result": {"accepted": "delivered", "rejected": "not delivered"}.get(receipt),
                        "started": moment(one["started"]) if one.get("started") else None, "ended": moment(one["ended"]), "by_person": False,
                        "person": False, "held": None if receipt else incidents.is_held(stretches, moment(one["ended"]))})
    return sorted(out, key=lambda one: one["ended"])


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

def do_rounds(root, now, site, shift, memory, seen, listed, robot_there, units, io, attempts, problems):
    done = memory.setdefault("rounds", {})
    if shift["state"] == "before" and done.get("ready") != stamp(shift["start"]) and shift["start"] - now <= timedelta(minutes=site.get("ready_min", rounds.READY)) - timedelta(minutes=3):
        # Three minutes in, so that every camera has been looked at more than once.
        who = guard(problems, "the list of people", lambda: people.reachable(people.load(root), shift["start"]),
                    {"ok": False, "say": "The list of people could not be read."})
        rounds.write(root, now, "before the shift", shift, rounds.before_shift(
            root, seen, now, listed, robot_there, (rounds.PASSED if who["ok"] else rounds.FAILED, who["say"] or "Somebody can be reached all through the shift.")))
        done["ready"] = stamp(shift["start"])
    if shift["state"] == "on":
        if done.get("shift") != stamp(shift["start"]):
            done.update(shift=stamp(shift["start"]), end=stamp(shift["end"]), hour=stamp(shift["start"]), sheet=None)
            done["owed"] = ([one for one in done.get("owed", []) if one["shift"] != done["shift"]] + [{"shift": done["shift"], "end": done["end"]}])[-14:]
        if (since(done["hour"], now) or 0) >= 3600:
            rounds.write(root, now, "hourly", shift, rounds.look_round(seen, now, listed, robot_there))
            done["hour"] = stamp(moment(done["hour"]) + timedelta(hours=int(since(done["hour"], now) // 3600)))
    # Every shift that was watched gets its sheet, also when the next one follows at once or this computer was off when it ended.
    for one in [one for one in done.get("owed", []) if now >= moment(one["end"]) + timedelta(minutes=rounds.AFTER) and long_ago(one.get("tried"), now) >= 60]:
        one["tried"] = stamp(now)
        over = {"start": moment(one["shift"]), "end": moment(one["end"]), "state": "over"}
        path = guard(problems, "the shift sheet", lambda: write_sheet(root, now, over, site, memory, io, attempts)[1])
        if path:
            done["owed"].remove(one)
            done["sheet"] = path.relative_to(root).as_posix()


def facts_of(root, now, shift, site, memory, io, attempts):
    start, end = shift["start"], min(shift["end"], now)
    units = [one for one in units_since(root, start, now, io, attempts) if one["kind"] == "work" and start <= one["ended"] < shift["end"]]
    events = work.logged(root, start, end)
    help_known = bool(site.get("help_recorded")) or any(one.get("event") == "help" for one in events) or any(
        one.get("shift") == stamp(start) for one in common.lines(Path(root) / "watch" / "help.jsonl"))
    events += [dict(one, event="help") for one in common.lines(Path(root) / "watch" / "help.jsonl") if one.get("on") is not None]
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

def ask_agent(root, now, io, memory, listed, touched, problems):
    """Start the agent on what is new, and take in what it has finished. Returns the incidents whose message may still wait for it."""
    kept = memory.setdefault("agent", {})
    chosen = guard(problems, "watch/agent.json", lambda: oncall.settings(root))
    for key, answer, problem in guard(problems, "what ran beside the watch", io.done, []):
        what, _, name = key.partition(" ")
        if what == "website":
            memory["website"] = problem
        elif what == "health":
            kept.update(tried=stamp(now), says=problem or answer)
            if not problem:
                kept["well"] = stamp(now)
        elif what in ("still", "unit"):
            wrong = guard(problems, f"the answer for {name}", lambda: judging.take_in(root, memory, what, name, answer, problem, io.save, (chosen or {}).get("agent") or "agent"))
            if wrong:
                problems.append(f"the agent, on {name}: {wrong}")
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
        ready = for_people(one, site, book, now)
        state = (kept.get("incidents") or {}).get(one["id"])
        if state:                                            # "I cannot", said at the station itself, counts like one sent from a phone
            for answer in one["answers"][state.get("read", 0):]:
                if answer["word"] == "cannot" and answer["person"] not in state["cannot"]:
                    state["cannot"].append(answer["person"])
            state["read"] = len(one["answers"])
        sends = guard(problems, "who to tell", lambda: people.plan(ready, book, now, kept), [])
        if sends:
            better = {send["person"]: one["cause"]["message"] for send in sends} if (one["cause"] or {}).get("message") else None
            told, failed = guard(problems, "a message", lambda: io.tell(root, ready, sends, book, site, now, kept, better), ([], []))
            for line in told:
                incidents.add(root, one["id"], "told", now, person=line["person"], channel=line["channel"], kind=line["kind"])
            problems += [f"{line['person']} by {line['channel']}: {line['why']}" for line in failed]
    if only is None:
        guard(problems, "the switch outside", lambda: io.alive(root, kept, now))


def until_(root, site, now):
    """When the planned stop that is on right now ends."""
    return max(until for first, until in rounds.planned(root, site, now - timedelta(seconds=1), now + timedelta(days=1)) if first <= now)


def for_people(one, site, book, now):
    """An incident as people.plan reads it. Trouble that is proved over and only waits for a word is no longer urgent."""
    kind = kinds.KINDS[one["kind"]]
    # Over when it was noticed, and still news: that unit is on its way out. The alarm of this computer reached nobody for sure.
    unheard = one["kind"] in kinds.OVER_ALREADY and all(told["person"] == people.HERE for told in one["told"])
    level = "today" if one["level"] == "now" and one["step"] in ("checking", "waiting for release") and not unheard else one["level"]
    return dict(one, level=level, needs_role=kind["first"], help_only_from=incidents.first_help(one, site, (book or {}).get("people"), now),
                matters_by=None)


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
    path = Path(root) / "watch" / "lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    file = path.open("a+")
    try:
        if os.name == "nt":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        file.close()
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
    with only_one(root):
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
