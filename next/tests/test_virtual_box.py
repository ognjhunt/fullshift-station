"""The program for real arms on a pretend ABC Box: its own process, the maker's SDK, the page and an AI over HTTP.

Needs the maker's SDK, and a way to draw for the whole job (`MUJOCO_GL=egl`). Every test starts the program anew.
"""

import importlib.util
import json
import signal
import tempfile
import time
import unittest

try:
    import can  # noqa: F401
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
    from PIL import Image  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK")

from examples import virtual_box

OUT = dict(x=0.4, z=0.25, down=60)


MAPS = importlib.util.find_spec("open3d")  # without it there is no map, and the job goes by the table of the setup

class Reaching(virtual_box.Ai):
    """Both hands out over the table, then up and down for as long as it may."""

    def think(self):
        yield "move", dict(steps=[dict(left=dict(OUT, y=-0.05), right=dict(OUT, y=-0.55))])
        while True:
            yield "move", dict(steps=[dict(left=dict(z=z), right=dict(z=z)) for z in (0.32, 0.25)] * 4)


def can_draw():
    try:
        mujoco.Renderer(mujoco.MjModel.from_xml_string("<mujoco/>"), 8, 8).close()
        return True
    except Exception:
        return False


class Box(unittest.TestCase):
    def begin(self, ai, draw=False, clicked=True):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box, self.ai = virtual_box.Box(virtual_box.THINGS, draw=draw), ai()
        self.addCleanup(self.box.close)
        self.addCleanup(self.ai.close)
        self.robot = virtual_box.Program(self.box, folder.name, self.ai)
        self.addCleanup(self.robot.end)
        self.assertTrue(self.robot.open(), self.robot.window())
        if draw and clicked:
            self.assertLessEqual(self.robot.measure(), 15)  # what the page itself takes
        elif not draw:
            self.robot.measure()  # a camera that sees only grey cannot be measured. The sizes are what counts
        return self.robot

    def reach_out(self):
        """The program, with both hands out over the table and on the move."""
        for _ in range(2):  # a computer that is busy with other things may stop the arms by itself, once
            self.assertEqual(self.begin(Reaching).call("start", clear=True)["phase"], "running")
            until = time.monotonic() + 20
            while (min(self.high()) < 0.24 or self.box.hand(0)[0] < 0.35) and time.monotonic() < until:
                time.sleep(0.05)
            time.sleep(0.5)
            now = self.robot.call()
            if now["phase"] == "running" and time.monotonic() < until:
                return
            self.robot.end()
        self.fail(now)

    def fold(self):
        self.box.fold()
        time.sleep(0.5)

    def high(self):
        return [round(self.box.hand(side)[2], 2) for side in (0, 1)]

    @unittest.skipUnless(can_draw(), "Nothing to draw with here. Set MUJOCO_GL=egl")
    def test_a_whole_job(self):
        for _ in range(2):  # on a busy computer the drawn pictures come too slowly, and that stops the arms
            robot = self.begin(virtual_box.Ai, draw=True)
            self.assertEqual(robot.call("start", clear=True)["phase"], "running")
            now = robot.until("ready", "held", seconds=600)
            last = now["tries"][-1]
            if "pictures are too old" not in last["note"] and "No new picture" not in last["note"]:
                break
            robot.end()
        self.assertTrue(last["done"], last)
        self.assertGreater(now["around"]["pictures"] if MAPS else 2, 1)  # it has looked around by itself, and worked by that map
        self.assertEqual(self.box.cell.judge(), {"red block": True})
        # From above it is good to centimetres, and the hand camera puts it right.
        x, y, _ = virtual_box.THINGS["red block"]["at"] + (0,)
        self.assertLess(max(abs(self.ai.guess[0] - x), abs(self.ai.guess[1] - y)), 0.05)
        self.assertLess(max(abs(self.ai.found[0] - x), abs(self.ai.found[1] - y)), 0.012)

    @unittest.skipUnless(can_draw(), "Nothing to draw with here. Set MUJOCO_GL=egl")
    def test_a_new_box_gets_to_know_itself_and_does_the_job(self):
        """Nobody clicks, measures or shows it anything. One press of Start."""
        for _ in range(2):
            robot = self.begin(virtual_box.Ai, draw=True, clicked=False)
            self.assertEqual(robot.call("start", clear=True)["phase"], "knowing")
            until = time.monotonic() + 800
            while time.monotonic() < until and not (now := robot.call())["tries"] and now["phase"] != "held" and not now["why"]:
                time.sleep(0.5)
            if now["tries"] or "too old" not in str(now["why"]):
                break
            robot.end()
        self.assertTrue(now["tries"], now["why"])
        self.assertTrue(now["tries"][-1]["done"], now["tries"][-1])
        self.assertGreater(now["around"]["pictures"] if MAPS else 2, 1)
        self.assertEqual(self.box.cell.judge(), {"red block": True})
        x, y = virtual_box.THINGS["red block"]["at"]
        self.assertLess(max(abs(self.ai.guess[0] - x), abs(self.ai.guess[1] - y)), 0.03)
        self.assertLess(max(abs(self.ai.found[0] - x), abs(self.ai.found[1] - y)), 0.012)
        cell = json.loads((robot.folder / "cell.json").read_text())
        self.assertLess(abs(cell["room"][2][0] - virtual_box.ROOM[2][0]), 0.004)  # it was told 3 cm higher

    def test_cameras_that_show_no_hand_are_asked_for_and_then_known(self):
        """Grey pictures do not tell which camera is on which hand. So the page asks, once, and nothing starts before that."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        file = virtual_box.Path(folder.name) / "cell.json"
        file.write_text('{"setup": "abc-box"}')
        self.box = virtual_box.Box(virtual_box.THINGS, draw=False)
        self.addCleanup(self.box.close)
        for _ in range(2):
            robot = virtual_box.Program(self.box, folder.name)
            self.addCleanup(robot.end)
            self.assertTrue(robot.open(), robot.window())
            now = robot.call()
            if not now["setup"]["measure"]:
                break
            asked = now["setup"]["measure"]["cameras"]
            self.assertEqual(asked["places"], {"above": "above", "wrist": "on the left hand", "wrist2": "on the right hand"})
            self.assertIn("where each camera is", robot.call("start", clear=True)["trouble"])
            now = robot.call("cameras", given=dict(zip(("wrist2", "above", "wrist"), asked["views"])))
            self.assertEqual((now["views"], now["setup"]["measure"], now["phase"]), (["above", "wrist", "wrist2"], {}, "ready"))
            robot.call("cameras", given=None)  # it was wrong
            self.assertEqual(robot.call()["setup"]["measure"]["cameras"]["views"], asked["views"])
            robot.call("cameras", given=dict(zip(("above", "wrist2", "wrist"), asked["views"])))
            robot.end()
            self.fold()
        self.assertEqual((now["views"], json.loads(file.read_text())["cameras"]["wrist2"]), (["above", "wrist", "wrist2"], {"source": "realsense:130322270003", "on": "right"}))

    def test_shutting_an_opened_guard_is_enough_to_go_on(self):
        """An opened guard cuts the motors' power. So the arms fall, and the maker's software gives both of them up."""
        self.reach_out()
        self.box.door("open")
        time.sleep(1.5)
        self.assertLess(max(self.high()), 0.15)
        self.assertRegex(self.robot.until("held")["why"], "guard is open.* The left arm and the right arm have no power")
        kept = json.loads((self.robot.folder / "health.json").read_text())
        self.assertEqual((kept["guard"], kept["guardless"]), (time.strftime("%Y-%m-%d"), None))  # it was seen to work
        self.assertIn("by hand", self.robot.call("back", confirmed=True)["trouble"])
        self.assertEqual(self.robot.call("free", confirmed=True)["phase"], "hands")
        self.fold()
        self.assertIn("Shut the guard", self.robot.call("ready")["trouble"])
        self.box.door("shut")
        self.assertEqual(self.robot.call("ready")["phase"], "ready")
        self.assertEqual(self.robot.call("start", clear=True)["phase"], "running")
        # Between two tries somebody opens it to lay the next things ready. The arms are folded, so nothing falls.
        self.robot.call("end")
        self.robot.until("ready")
        self.box.door("open")
        time.sleep(3)
        self.assertIn("have no power", self.robot.call()["why"])
        self.assertIn("Shut the guard", self.robot.call("start", clear=True)["trouble"])
        self.box.door("shut")
        self.assertEqual(self.robot.call("start", clear=True)["phase"], "running")
        self.assertIsNone(self.robot.call()["why"])

    def test_an_arm_whose_motor_fails_falls_alone(self):
        self.reach_out()
        self.box.motors[0][2].code = 0xE
        time.sleep(1.5)
        left, right = self.high()
        self.assertLess(left, 0.15)
        self.assertGreater(right, 0.2)
        told = self.robot.until("held")["why"]
        self.assertRegex(told, "The left arm has no power.* The other arm still holds, and falls when the guard opens")
        self.assertNotIn("right", told)
        self.robot.call("free", confirmed=True)
        self.fold()
        self.box.motors[0][2].silent = True
        self.assertIn("The left arm does not answer", self.robot.call("ready")["trouble"])
        self.box.motors[0][2].silent = False
        self.assertEqual(self.robot.call("ready")["phase"], "ready")
        self.assertEqual(self.robot.call("start", clear=True)["phase"], "running")

    def test_an_arm_is_only_taken_back_when_it_is_whole(self):
        """The maker's software waits without end for a motor that stays too hot, and takes a hand that holds something
        for a closed one. And nothing may start long after somebody pressed the button."""
        self.reach_out()
        self.robot.call("end")
        self.robot.until("ready")
        first = self.box.motors[0][0]
        first.stays, first.code = True, 0xC
        time.sleep(1.5)
        begun = time.monotonic()
        self.assertIn("motor 1 reports: motor over temperature", self.robot.call("start", clear=True)["trouble"])
        self.assertLess(time.monotonic() - begun, 5)
        first.stays = False
        self.box.between(0, 0.04)  # a block that the hand never let go of
        self.assertIn("If something is in it, take it out", self.robot.call("start", clear=True)["trouble"])
        self.box.between(0, 0)
        for motor in self.box.motors[0]:  # nobody knows whether a real one answers this
            motor.answers, motor.code = True, 0xD
        self.assertEqual(self.robot.call("start", clear=True)["phase"], "running")
        # An AI that does not listen when a motor is too hot
        time.sleep(3)
        self.box.motors[1][2].hot = 80
        self.robot.until("ready", seconds=20)
        time.sleep(1)
        self.assertLess(max(self.high()), 0.2)

    def test_motors_that_never_let_go_are_refused(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        box = virtual_box.Box(virtual_box.THINGS, draw=False)
        self.addCleanup(box.close)
        box.motors[1][3].registers[9] = 0
        robot = virtual_box.Program(box, folder.name)
        self.addCleanup(robot.end)
        self.assertFalse(robot.open())
        self.assertIn("The right arm: motor 4 would go on pushing", robot.window())

    def test_only_a_killed_program_drops_the_arms(self):
        self.reach_out()
        self.robot.end(signal.SIGINT)  # Ctrl-C brings them back first
        self.robot.until("ready")
        self.assertIsNone(self.robot.process.poll())
        time.sleep(2.5)  # a finished try makes way after two seconds
        self.assertEqual(self.robot.call("start", clear=True)["phase"], "running")
        time.sleep(4)
        self.assertGreater(min(self.high()), 0.2)
        self.robot.end()
        time.sleep(0.3)
        self.assertGreater(min(self.high()), 0.2)
        time.sleep(1.2)
        self.assertLess(max(self.high()), 0.15)


if __name__ == "__main__":
    unittest.main()
