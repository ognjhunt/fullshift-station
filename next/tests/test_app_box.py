"""The whole app on a pretend I2RT ABC Box: its own process, the maker's software, and arms that fall when nobody holds them.

Needs the maker's SDK, as `test_virtual_box` does.
"""

import contextlib
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_virtual_box import Reaching  # comes first, because it skips this file as well where the SDK is missing
from examples import virtual_box
from station import app
from station.files import write_json


class InApp(virtual_box.Program):
    asked = {"words": ""}

    def words(self, folder):
        return "-c", "from examples.virtual_box import stand_in; stand_in(); from station.app import main; main(['--serve'])"

    def open(self, seconds=60):
        """Press what a person presses until the robot's page is there."""
        until = time.monotonic() + seconds
        while time.monotonic() < until and self.process.poll() is None:
            self.url = self.url or app.running()
            now = self.url and self.call("app")
            if now and now["on"] == "robot":
                return True
            if now and now["ask"]:
                assert not now["ask"].get("field"), now["ask"]  # a robot that has its AI is not asked for a key
                self.asked = now["ask"] if now["ask"].get("title") else self.asked  # else "Look again", on a busy computer
                self.call("app/answer", id=now["ask"]["id"], value=True)
            time.sleep(0.2)
        return False

    def call(self, path="state", **body):
        if path == "app":
            with app.brains.HERE.open(self.url + "app", timeout=20) as reply:
                return app.json.loads(reply.read())
        return super().call(path, **body)


class SimulatorIsolation(unittest.TestCase):
    def test_only_the_virtual_bus_can_initialize(self):
        from station import setups
        import can

        with self.assertRaisesRegex(ValueError, "independent clearance"):
            setups.DRIVERS["yam"]("can0", {})
        with mock.patch.object(virtual_box, "_place", return_value=Path(".")), \
                mock.patch.object(Path, "is_socket", return_value=True), \
                mock.patch.dict(can.interfaces.BACKENDS, socketcan=("unexpected", "Bus")):
            with self.assertRaisesRegex(ValueError, "simulated motor bus"):
                virtual_box._virtual_yam("can0", {})
        with mock.patch.object(virtual_box.socket, "AF_CAN", 29, create=True):
            with self.assertRaises(PermissionError):
                virtual_box._no_kernel_can("socket.__new__", (None, 29, 3, 1))


class Box(unittest.TestCase):
    def begin(self):
        """A computer that was switched on: the pretend box, and the app that opens the robot of yesterday."""
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        change = mock.patch.dict(os.environ, {"FULLSHIFT_DATA": folder.name, "HOME": folder.name, "XDG_CONFIG_HOME": folder.name + "/config", "BROWSER": "true"})
        change.start()
        self.addCleanup(change.stop)
        write_json(app.data() / "app.json", {"open": "abc-box"})
        self.home = app.data() / "robots/abc-box"
        self.home.mkdir(parents=True)
        self.box, ai = virtual_box.Box(virtual_box.THINGS, draw=False), Reaching()
        self.addCleanup(self.box.close)
        self.addCleanup(ai.close)
        self.robot = InApp(self.box, str(self.home), ai)
        self.addCleanup(self.robot.end)
        until = time.monotonic() + 40
        while not app.running() and time.monotonic() < until:
            time.sleep(0.2)

    def open(self):
        self.assertTrue(self.robot.open(), (Path(self.home) / "window.txt").read_text())
        self.robot.measure()

    def high(self):
        return [round(self.box.hand(side)[2], 2) for side in (0, 1)]

    def reach_out(self):
        """Both hands out over the table and on the move."""
        for _ in range(4):  # a computer that is busy with other things may stop the pretend arms by itself
            now, until = {}, time.monotonic() + 40
            with contextlib.suppress(OSError):  # to take lost arms back can last longer than anybody waits
                now = self.robot.call("start", clear=True)
            while min(self.high()) < 0.24 and now.get("phase") == "running" and time.monotonic() < until:
                time.sleep(0.05)
                now = self.robot.call()
            if now.get("phase") == "running":
                return
            self.robot.end()
            self.begin()
            self.open()
        self.fail(now)

    def test_nothing_moves_before_a_press_and_a_shutdown_brings_the_arms_home_first(self):
        self.begin()
        time.sleep(3)
        # The computer came back after a power cut, and nobody is there: no motor has heard a word.
        self.assertEqual([motor.heard for motors in self.box.motors for motor in motors], [0.0] * 14)
        self.open()
        self.assertIn("Each hand closes and opens once", self.robot.asked["words"])
        self.reach_out()
        for path in ("app/quit", "app/other"):
            self.assertIn("still out there", self.robot.call(path)["trouble"])
        for _ in range(2):  # an impatient computer
            self.robot.process.send_signal(signal.SIGTERM)
        begun = time.monotonic()
        while self.robot.process.poll() is None and time.monotonic() - begun < 40:
            time.sleep(0.02)
        self.assertEqual(self.robot.process.poll(), 0, "It did not end.")
        after = self.high()
        time.sleep(2)  # nobody holds them any more. Folded on their stops they only nod
        self.assertLess(max(abs(a - b) for a, b in zip(after, self.high())), 0.06)


if __name__ == "__main__":
    unittest.main()
