"""A batch with the whole of the robot's program and the maker's arm model in simulated physics. Needs i2rt and mujoco, draws nothing.

The AI that works is a list of calls, and the checker sees what the simulation knows.
"""

import tempfile
import time
import unittest
from unittest.mock import patch

try:
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK")

from station import check, robot
from station.files import Trouble, read_json, write_json
from station.yam import Gap, Reach
from tests.pretend_batch import JOB
from tests.test_agent_sdk import ROOM, Blind, Script

THINGS = {"red block": dict(kind="block", colour="red", at=(0.35, -0.1)), "blue block": dict(kind="block", colour="blue", at=(0.33, 0.06)),
          "tray": dict(kind="tray", colour="white", at=(0.36, -0.32), size=0.24)}


class Whole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.04, room=ROOM)
        cls.reach = Reach(cls.gap)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cell, self.told = Blind(self.gap, THINGS), []
        self.script = Script(self.one)
        self.robot = robot.Robot(folder.name, self.cell.run().arms, self.cell, self.gap, self.reach, lambda: self.cell.shut, right=(0, -0.61, 0), brain=self.script, practice=self.cell)
        self.addCleanup(self.robot.quit)
        self.robot.job.write(**JOB)
        for n in range(3):
            name = f"20200101-00000{n}-abcd"
            write_json(self.robot.home / "tries" / name / "try.json", dict(id=name, words=self.robot._words(), right=True, at=0, seconds=1))
        check.keep(self.robot.home, dict(name="c", kind="gemini", url="https://example.com/v1beta", model="m"))
        self.robot.batch.tell, self.slow = self.told.append, 0
        for one in (patch.object(check, "look", self.look),):
            one.start()
            self.addCleanup(one.stop)

    def one(self, call, stopped):
        name = next((name for name, there in self.cell.judge().items() if not there), None)
        if not name:
            return call("finish", done=False, note="Nothing lies there.", left=False)
        x, y, _ = self.cell.where(name)
        if "holds something" not in call("move", steps=[{"left": dict(x=x, y=y, z=0.12, down=90, open=90)}, {"left": {"z": 0.02}}, {"left": {"open": 0}}, {"left": {"z": 0.15}}]):
            return None
        call("move", steps=[{"left": dict(x=0.36, y=-0.32 + 0.06 * (name == "red block"), z=0.15, down=60)}, {"left": {"z": 0.05}}, {"left": {"open": 94}}, {"left": {"z": 0.17}}])
        call("finish", done=True, note=name, left=not all(self.cell.judge().values()))

    def look(self, ai, job, now, before=None, again=False, during=None):
        time.sleep(self.slow)
        there = self.cell.judge()
        says = dict(person=False, view=False, strange=False, camera=False, fell=False, right=any(there.values()), wrong=not any(there.values()), left=not all(there.values()), over=all(there.values()))
        return dict(says=says, chances={}, tokens=[9, 0], usd=0.0, seconds=0.1)

    def until(self, test, seconds=60):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, (self.robot.phase, self.robot.pair.fault, self.robot.batch.row))
            if self.script.wrong:
                raise self.script.wrong
            time.sleep(0.02)

    def test_two_rounds_from_one_press_and_the_arms_are_never_ready_between_them(self):
        robot, phases = self.robot, set()
        robot.batch.start()
        with self.assertRaises(Trouble):
            robot.start()
        self.until(lambda: phases.add(robot.phase) or not robot.batch.running and self.told)
        self.assertEqual(phases, {"between", "running", "ready"})
        row = robot.batch.row
        self.assertEqual((row["why"], [one["went"] for one in row["rounds"]], self.cell.judge()), ("all done", ["right", "right"], {"red block": True, "blue block": True}))
        self.assertIn("THIS IS ONE ROUND OF MANY", self.script.prompt)
        self.assertIn("left", next(tool for tool in __import__("station.agent").agent.tools(("above",), rounds=True) if tool["name"] == "finish")["inputSchema"]["required"])
        tries = [t for t in robot.tries() if t.get("batch") == row["id"]]
        self.assertEqual([(t["round"], t["done"], t["left"], t["went"], len(t["checks"])) for t in tries], [(1, True, True, "right", 1), (2, True, False, "right", 1)])
        self.assertEqual(robot.state()["batch"]["right"], 2)
        self.until(lambda: not robot.pair.attempt)
        robot.start()  # a single try works as before
        self.until(lambda: robot.phase == "ready")
        self.assertNotIn("batch", robot.tries()[-1])

    def test_stop_and_the_guard_end_it_and_only_a_press_goes_on(self):
        robot = self.robot
        robot.batch.start()
        self.until(lambda: robot.phase == "running" and robot.pair.measured()[0:6] != robot.pair.home[0:6] and not robot.pair.resting())
        robot.stop()
        self.until(lambda: self.told)
        self.assertEqual((robot.phase, robot.batch.row["why"], robot.batch.running), ("held", "held", False))
        self.assertIn("pressed Stop", robot.batch.row["say"])
        with self.assertRaises(Trouble):
            robot.batch.start(on=True)  # the arms come first
        time.sleep(0.5)
        robot.back(True)
        self.until(lambda: robot.phase == "ready")
        time.sleep(2.5)
        self.told.clear()
        self.slow = 1.0
        robot.batch.start(on=True)
        self.until(lambda: robot.phase == "running")
        self.until(lambda: robot.phase == "between")
        self.cell.shut = False  # for a moment, while the checker looks
        time.sleep(0.2)
        self.cell.shut = True
        self.until(lambda: self.told)
        self.assertEqual((robot.batch.row["why"], robot.phase), ("guard", "ready"))
        kept = read_json(robot.batch.home / f"{robot.batch.row['id']}.json")
        self.assertEqual((kept["state"], [one["went"] for one in kept["rounds"]]), ("stopped", ["unsure", "right"]))
        self.told.clear()
        robot.batch.start(on=True)  # the first press is enough, also when the guard was opened before the last try had made way
        self.until(lambda: self.told)
        self.assertEqual((robot.batch.row["why"], [one["went"] for one in robot.batch.row["rounds"]]), ("all done", ["unsure", "right", "right"]))


if __name__ == "__main__":
    unittest.main()
