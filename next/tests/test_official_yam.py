"""Optional manufacturer solver tests, disconnected from the application."""

import importlib.util
import unittest
from unittest.mock import patch
from station.yam import YAM, Gap, Unreachable
from station.official_yam import OfficialReach


@unittest.skipUnless(importlib.util.find_spec("mink") and importlib.util.find_spec("quadprog"), "I2RT IK dependencies")
class Manufacturer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.04, right=YAM.right, room=YAM.room, blocks=YAM.blocks, arm=YAM)
        cls.s = OfficialReach(cls.gap)

    def test_both_hands(self):
        import numpy as np

        target = [0.12, 0.9, 1.0, 0.12, 0.15, 0, 0.5] * 2
        for hand in (0, 1):
            seed = list(target)
            seed[7 * hand] += 0.04
            self.s._place(target)
            site = self.s.sites[hand]
            p = self.s.data.site_xpos[site].copy()
            r = self.s.data.site_xmat[site].copy().reshape(3, 3)
            out = self.s._solve(seed, hand, p, r)
            self.assertIsNotNone(out)
            with patch.object(self.s.solver, "ik", return_value=(True, np.zeros(8))):
                self.assertIsNone(self.s._solve(seed, hand, p, r))
            self.assertIsNone(self.s._solve(seed, hand, p + np.array([3.0, 0.0, 0.0]), r))

    def test_path_and_obstruction(self):
        start = [0, 0.9, 1.0, 0.12, 0.15, 0, 0.5] * 2
        goals = {k: ((p[0] + 0.02, p[1], p[2]), *angles) for k, (p, *angles) in enumerate(self.s.hands(start))}
        rows, _ = self.s.path(start, goals)
        self.assertTrue(rows)
        with patch.object(self.s, "gap", side_effect=[True, False]), self.assertRaises(Unreachable):
            self.s.path(start, goals)

    def test_incompatible_gripper(self):
        with patch.object(self.gap, "gripper", "other"), self.assertRaises(ValueError):
            OfficialReach(self.gap)
