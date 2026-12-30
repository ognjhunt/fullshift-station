"""Offline Python binding contract. No robot address, connection or robot constructor."""

from types import SimpleNamespace as Sample
import unittest

from station.files import Trouble
from station.readback import Reader

try:
    import pylibfranka as vendor
except ImportError as error:
    raise unittest.SkipTest("Optional pylibfranka 0.21.3 on Python 3.12") from error


def reader():
    return Reader("fr3", "FR3", [(-3.0, 3.0)] * 7, 0.1)


class Binding(unittest.TestCase):
    def test_readback_api(self):
        for cls, fields in (
            (vendor.Robot, ["read_once"]),
            (vendor.Gripper, ["read_once"]),
            (vendor.RobotState, ["current_errors", "time", "q", "robot_mode"]),
            (vendor.GripperState, ["time", "width", "max_width"]),
            (vendor.Duration, ["to_sec"]),
        ):
            for field in fields:
                self.assertTrue(hasattr(cls, field), (cls, field))

    def test_sdk_modes_and_errors_with_synthetic_state(self):
        for mode in vendor.RobotMode.__members__.values():
            state = Sample(
                current_errors=vendor.Errors(), robot_mode=mode, q=[0.125] * 7, time=Sample(to_sec=lambda: 20)
            )
            status = Sample(width=0.031, max_width=0.08, time=Sample(to_sec=lambda: 20))
            arm = Sample(read_once=lambda: state)
            hand = Sample(read_once=lambda: status)
            r = reader()
            if mode in (vendor.RobotMode.Idle, vendor.RobotMode.Move):
                f = r.poll(arm, "FR3", 1, hand)
                self.assertEqual(f.grip, 0.031)
                self.assertEqual(f.radians, (0.125,) * 7)
                state.time = Sample(to_sec=lambda: 20.01)
                with self.assertRaises(Trouble):
                    r.poll(arm, "FR3", 1.01, hand)  # the hand did not update
            else:
                with self.assertRaises(Trouble):
                    r.poll(arm, "FR3", 1, hand)
            self.assertTrue(r.stopped)
