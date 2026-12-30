"""The setups that Station knows: what a short cell.json becomes, what still has to be measured, and what is refused."""

import json
import sys
import tempfile
import threading
import time
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import brains, robot, setups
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
        self.assertEqual(setups.SETUPS["yam-box"]["cameras"]["above"]["source"], "usb")  # the list itself stays as it is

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

    def test_arms_without_a_driver_are_refused_before_anything_is_opened(self):
        for name in ("two-piper", "two-arx", "aloha", "two-lite6"):
            cell = setups.full({"setup": name})
            self.assertEqual((cell["driver"], cell["tried"], cell["right_foot"], cell["right_turn"]),
                             ("none", "simulated", list(ARMS[cell["arm"]].right), ARMS[cell["arm"]].turn))
            with self.assertRaisesRegex(ValueError, f"no driver for this setup yet.*--practice --arms {cell['arm']}"):
                setups.open_arms(cell, None)
            with tempfile.TemporaryDirectory() as folder, patch.object(robot, "gap_of", side_effect=AssertionError), \
                    patch.object(setups, "find_cameras", side_effect=AssertionError):
                write_json(Path(folder) / "cell.json", {"setup": name})
                with self.assertRaisesRegex(SystemExit, "does not start real arms"):
                    robot.real(folder)

    def plugged(self, *numbers, usb=()):
        """These RealSense cameras and USB cameras are plugged in."""
        rs = SimpleNamespace(camera_info=SimpleNamespace(serial_number=1), context=lambda: SimpleNamespace(
            query_devices=lambda: [SimpleNamespace(get_info=lambda _, one=one: one) for one in numbers]))
        return patch.dict(sys.modules, pyrealsense2=rs), patch.object(setups, "find", lambda but: [one for one in usb if not but(one)])

    def look(self, cell, *numbers, usb=()):
        with self.plugged(*numbers, usb=usb)[0], self.plugged(*numbers, usb=usb)[1]:
            cameras, places = setups.find_cameras(setups.full(cell))
        return {name: one["source"] for name, one in cameras.items()}, places

    def test_a_camera_that_nobody_named_waits_until_its_place_is_known(self):
        known = {"above": {"source": "realsense:111"}, "wrist": {"source": "realsense:333"}, "wrist2": {"source": "realsense:222"}}
        whole = {name: one["source"] for name, one in known.items()}
        self.assertEqual(self.look({"setup": "abc-box", "cameras": known}, "111", "222", "333"), (whole, []))
        new = {"unsorted1": "realsense:111", "unsorted2": "realsense:222", "unsorted3": "realsense:333"}
        self.assertEqual(self.look({"setup": "abc-box"}, "111", "222", "333"), (new, ["above", "wrist", "wrist2"]))
        # Another one in place of a broken one. The others keep their places.
        self.assertEqual(self.look({"setup": "abc-box", "cameras": known}, "111", "222", "444"),
                         ({"above": "realsense:111", "wrist2": "realsense:222", "unsorted1": "realsense:444"}, ["wrist"]))
        # A USB camera above, beside two that also show up as USB cameras, and the computer's own one.
        called = {"/dev/video0": "Intel(R) RealSense(TM) Depth Camera 405", "/dev/video6": "Integrated Webcam", "/dev/video8": "HD USB Camera"}
        with patch("station.whichcam.name", called.get):
            self.assertEqual(self.look({"setup": "two-yams"}, "111", "222", usb=called),
                             ({"unsorted1": "realsense:111", "unsorted2": "realsense:222", "unsorted3": "/dev/video8"}, ["above", "wrist", "wrist2"]))

    def test_a_missing_camera_is_said_without_the_name_of_a_file(self):
        for cell, there, why in (({"setup": "abc-box"}, ["111", "222"], "This robot has 3 cameras, and I see 2. Look at the cable"),
                                 ({"setup": "abc-box", "cameras": {name: {"source": f"realsense:{n}"} for n, name in enumerate(("above", "wrist", "wrist2"))}}, ["0", "2"],
                                  "I do not see the camera on the left hand any more. Look at its cable")):
            with self.assertRaisesRegex(ValueError, why) as said:
                self.look(cell, *there)
            self.assertNotRegex(str(said.exception), "json|realsense|/dev")

    @unittest.skipUnless(find_spec("numpy") and find_spec("PIL"), "Needs NumPy and Pillow")
    def test_the_camera_on_a_hand_is_known_by_its_own_fingers(self):
        import numpy as np

        from station import whichcam

        def eyes(fingers, light=1.0, by=None):
            """Three cameras. `fingers` says how much of each picture they cover while a hand closes: {view: (left hand, right hand)}."""
            now = {"hand": None}
            def frames():
                found = {}
                for view, parts in fingers.items():
                    picture = np.full((480, 640, 3), 120, np.uint8)
                    if now["hand"] is not None:
                        picture = (picture * light).astype(np.uint8)
                        picture[: round(480 * parts[now["hand"]])] = 30
                    found[view] = picture
                return found
            looks = whichcam.Hands(SimpleNamespace(views=tuple(fingers), frames=frames))
            for k in (0, 1):
                with looks.during(k):
                    now["hand"] = k
                    time.sleep(0.4)
                now["hand"] = None
            return looks.tell({"wrist": 0, "wrist2": 1})
        clear = dict(a=(0, 0.02), b=(0.02, 0.1), c=(0.1, 0.02))
        self.assertEqual(eyes(clear), {"wrist": "c", "wrist2": "b"})
        self.assertEqual(eyes(clear, light=0.8), {"wrist": "c", "wrist2": "b"})  # a cloud
        self.assertEqual(eyes(dict(clear, a=(0.3, 0.02))), {"wrist2": "b"})  # somebody walked by while the left hand closed
        self.assertEqual(eyes(dict(a=(0, 0), b=(0.02, 0.02), c=(0.02, 0.02))), {})  # nothing is seen large
        self.assertEqual(eyes(dict(clear, c=(0.1, 0.08))), {})  # it moves with both

    @unittest.skipUnless(find_spec("numpy") and find_spec("PIL"), "Needs NumPy and Pillow")
    def test_what_the_robot_saw_and_what_a_person_said_is_kept(self):
        import numpy as np

        from station import eyes, robot
        from station.files import Trouble, read_json

        class Camera:
            read = lambda self: (time.sleep(0.02), (np.zeros((48, 64, 3), np.uint8), None, None))[1]
            close = lambda self: None
        with tempfile.TemporaryDirectory() as folder, patch.object(eyes, "_open", lambda source: Camera()):
            write_json(Path(folder) / "cell.json", {"setup": "abc-box", "cameras": {"above": {"source": "realsense:0", "measured": [[1]], "lens": [1]}}})
            made = robot.Robot.__new__(robot.Robot)  # without its arms
            made.home, made.lock, made.phase, made.pair, made.ready = Path(folder), threading.RLock(), "ready", None, lambda: None
            made.apart = SimpleNamespace(map=None, one=False)
            made.cell, made.places = setups.full(read_json(made.home / "cell.json")), ["above", "wrist", "wrist2"]
            made.eyes = eyes.Eyes({f"unsorted{n}": {"source": f"realsense:{n}"} for n in (1, 2, 3, 4)}, None, lambda: [0.0] * 14)
            self.addCleanup(made.eyes.close)
            with self.assertRaisesRegex(Trouble, "where each camera is"):
                made.awake()  # no Start before that
            made.sort({"wrist": "unsorted3"})
            self.assertEqual((made.places, made.eyes.views), (["above", "wrist2"], ("wrist", "unsorted1", "unsorted2", "unsorted4")))
            for wrong in ("above", {}, {"above": "unsorted1"}, {"above": "unsorted1", "wrist2": "unsorted1"}, {"above": "wrist", "wrist2": "unsorted1"}, {"above": [], "wrist2": "unsorted1"}):
                with self.assertRaisesRegex(Trouble, "for each place", msg=wrong):
                    made.cameras(wrong)
            made.cameras({"wrist2": "unsorted1", "above": "unsorted4"})
            self.assertEqual((made.places, made.eyes.views, set(made.eyes.look())), ([], ("above", "wrist", "wrist2"), {"above", "wrist", "wrist2"}))
            self.assertEqual(read_json(made.home / "cell.json")["cameras"], {"above": {"source": "realsense:4"}, "wrist": {"source": "realsense:3", "on": "left"},
                                                                             "wrist2": {"source": "realsense:1", "on": "right"}})
            with self.assertRaisesRegex(Trouble, "cannot be changed"):
                made.cameras({"above": "wrist"})
            # Somebody said it wrong. What the robot had found out about its cameras does not count any more either.
            made._keep({"known": {"cameras": {}}})
            made.cameras(None)
            self.assertEqual((made.places, made.eyes.views), (["above", "wrist", "wrist2"], ("unsorted1", "unsorted2", "unsorted3")))
            made.cameras({"above": "unsorted1", "wrist": "unsorted3", "wrist2": "unsorted2"})
            kept = read_json(made.home / "cell.json")
            self.assertEqual(({name: one["source"] for name, one in kept["cameras"].items()}, kept["known"], made.eyes.cameras["wrist"]),
                             ({"above": "realsense:4", "wrist": "realsense:1", "wrist2": "realsense:3"}, None, {"source": "realsense:1", "on": "left"}))

    def test_no_controller_without_port_lock(self):
        with patch.object(robot.socket, "socket", side_effect=PermissionError), self.assertRaisesRegex(ValueError, "permissions"):
            robot._take("test-port")
        # Windows Python may omit AF_UNIX altogether. No unlocked fallback.
        with patch.object(robot, "socket", object()), self.assertRaisesRegex(ValueError, "cannot reserve"):
            robot._take("test-port")

    @unittest.skipUnless(find_spec("numpy"), "The cameras need NumPy")
    def test_what_does_not_start_is_said_in_one_line(self):
        from station import eyes, robot

        with tempfile.TemporaryDirectory() as folder:
            write_json(Path(folder) / "cell.json", {"setup": "abc-box", "cameras": {n: {"source": f"realsense:{n}"} for n in ("above", "wrist", "wrist2")}})
            with patch.object(robot, "_take"), patch.object(robot, "gap_of"), patch("station.yam.Reach"), patch.object(robot, "Line") as guard, \
                    patch.object(setups, "find_cameras", lambda cell: (cell["cameras"], [])), patch.object(setups, "open_arms", side_effect=RuntimeError("motor 1 is silent")) as arms, \
                    patch.object(eyes, "_open", side_effect=RuntimeError("No device connected")):
                with self.assertRaisesRegex(SystemExit, "did not start. The camera above does not open. Look at its cable."):
                    robot.real(folder)
                arms.assert_not_called()  # no hand closes for nothing
                with patch.object(eyes, "Eyes") as cameras, self.assertRaisesRegex(SystemExit, "did not start. motor 1 is silent"):
                    robot.real(folder)
                cameras.return_value.close.assert_called_once()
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
