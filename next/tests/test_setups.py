"""The setups that Station knows: what a short cell.json becomes, what still has to be measured, and what is refused."""

import json
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import brains, setups
from station.arms import ARMS
from station.files import write_json
from .bench import unittest


class Setups(unittest.TestCase):
    def test_a_name_is_enough_and_what_differs_is_laid_over_it(self):
        cell = setups.full({"setup": "yam-box", "cameras": {"above": {"source": "/dev/video2"}, "wrist2": None, "hall": {"source": "rtsp://10.0.0.5/live"}},
                            "room": [[-0.3, 0.6], [-0.9, 0.3], [0, 1]], "measured": ["room"]})
        self.assertEqual((cell["title"], cell["arm"], cell["room"][0]), ("I2RT YAM Box", "yambox", [-0.3, 0.6]))
        self.assertEqual({k: v["source"] for k, v in cell["cameras"].items()}, {"above": "/dev/video2", "wrist": "realsense", "hall": "rtsp://10.0.0.5/live"})
        self.assertEqual(cell["cameras"]["wrist"]["on"], "left")
        self.assertEqual((cell["measured"], cell["known"]), (["room"], None))
        self.assertEqual(setups.SETUPS["yam-box"]["cameras"]["above"]["source"], "/dev/video0")  # the list itself stays as it is

    def test_a_ruler_is_only_for_a_setup_that_nobody_knows(self):
        for name in set(setups.SETUPS) - {"own"}:
            self.assertEqual(setups.unmeasured(setups.full({"setup": name})), {})
        own = {"setup": "own", "blocks": [["post", [-0.1, 0], [-0.3, -0.2], [0, 1]]]}
        self.assertEqual(list(setups.unmeasured(setups.full(own))), ["right_foot", "room", "blocks"])
        self.assertEqual(list(setups.unmeasured(setups.full({**own, "measured": ["room"], "arms": 1, "ports": ["can0"]}))), ["blocks"])

    def test_every_setup_is_whole(self):
        for name in setups.SETUPS:
            cell = setups.full({"setup": name})
            self.assertIn(cell["arm"], ARMS)
            self.assertTrue(cell["driver"] in setups.DRIVERS and cell["cameras"] and cell["title"] and cell["tried"])
            json.dumps(cell)

    def test_what_makes_no_sense_is_said_plainly(self):
        for wrong, why in ((None, "Say which"), ({}, "Say which"), ({"setup": "spaceship"}, "two-yams"), ({"setup": "abc-box", "colour": 1}, "colour"),
                           ({"setup": "abc-box", "arms": 3}, "one or two"), ({"setup": "abc-box", "ports": ["can0"]}, "its port"), ({"setup": "own", "arm": "none"}, "known kind"),
                           ({"setup": "own", "cameras": []}, "cameras")):
            with self.assertRaisesRegex(ValueError, why, msg=wrong):
                setups.full(wrong)

    def test_what_is_plugged_in_has_to_be_what_was_said(self):
        closed = []

        class Arm:
            def __init__(self, port, right=True):
                self.port, self.right = port, right

            wrong = lambda self, cell: None if self.right else "an arm says that it is big_yam."
            close = lambda self: closed.append(self.port)
        cell, gap = setups.full({"setup": "abc-box"}), SimpleNamespace(arm=ARMS["yam"])
        with patch.dict(setups.DRIVERS, yam=lambda port, cell: Arm(port)):
            self.assertEqual([arm.port for arm in setups.open_arms(cell, gap)], ["can0", "can1"])
            left, nobody = setups.open_arms(setups.full({"setup": "one-yam"}), gap)
        self.assertEqual((left.port, nobody.read(), nobody.state()), ("can0", [0.0] * 6 + [1.0], "responding"))
        nobody.send([1] * 7)
        self.assertEqual(nobody.read(), [1.0] * 7)
        with patch.dict(setups.DRIVERS, yam=lambda port, cell: Arm(port, port == "can0")), self.assertRaisesRegex(ValueError, "not the setup I2RT ABC Box: an arm says"):
            setups.open_arms(cell, gap)
        self.assertEqual(closed, ["can0", "can1"])

    def test_another_makers_driver_is_a_name_in_the_file(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(sys, "path", [folder, *sys.path]):
            (Path(folder) / "my_arm.py").write_text("class Arm:\n    close = lambda self: None\n\ndef open(port, cell):\n    arm = Arm()\n    arm.port = port\n    return arm\n")
            cell = setups.full({"setup": "own", "driver": "my_arm:open", "ports": ["left", "right"]})
            self.assertEqual([arm.port for arm in setups.open_arms(cell, None)], ["left", "right"])
        with self.assertRaisesRegex(ValueError, "cannot be loaded"):
            setups.open_arms(setups.full({"setup": "own", "driver": "nowhere:open"}), None)

    def test_a_camera_without_a_number_is_found_when_there_is_no_doubt(self):
        there = ["111", "222", "333"]
        rs = SimpleNamespace(camera_info=SimpleNamespace(serial_number=1), context=lambda: SimpleNamespace(
            query_devices=lambda: [SimpleNamespace(get_info=lambda _, one=one: one) for one in there]))
        with patch.dict(sys.modules, pyrealsense2=rs):
            cell = setups.full({"setup": "abc-box", "cameras": {"above": {"source": "realsense:111"}, "wrist": {"source": "realsense:333"}}})
            setups.find_cameras(cell)
            self.assertEqual(cell["cameras"]["wrist2"]["source"], "realsense:222")
            with self.assertRaisesRegex(ValueError, "which camera is which.*realsense:111, realsense:222, realsense:333"):
                setups.find_cameras(setups.full({"setup": "abc-box"}))

    @unittest.skipUnless(find_spec("numpy"), "The cameras need NumPy")
    def test_what_does_not_start_is_said_in_one_line(self):
        from station import eyes, robot

        with tempfile.TemporaryDirectory() as folder:
            write_json(Path(folder) / "cell.json", {"setup": "abc-box", "cameras": {n: {"source": f"realsense:{n}"} for n in ("above", "wrist", "wrist2")}})
            with patch.object(robot, "gap_of"), patch("station.yam.Reach"), patch.object(robot, "Line") as guard, \
                    patch.object(setups, "open_arms", side_effect=RuntimeError("motor 1 is silent")) as arms, \
                    patch.object(eyes, "_open", side_effect=RuntimeError("No device connected")):
                with self.assertRaisesRegex(SystemExit, "did not start. motor 1 is silent"):
                    robot.real(folder)
                arms.side_effect = None
                with self.assertRaisesRegex(SystemExit, 'did not start. The camera "above" .realsense:above. does not open: No device connected'):
                    robot.real(folder)
                guard.side_effect = OSError(2, "could not open port")
                with self.assertRaisesRegex(SystemExit, "did not start. The guard's plug does not open"):
                    robot.real(folder)

    def test_the_office_says_which_setup_a_robot_is(self):
        from station import fullshift

        with tempfile.TemporaryDirectory() as folder:
            write_json(Path(folder) / ".fullshift.json", {"key": "a" * 64 + ".b"}, private=True)
            self.assertIsNone(brains.told(folder))
            with patch.object(fullshift, "ask", return_value=(200, {"ai": None, "setup": "abc-box"})):
                self.assertTrue(brains.ask_office(folder, "ready", []))
            self.assertEqual(brains.told(folder), "abc-box")


if __name__ == "__main__":
    unittest.main()
