"""Who hears that the robot stopped, and what its page says then. No AI has a part in this, and nothing here moves an arm.

Fullshift's Office hears within a second why the arms stopped, and again until it says that it heard. It also hears how
hot the motors are, when somebody presses the red button, and goodbye before the program ends. What it does with that is
its own matter. The arms never wait for it, and the words of the red button stand on the page without it.
"""

import contextlib
import math
import re
import secrets
import threading
import time

from . import brains, stops
from .files import Trouble, read_json, write_json
from .past import Past

ALARM, OPEN = "alarm.json", ".stops.json"  # the red button, and the stops that are not over or that nobody has heard of
NAME = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")
HERE = ("stop", "ended", "enough", "guard", "held")  # why a batch ended when somebody stands there, or when the arms tell it themselves
SOON = 3  # seconds between two check-ins while something is open
AGAIN = (2, 4, 8)  # and while nobody has heard of it
REFUSED = 300  # seconds that the reason of a refused Start is told. After that nobody stands there any more, and it may no longer be so
LATER = 600  # until an Office that did not know these words is tried with them again. It may be a newer one by then
WARM, HOT, LIMIT = 65, 70, 75  # degrees Celsius. Nobody has measured what these motors do above the last one


class Bell:
    def __init__(self, robot):
        self.robot, self.lock, self.disk, self.news = robot, threading.RLock(), threading.Lock(), threading.Event()
        self.old = False  # since when the Office does not know what is new here. It is told only what it knows
        kept = read_json(robot.home / OPEN)
        self.stops = [one for one in (kept if isinstance(kept, list) else []) if _sound(one)]
        self.heard, self.seen, self.phase, self.last = {}, None, robot.phase, None
        self.refused = None, 0  # why the last Start was, and since when that is told
        alarm = read_json(robot.home / ALARM)  # "told" is whether the Office knows of it as it is now
        here = isinstance(alarm, dict) and re.fullmatch("[0-9a-f]{16}", str(alarm.get("id"))) and alarm.get("kind") in ("hurt", "smoke") and "at" in alarm
        self.alarm = alarm if here and not ("over" in alarm and alarm.get("told")) else None
        self.call, self.lost, self.heats = {}, "", {}
        self.past = Past(robot)  # what the cameras saw before it, for the Office

    # ------------------------------------------------------------ what happened

    def look(self):
        """See for itself what is new, many times a second, so that nothing else in the program has to say it."""
        pair, phase = self.robot.pair, self.robot.phase
        with self.lock:
            fresh, self.phase = phase != self.phase, phase
            cause = pair and pair.cause
            if cause and cause is not self.seen and phase != "ready":
                self._stopped(pair, cause)
                self.seen, fresh = cause, True
            for one in self.stops:
                if "over" not in one and (phase == "ready" and one["code"] not in ("ai-lost", "waits") or one["code"] == "waits" and self._came()):
                    one["over"], fresh = round(time.time(), 1), True
        if fresh:
            self.news.set()
            self._keep()

    def _stopped(self, pair, cause):
        """One stop, as facts. It has the number of its try, and on the way back the number of that way too."""
        name = str(pair.attempt)
        if NAME.fullmatch(name):
            self.last = name, pair.returns
        else:
            tried, before = self.last or (self.robot._name(), 0)
            name = f"{tried}-b{min(pair.returns - before, 999)}"
        self.call, self.heats = {}, {}
        one = dict(id=name, at=round(cause["at"], 1), code=cause["code"], resting=pair.resting(), holds=self._holds(pair))
        known = ("arm", "joint") + (("camera",) if re.fullmatch("[a-z][a-z0-9]{0,15}", cause.get("camera", "")) else ())  # a site may give it any name
        self.stops.append({**one, **{key: cause[key] for key in known if key in cause}})
        self.past.stopped(self.stops[-1])

    def _holds(self, pair):
        """The hands that something keeps from closing as far as they were told to."""
        size, wide = len(pair.home) // 2, self.robot.reach.opening * 1000
        with contextlib.suppress(Exception):  # an arm that does not answer cannot tell
            pose = pair.measured()
            return [side for side, k in zip(("left", "right")[: 1 if self.robot.reach.one else 2], (size - 1, 2 * size - 1))
                    if pose[k] - pair.target[k] > 2 / wide]
        return []

    def tried(self, name, result):
        """A try is over. One that ended because of its AI is told like a stop, and is over with the next that does not."""
        lost = result.get("ended") == "failed" and "too hot" not in str(result.get("why"))
        with self.lock:
            if lost and self.robot.phase == "ready":
                self.lost = str(result.get("why") or "")
                self.stops.append(dict(id=name, at=round(time.time(), 1), code="ai-lost", resting=True, holds=[]))
            for one in self.stops if not lost else ():
                if one["code"] == "ai-lost":
                    one.setdefault("over", round(time.time(), 1))
        self.news.set()
        self._keep()

    def batch(self, event):
        """A row of rounds ended before its time (`station.batch`). The arms rest and nothing holds, but somebody has to come."""
        if event["what"] in ("stopped", "asks") and event["why"] not in HERE:
            code, fault = ("ai-lost" if event["why"] in ("lost", "unchecked") else "waits"), self.robot.pair and self.robot.pair.cause
            if event["why"] == "trouble" and self.robot.desk.calls(self.robot.batch.row["rounds"][-1]["id"]):  # nobody is called twice for one thing
                fault = True
            with self.lock:
                self.lost = event["say"] if code == "ai-lost" else self.lost
                if not fault:
                    self.stops.append(dict(id=self.robot._name(), at=round(event["at"], 1), code=code, resting=True, holds=[]))
        self.news.set()
        self._keep()

    def _came(self):
        """Whether somebody has pressed at the robot since a batch waits for that."""
        row = self.robot.batch.row or {}
        return self.phase not in ("ready", "held", "hands") or row.get("state") not in ("stopped", "asks") or row.get("why") == "answered"

    def warm(self, heat, now):
        """Arms that stand stretched out get hotter. 65 and 70 degrees are told at once, whatever else is told."""
        for mark in (WARM, HOT):
            if heat >= mark and mark not in self.heats:
                self.heats[mark] = now, heat
                self.news.set()
        self.heats["now"] = heat

    def _pace(self):
        """Minutes until 75 degrees if it goes on as from 65 to 70, or None when that is not known."""
        if not {WARM, HOT} <= set(self.heats) or self.heats["now"] >= LIMIT:
            return None
        (since, low), (until, high) = self.heats[WARM], self.heats[HOT]
        return max(math.ceil((LIMIT - self.heats["now"]) * (until - since) / (high - low) / 60), 1) if high > low else None

    # ------------------------------------------------------------ the red button

    def press(self, kind):
        """Somebody is hurt, or there is smoke. The arms stop as with Stop, and nothing starts until it is over."""
        if kind not in ("hurt", "smoke"):
            raise Trouble("Say whether somebody is hurt or there is smoke or fire.")
        with self.lock:
            if not self._danger():
                self.alarm = dict(id=secrets.token_hex(8), at=round(time.time(), 1))
            self.alarm.update(kind=kind, told=False)
        self.news.set()
        try:
            self.robot.stop()
        finally:
            self._keep()

    def calm(self, name, over):
        """Somebody at the robot says that it is over. Who it was stays here."""
        name = " ".join(str(name or "").split())[:80]
        if not name or over is not True:
            raise Trouble("Write your name, and tick that the emergency is over.")
        with self.lock:
            if self._danger():
                self.alarm.update(over=round(time.time(), 1), by=name, told=False)
                self.robot.refused = None  # because of this
        self.news.set()
        self._keep()

    def _danger(self):
        return bool(self.alarm) and "over" not in self.alarm

    def check(self):
        """Nothing moves while there is an emergency."""
        if self._danger():
            raise Trouble("There is an emergency. First somebody has to say that it is over.")

    def _keep(self):
        """On disk, so that a new start of the program does not forget it.

        Never while `lock` is held: a slow disk must not keep somebody waiting who presses Stop or the red button.
        """
        with self.disk, contextlib.suppress(OSError, ValueError):  # a full disk is no reason not to tell anybody
            with self.lock:
                self.stops = self.stops[-50:]  # of a robot that nobody listens to
                now = self.robot.now if self.phase == "running" else None
                if now and all(one["id"] != now["id"] for one in self.stops):  # if the computer dies in this job, its next start finds this
                    now = [dict(id=now["id"], at=round(now["at"], 1), code="ended", resting=False, holds=[])]
                else:
                    now = []
                rows, alarm = [dict(one) for one in self.stops] + now, dict(self.alarm or {})
            write_json(self.robot.home / OPEN, rows, private=True)
            if alarm:
                write_json(self.robot.home / ALARM, alarm, private=True)

    # ------------------------------------------------------------ the Office

    def _heat(self):
        try:
            return self.robot._heat()
        except Exception:  # an arm that does not answer. That is told all the same
            return 0

    def _owed(self):
        """The newest stop that the Office has not heard of as it is now.

        For the Office a stop takes the place of the one before. So an older one waits until the newest is over.
        """
        with self.lock:
            for one in reversed(self.stops):
                if self.heard.get(one["id"]) != ("over" in one):
                    return dict(one)
                if "over" not in one:
                    return None

    def _owes(self):
        return bool(self._owed() or self.alarm and not self.alarm.get("told") or self.robot.desk and self.robot.desk.unsent())

    def _open(self):
        with self.lock:
            return [one["code"] for one in self.stops if "over" not in one] + ([self.alarm["kind"]] if self._danger() else [])

    def _refused(self):
        """Why the last Start was refused, for some minutes."""
        robot, now = self.robot, time.monotonic()
        if robot.refused != self.refused[0]:
            self.refused = robot.refused, now
        elif robot.refused and now - self.refused[1] > REFUSED:
            robot.refused, self.refused = None, (None, now)
        return robot.refused

    def more(self):
        """What a check-in says besides the phase and the tries."""
        robot, pair, stop, heat, refused = self.robot, self.robot.pair, self._owed(), self._heat(), self._refused()
        waits = robot.batch.row["say"] if "waits" in self._open() and robot.batch.row else None
        why = self.lost if stop and stop["code"] == "ai-lost" and "over" not in stop else robot.trouble or pair and pair.fault or waits or refused
        rests = bool(pair) and robot.phase != "hands" and pair.resting()
        needs = stops.needs(*self._open(), *(["hot"] if heat >= HOT and not rests else ["warm"] if heat >= WARM and not rests else []))
        needs = "site" if needs == "nobody" and refused and why == refused else needs  # whoever pressed Start still stands there
        said = dict(why=str(why)[:300] if why else None, needs=needs, stop=stop, resting=rests, heat=round(heat, 1) if 0 < heat <= 200 else None,
                    alarm=self.alarm and {key: self.alarm[key] for key in ("id", "at", "kind", "over") if key in self.alarm},
                    practice=True if robot.practice else None)
        return {key: value for key, value in said.items() if value is not None}

    def tell(self, phase=None):
        """One check-in. Whether the Office has now heard of everything."""
        more, events = {}, {}
        with self.lock:
            cause = self.seen
        if self.old and time.monotonic() - self.old > LATER:
            self.old = False
        if not self.old:
            try:
                more = self.more()
                events = self.robot.desk.more() if self.robot.desk else {}  # what went wrong by the rules of the site (`station.rules`), after the stop: it never costs its words
            except Exception as problem:  # the robot hears which AI to use, whatever goes wrong here
                print(f"What happened could not be told ({type(problem).__name__}).", flush=True)
        reply = brains.ask_office(self.robot.home, phase or self.robot.phase, self.robot.tries(), more, self.robot.batch.report(), events)
        if not reply:
            return False
        if events or self.robot.desk and reply.get("seen"):  # somebody away from here has seen it, also when there is nothing new to tell of it
            try:
                self.robot.desk.heard(events, reply)
            except Exception as problem:  # what the Office says to a stop counts all the same
                print(f"What the Office says of the rules could not be kept ({type(problem).__name__}).", flush=True)
        if reply.get("old"):
            self.old = time.monotonic()
            print("This Office does not know yet what a robot can tell of a stop. It hears the rest.", flush=True)
        if self.old:
            return True
        stop, alarm, call = more.get("stop"), more.get("alarm"), reply.get("call")
        self.past.asked(reply)
        keep = done = None
        with self.lock:
            if stop and reply.get("heard") == stop["id"]:
                self.heard[stop["id"]] = "over" in stop
                self.stops, keep = [one for one in self.stops if not (self.heard.get(one["id"]) and "over" in one)], True
            if alarm and self.alarm and all(self.alarm.get(key) == alarm.get(key) for key in ("id", "kind", "over")):
                self.alarm["told"], keep = True, True
                done = None if self._danger() else self.alarm
            # A reply already in flight when a different stop occurred cannot
            # establish that help was called for the new stop.
            if cause is self.seen:
                self.call = {key: call[key] for key in ("called", "taken") if type(call.get(key)) in (int, float)} if isinstance(call, dict) else {}
        if keep:
            self._keep()
        with self.lock:
            if done and self.alarm is done:  # it stands on the disk as over and told, and nobody has pressed again
                self.alarm = None
        return not self._owes()

    def listen(self, every):
        """Check in from time to time, and at once when something happened. Nothing that comes back moves an arm."""
        over = self.robot.over

        def watch():
            felt, wrong = 0, None
            while not over.wait(0.1):
                try:
                    self.look()
                    if time.monotonic() - felt >= 2 and self.robot.phase == "held" and not self.robot.pair.resting():
                        felt, heat = time.monotonic(), self._heat()
                        if heat:
                            self.warm(heat, felt)
                except Exception as problem:  # said once, and tried again
                    if repr(problem) != wrong:
                        wrong = repr(problem)
                        print(f"What happens could not be watched ({type(problem).__name__}).", flush=True)

        def office():
            wait, failed = every, 0
            while not over.is_set():
                self.news.wait(wait)
                if over.is_set():
                    return
                if self.news.is_set():
                    failed = 0
                self.news.clear()
                before = self._owed()
                try:
                    done = self.tell()
                except Exception as problem:  # the arms never depend on the Office
                    done = False
                    print(f"The Office check-in failed ({type(problem).__name__}).", flush=True)
                if done or self.old or not self._owes():
                    wait, failed = min(SOON, every) if set(self._open()) - {"ai-lost", "waits"} and not self.old else every, 0
                elif self._owed() != before:  # this one was heard, and there is one more
                    wait, failed = 0, 0
                else:
                    wait, failed = min(AGAIN[failed], every) if failed < len(AGAIN) else every, failed + 1
        self.past.run()
        row = self.robot.batch.row
        if row and row["why"] == "program" and not self.stops:  # it ended in the middle of a batch, and nobody was there to be told
            self.batch(dict(what=row["state"], why=row["why"], say=row["say"], at=time.time()))
        self.news.set()  # the first one at once: something may be open from before, and the page needs the numbers to call
        for name, loop in (("news", watch), ("office", office)):
            threading.Thread(target=loop, name=name, daemon=True).start()

    def bye(self):
        """The last word, so that nobody takes what follows for a silence. Without the internet it ends after three seconds."""
        with contextlib.suppress(Exception):
            self.look()
        if not self.old:
            def last():
                with contextlib.suppress(Exception):
                    self.tell("closed")
            one = threading.Thread(target=last, name="goodbye", daemon=True)
            one.start()
            one.join(3)

    # ------------------------------------------------------------ the page

    def shown(self):
        """What the page needs for the red button and for a hold."""
        robot, people, cell, fallen = self.robot, brains.people(self.robot.home), self.robot.cell or {}, self.robot.fallen()
        with self.lock:
            hot = robot.phase == "held" and self.heats.get("now", 0) >= WARM
            # The pair can be held before the watcher has recorded its cause.
            pair = robot.pair
            call = self.call if not pair or pair.cause is self.seen else {}
            return dict(
                alarm={**{key: self.alarm.get(key) for key in ("at", "kind", "told")}, "called": bool(self.alarm.get("told") and call.get("called"))}
                if self._danger() else None,
                help={**people, "emergency": str(cell.get("emergency") or people.get("emergency") or "911")},
                bell={**call, **(dict(heat=int(self.heats["now"]), minutes=self._pace()) if hot else {})} if robot.phase in ("held", "hands") else {},
                fallen=fallen, byhand=bool(robot.practice) or fallen or cell.get("hands") == "tried")


class Nobody:
    """For an arm on somebody's own desk: that person stands beside it, and no Office hears of it."""

    def shown(self):
        return {}


def _sound(one):
    """Whether this is a stop as `Bell` writes it. A file that somebody changed must not make the Office refuse a check-in."""
    return (isinstance(one, dict) and re.fullmatch(NAME.pattern + r"(-b\d{1,3})?", str(one.get("id"))) and one.get("code") in stops.STOPS
            and all(type(one.get(key, 1)) in (int, float) for key in ("at", "over")) and set(one) <= {"id", "at", "code", "arm", "joint", "camera", "resting", "holds", "over"} and {"at", "resting", "holds"} <= set(one))
