"""PiPER SDK feedback only. No CAN bus is created or contacted."""

import math
import struct
import unittest

from station.files import Trouble
from station.readback import Reader, PiperFrames

try:
    from can import Message
    from piper_sdk.piper_msgs.msg_v2 import CanIDPiper as IDs
except ImportError as missing:
    raise unittest.SkipTest("Install piper-sdk 0.6.2 and python-can 4.5.0") from missing


def feedback():
    return [
        (IDs.ARM_STATUS_FEEDBACK, bytes(8)),
        (IDs.ARM_JOINT_FEEDBACK_12, struct.pack(">ii", 90000, -45000)),
        (IDs.ARM_JOINT_FEEDBACK_34, struct.pack(">ii", 30000, 60000)),
        (IDs.ARM_JOINT_FEEDBACK_56, struct.pack(">ii", -1000, 2000)),
        (IDs.ARM_GRIPPER_FEEDBACK, struct.pack(">ihBB", 20000, 0, 0xC0, 0)),
    ]


def message(row, stamp=10, channel="recording"):
    return Message(
        timestamp=stamp, channel=channel, arbitration_id=row[0].value, is_extended_id=False, data=row[1]
    )


def reader():
    return Reader("piper", "test", [(-3.0, 3.0)] * 6, 0.1)


class VendorFrames(unittest.TestCase):
    def test_real_decoder_without_a_bus(self):
        p, r = PiperFrames("recording"), reader()
        for t in [10, 10.01]:
            for row in reversed(feedback()):
                self.assertTrue(p.feed(message(row, t)))
            f = r.poll(p, "test", t + 0.001)
            self.assertEqual(f.unit, "m")
            self.assertAlmostEqual(f.grip, 0.02)
            self.assertEqual(f.radians, tuple(map(math.radians, [90, -45, 30, 60, -1, 2])))
        r.close()
        with self.assertRaises(Trouble):
            r.poll(p, "test", 10.02)

    def test_empty_missing_or_stale_frame_never_counts_as_feedback(self):
        for missing in range(5):
            for stale in (None, 0.5, 10.1):
                p = PiperFrames("recording")
                for i, row in enumerate(feedback()):
                    if i != missing or stale:
                        p.feed(message(row, stale if i == missing else 10))
                with self.assertRaises(Trouble):
                    reader().poll(p, "test", 10.01)
        with self.assertRaises(Trouble):
            reader().poll(PiperFrames("recording"), "test", 0.01)

    def test_silent_joint_pair_cannot_hide_behind_newer_pairs(self):
        p, r = PiperFrames("recording"), reader()
        for row in feedback():
            p.feed(message(row))
        r.poll(p, "test", 10)
        for i, row in enumerate(feedback()):
            if i != 2:
                p.feed(message(row, 10.01))
        with self.assertRaises(Trouble):
            r.poll(p, "test", 10.02)
        self.assertTrue(r.stopped)

    def test_transient_fault_bad_bus_and_malformed_frames_latch(self):
        first, *_, grip = feedback()
        for bad in [
            message((first[0], bytes(7) + b"\1")),
            message((grip[0], bytes(5))),
            message(grip, channel="other"),
            message(grip, 0),
            message(grip, float("nan")),
            *[message((grip[0], bytes(6) + bytes([1 << bit, 0]))) for bit in range(6)],
        ]:
            p = PiperFrames("recording")
            with self.assertRaises(Trouble):
                p.feed(bad)
            with self.assertRaises(Trouble):
                p.feed(message(first, 11))
            with self.assertRaises(Trouble):
                reader().poll(p, "test", 11)
        p = PiperFrames("recording")
        p.feed(message(first))
        with self.assertRaises(Trouble):
            p.feed(message(first))
