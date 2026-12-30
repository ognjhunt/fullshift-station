import importlib.util
import unittest

from station.files import Trouble
from station.openyam_sim import simulation


@unittest.skipUnless(importlib.util.find_spec("anvil"), "Optional Anvil simulation environment")
class VendorSimulation(unittest.TestCase):
    def test_controller(self):
        for count in [1, 2]:
            with self.subTest(count=count), simulation(count) as rig:
                start = rig.read()
                q = start.q
                with self.assertRaises(Trouble):
                    rig.step(q, [0.035] * count)
                rig.claim()
                with self.assertRaises(Trouble):
                    rig.claim()
                with self.assertRaises(Trouble):
                    rig.step(q, [])
                index = start.arms[0].joints[0].actuator
                q[index] += 0.04
                tick = rig.runtime.latest().ticks
                for _ in range(210):
                    end = rig.step(q, [0.035] * count)
                self.assertEqual(end.ticks - tick, 210)
                self.assertAlmostEqual(end.q_commanded[index], q[index], places=3)
                self.assertGreater(abs(end.q[index] - start.q[index]), 0.001)
                self.assertTrue(all(0.015 < a.gripper.opening_m < 0.04 for a in end.arms))
                self.assertTrue(all(a.gripper.status_name == "Enabled" for a in end.arms))
                with self.assertRaises(Trouble):
                    rig.read()
                rig.stop()
                self.assertIsNone(rig.runtime.active())
                with self.assertRaises(Trouble):
                    rig.step(q, [0.035] * count)
