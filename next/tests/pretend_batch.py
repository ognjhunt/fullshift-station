"""A robot, a table, an AI that works and a checker, all pretended, for `station.batch`. A batch of eight takes milliseconds.

    world = World(8); world.robot(folder).batch.start()

Things are on the "table", in the "tray", on its "rim", on the "floor", or they are "strange" and lie on the table. The AI that
works does what `world.plan` says, one word for each round, and "right" when there is none. The checker sees the truth, unless `world.sees` changes it.
"""

import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import batch, check
from station.decide import NoAnswer
from station.files import Trouble, write_json
from station.jobfile import JobFile

JOB = dict(title="Things in the tray", do="Put every block in the white tray.", round="Put one block in the tray.", over="No block is left on the table.",
           right="It lies inside the tray.", wrong="It lies on the rim.")


class World:
    def __init__(self, things=8):
        self.things, self.plan, self.sees, self.when = ["table"] * things, [], None, {}  # `when` = {round: what happens at its end}
        self.hand = self.dark = self.knocked = self.silent = False
        self.shut, self.warm, self.shots, self.looks, self.told, self.cost = True, 0, 0, 0, [], 0.01

    def left(self):
        return any(one in ("table", "rim") for one in self.things)

    def work(self, what):
        """One round of the AI that works: (how it ended, done, left)."""
        old = self.things.index("table") if "table" in self.things else self.things.index("rim") if "rim" in self.things else None
        if old is None:
            return "finished", False, False
        if what in ("right", "says more", "says over", "says nothing"):
            self.things[old] = "tray"
            return "finished", True, {"right": self.left(), "says more": True, "says over": False, "says nothing": None}[what]
        if what in ("rim", "floor"):  # and it claims that all is well
            self.things[old] = what
            return "finished", True, self.left()
        return {"lie": ("finished", True, True), "not done": ("finished", False, True), "lost": ("failed", False, None), "slow": ("out of time", False, None),
                "hot": ("stopped", False, None), "dropped": ("finished", False, True)}[what]

    def look(self, _, job, now, before=None, again=False, during=None):
        """In place of `check.look`."""
        self.looks += 1
        if self.silent:
            raise NoAnswer("Nothing came.")
        then = self.then if before else self.things
        done = self.things.count("tray") - then.count("tray") == 1 and self.things.count("rim") == 0
        says = dict(person=self.hand, view=self.dark, strange="strange" in self.things)
        if before:
            says.update(left=self.left(), camera=self.knocked, fell=self.things.count("floor") > then.count("floor"), right=done)
        if before and again:
            says.update(over=not self.left(), wrong=not done)
        if self.sees:
            says = self.sees(says, again, bool(before)) or says
        return dict(says=says, chances={}, tokens=[2000, 0], usd=0.0002, seconds=0.5)

    def robot(self, folder, earned=True):
        return Robot(self, Path(folder), earned)


class Robot:
    """As much of `station.robot.Robot` as a batch asks for."""

    def __init__(self, world, home, earned=True):
        self.world, self.home, self.job, self.lock = world, home, JobFile(home / "job"), threading.RLock()
        self.phase, self.now, self.last, self.trouble, self.practice, self.rows, self.n = "ready", None, None, None, None, [], 100 * len(list((home / "batches").glob("*")))
        self.pair, self.sight, self.bell = SimpleNamespace(attempt=None, fault=None), {}, SimpleNamespace(check=lambda: None)
        self.eyes = SimpleNamespace(views=("above", "wrist"), cameras={"above": {}, "wrist": {"on": "left"}}, look=self._look, alive=self._alive)
        if earned:
            self.job.write(**JOB)
            self.rows = [dict(id=f"t{n}", words=self._words(), right=True) for n in range(3)]
            write_json(home / check.FILE, dict(name="c", kind="gemini", url="https://example.com/v1beta", model="m", key="", price={}))
        self.health = SimpleNamespace(look=lambda: [])
        self.batch = batch.Batch(self, 60)
        self.batch.tell = world.told.append

    def _look(self):
        self.world.shots += 1
        return {view: b"\xff\xd8%d" % self.world.shots for view in self.eyes.views}

    def _alive(self):
        self.world.shots += 1
        return time.monotonic(), {view: b"\xff\xd8%d" % self.world.shots for view in self.eyes.views}

    def interlock(self):
        return self.world.shut

    def _heat(self):
        self.world.warm = max(self.world.warm - 6, 0)
        return self.world.warm

    def _words(self):
        return "w" + str(hash(self.job.path.read_bytes())) if self.job.path.is_file() else ""

    def _name(self):
        self.n += 1
        return f"20261229-{self.n:06d}-abcd"

    def awake(self):
        pass

    def tries(self):
        return self.rows

    def judge(self, name, right, lesson=""):
        self.rows = [dict(row, right=right) if row["id"] == name else row for row in self.rows]

    def start(self, turn=None, saw=None):
        if self.phase != "between":
            raise Trouble("The arms are not ready.")
        if self.world.shut is not True:
            raise Trouble("The guard is open or the stop is pressed.")
        name = self._name()
        (self.home / "tries" / name).mkdir(parents=True)
        self.now, self.phase = dict(id=name, **turn), "running"
        threading.Thread(target=self._try, args=(turn,), daemon=True).start()

    def _try(self, turn):
        world = self.world
        world.then = list(world.things)
        what = world.plan.pop(0) if world.plan else "right"
        end, done, left = ("held", False, None) if what == "held" else world.work(what)
        world.when.pop(turn["round"], lambda: None)()
        with self.lock:
            self.last = dict(self.now, ended=end, done=done, seconds=1, usd=world.cost, why="It answered 402." if end == "failed" else None, tokens=[1000, 100], words=self._words(), **({} if left is None else {"left": left}))
            self.rows.append(self.last)
            self.pair.fault = "The arms stopped." if what == "held" else None
            self.phase, self.now = "held" if what == "held" else "between", None

    def until_over(self, seconds=20):
        end = time.monotonic() + seconds
        while self.batch.running or not self.world.told or self.world.told[-1]["what"] == "rests":
            assert time.monotonic() < end, "This batch does not end."
            time.sleep(0.001)
        return self.batch.row


def quick(world):
    """No waiting, and the checker of `world()` in place of the real one."""
    return patch.multiple(batch, STILL=0), patch.object(check, "look", lambda *given, **more: world().look(*given, **more))
