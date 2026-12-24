"""A whole night in a few seconds: a made-up robot, cameras and people, and the real watch looking after them.

    python3 practice.py scenarios/camera-moved.json          what would happen, minute by minute
    ./fullshift practice camera-moved                        the same, with this station's own people and hours

Nothing real is touched. No message leaves this computer, no robot is asked and nothing is written into the station's own
folder. Everything between "something happened" and "the right person was told, and it was proved over" is the code that
runs at night: only the clock and the world are pretend.

A scenario is a small file:
    {"title": "...", "start": "22:00", "hours": 3, "cameras": {"side": "fixed"}, "robot": true, "units": 60,
     "people": [...], "site": {...},
     "then": [{"at": "0:20", "camera side": "moved"}, {"at": "0:31", "sam": "fixed: tightened the mount", "camera side": "fine"}],
     "expect": [{"opened": "camera_moved", "by": "0:24"}, {"told": "sam", "by": "0:25"}, {"never told": "ana"}]}
"units" is the seconds one unit takes. Times in "then" and "expect" count from the start.
"""
import json
import shutil
import sys
import tempfile
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import common
import incidents
import kinds
import oncall
import people
import setups
import sources
import watch
from common import moment, spoken, stamp

EVERY = 30                                                    # seconds between two turns of the pretend night
SEES = {"moved": "camera_moved", "dark": "camera_dark", "blurred": "camera_blurred", "blocked": "camera_blocked", "missing": "camera_missing",
        "frozen": "camera_frozen", "swapped": "camera_swapped", "drifting": "camera_drifting"}
CANNOT = {"camera_dark": ("camera_moved", "camera_blurred", "camera_blocked", "camera_swapped", "camera_drifting"),
          "camera_missing": tuple(kind for kind in SEES.values() if kind != "camera_missing"),
          "camera_frozen": ("camera_moved", "camera_drifting"), "camera_blocked": ("camera_moved", "camera_drifting", "camera_swapped"),
          "camera_blurred": ("camera_drifting",), "camera_moved": ("camera_drifting",), "camera_swapped": ("camera_moved", "camera_drifting"),
          "camera_drifting": ()}
Space = namedtuple("Space", "total used free")


# Who is there when a scenario or the station itself does not say. Sam runs the robot and lives 25 minutes away, Ana is on the
# floor, Lee stands in for Sam, Kim has the keys and the fuse box, Ray looks after the orders.
SITE = {"hours": "22:00-06:00", "visits": "always", "travel_min": 25}
_all = ["look", "photo", "wipe", "plug", "clear", "reset", "move camera", "accept view", "release", "repair"]
PEOPLE = [dict(id=name, name=name.capitalize(), roles=[role], hours=hours, may=may, channels=[{"by": "ntfy"}, {"by": "email"}], drilled="2026-03-02T12:00:00+00:00")
          for name, role, hours, may in (("sam", "operator", "always", _all), ("ana", "floor", "22:00-06:00", ["look", "photo"]),
                                         ("lee", "backup", "always", _all), ("kim", "facility", "Mon-Fri 08:00-18:00", ["look", "plug"]),
                                         ("ray", "orders", "Mon-Fri 08:00-18:00", ["look"]))]


def ago(text):
    """"1:05" or "1:05:30" as a stretch of time from the start of the night."""
    parts = [int(part) for part in str(text).split(":")]
    return timedelta(hours=parts[0], minutes=parts[1], seconds=parts[2] if len(parts) > 2 else 0)


class World:
    """The pretend cell. `then` changes it; everything else follows from what it is at that moment."""

    def __init__(self, root, scenario, start):
        self.root, self.start, self.scenario = root, start, scenario
        self.cameras = {name: {"mount": mount, "state": "fine", "approved": stamp(start - timedelta(days=1))}
                        for name, mount in (scenario.get("cameras") or {}).items()}
        self.robot = "running" if scenario.get("robot", True) else None
        self.reason, self.goods, self.net, self.result, self.asleep = None, True, True, "delivered", None
        self.takes = scenario.get("units") or 0
        self.unit, self.number, self.said, self.units, self.sent, self.replies, self.agent, self.refused = None, 0, None, [], [], [], [], []
        self.clock_off = 0
        self.space, self.agent_says, self.agent_well, self.checked, self.next_kind, self.quiet = 200, None, True, True, "work", False

    # what a robot's own software would write
    def turn(self, now):
        if self.robot is None and not self.takes:
            return
        if self.robot and self.robot != "silent" and (self.said is None or self.said[0] != (self.robot, self.reason) or (now - self.said[1]).total_seconds() >= 30):
            self.write({"at": stamp(now), "event": "state", "state": self.robot, **({"reason": self.reason} if self.reason else {})})
            self.said = ((self.robot, self.reason), now)
        if self.robot != "silent":
            self.write({"at": stamp(now), "event": "alive"})
        works = self.takes and (self.robot in ("running", None))
        if works and self.unit and (now - self.unit[1]).total_seconds() >= self.takes and self.goods:
            self.write({"at": stamp(now), "event": "end", "attempt": self.unit[0], "claim": "done"})
            if self.checked:
                self.units.append({"id": self.unit[0], "attempt": self.unit[0], "kind": self.next_kind, "result": self.result, "ended": now, "answered": now,
                                   "person": False, "by_person": False, "job": "practice"})
                self.next_kind = "work"
            self.unit = None
        if works and self.unit is None and self.goods:
            self.number += 1
            self.unit = (f"u{self.number}", now)
            self.write({"at": stamp(now), "event": "start", "attempt": self.unit[0]})

    def write(self, line):
        if not self.quiet:                                   # the recorder may stop while the robot goes on
            common.append(self.root / "outbox" / "practice.jsonl", line)

    def listed(self):
        return [{"id": name, "view": name, "mount": one["mount"], "marks": 12 if one["mount"] != "moving" else 0, "approved": one["approved"]}
                for name, one in self.cameras.items()]

    def look(self, root, camera, now, robot=None):
        one = self.cameras[camera["id"]]
        shows = SEES.get(one["state"])
        out = []
        for kind in SEES.values():
            answer = kind == shows if kind not in CANNOT.get(shows, ()) else None
            if kind in ("camera_moved", "camera_drifting", "camera_swapped") and not camera["marks"]:
                answer = None
            out.append({"kind": kind, "part": camera["id"], "on": answer, "at": stamp(now), "last_good": one.get("good"), "evidence": [], "numbers": {},
                        "seen": f"{kinds.KINDS[kind]['title']}: {camera['id']}." if answer else f"Not so: {kind}." if answer is False else "Cannot tell."})
        if not shows:
            one["good"] = stamp(now)
        return {"camera": camera["id"], "at": stamp(now), "picture": None, "answer": one["state"], "shift": 0.0 if not shows else None, "signals": out}

    # what happens at a moment of the scenario
    def happen(self, step, now, engine):
        for key, value in step.items():
            if key == "at":
                continue
            if key.startswith("camera "):
                name = key[7:]
                self.cameras[name]["state"] = value
                if value == "approved":
                    self.cameras[name].update(state="fine", approved=stamp(now))
            elif key == "robot":
                self.robot, _, reason = value.partition(":")
                self.reason, self.said = reason or None, None
            elif key == "change":
                self.write({"at": stamp(now), "event": "change", "what": value[0], "to": value[1]})
            elif key == "help":
                self.write({"at": stamp(now), "event": "help", "on": value != "over", **({"where": value} if value != "over" else {})})
            elif key == "trouble":                           # somebody at the cell, or an agent, says so
                incidents.open_incident(self.root, value[0], now, value[1], who="person", by=value[2] if len(value) > 2 else "somebody at the cell")
            elif key in ("goods", "internet", "clock off", "result", "recorder", "checked", "next", "disk", "agent", "agent says", "takes", "asleep"):
                self.set(key, value, now)
            else:                                            # a person says or does something
                self.person(key, value, now)

    def set(self, key, value, now):
        if key == "goods":
            self.goods = bool(value)
        elif key == "internet":
            self.net = bool(value)
        elif key == "clock off":
            self.clock_off = value
        elif key == "result":
            self.result = value
        elif key == "recorder":
            self.quiet = not value
        elif key == "checked":
            self.checked = bool(value)
        elif key == "next":
            self.next_kind, self.result = value[0], value[1]
        elif key == "disk":
            self.space = value
        elif key == "agent":
            self.agent_well = bool(value)
        elif key == "agent says":
            self.agent_says = value
        elif key == "takes":
            self.takes = value
        elif key == "asleep":
            self.asleep = now + timedelta(minutes=value)

    def person(self, name, says, now):
        """"mine", "cannot", "fixed: what they did", "check: arm check", "cause: ...", "release", "false alarm: why"."""
        for says in says if isinstance(says, list) else [says]:
            word, _, rest = says.partition(":")
            waiting = [one for one in incidents.every(self.root, still_open=True) if one["level"] != "record"] or incidents.every(self.root, still_open=True)
            if not waiting:
                continue
            one = waiting[-1]
            if word in ("mine", "cannot"):                   # these come back over the phone, like a real answer
                self.replies.append({"person": name, "incident": one["id"], "word": word, "text": rest.strip(), "at": stamp(now)})
            elif word == "fixed":
                incidents.add(self.root, one["id"], "fixed", now, who="person", by=name, what=rest.strip() or "They say it is fixed.")
            elif word == "check":
                incidents.add(self.root, one["id"], "check", now, who="person", by=name, check=rest.strip(), passed=True)
            elif word == "cause":
                incidents.add(self.root, one["id"], "looked", now, who="person", by=name, cause=rest.strip(), why="They were there.", basis="seen directly")
            elif word == "release":
                try:
                    incidents.add(self.root, one["id"], "released", now, who="person", by=name, person=name)
                except ValueError as problem:                # too early: the scenario may be about exactly that
                    self.refused.append(str(problem))
            elif word == "false alarm":
                incidents.add(self.root, one["id"], "false alarm", now, who="person", by=name, person=name, why=rest.strip() or "nothing was wrong")

    def io(self, now):
        """What watch.real gives, from the pretend world."""
        def ask(root, one, evidence, facts, when, chosen):
            if not self.agent_well:
                raise ValueError("It is not signed in.")
            says = self.agent_says or {}
            return {"cause": says.get("cause", oncall.UNSURE), "why": says.get("why", ""), "evidence": ["F1"], "against": [], "sure": says.get("sure", "a guess"),
                    "next_look": "", "more_urgent": bool(says.get("more_urgent")), "message": "", "text_seen": []}

        def health(chosen):
            if not self.agent_well:
                raise ValueError("It is not signed in.")
            return "well"

        def later(key, work_, *args):
            try:
                self.agent.append((key, work_(*args), None))
            except Exception as problem:
                self.agent.append((key, None, str(problem)))
            return True

        def done():
            out, self.agent = self.agent, []
            return out

        def tell(root, incident, sends, book, site, when, memory, better=None):
            told, failed = [], []
            for one in sends:
                person = next((each for each in book["people"] if each["id"] == one["person"]), {"id": one["person"], "roles": ["floor"]})
                line = {"person": one["person"], "channel": one["channel"], "at": stamp(when), "kind": one["kind"], "loud": one["loud"]}
                if not self.net and one["person"] != people.HERE:
                    failed.append(dict(line, why="no internet"))
                    continue
                message = people.words(incident, person, one["kind"], site, when, (better or {}).get(one["person"]))
                self.sent.append(dict(one, at=when, title=message["title"], text=message["text"]))
                told.append(line)
            return told, failed

        def answers(root, memory, when):
            out, self.replies = self.replies, []
            return out
        return SimpleNamespace(cameras=self.listed, look=self.look, poll=sources.poll, signals=sources.signals, attempts=sources.attempts,
                               records=lambda since_: [one for one in self.units if one["ended"] >= since_], receipts=lambda: {}, review=lambda: None, share=lambda *_: None,
                               online=lambda: (self.net, self.clock_off if self.net else None), free=lambda: Space(500 * 10**9, 0, self.space * 10**9), later=later, done=done, ask=ask,
                               health=health, tell=tell, answers=answers, alive=lambda *_: None)


def play(scenario, root, every=EVERY, watch_folder=None):
    """Run one scenario. Returns {"world", "incidents", "sent", "now" (the last summary), "problems", "start", "end"}."""
    root = Path(root)
    hour, minute = map(int, scenario.get("start", "22:00").split(":"))
    start = datetime(2026, 3, 3, hour, minute).astimezone(timezone.utc)       # a Tuesday, no change of clocks near it
    end = start + timedelta(hours=scenario.get("hours", 3))
    (root / "watch").mkdir(parents=True, exist_ok=True)
    site, book, chosen = scenario.get("site"), scenario.get("people"), scenario.get("agent")
    for name, value in (("site.json", site), ("people.json", {"people": book} if isinstance(book, list) else book), ("agent.json", chosen)):
        if value is None and watch_folder and (Path(watch_folder) / name).is_file():
            shutil.copyfile(Path(watch_folder) / name, root / "watch" / name)
        elif value is not None or name != "agent.json":
            common.write(root / "watch" / name, value if value is not None else SITE if name == "site.json" else {"people": PEOPLE})
    if scenario.get("setup"):
        setups.change(root, start - timedelta(days=1), scenario["setup"], "practice")
    world, memory, steps, last, problems = World(root, scenario, start), {}, list(scenario.get("then", [])), None, []
    now = start
    while now <= end:
        while steps and start + ago(steps[0]["at"]) <= now:
            world.happen(steps.pop(0), start + ago(scenario["then"][len(scenario["then"]) - len(steps) - 1]["at"]), None)
        world.turn(now)
        if world.asleep and now < world.asleep:
            now += timedelta(seconds=every)
            continue
        last = watch.tick(root, now, world.io(now), memory)
        problems += [f"{spoken((now - start).total_seconds())}: {one}" for one in last["problems"]]
        now += timedelta(seconds=every)
    return {"world": world, "incidents": incidents.every(root), "sent": world.sent, "now": last, "problems": problems, "start": start, "end": end, "root": root}


def expect(scenario, night):
    """What did not come out as the scenario says it should: a list of sentences, empty when all is well."""
    start, wrong = night["start"], []
    into = lambda at: (moment(at) if isinstance(at, str) else at) - start
    events = [(one, event) for one in night["incidents"] for event in one["events"]]
    for want in scenario.get("expect", []):
        by, after = ago(want["by"]) if "by" in want else None, ago(want["after"]) if "after" in want else timedelta(0)
        fits = lambda at: after <= into(at) and (by is None or into(at) <= by)
        if "opened" in want:
            ok = any(one["kind"] == want["opened"] and fits(one["opened"]) and ("part" not in want or one["part"] == want["part"]) for one in night["incidents"])
        elif "only" in want:                                 # these kinds and no others
            ok = sorted({one["kind"] for one in night["incidents"] if not (one["why"] or "").startswith("part of ")}) == sorted(want["only"])
        elif "told" in want:
            ok = any(one["person"] == want["told"] and fits(one["at"]) and ("kind" not in want or one["kind"] == want["kind"]) for one in night["sent"])
        elif "never told" in want:
            ok = not any(one["person"] == want["never told"] and fits(one["at"]) for one in night["sent"])
        elif "at most" in want:
            ok = sum(one["person"] == want["to"] and fits(one["at"]) for one in night["sent"]) <= want["at most"]
        elif "event" in want:
            ok = any(event["event"] == want["event"] and fits(event["at"]) and ("kind" not in want or one["kind"] == want["kind"]) for one, event in events)
        elif "over" in want:
            ok = any(one["kind"] == want["over"] and one["closed"] and fits(one["closed"]) for one in night["incidents"])
        elif "still open" in want:
            ok = any(one["kind"] == want["still open"] and not one["closed"] for one in night["incidents"])
        elif "step" in want:
            ok = any(one["kind"] == want["kind"] and one["step"] == want["step"] for one in night["incidents"])
        elif "said" in want:
            ok = any(want["said"].lower() in (one["title"] + " " + one["text"]).lower() and fits(one["at"]) for one in night["sent"])
        elif "never said" in want:
            ok = not any(want["never said"].lower() in (one["title"] + " " + one["text"]).lower() for one in night["sent"])
        else:
            ok = False
        if not ok:
            wrong.append("not so: " + json.dumps(want, ensure_ascii=False))
    return wrong


def tell(night):
    """The night, minute by minute."""
    lines, start = [], night["start"]
    for one in night["incidents"]:
        for event in one["events"]:
            what = {"opened": f"noticed: {one['title']}" + (f", {one['part']}" if one["part"] else "") + f". {event.get('seen')}",
                    "seen again": f"seen again: {event.get('seen')}", "looked": f"likely cause, by {event.get('by')}: {event.get('cause')}",
                    "has it": f"{event.get('person')} has it", "cannot": f"{event.get('person')} cannot", "fixed": f"said to be fixed, by {event.get('by')}: {event.get('what')}",
                    "check": f"{'passed' if event.get('passed') else 'FAILED'}: {event.get('check')}. {event.get('says') or ''}",
                    "released": f"{event.get('person')} says work may count again", "closed": f"closed: {event.get('why')}", "reopened": f"it is back. {event.get('why')}",
                    "false alarm": f"{event.get('person')} says nothing was wrong: {event.get('why')}", "level": f"now {event.get('level')}: {event.get('why')}"}.get(event["event"])
            if what:
                lines.append((moment(event["at"]), 0, f"[{one['kind']}] {what}"))
    for one in night["sent"]:
        lines.append((one["at"], 1, f"    -> {one['person']} by {one['channel']} ({one['kind']}{', loud' if one.get('loud') else ''}): {one['title']} | {one['text']}".replace("\n", " / ")))
    return "\n".join(f"{common.clock(at)}  +{spoken((at - start).total_seconds())}  {text}" for at, _, text in sorted(lines, key=lambda line: line[:2]))


def main(words_):
    for name in words_:
        scenario = common.read(name)
        if scenario is None:
            sys.exit(f"There is no {name}.")
        with tempfile.TemporaryDirectory(prefix="fullshift-practice-") as root:
            night = play(scenario, root)
            print(f"\n{scenario.get('title', name)}\n{tell(night)}")
            for one in dict.fromkeys(night["problems"]):
                print("problem:", one)
            wrong = expect(scenario, night)
            print("\n".join(wrong) if wrong else f"As expected ({len(scenario.get('expect', []))} things checked).")


if __name__ == "__main__":
    main(sys.argv[1:])
