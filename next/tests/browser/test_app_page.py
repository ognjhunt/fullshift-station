"""The app's own page in a real browser: which robot is this, what is missing, and closing it."""

import os
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from station import app
from station.files import Trouble
from tests.browser import drive, states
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
            app_.person(title="Connect the arms.", yes="Connect the arms", words="Each hand closes and opens once.")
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

    def show(self, width=1366, height=768, go=True):
        self.tab = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(self.tab.close)
        self.tab.set_default_timeout(30000)  # a busy computer
        if go:
            self.tab.goto(self.app.page.way_in())  # as the browser is started
        return self.tab

    def on_its_page(self):
        self.tab.locator("#details footer button").first.wait_for(state="attached")  # it has drawn itself, so nothing moves away under a click

    def more(self, name):
        """One of the few things below the page, which nobody needs every day."""
        button = self.tab.get_by_role("button", name=name)
        if not button.is_visible():
            self.tab.get_by_text("Details", exact=True).click()
        try:
            button.wait_for()
        except Exception as problem:
            raise AssertionError(self.tab.evaluate("[location.pathname.length, document.hidden, ...[...document.querySelectorAll('details, .foot')].map(one => one.outerHTML.slice(0, 600))].join('\\n')")) from problem
        return button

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
                tab.get_by_role("heading", name="Plug in the robot.").wait_for()
                self.assertEqual(tab.url, self.app.page.url)
                tab.reload()  # the address that worked once is gone, the page stays
                tab.get_by_role("heading", name="Plug in the robot.").wait_for()
                self.shot(f"plug-{width}")
                tab.get_by_role("button", name="Something else").click()
                self.shot(f"which-{width}")
                tab.get_by_role("listitem").filter(has_text="NexArm").get_by_role("button", name="Open").click()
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
                self.shot(f"connect-{width}")
                go.click()
                self.on_its_page()  # loaded by itself
                self.shot(f"robot-{width}")
                self.more("Another robot").click()
                tab.get_by_role("heading", name="Plug in the robot.").wait_for()

    def test_a_robot_shows_its_own_page_until_it_is_ready(self):
        ready = threading.Event()
        own = SimpleNamespace(get={"": ("text/html", b'<head></head><main id="main"><ol id="steps"><li>Plug me in.</ol></main>'), "state": ("application/json", b"{}")}.get, post=lambda path, body: {})

        def make(app_, folder):
            app_.getting = own
            while not ready.is_set():
                app_.stay(0.05)
            return self.robot
        self.app.kinds["one"] = app.Kind("one", "One arm", "", make)
        tab = self.show()
        tab.add_init_script("window.fullshiftWindow = true")  # as the Mac's window says it
        tab.get_by_role("heading", name="Plug in the robot.").wait_for()
        self.app.post("choose", {"name": "one"})
        tab.get_by_text("Plug me in.").wait_for()  # loaded by itself
        self.more("Another robot").click()
        tab.get_by_role("heading", name="Plug in the robot.").wait_for()
        self.assertEqual(tab.get_by_text("Close Fullshift").count(), 0)  # that window closes like any other
        self.app.post("choose", {"name": "one"})
        tab.get_by_text("Plug me in.").wait_for()
        ready.set()
        self.on_its_page()
        ready.clear()
        tab.route("**/app", lambda route: route.abort())  # the robot's page notices it too, and never says that the program is gone
        self.app.again = True  # its plug was pulled out
        tab.get_by_text("Plug me in.").wait_for()

    def test_the_page_says_that_the_hands_move_for_as_long_as_they_do(self):
        connected, tab = threading.Event(), self.show()
        self.addCleanup(connected.set)
        self.app.kinds["one"] = app.Kind("one", "Two arms", "", app._real)
        with mock.patch.object(app.robot, "real", lambda folder: connected.wait(30) and self.robot):
            self.app.post("choose", {"name": "one"})
            go = tab.get_by_role("button", name="Yes, connect the arms")
            go.wait_for()
            self.assertFalse(self.app.moves)
            go.click()
            tab.get_by_role("heading", name="The hands close and open now.").wait_for()
            tab.get_by_text("press the red button on the guard").wait_for()
            self.assertEqual(tab.get_by_text("Nothing moves").count(), 0)
            self.shot("hands")
            connected.set()
            self.on_its_page()
        self.assertFalse(self.app.moves)

    def test_an_arm_out_there_keeps_the_program_and_says_why(self):
        tab, wrong, self.there = self.show(), [], True
        tab.on("pageerror", lambda problem: wrong.append(str(problem)))
        self.app.page.robot = self.robot
        self.on_its_page()
        close = self.more("Close Fullshift")
        self.robot.fine = False
        close.click()
        tab.get_by_text("An arm is still out there").wait_for()
        self.shot("would-fall")
        self.robot.fine = True
        close.click()
        tab.get_by_role("heading", name="Fullshift is closed.").wait_for()
        self.assertEqual(tab.get_by_role("heading").count(), 1)
        self.shot("closed")
        tab.wait_for_timeout(2500)
        self.assertEqual(wrong, [])

    def test_when_the_computer_shuts_down_the_page_keeps_its_stop_until_the_arm_is_back(self):
        tab, self.there = self.show(), True
        self.app.page.robot, self.robot.now["phase"], self.robot.fine = self.robot, "running", False
        tab.get_by_role("button", name="Stop").wait_for()
        self.app.leave()
        tab.wait_for_timeout(3000)
        self.assertEqual((tab.get_by_role("button", name="Stop").is_visible(), tab.get_by_text("Fullshift is closed").count()), (True, 0))
        self.robot.fine = True
        tab.get_by_role("heading", name="Fullshift is closed.").wait_for()
        self.app.page.server.shutdown()
        tab.wait_for_timeout(2500)  # nobody answers any more, and that is no alarm now
        self.assertNotIn("alarm", tab.locator("body").get_attribute("class") or "")

    def test_a_slow_computer_loads_the_other_page_once(self):
        """The page asks more often than a slow computer can load the next one. Each answer had begun that anew."""
        asked, get = [], self.app.page.get

        def slow(path, data):
            if path == "" and self.app.page.robot:
                asked.append(time.monotonic())
                time.sleep(3)
            return get(path, data)
        tab = self.show()
        tab.get_by_role("heading", name="Plug in the robot.").wait_for()
        self.app.page.get = slow
        self.app.page.robot = self.robot
        self.on_its_page()
        self.more("Close Fullshift").wait_for()
        self.assertEqual(len(asked), 1)

    def test_how_to_switch_the_arm_off_stays_when_its_plug_is_out(self):
        """The first of the steps is to pull it out, and then no robot is open any more. The arm still has power, and falls without a hand."""
        arm = states.Pretend(states.STATES["1-the-job-is-there"])
        arm.safe, arm.stopped, arm.quit = lambda: True, threading.Event(), lambda: None
        self.app.page.robot = arm
        tab = self.show()
        tab.get_by_role("button", name="Before you switch me off").click()
        tab.get_by_role("heading", name="Switch me off like this.").wait_for()
        self.app.page.robot = None
        tab.wait_for_timeout(5000)
        self.assertTrue(tab.get_by_text("Hold my arm with one hand").is_visible())
        self.assertGreater(tab.evaluate("document.querySelector('#picture img').naturalWidth"), 0)
        tab.get_by_role("button", name="Back").click()
        tab.get_by_role("heading", name="Plug in the robot.").wait_for()

    def test_a_covered_page_is_nobody_who_looks_once_the_arm_rests(self):
        self.app.page.robot = self.robot
        tab = self.show()
        self.on_its_page()
        tab.evaluate("Object.defineProperty(document, 'hidden', { get: () => true, configurable: true })")
        looks = lambda: (tab.wait_for_timeout(5500), time.monotonic() - self.app.seen < 5)[1]
        self.assertFalse(looks())
        self.assertTrue(self.robot.away)  # the robot hears as before that its page is still there
        self.robot.now["phase"] = "running"
        tab.wait_for_timeout(4500)
        self.assertTrue(looks())

    def test_without_internet_the_page_says_what_still_works(self):
        tab = self.show()
        tab.get_by_role("heading", name="Plug in the robot.").wait_for()
        tab.evaluate("Object.defineProperty(navigator, 'onLine', { value: false })")
        tab.get_by_text("This computer is not on the internet.").wait_for()
        self.shot("offline")

    def test_a_sites_computer_says_when_fullshift_does_not_answer(self):
        self.app.joined = True
        with mock.patch.object(app.brains, "linked", lambda _: True), mock.patch.object(app.fullshift, "silent", True):
            self.app.page.robot = self.robot
            tab = self.show()
            tab.get_by_text("Fullshift does not answer. Look at this computer's internet.").wait_for()
            app.fullshift.silent = False
            tab.get_by_text("Fullshift does not answer.").wait_for(state="hidden")


if __name__ == "__main__":
    unittest.main()
