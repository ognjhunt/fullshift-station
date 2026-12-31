"""A pretend cell for quick tests: two arms that go where they are told, things that can be taken and lost, and no maker's SDK.

What really happened is in `Cell.taken` and `Cell.where`, and never what an AI says.
"""

import itertools
import shutil
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station.arms import Row
from station import robot
from station.yam import Reach

WIDE, FAR = 94, 2  # millimetres that a hand opens, and how many joint units one metre is
VIEWS = ("above", "wrist", "wrist2")


class Arm:
    lag, stuck = (0.5,) * 6, (0.5,) * 6

    def __init__(self, cell, side):
        self.cell, self.side, self.pose, self.goal, self.held, self.at = cell, side, [0.0] * 6 + [1.0], [0.0] * 6 + [1.0], None, time.monotonic()

    def read(self):
        """The hand is there at once. The fingers need their time, and stop at what is between them."""
        with self.cell.lock:
            now = time.monotonic()
            most, self.at = (now - self.at) * 4, now
            goal, fingers = self.goal, self.pose[6]
            here = spot(goal, self.side)
            closer = max(goal[6], fingers - most) if goal[6] < fingers else goal[6]
            if goal[6] < fingers and not self.held:
                near = [name for name, thing in self.cell.things.items() if thing["wide"] and all(abs(a - b) < 0.02 for a, b in zip(thing["at"], here))]
                if near and closer * WIDE <= self.cell.things[near[0]]["wide"]:
                    self.held = near[0]
            if self.held:
                thing = self.cell.things[self.held]
                if closer * WIDE > thing["wide"] + 1:
                    self.held = None
                    thing["at"] = (*here[:2], 0.02)
                else:
                    closer = thing["wide"] / WIDE
                    thing["at"] = here
                    if here[2] > 0.08 and self.held not in self.cell.up:
                        self.cell.up.add(self.held)
                        self.cell.taken.append(self.held)
                    if here[2] > 0.08 and self.held in self.cell.slippery:
                        self.cell.slippery.remove(self.held)
                        thing["at"], self.held = (*here[:2], 0.02), None
                    elif here[2] < 0.05 and self.held in self.cell.early and self.held in self.cell.taken:
                        thing["at"], self.held = (*here[:2], 0.02), None
                    elif here[2] < 0.05:
                        self.cell.up.discard(self.held)
            if not self.held:
                self.cell.up -= {name for name, thing in self.cell.things.items() if thing["at"][2] < 0.05}
            self.pose = [*goal[:6], closer]
            return list(self.pose)

    def send(self, pose):
        self.goal = list(pose)

    def free(self):
        self.goal = [0.0] * 6 + [1.0]

    def state(self):
        return "simulation"

    def heat(self):
        return None


def spot(pose, side):
    """Where a hand is: its first three joints are ahead, left and up."""
    x, y, z = pose[:3]
    return 0.1 + x / FAR, (-0.6 if side else 0.0) + y / FAR, 0.2 + z / FAR


class Toy:
    """In place of `station.yam.Reach`."""

    one, opening = False, WIDE / 1000
    range = [[(-3.0, 3.0)] * 6] * 2
    arm = SimpleNamespace(home=(0.0,) * 6, start=((0.0,) * 6 + (1.0,)) * 2, hang=0.1, row=Row(), shut=0, step=0.4, name="toy", feel="")
    five = False

    @staticmethod
    def timed(start, corners, seconds, rate, step):
        return Reach.timed(start, corners, seconds if seconds == 0.4 else seconds / 3, rate, 0.13)  # the hand gets its time to feel

    def hands(self, pose):
        return [(spot(pose[7 * side : 7 * side + 7], side), 90.0, 0.0, 0.0) for side in (0, 1)]

    def bearing(self, arm, place):
        return 0.0

    def path(self, pose, goals, *, seconds_each_metre=4.0, rate=30, step=0.05):
        last = list(pose)
        for side, ((x, y, z), *_) in goals.items():
            if z < 0:
                raise ValueError("The table is in the way.")
            last[7 * side : 7 * side + 3] = [(x - 0.1) * FAR, (y - (-0.6 if side else 0)) * FAR, (z - 0.2) * FAR]
        return self.timed(pose, [last], 0.3, rate, step), True


class Apart:
    settings = None

    def __call__(self, pose, share=1.0):
        return True

    def why(self, pose):
        return None


class Cell:
    views, words = VIEWS, "Pretend cameras."

    def __init__(self, **things):
        self.lock, self.taken, self.up, self.slippery, self.early = threading.RLock(), [], set(), set(), set()  # `early`: falls just before it is put down
        self.pictures = itertools.count()  # no two are the same. The clock of Windows stands still for 16 ms, and the same picture twice is a camera that stuck
        self.things = {name: dict(at=(*at, 0.02), wide=wide) for name, (*at, wide) in things.items()}
        self.arms = Arm(self, 0), Arm(self, 1)

    def look(self):
        return {view: b"\xff\xd8%s %d\xff\xd9" % (view.encode(), next(self.pictures)) for view in self.views}

    def peek(self, view):
        return self.look()[view]

    def alive(self):
        return time.monotonic(), self.look()

    def spot(self, view, x, y):
        return None

    def where(self, name):
        return self.things[name]["at"]


class Script:
    """In place of an AI: calls the tools one after the other. What goes wrong in it is kept for the test."""

    name = "script"

    def __init__(self, act):
        self.act, self.wrong, self.sent, self.prompt = act, None, "", ""

    def run(self, hands, prompt, stopped, seconds):
        self.prompt, self.hands = prompt, hands
        self.sent += prompt

        def call(name, **given):
            said = " ".join(a if isinstance(a, str) else "<picture>" for a in hands.call(name, given)[0])
            self.sent += said
            return said
        try:
            self.act(call)
        except Exception as problem:
            self.wrong = problem
        return {"ended": "stopped" if stopped.is_set() else "ended", "tokens": [0, 0]}


RED, GREEN = (0.35, -0.1), (0.3, 0.1)


def take(place, side="left"):
    x, y = place[:2]
    return [{side: dict(x=x, y=y, z=0.15, open=WIDE)}, {side: {"z": 0.02}}, {side: {"open": 0}}, {side: {"z": 0.15}}]


def put(x=0.4, y=0.3, side="left"):
    return [{side: dict(x=x, y=y, z=0.15)}, {side: {"z": 0.02}}, {side: {"open": WIDE}}, {side: {"z": 0.15}}]


def make(test, act, house=(), job=(), brain=None, folder=None, **things):
    """A robot in a pretend cell, with these rules. Everything ends with the test."""
    # These scripts say "done" without any work, to see what the rules do. What Station thinks of that is in test_placed.
    real = patch.object(robot.agent.Hands, "_unlikely", lambda self: None)
    real.start()
    test.addCleanup(real.stop)
    if folder is None:
        folder = tempfile.mkdtemp()
        test.addCleanup(shutil.rmtree, folder, ignore_errors=True)  # a try that was cut off may still be writing its last line
    if house:
        Path(folder, "house.md").write_text("# House rules\n\n## If something goes wrong\n\n" + "".join(f"- {one}\n" for one in house), encoding="utf-8")
    cell = Cell(**(things or dict(red=(*RED, 40), green=(*GREEN, 40))))
    made = robot.Robot(folder, cell.arms, cell, Apart(), Toy(), lambda: True, right=(0, -0.6, 0), brain=brain or Script(act))
    test.addCleanup(made.quit)
    made.pair.max_age = 3  # a computer that stands still for a second is held by the program, and that is tried in test_two_arms
    made.cell_ = cell
    made.job.write(title="Tidy", do="Put the red and the green block in the tray.", trouble=list(job))
    return made


def run(robot, seconds=30):
    """One try. Its record."""
    robot.start()
    end = time.monotonic() + seconds
    while robot.phase == "running":
        if time.monotonic() > end:
            raise AssertionError((robot.phase, robot.pair.fault, robot.events[-3:]))
        time.sleep(0.02)
    # Robot._try updates phase before publishing the stop and final record.
    # Join that critical section before any test inspects the outcome.
    if not robot.lock.acquire(timeout=max(0, end - time.monotonic())):
        raise AssertionError("The robot did not finish recording the attempt.")
    try:
        if getattr(robot.fixed, "wrong", None):
            raise robot.fixed.wrong
        return robot.tries()[-1]
    finally:
        robot.lock.release()
