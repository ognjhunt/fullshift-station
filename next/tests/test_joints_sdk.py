"""Arms of five and seven joints: the same tools, checks and driver. Simulated physics, draws nothing.

    pip install i2rt==1.4.11 mujoco-menagerie==2026.12.10

The second fetches each model once over the internet. Without it these tests are left out.
"""

import contextlib
import io
import json
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from .test_agent_sdk import Blind, Script  # skips this file too without the maker's SDK

from station import brains, robot, setups
from station.arms import ARMS, LAYOUTS, YAM, Missing, Row
from station.pair import Pair
from station.yam import Gap, Reach, Unreachable


class Counting(unittest.TestCase):
    def test_which_value_is_which(self):
        self.assertEqual((YAM.row.size, YAM.row.grippers, YAM.row.every), (14, (6, 13), (0, 1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 12)))
        self.assertEqual((ARMS["fr3"].row.joints, ARMS["fr3"].row.grippers, list(range(16))[ARMS["fr3"].row.turns[1]]), (7, (7, 15), [*range(8, 15)]))
        self.assertEqual((ARMS["so101"].row.joints, Row(5).size, list(range(12))[Row(5).arms[1]]), (5, 12, [*range(6, 12)]))
        self.assertEqual(YAM.start, (0, 0, 0, 0, 0, 0, 1.0) * 2)
        for name, arm in ARMS.items():
            count = arm.row.joints
            self.assertEqual({len(arm.lag), len(arm.stuck)}, {count}, name)
            self.assertEqual({len(bend) for bend in arm.bends}, {count if arm.tilts else count - 1}, name)

    def test_the_driver_takes_five_to_seven_and_nothing_else(self):
        def pair(count, reads=None):
            arm = lambda: SimpleNamespace(lag=(0.3,) * count, stuck=(0.1,) * count, read=lambda: [0.0] * (reads or count) + [1.0])
            return Pair(arm(), arm(), cameras=lambda: (0, {}), interlock=lambda: True, apart=lambda *_: True, home=([0.0] * count + [1.0]) * 2,
                        limits=[(-1, 1)] * (2 * count + 2), step=[0.1] * (2 * count + 2), max_age=0.8)
        for count in (5, 6, 7):
            self.assertEqual(len(pair(count).measured()), 2 * count + 2)
        for wrong in ((4,), (8,), (7, 6), (5, 6)):
            with self.assertRaises(ValueError):
                pair(*wrong)

    def test_robot_models_stay_with_six(self):
        hands = SimpleNamespace(pair=SimpleNamespace(row=Row(7)), attempt="a", eyes=SimpleNamespace(views=("above", "wrist", "wrist2")), reach=SimpleNamespace(one=False))
        self.assertIn("six joints", brains.Movement(None, "x").run(hands, "", threading.Event(), 1)["why"])


class RealOnes(unittest.TestCase):
    def test_they_are_refused_before_anything_is_opened(self):
        for name in ("droid", "fr3-duo", "two-so101"):
            self.assertEqual((setups.SETUPS[name]["tried"], setups.SETUPS[name]["driver"]), ("simulated", "none"))
            with tempfile.TemporaryDirectory() as folder, unittest.mock.patch.object(setups, "find_cameras", side_effect=AssertionError):
                (Path(folder) / "cell.json").write_text(json.dumps({"setup": name}))
                with self.assertRaisesRegex(SystemExit, "no driver for this setup yet .*--practice --arms " + setups.SETUPS[name]["arm"]):
                    robot.real(folder)


class Bench:
    name, lift, put = None, dict(z=0.12, down=90), 60
    places = ()  # (arm, place over the table, down)

    @classmethod
    def setUpClass(cls):
        arm = cls.arm = ARMS[cls.name]
        try:
            cls.gap = Gap(gap=0.04, right=arm.right, room=arm.room, blocks=arm.blocks, arm=arm, one=arm.alone)
        except Missing as why:
            raise unittest.SkipTest(str(why))
        cls.reach, cls.start, cls.table = Reach(cls.gap), list(arm.start), arm.room[2][0]

    def work(self, act):
        """One try in the cell that `--practice --arms` opens, where the AI is `act`. Returns what is kept of it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        with unittest.mock.patch("station.practice.Cell", Blind):
            self.robot = robot.practice(folder.name, seed=1, arms=self.name)
        self.addCleanup(self.robot.quit)
        self.cell, self.script = self.robot.practice, Script(act)
        self.cell.again, self.robot.fixed = None, self.script
        self.robot.start()
        self.wait("running")
        return self.robot.tries()[-1]

    def wait(self, phase):
        end = time.monotonic() + 45
        while self.robot.phase == phase:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        if self.script.wrong:
            raise self.script.wrong

    def why(self, arm, place, down=90):
        """What is wrong with a hand there, or None. The place is counted from the table."""
        x, y, z = place
        place = (x, y, z + self.table)
        joints = self.reach._anywhere(self.start, arm, place, self.reach._axes(down, 0 if down == 90 else self.reach.bearing(arm, place), 0))
        pose = list(self.start)
        pose[self.arm.row.turns[arm]] = joints
        return self.gap.why(pose)

    def test_it_reaches_what_lies_before_it_and_does_not_creep(self):
        self.assertIsNone(self.gap.why(self.start))
        pose, ends = self.start, []
        for _ in range(4):
            for arm, (x, y, z), down in self.places:
                place = (x, y, z + self.table)
                turn = 0.0 if down == 90 else self.reach.bearing(arm, place)
                rows, _ = self.reach.path(pose, {arm: (place, down, turn, 0)})
                there, *lean = self.reach.hands(rows[-1])[arm]
                self.assertLess(max(abs(a - b) for a, b in zip(there, place)), 0.001, place)
                self.assertLess(abs(lean[0] - down), 1, place)
                for before, row in zip([pose, *rows], rows):
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(before, row)), self.arm.step)
                    if self.arm.still is not None:
                        self.assertEqual(abs(row[self.arm.row.turns[arm]][self.arm.still]), self.arm.home[self.arm.still])
                pose = rows[-1]
            ends.append(pose)
        self.assertLess(max(abs(a - b) for a, b in zip(ends[1], ends[-1])), 0.01)

    def test_a_whole_job(self):
        def act(call, stopped):
            (x, y, _), (a, b), t = self.cell.where("red block"), self.cell.things["tray"]["at"], self.table
            self.assertIn(f"x {x:.3f}, y {y:.3f}", call("where", view=self.cell.views[-1], points=[[1, 1]]))
            self.assertIn("left hand cannot get to", call("move", steps=[{"left": {"x": 1.3}}]))
            self.assertIn("would touch the table", call("move", steps=[{"left": {"x": x, "y": y, "z": t - 0.02, "down": 90}}]))
            up = {**self.lift, "z": t + self.lift["z"]}
            self.assertIn("it holds something", call("move", steps=[
                {"left": {"x": x, "y": y, **up, "open": 65}}, {"left": {"z": t + 0.02}}, {"left": {"open": 0}}, {"left": {"z": up["z"]}}]))
            self.assertGreater(self.cell.where("red block")[2], t + self.lift["z"] - 0.03)
            self.assertNotIn("Nothing moved", call("move", steps=[
                {"left": {"x": a, "y": b, "z": t + 0.15, "down": self.put}}, {"left": {"z": t + 0.05}}, {"left": {"open": 80}}, {"left": {"z": t + 0.17}}]))
            self.assertIn("back in their start pose", call("finish", done=True, note="It lies in the tray."))
        last = self.work(act)
        self.assertEqual((last["done"], last["fault"], last["truth"]["red block"], last["arms"]), (True, None, True, self.arm.name))
        self.assertEqual(last["cameras"], [view for view in LAYOUTS[self.arm.cameras]["views"] if view not in LAYOUTS[self.arm.cameras].get("kept", ())])
        self.assertIn(self.arm.feel, self.script.prompt)
        self.assertIn(f"the table is at z = {self.table:g}", self.script.prompt)

    def test_an_open_guard_holds_it_and_it_finds_its_way_back(self):
        def on_the_way():
            while max(abs(a - b) for a, b in zip(self.robot.pair.measured(), self.start)) < 0.3:
                time.sleep(0.02)
            self.cell.shut = False

        def act(call, stopped):
            threading.Thread(target=on_the_way, daemon=True).start()
            arm, (x, y, z), down = self.places[0]
            self.assertIn("on hold", call("move", steps=[{"left": {"x": x, "y": y, "z": z + self.table, "down": down}}], slow=True))
        self.assertIn("guard is open", self.work(act)["note"])
        self.assertFalse(self.robot.pair.resting())
        self.cell.shut = True
        self.robot.back(True)
        self.wait("back")
        self.assertEqual((self.robot.phase, self.robot.pair.resting()), ("ready", True))


class Seven(Bench, unittest.TestCase):
    name = "fr3"
    places = (0, (0.7, -0.3, 0.05), 60), (0, (0.35, 0.2, 0.02), 90), (0, (0.5, 0.3, 0.3), 45), (0, (0.5, -0.1, 0.02), 90)

    def test_it_refuses_the_edges_of_the_cell_and_itself(self):
        for place, down, why in (((0.5, 0, -0.01), 90, "the left hand would touch the table"), ((0.48, 0.51, 0.1), 90, "the left hand would touch the left wall"),
                                 ((-0.01, -0.02, 0.39), 60, "the left arm would touch itself")):
            self.assertEqual(self.why(0, place, down), why)

    def test_one_arm_has_no_second_hand(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(SystemExit, "no right hand"):
            robot.main([folder, "--practice", "--arms", "fr3", "--cameras", "wrists", "--no-browser"])
        with tempfile.TemporaryDirectory() as folder, unittest.mock.patch("station.practice.Cell", Blind):
            one = robot.practice(folder, one=True)
            self.addCleanup(one.quit)
        self.assertEqual((one.reach.arm, one.eyes.views), (YAM, ("above", "wrist")))


class SevenTwice(Bench, unittest.TestCase):
    name = "fr3duo"
    places = (0, (0.6, 0.3, 0.05), 60), (1, (0.55, -0.4, 0.02), 90), (0, (0.55, 0.1, 0.02), 90), (1, (0.7, -0.3, 0.15), 45)

    def test_it_refuses_the_other_arm_itself_the_mount_and_the_edges_of_the_cell(self):
        for arm, place, down, why in ((0, (0.55, 0.1, -0.01), 90, "the left hand would touch the table"), (0, (0.5, 0.71, 0.3), 90, "the left arm would touch the left wall"),
                                      (0, (0.45, -0.38, 0.3), 90, "the two arms would come too close to each other"), (1, (0.45, 0.28, 0.3), 90, "the two arms would come too close to each other"),
                                      (0, (0.04, 0.12, 0.27), 90, "the left arm would touch itself"), (0, (0.12, 0, 0.131), 90, "the left hand would touch the cover")):
            self.assertEqual(self.why(arm, place, down), why, place)

    def test_the_right_arm_is_the_left_one_in_a_mirror(self):
        (a, *_), (b, *_) = self.reach.hands(self.start)
        self.assertLess(max(abs(p - q) for p, q in zip(a, (b[0], self.arm.right[1] - b[1], b[2]))), 0.001)


class Five(Bench, unittest.TestCase):
    name, lift, put = "so101", dict(z=0.09, down=70), 50
    places = (0, (0.28, 0.1, 0.05), 60), (0, (0.2, 0.15, 0.02), 90), (1, (0.25, -0.3, 0.04), 70), (0, (0.2, 0.0, 0.02), 90)

    def test_it_refuses_the_other_arm_itself_and_the_edges_of_the_cell(self):
        self.assertEqual(self.why(0, (0.2, 0.1, -0.01)), "the left hand would touch the table")
        self.assertEqual(self.why(0, (0.21, -0.32, 0.12), 45), "the two arms would come too close to each other")
        self.assertEqual(self.gap.why([-1.5, 1.0, -0.8, 0.5, -1.6, 1.0, *self.start[6:]]), "the left hand would touch the left wall")
        self.assertEqual(self.gap.why([0, -1.2, 1.2, 1.2, 1.57, 1.0, *self.start[6:]]), "the left arm would touch itself")

    def test_it_is_only_asked_for_what_five_joints_can_do(self):
        place = (0.24, 0.12, 0.05)
        for turn in (60, 0, -45):  # straight down its fingers close every way
            rows, _ = self.reach.path(self.start, {0: ((0.2, 0.1, 0.03), 90, turn, 0)})
            off = (self.reach.hands(rows[-1])[0][2] - turn + 90) % 180 - 90
            self.assertLess(abs(off), 1, turn)
        with self.assertRaisesRegex(Unreachable, "only point away from its foot"):
            self.reach.path(self.start, {0: (place, 60, self.reach.bearing(0, place) + 30, 0)})
        twist = self.reach.hands(self.reach.path(self.start, {0: (place, 60, self.reach.bearing(0, place), 40)})[0][-1])[0][3]
        self.assertLess(abs(twist - 40), 8)

        def act(call, stopped):
            said = call("move", steps=[{"left": {"x": 0.24, "y": 0.12, "z": 0.05, "down": 60, "turn": 80}}])
            self.assertRegex(said, "cannot get to .* with down 60 and turn 80. It can with .*down 70 with turn 3")
            self.assertNotIn("Nothing moved", call("move", steps=[{"left": {"x": 0.24, "y": 0.12, "z": 0.05, "down": 60}}, {"left": {"y": -0.1}}, {"left": {"x": 0.2}}]))
            call("finish", done=False, note="Only tried")
        self.assertEqual(self.work(act)["note"], "Only tried")


if __name__ == "__main__":
    unittest.main()
