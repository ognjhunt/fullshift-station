"""The robot's own page in a real browser, with a pretend robot behind it: what a person sees, types and presses."""

import threading
import time
from types import SimpleNamespace

from station import robot
from tests.browser import drive
from tests.browser.drive import unittest

JOB = dict(title="Pack jars", do="Put each jar in the box.", right="", wrong="", lessons=[], photos=[])


class Pretend:
    """Says what the test wants and remembers what was pressed."""

    def __init__(self):
        self.now = dict(phase="running", practice=False, ready=True, linked=True, ending=False, job=dict(JOB), events=[], seconds=1, question=None,
                        why=None, tries=[], count=dict(same=0, right=0, all=0, allright=0), views=["above", "wrist", "wrist2"], warm=None)
        self.pressed, self.slow, self.practice = [], 0, None
        self.eyes = SimpleNamespace(views=("above", "wrist", "wrist2"), peek=lambda view: b"\xff\xd8\xff\xd9")
        self.job = SimpleNamespace(write=lambda **change: self.now["job"].update(change), add_photo=lambda *_: None)

    phase = property(lambda self: self.now["phase"])

    def state(self):
        time.sleep(self.slow)
        return self.now

    def __getattr__(self, name):
        if name not in ("start", "stop", "end", "ready", "back", "free", "judge", "tell"):
            raise AttributeError(name)

        def press(*given):
            time.sleep(self.slow)
            self.pressed.append((name, *given))
        return press


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class RobotPage(unittest.TestCase):
    def setUp(self):
        self.browser = drive.browser()
        self.robot = Pretend()
        self.served = robot.Page(self.robot)
        threading.Thread(target=self.served.server.serve_forever, daemon=True).start()
        self.addCleanup(self.served.server.shutdown)

    def show(self, width=1366, height=641):
        tab = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(tab.close)
        tab.set_default_timeout(8000)
        tab.goto(self.served.url)
        tab.locator("#now h1").wait_for()
        return tab

    def test_stop_is_in_sight_on_a_small_laptop_and_a_phone(self):
        for size in ((1366, 641), (1280, 720), (390, 664)):
            tab = self.show(*size)
            box = tab.get_by_role("button", name="Stop", exact=True).bounding_box()
            self.assertLess(box["y"] + box["height"], size[1] * 0.75, size)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])

    def test_words_and_focus_stay_while_the_robot_asks(self):
        tab = self.show()
        words = tab.get_by_label("Tell it something, or answer")
        words.type("Not the green")
        self.robot.now["question"] = "Which one first?"
        tab.get_by_text("Which one first?").wait_for()
        words.type(" one")
        self.assertEqual(words.input_value(), "Not the green one")
        words.press("Enter")
        self.until(lambda: ("tell", "Not the green one") in self.robot.pressed)
        tab.get_by_role("button", name="Stop", exact=True).focus()
        self.robot.now["question"] = None
        time.sleep(1.5)
        tab.keyboard.press("Enter")
        self.until(lambda: ("stop",) in self.robot.pressed)

    def test_a_program_that_hangs_does_not_look_like_one_that_works(self):
        tab = self.show()
        self.robot.slow = 20
        tab.get_by_role("button", name="Stop", exact=True).click()
        tab.get_by_text("Press the red button on the guard.").wait_for()
        tab.get_by_text("No answer.").wait_for(timeout=12000)
        self.assertTrue(tab.get_by_role("button", name="Stop", exact=True).is_visible())
        self.robot.slow = 0

    def test_a_call_that_nobody_can_read_does_not_hide_the_rest(self):
        self.robot.now["events"] = [dict(n=1, kind="says", text="First words"), dict(n=2, kind="call", tool="move", given=None),
                                    dict(n=3, kind="call", tool="ask", given=None), dict(n=4, kind="says", text="Second words")]
        tab = self.show()
        tab.get_by_text("First words").wait_for()
        tab.get_by_text("Second words").wait_for()

    def test_a_lesson_is_not_lost_and_a_hold_says_what_to_do(self):
        self.robot.now.update(phase="ready", tries=[dict(id="20261229-180348-e230", at=1, seconds=60, done=True, note="All in.")])
        tab = self.show(1366, 900)
        lesson = tab.get_by_label("What should it do differently? It remembers this.")
        lesson.type("Gentler with the glass ones")
        self.robot.now["job"] = dict(JOB, lessons=["Something new"])
        tab.get_by_text("Something new").wait_for()
        self.assertEqual(lesson.input_value(), "Gentler with the glass ones")
        tab.get_by_role("button", name="Not right").click()
        self.until(lambda: ("judge", "20261229-180348-e230", False, "Gentler with the glass ones") in self.robot.pressed)
        self.robot.now.update(phase="hands", why="Somebody pressed Stop.")
        tab.get_by_text("Fold both arms back until they rest on their stops").wait_for()

    def until(self, test, seconds=6):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, self.robot.pressed)
            time.sleep(0.05)
