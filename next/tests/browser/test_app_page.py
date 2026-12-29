"""The app's own page in a real browser: which robot is this, what is missing, and closing it."""

import os
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from station import app
from station.files import Trouble
from tests.browser import drive
from tests.browser.drive import unittest
from tests.browser.test_robot_page import Pretend

SHOTS = os.environ.get("STATION_SHOTS")  # a folder for pictures of every page, to look at them


class Arm(Pretend):
    """The pretend robot, as the app needs it."""

    fine = True

    def __init__(self):
        super().__init__()
        self.now["phase"], self.stopped = "ready", threading.Event()

    def safe(self):
        return self.fine

    def quit(self):
        pass

    listen = quit


class AppCase(unittest.TestCase):
    """The app with one pretend arm to choose, and its page in a browser."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        change = mock.patch.dict(os.environ, {"FULLSHIFT_DATA": folder.name, "HOME": folder.name, "USERPROFILE": folder.name, "XDG_CONFIG_HOME": folder.name + "/config"})
        change.start()
        self.addCleanup(change.stop)
        self.browser, self.robot, self.there = drive.browser(), Arm(), False

        def make(app_, folder):
            def look():
                if not self.there:
                    raise Trouble("I see no arm on this computer. Switch it on, then plug its cable in.")
                return None, "It answers. More about it is in /Users/somebody/.local/share/fullshift/robots/one/a-very-long-name-without-any-gap/arm.jsonl on this computer."
            app_.step("The arm", look)
            self.key = app_.person(title="Your Gemini API key.", field="Paste the key", yes="Use this key", words="It stays on this computer.")
            app_.person(title="Connect the arms.", yes="Connect the arms", checks=["The guard is shut.", "The hands are empty."], words="Each hand closes and opens once.")
            return self.robot
        kinds = {"one": app.Kind("one", "NexArm on a desk", "One small arm.", make), "practice": app.Kind("practice", "Two drawn arms", "On a drawn table.", make, drawn=True)}
        with mock.patch.object(app, "kinds", lambda: kinds):
            self.app = app.App()
        main = threading.Thread(target=self.app.run, daemon=True)
        threading.Thread(target=self.app.page.server.serve_forever, daemon=True).start()
        main.start()
        self.addCleanup(self.app.page.server.server_close)
        self.addCleanup(self.app.page.server.shutdown)
        self.addCleanup(lambda: (self.app.leave(), main.join(5)))

    def show(self, width=1366, height=768):
        self.tab = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(self.tab.close)
        self.tab.set_default_timeout(8000)
        self.tab.goto(self.app.page.url)
        return self.tab

    def shot(self, name):
        self.assertLessEqual(self.tab.evaluate("document.documentElement.scrollWidth"), self.tab.viewport_size["width"], name)
        if SHOTS:
            self.tab.screenshot(path=f"{SHOTS}/{name}.png", full_page=True)


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class AppPage(AppCase):
    def test_from_an_empty_computer_to_the_robots_page_and_closed_again(self):
        for width, height in ((1366, 768), (390, 800)):
            with self.subTest(width=width):
                self.there, tab = False, self.show(width, height)
                tab.get_by_role("heading", name="Which robot is this?").wait_for()
                self.shot(f"which-{width}")
                self.assertEqual(tab.get_by_text("Connect to Fullshift").count(), 0)  # not built in here
                tab.get_by_role("listitem").filter(has_text="NexArm").get_by_role("button", name="Choose").click()
                tab.get_by_role("heading", name="Something is missing.").wait_for()
                tab.get_by_text("I see no arm on this computer.").wait_for()
                self.shot(f"missing-{width}")
                self.there = True
                tab.get_by_role("button", name="Look again").click()
                tab.get_by_label("Paste the key").fill("a-secret-key")
                self.shot(f"key-{width}")
                tab.get_by_role("button", name="Use this key").click()
                go = tab.get_by_role("button", name="Connect the arms")
                go.wait_for()
                self.assertEqual(self.key, "a-secret-key")
                self.assertTrue(go.is_disabled())
                for box in tab.get_by_role("checkbox").all():
                    box.check()
                self.shot(f"connect-{width}")
                go.click()
                tab.get_by_role("button", name="Start one try").wait_for()  # the robot's own page, loaded by itself
                tab.get_by_role("button", name="Close Fullshift").wait_for()
                self.shot(f"robot-{width}")
                tab.get_by_role("button", name="Another robot").click()
                tab.get_by_role("heading", name="Which robot is this?").wait_for()

    def test_an_arm_out_there_keeps_the_program_and_says_why(self):
        tab, self.there = self.show(), True
        self.app.page.robot = self.robot
        close = tab.get_by_role("button", name="Close Fullshift")
        tab.get_by_role("button", name="Another robot").or_(close).first.wait_for()
        tab.get_by_role("button", name="Start one try").wait_for()
        self.robot.fine = False
        close.click()
        tab.get_by_text("An arm stands out there and would fall.").wait_for()
        self.shot("would-fall")
        self.robot.fine = True
        close.click()
        tab.get_by_role("heading", name="Fullshift is closed.").wait_for()
        self.shot("closed")

    def test_it_opens_by_itself_after_a_power_cut_when_somebody_wants_that(self):
        tab = self.show()
        self.app.page.robot = self.robot
        tab.get_by_role("button", name="Opens by itself when this computer starts: off").click()
        self.shot("starts")
        tab.get_by_role("button", name="Open it by itself").click()
        tab.get_by_role("button", name="Opens by itself when this computer starts: on").wait_for()

    def test_without_internet_the_page_says_what_still_works(self):
        tab = self.show()
        tab.get_by_role("heading", name="Which robot is this?").wait_for()
        tab.evaluate("Object.defineProperty(navigator, 'onLine', { value: false })")
        tab.get_by_text("This computer is not on the internet.").wait_for()
        self.shot("offline")


if __name__ == "__main__":
    unittest.main()
