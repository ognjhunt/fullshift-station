"""The program for real arms on a pretend ABC Box: its own process, the maker's SDK, the page and an AI over HTTP.

Needs the maker's SDK, and a way to draw for the whole job (`MUJOCO_GL=egl`). Every test starts the program anew.
"""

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
    def begin(self, ai, draw=False):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.box, self.ai = virtual_box.Box(virtual_box.THINGS, draw=draw), ai()
        self.addCleanup(self.box.close)
        self.addCleanup(self.ai.close)
        self.robot = virtual_box.Program(self.box, folder.name, self.ai)
        self.addCleanup(self.robot.end)
        self.assertTrue(self.robot.open(), self.robot.window())
        if draw:
            self.assertLess(self.robot.measure(), 15)
        else:
            self.robot.measure()  # a camera that sees only grey cannot be measured. The sizes are what counts
        return self.robot

    def reach_out(self):
        """The program, with both hands out over the table and on the move."""
        for _ in range(2):  # a computer that is busy with other things may stop the arms by itself, once
            self.assertEqual(self.begin(Reaching).call("start")["phase"], "running")
            until = time.monotonic() + 20
            while (min(self.high()) < 0.24 or self.box.hand(0)[0] < 0.35) and time.monotonic() < until:
                time.sleep(0.05)
            time.sleep(0.5)
            now = self.robot.call()
            if now["phase"] == "running" and time.monotonic() < until:
                return
            self.robot.end()
        self.fail(now)

    def high(self):
        return [round(self.box.hand(side)[2], 2) for side in (0, 1)]

    @unittest.skipUnless(can_draw(), "Nothing to draw with here. Set MUJOCO_GL=egl")
    def test_a_whole_job(self):
        for _ in range(2):  # on a busy computer the drawn pictures come too slowly, and that stops the arms
            robot = self.begin(virtual_box.Ai, draw=True)
            self.assertEqual(robot.call("start")["phase"], "running")
            last = robot.until("ready", "held")["tries"][-1]
            if "pictures are too old" not in last["note"]:
                break
            robot.end()
        self.assertTrue(last["done"], last)
        self.assertEqual(self.box.cell.judge(), {"red block": True})
        # From above it is good to centimetres, and the hand camera puts it right.
        x, y, _ = virtual_box.THINGS["red block"]["at"] + (0,)
        self.assertLess(max(abs(self.ai.guess[0] - x), abs(self.ai.guess[1] - y)), 0.05)
        self.assertLess(max(abs(self.ai.found[0] - x), abs(self.ai.found[1] - y)), 0.012)

    def test_only_a_killed_program_drops_the_arms(self):
        self.reach_out()
        self.robot.end(signal.SIGINT)  # Ctrl-C brings them back first
        self.robot.until("ready")
        self.assertIsNone(self.robot.process.poll())
        time.sleep(2.5)  # a finished try makes way after two seconds
        self.assertEqual(self.robot.call("start")["phase"], "running")
        time.sleep(4)
        self.assertGreater(min(self.high()), 0.2)
        self.robot.end()
        time.sleep(0.3)
        self.assertGreater(min(self.high()), 0.2)
        time.sleep(1.2)
        self.assertLess(max(self.high()), 0.15)


if __name__ == "__main__":
    unittest.main()
