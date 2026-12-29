"""A batch on the robot's own page, in a real browser with a pretended robot behind it."""

import io
import re
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

try:
    from PIL import Image
except ImportError:
    Image = None

from station import robot
from tests.browser import drive
from tests.browser.drive import unittest
from tests.browser.test_robot_page import Pretend

QUIET = dict(id="20261229-180000-aaaa", running=False, doing=None, ending=False, state=None, why=None, say=None, round=0, minutes=0, right=0, wrong=0, unsure=0,
             asks=None, missing="After 3 tries in a row that you marked right it can keep going by itself. 1 so far.", on=False)
TRY = "20261229-180348-e230"


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class BatchPage(unittest.TestCase):
    def setUp(self):
        self.browser, self.robot = drive.browser(), Pretend()
        self.robot.now.update(phase="ready", batch=dict(QUIET))
        self.robot.batch = SimpleNamespace(enough=False, start=lambda on=False: self.robot.pressed.append(("batch", on)), answer=lambda right: self.robot.pressed.append(("answer", right)))
        self.served = robot.Page(self.robot)
        threading.Thread(target=self.served.server.serve_forever, daemon=True).start()
        self.addCleanup(self.served.server.shutdown)

    def show(self, width=1366, height=800):
        tab = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(tab.close)
        tab.set_default_timeout(8000)
        tab.goto(self.served.url)
        tab.locator("#now h1").wait_for()
        return tab

    def batch(self, **change):
        self.robot.now["batch"] = dict(QUIET, missing=None, **change)

    def press(self, tab, name, *expected):
        tab.get_by_role("button", name=name, exact=True).click()
        end = time.monotonic() + 6
        while expected not in self.robot.pressed:
            self.assertLess(time.monotonic(), end, self.robot.pressed)
            time.sleep(0.05)

    def test_a_batch_is_offered_only_when_nothing_is_missing(self):
        tab = self.show()
        tab.get_by_text("After 3 tries in a row that you marked right").wait_for()
        self.assertEqual(tab.get_by_role("button", name="Start a batch").count(), 0)
        self.batch()
        self.press(tab, "Start a batch", "batch", False)
        self.press(tab, "Start one try", "start")

    def test_while_it_runs_there_is_one_red_button_in_sight(self):
        self.robot.now["phase"] = "between"
        self.batch(running=True, state="running", doing="looks", round=6, right=5, unsure=1, minutes=3)
        for size in ((1366, 641), (390, 664)):
            tab = self.show(*size)
            stop = tab.locator("#now .button.stop")
            self.assertEqual((stop.count(), stop.inner_text()), (1, "Stop"))
            box = stop.bounding_box()
            self.assertLess(box["y"] + box["height"], size[1], size)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
        self.assertIn("0 not right · 1 not sure · 3 minutes", tab.locator(".tally").inner_text())
        self.assertGreater(tab.locator(".tally strong").evaluate("one => parseFloat(getComputedStyle(one).fontSize)"), 70)
        for name in ("What should it do?", "One round", "It is over when"):  # its words stay as they are while it works
            self.assertTrue(tab.get_by_label(name).is_disabled())
        self.robot.now["phase"] = "running"
        self.batch(running=True, state="running", doing="works", round=7, right=6, minutes=4)
        tab.get_by_text("It works on the next one.").wait_for()
        self.robot.now["question"] = "Which one first?"
        tab.get_by_label("Your answer").fill("The red one")
        self.press(tab, "Say it", "tell", "The red one")
        self.press(tab, "Stop", "stop")
        tab.get_by_role("button", name="Stop after this one").click()
        self.batch(running=True, state="running", ending=True, round=7, right=6)
        tab.get_by_text("does not begin another").wait_for()
        self.assertTrue(self.robot.batch.enough)

    def test_it_asks_with_a_picture_and_goes_on_only_when_somebody_presses(self):
        home = Path(tempfile.mkdtemp())
        (home / "tries" / TRY).mkdir(parents=True)
        out = io.BytesIO()
        Image.new("RGB", (640, 480), "grey").save(out, "JPEG")
        (home / "tries" / TRY / "902-above.jpg").write_bytes(out.getvalue())
        self.robot.home = home
        self.robot.now["tries"] = [dict(id=TRY, at=1, seconds=60, done=True, note="All in.", batch=QUIET["id"], went="unsure")]
        self.batch(state="asks", why="is it right", say="Is this right?", round=6, right=5, unsure=1, asks=dict(id=TRY, pictures=["902-above.jpg"]))
        tab = self.show()
        self.assertEqual(tab.locator("#now h1").inner_text(), "Is this right?")
        self.assertEqual(tab.get_by_alt_text("What the robot saw after the last one").evaluate("one => one.decode().then(() => one.naturalWidth)"), 640)
        self.assertEqual(tab.get_by_role("button", name=re.compile("Go on|Start")).count(), 0)
        self.press(tab, "No", "answer", False)
        self.batch(state="stopped", why="answered", say="Thank you. Put it right, or take it away.", round=6, right=5, wrong=1, on=True)
        tab.get_by_text("Put it right, or take it away.").wait_for()
        self.press(tab, "Go on", "batch", True)

    def test_the_end_says_why_and_can_be_left(self):
        self.batch(state="over", why="all done", say="Nothing is left.", round=8, right=8, minutes=4)
        tab = self.show()
        tab.get_by_text("Nothing is left.").wait_for()
        self.press(tab, "Start the next batch", "batch", False)
        tab.get_by_role("button", name="Back").click()
        tab.get_by_role("button", name="Start one try").wait_for()
        self.batch(state="stopped", why="guard", say="The guard was opened.", round=3, right=3, on=True, id="20261229-190000-aaaa")
        tab.get_by_text("The guard was opened.").wait_for()
        self.robot.now["phase"] = "held"  # the arms come first
        tab.get_by_text("On hold").wait_for()
        self.robot.now.update(phase="ready", tries=[dict(id="20261229-200000-e230", at=1, seconds=60, done=True, note="All in.")])
        tab.get_by_text("Was it right?").wait_for()  # a single try afterwards


if __name__ == "__main__":
    unittest.main()
