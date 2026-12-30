"""The arms that benchmarks use, two of each, at the same job with the same tools. Simulated physics, draws nothing.

    pip install i2rt==1.4.11 mujoco-menagerie==2026.12.10

The second fetches each model once, 4 to 32 MB. An arm whose model is missing is skipped.
"""

import tempfile
import threading
import time
import unittest

from .test_agent_sdk import Blind, Script  # skips this file too without the maker's SDK

from station import robot, setups
from station.arms import ALOHA, ARMS, ARX, LITE6, PIPER, Missing
from station.robot import gap_of
from station.yam import Gap, Reach


class Bench(unittest.TestCase):
    itself = (0.05, 0.05, 0.03, 90)  # a place so near its own foot that it would touch itself, and how far down it points
    beside = (0.1, 0.44, 0.2)  # a place at the left wall

    @classmethod
    def setUpClass(cls):
        arm = cls.arm
        try:
            cls.gap = Gap(gap=0.04, right=arm.right, turn=arm.turn, room=arm.room, arm=arm)
        except Missing as why:
            raise unittest.SkipTest(str(why))
        cls.reach, cls.start = Reach(cls.gap), [*arm.home, 1.0] * 2

    def work(self, act):
        """One try, where the AI is `act`. Returns what is kept of it."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ahead, left = self.arm.work
        self.cell, self.script = Blind(self.gap, {
            "red block": dict(kind="block", colour="red", at=(0.36 + ahead, -0.1 + left), size=self.arm.size),
            "tray": dict(kind="tray", colour="white", at=(0.36 + ahead, -0.32 + left), size=0.24)}), Script(act)
        self.robot = robot.Robot(folder.name, self.cell.run().arms, self.cell, self.gap, self.reach, lambda: self.cell.shut,
                                 right=self.arm.right, brain=self.script, practice=self.cell)
        self.addCleanup(self.robot.quit)
        self.robot.job.write(title="Tidy", do="Put the red block in the tray.")
        self.robot.start()
        self.wait("running")
        return self.robot.tries()[-1]

    def wait(self, phase):
        end = time.monotonic() + 50
        while self.robot.phase == phase:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        if self.script.wrong:
            raise self.script.wrong

    def test_a_whole_job_and_what_it_refuses(self):
        def act(call, stopped):
            (x, y, _), (a, b) = self.cell.where("red block"), self.cell.things["tray"]["at"]
            grip, wide = self.arm.size / 2, int(1000 * (self.arm.shut + self.reach.opening))
            low = {"x": x, "y": y, "z": grip, "down": 90}
            near = dict(zip(("x", "y", "z", "down"), self.itself))
            middle = {"x": self.arm.right[0] / 2 or 0.3, "y": self.arm.right[1] / 2, "z": 0.1, "down": 60}
            for steps, why in (([{"left": {**low, "z": -0.02}}], "would touch the table"),
                               ([{"left": dict(zip("xyz", self.beside), down=45)}], "would touch the left wall"),
                               ([{"left": near}], "the left arm would touch itself"),
                               ([{"left": middle, "right": {**middle, "z": 0.12}}], "the two arms would come too close"),
                               ([{"left": {"x": 1.5}}], "left hand cannot get to")):
                self.assertIn(why, call("move", steps=steps), self.arm.name)
            self.assertTrue(self.robot.pair.resting())  # nothing has moved
            self.assertIn("it holds something", call("move", steps=[
                {"left": {**low, "z": 0.12}}, {"left": {"z": grip}}, {"left": {"open": 0}}, {"left": {"z": 0.12}}]))
            self.assertGreater(self.cell.where("red block")[2], 0.08)
            self.assertNotIn("Nothing moved", call("move", steps=[
                {"left": {"x": a, "y": b, "z": 0.14, "down": 60}}, {"left": {"z": 0.05}}, {"left": {"open": wide}}, {"left": {"z": 0.15}}]))
            self.assertIn("back in their start pose", call("finish", done=True, note="It lies in the tray."))
        last = self.work(act)
        self.assertEqual((last["done"], last["fault"], last["truth"], last["arms"]), (True, None, {"red block": True}, self.arm.name))
        self.assertIn(self.arm.feel, self.script.prompt)

    def test_an_open_guard_holds_it_and_it_finds_its_way_back(self):
        def on_the_way():
            while max(abs(a - b) for a, b in zip(self.robot.pair.measured(), self.start)) < 0.4:
                time.sleep(0.02)
            self.cell.shut = False

        def act(call, stopped):
            threading.Thread(target=on_the_way, daemon=True).start()
            x, y, _ = self.cell.where("red block")
            self.assertIn("on hold", call("move", steps=[{"left": {"x": x, "y": y, "z": 0.1, "down": 90}}], slow=True))
        self.assertIn("guard is open", self.work(act)["note"])
        self.assertFalse(self.robot.pair.resting())
        held = self.robot.pair.measured()
        time.sleep(0.5)
        self.assertLess(max(abs(a - b) for a, b in zip(held, self.robot.pair.measured())), 0.05)
        self.cell.shut = True
        self.robot.back(True)
        self.wait("back")
        self.assertEqual((self.robot.phase, self.robot.pair.resting()), ("ready", True))

    def test_the_fingers_are_as_far_apart_as_the_ai_is_told(self):
        import numpy as np

        for share in (0.5, 1.0):
            self.reach._place([*self.arm.home, share] * 2)
            model, data, site, hit, far = self.gap.model, self.reach.data, self.reach.sites[0], np.zeros(1, np.int32), 0
            for way in (1, -1):  # by the maker's own shape of the fingers, seen from the point between their tips
                far += self.gap.mujoco.mj_ray(model, data, data.site_xpos[site], way * data.site_xmat[site][[0, 3, 6]], None, 1, -1, hit)
                self.assertIn("left_tip", model.body(model.geom_bodyid[hit[0]]).name)
            self.assertAlmostEqual(far, self.arm.shut + share * self.reach.opening, delta=0.002, msg=share)

    def test_both_hands_reach_what_lies_before_them(self):
        foot, faces = self.arm.right[:2], -1 if self.arm.turn else 1
        for arm in (0, 1):
            for x, y, z, down in ((0.25, 0.05, 0.02, 90), (0.25, -0.1, 0.1, 90), (0.35, 0.15, 0.05, 60), (0.3, 0, 0.3, 20)):
                place = (foot[0] + faces * x, foot[1] + faces * y, z) if arm else (x, y, z)
                turn = 0.0 if down == 90 else self.reach.bearing(arm, place)
                rows, _ = self.reach.path(self.start, {arm: (place, down, turn, 0)})
                there, *lean = self.reach.hands(rows[-1])[arm]
                self.assertLess(max(abs(a - b) for a, b in zip(there, place)), 0.001, (arm, place))
                self.assertLess(max(abs((a - b + 180) % 360 - 180) for a, b in zip(lean, (down, turn, 0))), 1.0, (arm, place))
                self.assertIsNone(self.gap.why(rows[-1]), (arm, place))
                for before, row in zip([self.start, *rows], rows):
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(before, row)), self.arm.step)

    def test_its_setup_stands_as_it_does_in_practice(self):
        name = next(name for name, one in setups.SETUPS.items() if ARMS[one["arm"]] is self.arm)
        gap = gap_of(setups.full({"setup": name}))
        self.assertEqual((gap.arm, gap.right, gap.turn, gap.room), (self.arm, self.arm.right, self.arm.turn, self.arm.room))
        self.assertIsNone(gap.why(self.start))


class Piper(Bench):
    arm, itself = PIPER, (0.05, 0, 0.03, 90)


class Arx(Bench):
    arm = ARX

    def test_its_hand_stays_out_of_its_own_arm(self):
        into = [-0.816, 0.837, 0.493, -1.157, 0.234, 1.644, 1.0]  # 13 mm deep, and allowed while each part was only a rod
        self.assertEqual(self.gap.why([*into, *self.start[7:]]), "the left arm would touch itself")


class Aloha(Bench):
    arm, beside = ALOHA, (0.2, 0.59, 0.2)


class Lite6(Bench):
    arm, beside = LITE6, (0.1, 0.49, 0.2)


del Bench  # it is only what the others share


if __name__ == "__main__":
    unittest.main()
