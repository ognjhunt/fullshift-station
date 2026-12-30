"""The robot's own page in a real browser, with a pretend robot behind it: what a person sees, types and presses."""

import io
import threading
import time
from types import SimpleNamespace

try:
    from PIL import Image
except ImportError:
    Image = None

from station import robot
from tests.browser import drive
from tests.browser.drive import unittest

JOB = dict(title="Pack jars", do="Put each jar in the box.", right="", wrong="", lessons=[], photos=[])


class Pretend:
    """Says what the test wants and remembers what was pressed."""

    def __init__(self):
        self.now = dict(phase="running", practice=False, ready=True, linked=True, ending=False, job=dict(JOB), events=[], seconds=1, question=None,
                        why=None, setup=None, tries=[], count=dict(same=0, right=0, all=0, allright=0), views=["above", "wrist", "wrist2"], warm=None)
        self.pressed, self.slow, self.practice = [], 0, None
        self.eyes = SimpleNamespace(views=("above", "wrist", "wrist2"), peek=lambda view: b"\xff\xd8\xff\xd9")
        self.job = SimpleNamespace(write=lambda **change: self.now["job"].update(change), add_photo=lambda *_: None)

    phase = property(lambda self: self.now["phase"])

    def state(self):
        time.sleep(self.slow)
        return self.now

    def __getattr__(self, name):
        if name not in ("start", "stop", "end", "ready", "back", "free", "judge", "tell", "size", "learn", "look_still"):
            raise AttributeError(name)

        def press(*given):
            time.sleep(self.slow)
            self.pressed.append((name, *given))
            return 0.004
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

    def test_what_the_watcher_saw_stands_in_one_line_and_takes_no_words_away(self):
        tab = self.show()
        self.assertFalse(tab.locator("#watch").is_visible())
        words = tab.get_by_label("Tell it something, or answer")
        words.type("Not the")
        self.robot.now["watch"] = "The red cube fell down."
        tab.get_by_text("The red cube fell down.").wait_for()
        words.type(" green one")
        self.assertEqual(words.input_value(), "Not the green one")
        self.robot.now["watch"] = None
        self.until(lambda: not tab.locator("#watch").is_visible())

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

    def test_whoever_sets_it_up_checks_sizes_and_shows_where_a_camera_stands(self):
        out = io.BytesIO()
        Image.new("RGB", (640, 480), "grey").save(out, "JPEG")
        still = {"above": out.getvalue(), "wrist": out.getvalue()}
        setup = dict(title="I2RT ABC Box", cameras=["above"], tellers=["wrist"], measure=dict(
            right_foot=dict(words="from foot to foot", value=[0, -0.61, 0]),
            blocks=dict(words="every solid thing", value=[["camera post", [-0.05, 0], [-0.335, -0.275], [0, 0.7]]])))
        self.robot.now.update(phase="ready", setup=setup)
        tab = self.show(1366, 900)
        self.assertEqual(tab.get_by_role("button", name="Start one try").count(), 0)
        tab.get_by_label("To the right, in cm").fill("59.5")
        tab.get_by_role("button", name="I measured it. This is right").click()
        self.until(lambda: ("size", "right_foot", [0, -0.595, 0]) in self.robot.pressed)
        del setup["measure"]["right_foot"]
        tab.get_by_role("heading", name="camera post").wait_for()
        self.assertEqual([tab.get_by_label(name).input_value() for name in ("Left edge, to the right, in cm", "Right edge, to the right, in cm")], ["27.5", "33.5"])
        tab.get_by_label("Top, in cm").fill("65")
        tab.get_by_role("button", name="I measured it. This is right").click()
        self.until(lambda: ("size", "blocks", [["camera post", [-0.05, 0], [-0.335, -0.275], [0, 0.65]]]) in self.robot.pressed)
        setup["measure"] = {}
        tab.get_by_role("button", name="Start one try").wait_for()
        show = tab.get_by_role("button", name="Show it where the camera “above” stands")
        self.robot.still = {"wrist": still["wrist"]}
        show.click()
        tab.get_by_text("No picture came from “above”. Check the camera and try again.").wait_for()
        self.robot.still = still

        def late(route):  # a click before the picture is there would count as its corner
            time.sleep(0.4)
            route.continue_()
        tab.route("**/still/**", late)
        show.click()
        above, wrist = tab.get_by_alt_text("What “above” sees"), tab.get_by_alt_text("What “wrist” sees")
        for n in range(4):
            above.click(position={"x": 60 + 40 * n, "y": 50 + 30 * (n % 2)})
            wrist.click(position={"x": 50 + 30 * n, "y": 40})
        above.click(position={"x": 100, "y": 120})
        box = tab.get_by_role("dialog")
        box.get_by_label("Ahead, in cm").fill("40")
        box.get_by_label("To the left, in cm").fill("-20")
        box.get_by_role("button", name="Use these numbers").click()
        self.assertEqual(box.get_by_role("listitem").count(), 5)
        box.get_by_role("button", name="Done").click()
        tab.get_by_text("It knows now, to 4 mm.").wait_for()
        _, view, marks = next(one for one in self.robot.pressed if one[0] == "learn")
        self.assertEqual((view, len(marks), marks[0]["by"], marks[4]["place"]), ("above", 5, "wrist", [0.4, -0.2]))
        self.assertTrue(all(0 < x < 640 and 0 < y < 480 for one in marks for x, y in [one["at"]]), marks)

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

    def test_an_arm_on_a_desk_has_its_own_words_and_the_keyboard_stops_it(self):
        out = io.BytesIO()
        Image.new("RGB", (640, 480), "grey").save(out, "JPEG")
        self.robot.shots = [((0.2, 0, 0.02), {"above": out.getvalue()})] * 5
        self.robot.eyes = SimpleNamespace(views=("camera1", "camera2"), peek=lambda view: out.getvalue())
        about = dict(name="Pretend arm", confirmed=False, roles={}, ai="One", ais=["One", "Two"], second=True, shots=0, places=5, film=True, learned={}, blind=["above"])

        def cameras(given):
            self.robot.pressed.append(("cameras", given))
            self.robot.eyes.views = ("above",)
            self.robot.now.update(views=["above"], desk=dict(about, confirmed=True, shots=5))
        self.robot.cameras = cameras
        self.robot.now.update(phase="ready", views=["camera1", "camera2"], desk=about)
        tab = self.show(1366, 900)
        tab.get_by_text("Which camera is which").wait_for()
        for box in tab.locator("select").all():
            box.select_option("above")
        tab.get_by_role("button", name="This is right").click()
        tab.get_by_text("Two pictures have the same place.").wait_for()
        tab.locator("select").nth(1).select_option("")
        tab.get_by_role("button", name="This is right").click()
        for n in range(5):  # the tip of the hand in five pictures
            tab.wait_for_function("n => { const i = document.querySelector('.aim img'); return i?.src.includes(`shot/${n}/above`) && i.naturalWidth }", arg=n)
            tab.locator(".aim img").click(position={"x": 100, "y": 120})
        tab.get_by_role("button", name="Learn it").click()
        tab.get_by_text("knows the desk now, to 4 mm.").wait_for()
        _, view, marks = next(one for one in self.robot.pressed if one[0] == "learn")
        self.assertEqual((view, [one["n"] for one in marks]), ("above", [0, 1, 2, 3, 4]))
        self.assertEqual(self.robot.pressed[0], ("cameras", {"above": "camera1"}))
        self.robot.now.update(phase="running", desk=dict(about, confirmed=True))
        tab.get_by_text("Working").wait_for()
        self.assertFalse(tab.get_by_text("guard").count())
        tab.get_by_label("Tell it something, or answer").press("Escape")
        self.until(lambda: ("stop",) in self.robot.pressed)
        # Covered by another window it goes on, and says that it is covered. Only a page that is closed never asks again.
        asked = []
        tab.on("request", lambda request: asked.append(request.url.rpartition("/")[2]))
        hide = "hidden => Object.defineProperty(document, 'hidden', { get: () => hidden, configurable: true })"
        tab.evaluate(hide, True)
        tab.wait_for_timeout(1500)
        asked.clear()
        tab.wait_for_timeout(4500)
        self.assertEqual({one for one in asked if one in ("state", "hidden")}, {"hidden"})
        tab.evaluate(hide, False)
        tab.wait_for_timeout(4500)
        self.assertEqual(asked[-1:] and [one for one in asked if one in ("state", "hidden")][-1], "state")

    def test_a_covered_page_that_is_closed_says_so(self):
        tab = self.show()
        tab.evaluate("Object.defineProperty(document, 'hidden', { get: () => true, configurable: true })")
        until = time.monotonic() + 8
        while not getattr(self.robot, "away", False) and time.monotonic() < until:
            tab.wait_for_timeout(100)
        self.assertTrue(self.robot.away)
        tab.goto("about:blank")
        until = time.monotonic() + 8
        while self.robot.away and time.monotonic() < until:
            tab.wait_for_timeout(100)
        self.assertFalse(self.robot.away)

    def until(self, test, seconds=6):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, self.robot.pressed)
            time.sleep(0.05)
