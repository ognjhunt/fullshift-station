"""The same tools with another arm and with other cameras. Simulated physics, draws nothing.

    pip install i2rt==1.4.11 mujoco-menagerie==2026.12.10

The second brings the UR5e, 3 MB that it fetches once. Without it only the tests of the cameras run.
"""

import contextlib
import io
import tempfile
import threading
import time
import unittest
import unittest.mock

from .test_agent_sdk import Blind, Script  # skips this file too without the maker's SDK

from station import agent, robot
from station.arms import ARMS, LAYOUTS, UR5E, YAM, YAMBOX, Missing
from station.yam import Gap, Reach, Unreachable


def cell_for(arm, cameras):
    ahead, left = arm.work
    return Blind(Gap(gap=0.04, right=arm.right, room=arm.room, blocks=arm.blocks, arm=arm), {
        "red block": dict(kind="block", colour="red", at=(0.36 + ahead, -0.1 + left)),
        "tray": dict(kind="tray", colour="white", at=(0.36 + ahead, -0.32 + left), size=0.24)}, cameras=cameras)


class Bench(unittest.TestCase):
    arm = YAM

    @classmethod
    def setUpClass(cls):
        try:
            cls.gap = Gap(gap=0.04, right=cls.arm.right, room=cls.arm.room, blocks=cls.arm.blocks, arm=cls.arm)
        except Missing as why:
            raise unittest.SkipTest(str(why))
        cls.reach, cls.start = Reach(cls.gap), [*cls.arm.home, 1.0] * 2

    def work(self, cameras, act):
        """One try, where the AI is `act`. Returns what is kept of it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cell, self.script = cell_for(self.arm, cameras), Script(act)
        self.robot = robot.Robot(folder.name, self.cell.run().arms, self.cell, self.gap, self.reach, lambda: self.cell.shut,
                                 right=self.arm.right, brain=self.script, practice=self.cell)
        self.addCleanup(self.robot.quit)
        self.robot.job.write(title="Tidy", do="Put the red block in the tray.")
        self.robot.start()
        self.wait("running")
        return self.robot.tries()[-1]

    def wait(self, phase):
        end = time.monotonic() + 40
        while self.robot.phase == phase:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        if self.script.wrong:
            raise self.script.wrong

    def tidy(self, call, stopped):
        """Pick the block up and put it in the tray, with words that every arm understands."""
        x, y, _ = self.cell.where("red block")
        tray = self.cell.things["tray"]["at"]
        self.assertIn(f"x {x:.3f}, y {y:.3f}", call("where", view=self.cell.views[-1], points=[[1, 1]]))
        self.assertIn("left hand cannot get to", call("move", steps=[{"left": {"x": 1.2}}]))
        self.assertIn("would touch the table", call("move", steps=[{"left": {"x": x, "y": y, "z": -0.02, "down": 90}}]))
        self.assertIn("it holds something", call("move", steps=[
            {"left": {"x": x, "y": y, "z": 0.12, "down": 90}}, {"left": {"z": 0.02}}, {"left": {"open": 0}}, {"left": {"z": 0.15}}]))
        self.assertGreater(self.cell.where("red block")[2], 0.1)
        self.assertNotIn("Nothing moved", call("move", steps=[
            {"left": {"x": tray[0], "y": tray[1], "z": 0.15, "down": 60}}, {"left": {"z": 0.05}}, {"left": {"open": 80}}, {"left": {"z": 0.17}}]))
        self.assertIn("back in their start pose", call("finish", done=True, note="It lies in the tray."))


class OtherArm(Bench):
    arm = UR5E

    def test_it_reaches_what_lies_before_it(self):
        for arm, place, down in ((0, (0.48, -0.23, 0.02), 90), (1, (0.48, -0.45, 0.05), 90), (0, (0.75, 0.1, 0.1), 60), (1, (0.4, -1.2, 0.3), 20)):
            turn = 0.0 if down == 90 else self.reach.bearing(arm, place)
            rows, _ = self.reach.path(self.start, {arm: (place, down, turn, 0)})
            there, *lean = self.reach.hands(rows[-1])[arm]
            self.assertLess(max(abs(a - b) for a, b in zip(there, place)), 0.001, place)
            self.assertLess(max(abs(a - b) for a, b in zip(lean, (down, turn, 0))), 1.0, place)
            self.assertIsNone(self.gap.why(rows[-1]), place)
            for before, row in zip([self.start, *rows], rows):
                self.assertLessEqual(max(abs(a - b) for a, b in zip(before, row)), self.arm.step)
        with self.assertRaises(Unreachable):
            self.reach.path(self.start, {0: ((1.1, 0, 0.1), 90, 0, 0)})

    def test_it_knows_the_other_arm_and_the_edges_of_the_cell(self):
        inward = lambda angle: [-angle, -1.0, 1.4, -1.97, -1.57, 0, 1, angle, -1.0, 1.4, -1.97, -1.57, 0, 1]
        self.assertEqual([self.gap(inward(a)) for a in (-0.3, 0, 0.3, 0.6)], [True, True, True, False])
        self.assertEqual(self.gap.why(inward(0.6)), "the two arms would come too close to each other")
        for place, why in (((0.5, 0, -0.01), "the left hand would touch the table"), ((0.3, 0.48, 0.2), "the left hand would touch the left wall"),
                           ((0.15, -0.85, 0.2), "the two arms would come too close to each other")):
            joints = self.reach._anywhere(self.start, 0, place, self.reach._axes(90, 0, 0))
            self.assertEqual(self.gap.why(joints + self.start[6:]), why)
        self.assertIsNone(self.gap.why(self.start))
        self.assertNotEqual(self.gap.settings, Gap(gap=0.04, right=self.arm.right, room=self.arm.room).settings)  # another approval

    def test_a_whole_job(self):
        last = self.work("wrists", self.tidy)
        self.assertEqual((last["done"], last["fault"], last["truth"], last["arms"]), (True, None, {"red block": True}, UR5E.name))
        self.assertIn(UR5E.feel, self.script.prompt)
        self.assertIn("(0, -0.9, 0)", self.script.prompt)

    def test_an_open_guard_holds_it_and_it_finds_its_way_back(self):
        def on_the_way():
            while max(abs(a - b) for a, b in zip(self.robot.pair.measured(), self.start)) < 0.4:
                time.sleep(0.02)
            self.cell.shut = False

        def act(call, stopped):
            threading.Thread(target=on_the_way, daemon=True).start()
            self.assertIn("on hold", call("move", steps=[{"left": {"x": 0.6, "z": 0.1}}], slow=True))
        self.assertIn("guard is open", self.work("above", act)["note"])
        self.assertFalse(self.robot.pair.resting())
        self.cell.shut = True
        self.robot.back(True)
        self.wait("back")
        self.assertEqual((self.robot.phase, self.robot.pair.resting()), ("ready", True))


class ReadyMadeBox(Bench):
    arm = YAMBOX

    def test_a_whole_job_beside_the_post(self):
        across = {self.gap.why([*self.start[:7], turn / 10, lift, bend, 0, 0, 0, 1.0]) for turn in range(8, 18) for lift, bend in ((1.6, 0.4), (0.9, 0.2))}
        self.assertTrue(any("camera post" in (why or "") or "housing" in (why or "") for why in across), across)
        last = self.work("wrists", self.tidy)
        self.assertEqual((last["done"], last["fault"], last["truth"], last["arms"]), (True, None, {"red block": True}, "I2RT YAM Box"))


class Turned(Bench):
    def test_no_hand_arrives_the_wrong_way_round(self):
        import numpy as np

        chance, right = np.random.default_rng(5), 0
        there = [((0.15, -0.3, 0.25), 60, 64, 0)] + [((chance.uniform(0.12, 0.5), chance.uniform(-0.95, -0.25), chance.uniform(0.02, 0.35)),
                                                      chance.uniform(0, 90), chance.uniform(-180, 180), 0) for _ in range(60)]
        for goal in there:
            try:
                rows, _ = self.reach.path(self.start, {1: goal})
            except Unreachable:
                continue
            self.reach._place(rows[-1])
            now, wanted = self.reach.data.site_xmat[self.reach.sites[1]].reshape(3, 3), self.reach._axes(*goal[1:])
            off = max(np.trace(now.T @ (wanted * np.array([way, way, 1]))) for way in (1, -1))  # two fingers are the same half a turn on
            self.assertGreater(off, 2.999, goal)
            right += 1
        self.assertGreater(right, 10)


class OtherCameras(Bench):
    def test_a_whole_job_with_a_camera_beside_the_table(self):
        def act(call, stopped):
            self.assertEqual(call("look").count("<picture>"), 2)
            self.assertIn("(above, side)", call("where", view="wrist", points=[[1, 1]]))
            self.tidy(call, stopped)
        last = self.work("side", act)
        self.assertEqual((last["done"], last["fault"], last["truth"], last["cameras"]), (True, None, {"red block": True}, ["above", "side"]))
        self.assertIn('"side" stands at the left edge', self.script.prompt)
        self.assertNotIn("wrist", self.script.prompt)
        self.assertEqual(self.robot.state()["views"], ["above", "side"])
        with unittest.mock.patch.object(self.cell, "words", LAYOUTS["wrists"]["words"]):
            self.assertNotEqual(self.robot._words(), last["words"])  # with other cameras the count starts again

    def test_the_words_are_true(self):
        """What the AI is told of a picture is how the camera stands."""
        for arm in ARMS.values():
            for name, layout in LAYOUTS.items():
                self.assertEqual(next(iter(layout["views"])), "above")  # the photos of a job come from it
                self.assertTrue(all(f'"{view}"' in layout["words"] for view in layout["views"]), name)
                self.assertEqual(agent.tools(layout["views"])[2]["inputSchema"]["properties"]["view"]["enum"], list(layout["views"]))
                try:
                    cell = cell_for(arm, name)
                except Missing as why:
                    self.skipTest(str(why))
                self.addCleanup(cell.close)
                cell.mujoco.mj_forward(cell.model, cell.data)
                for view in layout["views"]:
                    right, up, back = cell.data.camera(view).xmat.reshape(3, 3).T
                    if view == "above":
                        self.assertGreater(min(up[0], -right[1], back[2]), 0.49)
                    if view == "side":
                        self.assertGreater(min(up[2], -right[0], back[1]), 0.8)
                        self.assertGreater(cell.data.camera(view).xpos[1], arm.room[1][1])  # out of the arms' way

    def test_what_is_missing_or_makes_no_sense_is_said_plainly(self):
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(io.StringIO()) as said:
            with unittest.mock.patch.dict("sys.modules", mujoco_menagerie=None), self.assertRaisesRegex(SystemExit, "pip install mujoco-menagerie"):
                robot.main([folder, "--practice", "--arms", "ur5e", "--no-browser"])
            for words in ([folder, "--arms", "ur5e"], [folder, "--cameras", "side"], [folder, "--practice", "--arms", "none"]):
                with self.assertRaises(SystemExit):
                    robot.main(words)
        self.assertIn("Real arms and cameras are what cell.json says", said.getvalue())


del Bench  # it is only what the others share


if __name__ == "__main__":
    unittest.main()
