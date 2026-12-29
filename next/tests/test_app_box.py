"""The whole app on a pretend I2RT ABC Box: its own process, the maker's software, and arms that fall when nobody holds them.

Needs the maker's SDK, as `test_virtual_box` does.
"""

import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from examples import virtual_box
from station import app
from station.files import write_json
from tests.test_virtual_box import Reaching  # skips this file as well where the SDK is missing


class InApp(virtual_box.Program):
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
                self.asked = now["ask"]
                assert self.asked.get("checks"), self.asked  # a robot that has its AI is not asked for a key
                self.call("app/answer", id=now["ask"]["id"], value=True)
            time.sleep(0.2)
        return False

    def call(self, path="state", **body):
        if path == "app":
            with app.brains.HERE.open(self.url + "app", timeout=20) as reply:
                return app.json.loads(reply.read())
        return super().call(path, **body)


class Box(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        change = mock.patch.dict(os.environ, {"FULLSHIFT_DATA": folder.name, "HOME": folder.name, "XDG_CONFIG_HOME": folder.name + "/config", "BROWSER": "true"})
        change.start()
        self.addCleanup(change.stop)
        write_json(app.data() / "app.json", {"open": "abc-box"})  # chosen yesterday
        self.home = app.data() / "robots/abc-box"
        self.home.mkdir(parents=True)
        self.box, ai = virtual_box.Box(virtual_box.THINGS, draw=False), Reaching()
        self.addCleanup(self.box.close)
        self.addCleanup(ai.close)
        self.robot = InApp(self.box, str(self.home), ai)
        self.addCleanup(self.robot.end)

    def high(self):
        return [round(self.box.hand(side)[2], 2) for side in (0, 1)]

    def test_nothing_moves_before_a_press_and_a_shutdown_brings_the_arms_home_first(self):
        until = time.monotonic() + 40
        while not app.running() and time.monotonic() < until:
            time.sleep(0.2)
        time.sleep(3)
        # The computer came back after a power cut, and nobody is there: no motor has heard a word.
        self.assertEqual([motor.heard for motors in self.box.motors for motor in motors], [0.0] * 14)
        self.assertTrue(self.robot.open(), (Path(self.home) / "window.txt").read_text())
        self.assertIn("Each hand closes and opens once", self.robot.asked["words"])
        self.robot.measure()
        for _ in range(3):  # a computer that is busy with other things may stop the arms by itself
            now = self.robot.call("start")
            self.assertEqual(now.get("phase"), "running", now)
            until = time.monotonic() + 30
            while min(self.high()) < 0.24 and self.robot.call()["phase"] == "running" and time.monotonic() < until:
                time.sleep(0.05)
            if self.robot.call()["phase"] == "running":
                break
            self.robot.call("back", confirmed=True)
            self.robot.until("ready")
            time.sleep(2.5)  # a finished try makes way after two seconds
        self.assertGreaterEqual(min(self.high()), 0.24, self.robot.call())
        self.assertIn("still out there", self.robot.call("app/quit")["trouble"])
        self.assertIn("still out there", self.robot.call("app/other")["trouble"])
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
