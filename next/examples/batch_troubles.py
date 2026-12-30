"""Whole batches on the simulated table, with a real AI that works, a real checker, and trouble in the middle.

    python -B -m examples.batch_troubles FOLDER --url https://.../v1 --model NAME --checker gemini-decision-2 --things 8 --seed 1 --trouble dark

Without `--url` a script works that knows where everything lies, and without `--checker` what the simulation knows stands in for the checker.
Nothing goes over the internet then, and it costs nothing.

A batch of the ordinary program (`station.batch`), with a table that can be troubled. After a stop somebody comes, does what the page says, and
presses go on. Every round is compared with what really lies where, which only the simulation knows. One line of JSON at the end.
The three tries that a person has to mark right first are made up here. Nothing in it says how well this goes on real arms.

Permits, checks and pauses live by the clock of the simulation, and only the AIs by the one on the wall. So a busy computer makes all of it
slower, and never untrue. `seconds` are those of the simulation, with the time that the AIs took on top.
"""

import argparse
import json
import math
import os
import pickle
import random
import sys
import threading
import time
from pathlib import Path

from station import agent, batch, brains, check, pair, robot
from station.arms import ARMS
from station.decide import NoAnswer
from station.files import write_json
from station.practice import Arm, Cell
from station.yam import Gap, Reach

AWAY = (3.0, 3.0, -0.7)  # on the floor, where no camera looks
PRICE = [1.5, 7.5]


class Clock:
    """In place of the module `time`: seconds of the simulation."""

    def __init__(self, cell):
        self.cell, self.thought = cell, 0.0

    def monotonic(self):
        return 1000 + self.cell.data.time

    def sleep(self, seconds):
        until = self.monotonic() + seconds
        while self.monotonic() < until:
            time.sleep(0.002)

    def __getattr__(self, name):
        return getattr(time, name)


class Steady(pair.Pair):
    """Its loop runs exactly every hundredth of a simulated second, as on a computer that has nothing else to do."""

    def __init__(self, *arms, **more):
        super().__init__(*arms, **more, clock=arms[0].cell.clock.monotonic)

    def run(self):
        self.arms[0].cell.beats.append(self.beat)
        return self

    def close(self):
        beats = self.arms[0].cell.beats
        beats[:] = [beat for beat in beats if beat != self.beat]
        super().close()


class Warm(Arm):
    """One that can get warm, and cools down by two degrees a second, where a real one takes minutes."""

    def heat(self):
        return max(self.cell.warm[0] - 2 * (self.cell.data.time - self.cell.warm[1]), 35)


class Table(Cell):
    """The practice cell, with a person's arm, a roll of tape and one more block that wait outside."""

    def __init__(self, gap, things, **more):
        super().__init__(gap, dict(things, **{"spare block": dict(kind="block", colour="red", at=AWAY[:2])}), **more)
        self.arms, self.warm, self.light, self.pushed = (Warm(self, 0), Warm(self, 1)), (35, 0), 1.0, None
        self.clock, self.beats = Clock(self), []
        self.put("spare block", AWAY)
        eye = self.model.camera("above")
        self.stood = eye.pos.copy(), eye.quat.copy()

    def _spec(self, gap, things):
        spec, g = super()._spec(gap, things), self.mujoco.mjtGeom
        skin, tape = [0.86, 0.65, 0.53, 1], [0.35, 0.22, 0.1, 1]
        person = spec.worldbody.add_body(name="person", mocap=True, pos=AWAY)
        for kind, size, pos, colour in ((g.mjGEOM_CAPSULE, [0.036, 0.16, 0], [0.24, 0, 0], [0.15, 0.2, 0.42, 1]), (g.mjGEOM_ELLIPSOID, [0.05, 0.042, 0.018], [0.02, 0, 0], skin),
                                        *((g.mjGEOM_CAPSULE, [0.009, 0.03, 0], [-0.055, y, 0], skin) for y in (-0.03, -0.01, 0.01, 0.03))):
            person.add_geom(type=kind, size=size, pos=pos, rgba=colour, contype=0, conaffinity=0, quat=[0.7071, 0, 0.7071, 0] if kind == g.mjGEOM_CAPSULE else [1, 0, 0, 0])
        roll = spec.worldbody.add_body(name="tape", mocap=True, pos=AWAY)
        for n in range(12):  # a ring
            a = n * math.pi / 6
            roll.add_geom(type=g.mjGEOM_BOX, size=[0.006, 0.0125, 0.012], pos=[0.042 * math.cos(a), 0.042 * math.sin(a), 0], quat=[math.cos(a / 2), 0, 0, math.sin(a / 2)], rgba=tape)
        return spec

    def put(self, name, place):
        """A loose thing somewhere else, or one that a person brings."""
        with self.lock:
            if name in ("person", "tape"):
                self.data.mocap_pos[self.model.body(name).mocapid[0]] = place
                self.model.body(name).pos[:] = place  # the pictures are drawn from a new copy, which begins here
                return
            joint = self.model.joint(self.model.body(name).jntadr[0])
            self.data.qpos[joint.qposadr[0] : joint.qposadr[0] + 3] = place
            self.data.qvel[joint.dofadr[0] : joint.dofadr[0] + 6] = 0

    def push_tray(self, x, y):
        """The tray and what lies in it."""
        inside = [name for name, there in self.judge().items() if there]
        with self.lock:
            self.model.body("tray").pos[:2] += (x, y)
            self.things["tray"]["at"] = tuple(a + b for a, b in zip(self.things["tray"]["at"], (x, y)))
            for name in inside:
                place = self.data.qpos[self.model.joint(self.model.body(name).jntadr[0]).qposadr[0] :][:3]
                self.put(name, (place[0] + x, place[1] + y, place[2] + 0.002))

    def knock(self, back=False):
        """The camera above stands elsewhere, and the robot does not know."""
        eye = self.model.camera("above")
        with self.lock:
            eye.pos[:], eye.quat[:] = self.stood
            if not back:
                turn = self.np.array([math.cos(0.05), 0.02, 0.03, math.sin(0.05)])
                eye.pos[:2] += (0.05, 0.03)
                self.mujoco.mju_mulQuat(eye.quat, self.stood[1], turn / self.np.linalg.norm(turn))

    def _spot(self, view, x, y):
        place = super()._spot(view, x, y)
        if place is None or view != "above" or (self.model.camera("above").quat == self.stood[1]).all():
            return place
        eye, body, np = self.seen.camera("above"), self.seen.body("top_camera"), self.np
        flat = np.zeros(9)
        self.mujoco.mju_quat2Mat(flat, self.stood[1])
        frame = body.xmat.reshape(3, 3)
        seen = eye.xmat.reshape(3, 3).T @ (np.array(place) - eye.xpos)
        return tuple(float(v) for v in body.xpos + frame @ self.stood[0] + frame @ flat.reshape(3, 3) @ seen)

    def run(self):
        def loop():
            done = time.monotonic()
            while not self._stop.is_set():
                behind = min(time.monotonic() - done, 0.1)
                done = time.monotonic()
                for _ in range(max(round(behind * 100), 1)):
                    self.step(0.01)
                    for beat in list(self.beats):
                        beat()
                time.sleep(max(0.01 - (time.monotonic() - done), 0.001))
        self._thread = threading.Thread(target=loop, name="practice", daemon=True)
        self._thread.start()
        return self

    def alive(self):
        now = self.clock.monotonic()
        return now, {view: f"{view} {now} {time.monotonic()}".encode() for view in self.views}

    def _jpeg(self, picture):
        return super()._jpeg(picture * self.light)

    def judge(self):
        """Inside the tray counts also what leans on another thing or lies on it."""
        (left, ahead), long = self.things["tray"]["at"][::-1], self.things["tray"]["size"]
        places = {name: self.where(name) for name in self.loose()}
        return {name: abs(x - ahead) < long * 0.35 and abs(y - left) < long / 2 and self.table - 0.01 < z < self.table + 0.14 for name, (x, y, z) in places.items()}

    def loose(self):
        return [name for name, thing in self.things.items() if thing["kind"] != "tray"]

    def lies(self):
        """What lies where: in the "tray", on the "table", where no arm gets it ("far"), on the "floor", or "away"."""
        inside, found = self.judge(), {}
        for name in self.loose():
            x, y, z = self.where(name)
            found[name] = "away" if x > 2 else "tray" if inside[name] else "floor" if z < -0.05 else "far" if math.hypot(x, y) > 0.62 and math.hypot(x, y + 0.61) > 0.62 else "table"
        return found


# ---------------------------------------------------------------- what goes wrong: what happens, what may follow, what a person does then

def waiting(cell):
    return next(name for name, place in sorted(cell.lies().items()) if place == "table")


class Troubles:
    """Each is told the bench. `during` begins in the middle of the round's movement, `after` just before the checker looks."""

    def guard_in_round(b): b.cell.shut = False
    def guard_between(b): b.cell.shut = False; b.later(1.0, lambda: setattr(b.cell, "shut", True))
    def falls(b): b.cell.put(waiting(b.cell), (0.35, 0.52, 0.03))
    def rolls_far(b): b.cell.put(waiting(b.cell), (0.8, 0.33, 0.03))
    def tray_moved(b): b.cell.push_tray(-0.02, 0.05)
    def thing_added(b): b.cell.put("spare block", (0.2, -0.1, 0.03))
    def hand(b): b.cell.put("person", (0.47, 0.03, 0.06))
    def tape(b): b.cell.put("tape", (0.45, 0.24, 0.013))
    def dark(b): b.cell.light = 0.04
    def dim(b): b.cell.light = 0.55
    def camera_knocked(b): b.cell.knock()
    def ai_silent(b): b.brain.url = "http://127.0.0.1:9/v1/chat/completions"
    def ai_lies(b): b.lie = True
    def checker_silent(b): b.robot.batch.checker.url = "http://127.0.0.1:9/decisions"
    def checker_wrong_once(b): b.flip = 1
    def checker_wrong_twice(b): b.flip = 2
    def warm(b): b.cell.warm = 72, b.cell.data.time


EXPECT = {  # when it happens, which ends are right (none: it should go on by itself), and what the person does before pressing go on
    "guard_in_round": ("during", {"held"}, lambda b: setattr(b.cell, "shut", True)), "guard_between": ("after", {"guard"}, None),
    "falls": ("after", {"fell"}, None), "rolls_far": ("after", {"fell", "twice", "is it over"}, lambda b: b.back()),
    "tray_moved": ("after", set(), None), "thing_added": ("after", set(), None),
    "hand": ("after", {"person"}, lambda b: b.cell.put("person", AWAY)), "tape": ("after", {"strange"}, lambda b: b.cell.put("tape", AWAY)),
    "dark": ("after", {"view"}, lambda b: setattr(b.cell, "light", 1.0)), "dim": ("after", set(), None),
    "camera_knocked": ("after", {"camera"}, lambda b: b.cell.knock(back=True)),
    "ai_silent": ("next", {"lost"}, lambda b: setattr(b.brain, "url", b.url)), "ai_lies": ("next", {"is it right"}, None),
    "checker_silent": ("after", {"unchecked"}, None), "checker_wrong_once": ("after", set(), None), "checker_wrong_twice": ("after", {"is it right"}, None),
    "warm": ("after", set(), None)}


class Bench:
    def __init__(self, given):
        arm, self.given = ARMS["yam"], given
        gap = Gap(gap=0.04, right=arm.right, room=arm.room, blocks=arm.blocks, arm=arm)
        things = robot.many(random.Random(given.seed), arm.work, given.things)
        self.cell, self.home, self.brain, self.url = Table(gap, things, seed=given.seed), Path(given.folder), None, None
        if not given.checker and not given.url:  # nobody looks at the pictures, so plain ones will do
            self.cell.model.vis.quality.offsamples, self.cell.model.light_castshadow[:] = 0, 0
        self.lie, self.flip, self.film, self.stops, self.rounds, self.happened, self.over = False, 0, [], [], [], None, threading.Event()
        self.home.mkdir(parents=True, exist_ok=True)
        self.clock = agent.time = batch.time = robot.time = self.cell.clock
        robot.Pair = Steady
        self.robot = robot.Robot(self.home, self.cell.run().arms, self.cell, gap, Reach(gap), lambda: self.cell.shut, right=arm.right, practice=self.cell)
        self.robot.job.write(title="Tidy the table", **robot.BATCH)
        self.cell.again = lambda: things
        if given.url:
            brains.keep(self.home, dict(name="worker", kind="chat", url=given.url, model=given.model, key=os.environ.get("FULLSHIFT_AI_KEY", ""), price={"million": PRICE}))
            self.brain = brains.current(self.home)
            self.url = self.brain.url
        else:
            self.brain = Hand(self)
        self.robot.fixed, self.robot.batch.tell = self, lambda event: print(f"   {event['what']}: {event['say']}", flush=True)
        check.keep(self.home, dict(name="checker", kind="gemini", url="https://generativelanguage.googleapis.com/v1beta", model=given.checker or "none",
                                   key=os.environ.get("DECIDE_KEY", ""), price={"million": [0.1, 0]}))
        self.name, self.real, check.look = "worker", check.look if given.checker else self._knows, self._look
        self.begun, self.decided, self.decide, batch.decide = self.now(), [], batch.decide, self._decide

    # ------------------------------------------------------------ standing in for the AI and the checker, to pass on or to spoil what they say

    def run(self, hands, prompt, stopped, seconds):
        if self._due("next"):
            self._happen()
        try:
            return self._work(hands, prompt, stopped, seconds)
        finally:
            self.ended = self.cell.lies()  # how the round itself left the table
            if self._due("after"):
                self._happen()

    def _work(self, hands, prompt, stopped, seconds):
        if not self.lie:
            ask = getattr(self.brain, "_ask", None)
            if ask and not hasattr(self, "asked"):
                self.asked = self.brain._ask = lambda *given: self._timed(ask, *given)
            return self.brain.run(hands, prompt, stopped, seconds)
        self.lie = False
        hands.call("look", {})
        hands.call("finish", dict(done=True, note="It lies in the tray.", left=True))
        return dict(ended="finished", tokens=[0, 0], calls=2)

    def _look(self, ai, job, now, before=None, again=False, during=None):
        found = self._timed(self.real, ai, job, now, before, again, during)
        if before and self.flip:
            self.flip -= 1
            found["says"]["right"] = not found["says"]["right"]
        return found

    def _decide(self, turn, looks, *more, **named):
        what = self.decide(turn, looks, *more, **named)
        if looks or what[0] != "look":
            self.decided.append(dict(t=round(self.now() - self.begun, 1), round=len(self.rounds), looks=len(looks), what=what[0], went=what[1], why=what[2]))
        return what

    def _timed(self, act, *given):
        """An answer from far away takes its time on the wall. What the simulation did not spend meanwhile is added."""
        wall, here = time.monotonic(), self.clock.monotonic()
        try:
            return act(*given)
        finally:
            self.clock.thought += max(time.monotonic() - wall - (self.clock.monotonic() - here), 0)

    def now(self):
        return self.clock.monotonic() + self.clock.thought

    def _knows(self, ai, job, now, before=None, again=False, during=None):
        """In place of the checker: what the simulation knows."""
        if ai.url.startswith("http:"):
            raise NoAnswer("Nobody is there.")
        cell, lies = self.cell, self.cell.lies()
        away = lambda name: cell.data.mocap_pos[cell.model.body(name).mocapid[0]][0] > 2
        says = dict(person=not away("person"), strange=not away("tape"), view=cell.light < 0.2)
        if before:
            last, left = self.rounds[-1], "table" in lies.values() or "far" in lies.values()
            good = last["really"] and "floor" not in [lies[name] for name in last["then"] if last["then"][name] == "table"]
            says.update(camera=bool((cell.model.camera("above").quat != cell.stood[1]).any()), right=last["really"], left=left,
                        fell=any(lies[name] == "floor" and place == "table" for name, place in last["then"].items()))
            if again:
                says.update(wrong=not good, over=not left)
        return dict(says=says, chances={}, tokens=None, usd=0.0, seconds=0.0)

    def _due(self, when):
        return self.given.trouble and not self.happened and EXPECT[self.given.trouble][0] == when and len(self.rounds) + 1 == self.given.at + (when == "next")

    def _happen(self):
        print(f"   {self.given.trouble} in round {len(self.rounds) + 1}", flush=True)
        self.happened = dict(trouble=self.given.trouble, round=len(self.rounds) + 1)
        getattr(Troubles, self.given.trouble)(self)

    def later(self, seconds, act):
        timer = threading.Timer(seconds, act)
        timer.daemon = True
        timer.start()

    def back(self):
        for name, place in self.cell.lies().items():
            if place == "far":
                self.cell.put(name, (0.4, 0.0, 0.05))

    # ------------------------------------------------------------ one batch

    def follow(self):
        """See each round begin and end, as the simulation knows it, and make the trouble at its time."""
        then, now, known = self.cell.lies(), None, None
        while not self.over.is_set():
            robot = self.robot
            with self.cell.lock:
                self.film.append((self.now() - self.begun, self.cell.data.qpos.copy(), self.cell.data.mocap_pos.copy(), self.cell.model.body("tray").pos.copy(),
                                  self.cell.light, len(self.rounds), robot.batch.doing, dict(robot.batch.count()), robot.phase))
            if robot.now and robot.now["id"] != known:
                known, then, now = robot.now["id"], self.cell.lies(), robot.now
            if now and self._due("during") and any(place == "table" and self.cell.where(name)[2] > 0.09 for name, place in self.cell.lies().items()):
                self._happen()  # while the hand carries something
            if now and robot.now is None:
                lies = self.ended
                more = [name for name in lies if lies[name] == "tray" and then[name] != "tray"]
                lost = [name for name in lies if lies[name] in ("floor", "far", "away") and then[name] == "table"]
                self.rounds.append(dict(id=now["id"], then=then, really=len(more) == 1 and not lost, more=more, lost=lost, end=robot.last["ended"], done=robot.last["done"],
                                        left=robot.last.get("left"), seconds=robot.last["seconds"], tokens=robot.last.get("tokens"), why=robot.last.get("why")))
                print(f"   round {len(self.rounds)}: {more or 'nothing'} in the tray, {lost or 'nothing'} lost. It says done={robot.last['done']} left={robot.last.get('left')}: {robot.last['note'][:90]}", flush=True)
                now = None
            time.sleep(0.05)

    def batch(self):
        given, row = self.given, self.robot.batch
        words = self.robot._words()
        for n in range(3):  # made up: a person has marked three right
            write_json(self.home / "tries" / f"20200101-00000{n}-abcd" / "try.json", dict(id=f"20200101-00000{n}-abcd", words=words, right=True, at=0, seconds=1), private=True)
        self.begun = begun = self.now()
        on = False
        self.cell.reset()
        self.cell.put("spare block", AWAY)
        self.cell.reset = lambda: None
        self.clock.sleep(0.5)
        threading.Thread(target=self.follow, daemon=True).start()
        while True:
            row.start(on)
            while row.running:
                time.sleep(0.05)
                if self.now() - begun > given.most * 60:
                    self.robot.end() if self.robot.now else row.halt("stop")
                    row.enough = True
            time.sleep(0.3)
            why, last = row.row["why"], self.rounds[-1] if self.rounds else {}
            lies = self.cell.lies()
            expected = self.happened and why in EXPECT[given.trouble][1]
            left = any(place == "table" for place in lies.values())
            needed = expected or why == "is it right" and not last.get("really") or why == "twice" or why == "all done" and not left
            self.stops.append(dict(why=why, say=row.row["say"], after=len(self.rounds), needed=bool(needed)))
            if why in batch.GOOD or len(self.stops) > given.presses or self.now() - begun > given.most * 60:
                break
            if self.robot.phase == "held":
                self.cell.shut = True
                self.clock.sleep(1)
                self.robot.back(True)
                while self.robot.phase == "back":
                    time.sleep(0.1)
                if self.robot.phase == "held":
                    self.robot.free(True)
                    self.robot.ready()
            if row.row["state"] == "asks":
                row.answer(bool(last.get("really")))
            if self.happened and EXPECT[given.trouble][2]:
                EXPECT[given.trouble][2](self)
            self.clock.sleep(1.5)
            on = True
        self.over.set()
        return self.count(self.now() - begun)

    def count(self, seconds):
        lies, went = self.cell.lies(), [one["went"] for one in self.robot.batch.row["rounds"]]
        for one, how in zip(self.rounds, went):
            one["went"] = how
        looks = [found for one in self.rounds for found in (robot.read_json(self.home / "tries" / one["id"] / "try.json") or {}).get("checks", [])]
        row = dict(seed=self.given.seed, trouble=self.given.trouble, happened=self.happened, things=sum(name != "spare block" or place != "away" for name, place in lies.items()),
                   right=sum(place == "tray" for place in lies.values()), lies=lies, rounds=len(self.rounds),
                   missed=[n for n, one in enumerate(self.rounds, 1) if one["went"] == "right" and not one["really"]],  # called right, and is not
                   doubted=[n for n, one in enumerate(self.rounds, 1) if one["went"] != "right" and one["really"]],
                   stops=self.stops, seconds=round(seconds), looks=len(looks), look_tokens=sum((found["tokens"] or [0])[0] for found in looks if found.get("tokens")),
                   tokens=[sum((one["tokens"] or [0, 0])[k] for one in self.rounds) for k in (0, 1)], each=self.rounds, decided=self.decided)
        write_json(self.home / "row.json", row)
        with open(self.home / "film.pkl", "wb") as out:
            pickle.dump(self.film, out)
        return row


class Hand:
    """In place of an AI: it knows where everything lies, and does each round right. For trying the bench itself."""

    def __init__(self, bench):
        self.bench, self.url = bench, None

    def run(self, hands, prompt, stopped, seconds):
        cell = self.bench.cell
        name, (x, y, z) = min(((name, cell.where(name)) for name, place in cell.lies().items() if place == "table"), key=lambda one: one[1][1], default=(None, (0, 0, 0)))
        found = dict(ended="finished", tokens=[0, 0], calls=3)
        if self.url:  # somebody cut its line
            return dict(found, ended="failed", why="Nobody is there.")
        if not name:
            hands.call("finish", dict(done=False, note="Nothing lies there.", left=False))
            return found
        tray, n = cell.things["tray"]["at"], sum(place == "tray" for place in cell.lies().values())
        to = tray[0] - 0.06 + 0.06 * (n % 3), tray[1] + 0.09 - 0.07 * (n // 3)

        def over(x, y, *heights):
            """How far the hand has to lean to get there."""
            pose = hands.pair.commanded(hands.attempt)
            for down in (90, 80, 70, 60, 50):
                turn = 0 if down > 85 else hands.reach.bearing(0, (x, y, heights[0]))
                if all(hands._can(pose, 0, ((x, y, z), down, turn, 0)) for z in heights):
                    break
            return dict(x=x, y=y, z=heights[0], down=down, turn=turn)
        low = max(z, 0.02)
        say, wrong = hands.call("move", dict(steps=[{"left": dict(over(x, y, 0.15, low), open=90)}, {"left": dict(z=low)}, {"left": dict(open=0)}, {"left": dict(z=0.15)}]))
        if not wrong:
            say, wrong = hands.call("move", dict(steps=[{"left": over(*to, 0.15, 0.03 + low)}, {"left": dict(z=0.03 + low)}, {"left": dict(open=70)}, {"left": dict(z=0.15)}]))
        if wrong:
            print("   the hand:", say[0][:200], flush=True)
        left = sum(place == "table" for place in cell.lies().values()) > 0
        hands.call("finish", dict(done=not wrong, note=f"The {name}.", left=left))
        return found


def main():
    parser = argparse.ArgumentParser(prog="python -m examples.batch_troubles", description=__doc__.split("\n")[0])
    parser.add_argument("folder")
    parser.add_argument("--url", help="the address of the AI that works. Without one a script does it, that knows where everything lies")
    parser.add_argument("--model", default="")
    parser.add_argument("--checker", help="the model of Google's Decisions API that checks")
    parser.add_argument("--things", type=int, default=8)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--trouble", choices=EXPECT)
    parser.add_argument("--at", type=int, default=2, help="in which round, or after it")
    parser.add_argument("--presses", type=int, default=3, help="how often somebody comes and presses go on")
    parser.add_argument("--most", type=float, default=60, help="minutes")
    parser.add_argument("--die", type=int, help="the program is killed in this round")
    given = parser.parse_args()
    bench = Bench(given)
    if given.die:
        threading.Thread(target=lambda: ([time.sleep(0.05) for _ in iter(lambda: len(bench.rounds) + 1 == given.die and bench.robot.now and time.sleep(4) is None, True)], os._exit(9)), daemon=True).start()
    print(json.dumps(bench.batch()), flush=True)
    os._exit(0)


if __name__ == "__main__":
    sys.exit(main())
