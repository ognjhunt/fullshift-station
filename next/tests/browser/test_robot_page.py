"""The robot's own page in a real browser, with a pretend robot behind it: what a person sees, types and presses."""

import io
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch

try:
    from PIL import Image
except ImportError:
    Image = None

from station import health, robot
from tests.browser import drive, states
from tests.browser.drive import unittest

JOB = {**states.NONE, "title": "Pack jars", "do": "Put each jar in the box."}


class Pretend(states.Pretend):
    """A robot that packs jars, for the page's tests and for those of the app."""

    def __init__(self):
        super().__init__(states.state(desk=None, phase="running", seconds=1, job=dict(JOB)))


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
        tab.set_default_timeout(20000)
        tab.goto(self.served.url)
        tab.locator("#now h1").wait_for()
        return tab

    def test_stop_is_in_sight_on_a_small_laptop_and_a_phone(self):
        for size in ((1366, 641), (1280, 720), (390, 664)):
            tab = self.show(*size)
            box = tab.get_by_role("button", name="Stop", exact=True).bounding_box()
            self.assertLess(box["y"] + box["height"], size[1], size)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])

    def test_a_new_place_needs_nothing_but_start(self):
        """The page says that the robot looks around first, how far it is, and in one sentence what a person can do if it cannot."""
        setup = dict(title="I2RT ABC Box", cameras=[], uncut=[], tellers=[], measure={})
        self.robot.now.update(phase="ready", setup=setup, unseen=True, known=None, knowing=None)
        tab = self.show()
        tab.get_by_text("First I look around").wait_for()
        self.assertEqual(tab.locator("#now button").count(), 1)
        tab.locator("#details > summary").click()
        self.assertEqual(tab.get_by_text("Show it where").count() + tab.get_by_text("Measure").count(), 0)
        tab.get_by_role("button", name="Start", exact=True).click()
        self.robot.now.update(phase="knowing", knowing=dict(step=6, steps=21))
        tab.get_by_role("heading", name="I look around.").wait_for()
        self.assertEqual(tab.get_by_role("progressbar").get_attribute("value"), "6")
        for size in ((1366, 641), (390, 664)):
            tab.set_viewport_size(dict(width=size[0], height=size[1]))
            box = tab.get_by_role("button", name="Stop", exact=True).bounding_box()
            self.assertLessEqual(box["y"] + box["height"], size[1], size)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
        tab.get_by_role("button", name="End this and go back").click()
        tab.get_by_role("button", name="Stop", exact=True).click()
        why = "Something covers the camera above. Uncover it. Then press Start again."
        self.robot.now.update(phase="ready", knowing=None, why=why, setup=dict(setup, cameras=["above"]))
        tab.get_by_text(why).wait_for()
        tab.get_by_role("button", name="Show it where the camera “above” stands").wait_for()
        self.robot.now.update(why=None, unseen=False, known="The robot knows this place now.", setup=setup)
        tab.get_by_text("The robot knows this place now.").wait_for()
        self.assertEqual([one[0] for one in self.robot.pressed], ["start", "end", "stop"])

    def test_words_and_focus_stay_while_the_robot_asks(self):
        tab = self.show()
        tab.locator("#details > summary").click()
        words = tab.get_by_label("Tell it something while it works")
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
        tab.locator("#doing").wait_for()
        self.assertEqual(tab.locator("#along").inner_text(), "")
        self.robot.now["watch"] = "The red cube fell down."
        tab.locator("#along").get_by_text("The red cube fell down.").wait_for()
        self.assertTrue(tab.get_by_role("button", name="Stop").first.is_visible())
        self.robot.now["watch"] = None
        self.until(lambda: not tab.locator("#along").inner_text())

    def test_a_guard_that_leaves_the_power_on_is_said_whoever_stopped_the_robot(self):
        """Somebody presses Stop and opens the guard, as people do. The arms still have power, and the page must not keep that to itself."""
        found = dict(busy=False, checked=True, guard=health.LIVE, lines=[], different=[])
        stopped = "Somebody pressed Stop on the page."
        self.robot.now = states.state(desk=None, phase="held", why=f"{health.LIVE} {stopped}", simple=dict(held="person"), health=found)
        tab = self.show()
        said = tab.locator("#now").get_by_text(health.LIVE)
        said.wait_for()
        for now in (dict(phase="held", why=f"{health.LIVE} The guard is open.", simple=dict(held="program")), {}, dict(simple=dict(trouble=health.LIVE)), dict(simple=dict(trouble="The disk is full."))):
            self.robot.now = states.state(desk=None, health=found, **now)
            words = now.get("simple", {}).get("trouble") or now.get("why") or "I put the red block"
            tab.locator("#now").get_by_text(words).wait_for()
            self.assertEqual(said.count(), 1, now)
        tab.locator("#details > summary").click()
        tab.get_by_text("Check the robot again").wait_for()
        self.assertEqual(tab.get_by_text("All fine").count(), 0)
        self.robot.now = states.state(desk=None, health={**found, "guard": None})
        tab.get_by_text("Checked today. All fine.").wait_for()
        self.assertEqual(said.count(), 0)

    def test_a_call_that_nobody_can_read_does_not_hide_the_rest(self):
        self.robot.now["events"] = [dict(n=1, kind="says", text="First words"), dict(n=2, kind="call", tool="move", given=None),
                                    dict(n=3, kind="call", tool="ask", given=None), dict(n=4, kind="says", text="Second words")]
        tab = self.show()
        tab.locator("#details > summary").click()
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
        self.assertEqual(tab.get_by_role("button", name="Start", exact=True).count(), 0)
        # What it was told is only a guess beside an empty box, and it goes on only once every box has a number.
        tab.get_by_role("button", name="Inches").click()
        tab.get_by_text("My guess: 24").wait_for()
        self.assertEqual([one.input_value() for one in tab.locator("#now input").all()], ["", "", ""])
        tab.get_by_role("button", name="I measured it. This is right").click()
        tab.get_by_text("Write a number in every box.").wait_for()
        for name, inches in (("Ahead", "0"), ("To the right", "24"), ("Higher", "0")):
            tab.get_by_label(name + ", in inches").fill(inches)
        tab.get_by_role("button", name="Centimetres").click()  # no number counts in another unit than the one it was written in
        self.assertEqual([one.input_value() for one in tab.locator("#now input").all()], ["", "", ""])
        tab.get_by_text("My guess: 61").wait_for()
        for name, cm in (("Ahead", "0"), ("To the right", "59.5"), ("Higher", "0")):
            tab.get_by_label(name + ", in cm").fill(cm)
        self.assertFalse([one for one in self.robot.pressed if one[0] == "size"])
        tab.get_by_role("button", name="I measured it. This is right").click()
        self.until(lambda: ("size", "right_foot", [0, -0.595, 0]) in self.robot.pressed)
        del setup["measure"]["right_foot"]
        tab.get_by_role("heading", name="camera post").wait_for()
        tab.get_by_role("button", name="Inches").click()
        for name, inches in (("How far ahead its back edge is", "-2"), ("How far ahead its front edge is", "0"), ("How far right its left edge is", "11"),
                             ("How far right its right edge is", "13"), ("How high it begins", "0"), ("How high it ends", "25")):
            tab.get_by_label(name + ", in inches").fill(inches)
        tab.get_by_role("button", name="I measured it. This is right").click()
        self.until(lambda: any(one[:2] == ("size", "blocks") for one in self.robot.pressed))
        ((name, *sides),) = self.robot.pressed[-1][2]
        self.assertEqual((name, [[round(x, 4) for x in side] for side in sides]), ("camera post", [[-0.0508, 0], [-0.3302, -0.2794], [0, 0.635]]))
        setup["measure"] = {}
        tab.get_by_role("button", name="Start", exact=True).wait_for()
        tab.locator("#details > summary").click()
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

    def test_a_person_puts_right_what_the_robot_calls_its_places(self):
        def rename(name, new):
            self.robot.pressed.append((name, new))
            around.update(names=[new], places=[f"{new}: middle at x 0.450, y -0.120, z 0.050, 56 x 28 cm, level."])

        around = dict(names=["lower shelf"], places=["lower shelf: middle at x 0.450, y -0.120, z 0.050, 56 x 28 cm, level."], pictures=1)
        self.robot.around = SimpleNamespace(shown=[0], picture=lambda n: b"\xff\xd8\xff\xd9", rename=rename)
        self.robot.now.update(phase="ready", around=around)
        tab = self.show()
        tab.locator("#details > summary").click()
        tab.get_by_text("What it knows of this place (1)").click()
        tab.get_by_text("56 x 28 cm, level").wait_for()
        self.assertEqual(tab.locator("#places img").get_attribute("src"), "place/0?lower%20shelf")
        box = tab.get_by_label("lower shelf")
        box.fill("Shelf 2")
        box.press("Enter")
        self.until(lambda: ("lower shelf", "Shelf 2") in self.robot.pressed)
        tab.get_by_label("Shelf 2").wait_for()

    def test_a_camera_that_the_robot_could_not_place_is_asked_for_with_its_picture(self):
        out = io.BytesIO()
        Image.new("RGB", (640, 480), "grey").save(out, "JPEG")
        self.robot.eyes = SimpleNamespace(views=("wrist2", "unsorted1", "unsorted2", "unsorted3"), peek=lambda view: out.getvalue())
        setup = dict(title="I2RT ABC Box", cameras=[], tellers=[], measure=dict(cameras=dict(views=["unsorted1", "unsorted2", "unsorted3"], places=dict(above="above", wrist="on the left hand"))))

        def cameras(given):
            self.robot.pressed.append(("cameras", given))
            setup["measure"] = {}
        self.robot.cameras = cameras
        self.robot.now.update(phase="ready", views=["wrist2", "unsorted1", "unsorted2", "unsorted3"], setup=setup)
        tab = self.show(1366, 900)
        tab.get_by_role("heading", name="Where is each camera?").wait_for()
        self.assertEqual((tab.locator("select").count(), tab.get_by_role("button", name="Start", exact=True).count()), (3, 0))
        self.assertNotIn("unsorted", tab.locator("#now").inner_text())
        right = tab.get_by_role("button", name="This is right")
        for chosen, trouble in (((), "Say it for every picture."), (("Above", "Above", "Not used"), "Two pictures have the same place."),
                                (("Above", "Not used", "Not used"), "Which picture comes from the camera on the left hand?")):
            for n, words in enumerate(chosen):
                tab.locator("select").nth(n).select_option(label=words)
            right.click()
            tab.get_by_text(trouble).wait_for()
        tab.locator("select").nth(1).select_option(label="On the left hand")
        right.click()
        tab.get_by_role("button", name="Start", exact=True).wait_for()
        self.assertEqual(self.robot.pressed, [("cameras", {"above": "unsorted1", "wrist": "unsorted2"})])
        tab.locator("#details > summary").click()
        tab.get_by_role("button", name="Say again which camera is which").click()
        self.until(lambda: self.robot.pressed[-1] == ("cameras", None))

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
        tab.get_by_role("heading", name="Which camera is which").wait_for()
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
        tab.get_by_role("button", name="Stop", exact=True).wait_for()
        self.assertFalse(tab.get_by_text("guard").count())
        tab.locator("#details > summary").click()
        tab.get_by_label("Tell it something while it works").press("Escape")
        self.until(lambda: ("stop",) in self.robot.pressed)
        # Covered by another window it goes on, and says that it is covered. Only a page that is closed never asks again.
        asked = []
        tab.on("request", lambda request: asked.append(request.url.rpartition("/")[2]))
        hide = "hidden => Object.defineProperty(document, 'hidden', { get: () => hidden, configurable: true })"
        tab.evaluate(hide, True)
        tab.wait_for_timeout(1500)
        asked.clear()
        self.hears(tab, lambda: {"state", "hidden"} & set(asked))
        self.assertEqual({one for one in asked if one in ("state", "hidden")}, {"hidden"})
        tab.evaluate(hide, False)
        self.hears(tab, lambda: "state" in asked)

    def hears(self, tab, test):
        """The browser tells what it asked for only while somebody waits for it."""
        for _ in range(20):
            tab.wait_for_timeout(1000)
            if test():
                return
        self.fail("The page did not ask any more.")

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

    def test_a_job_that_the_customer_approved_says_so_and_is_not_forced_on_words_written_here(self):
        words, at = dict(title="Pack all jars", do="Put each jar in the box. Label facing out."), 1798567428000
        self.robot.now.update(phase="ready", approved=dict(version=1, by="Ana Ruiz", at=at, changed=False, new=None))
        chosen = []
        with patch.object(robot.approved, "choose", lambda _, use: chosen.append(use)):
            tab = self.show(390, 844)
            self.robot.now["approved"] = dict(version=1, by="Ana Ruiz", at=at, changed=True, new=dict(version=2, by="Ben Ito", at=at, words=words, photos=1, kept=False))
            tab.get_by_text("Label facing out.").wait_for()
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), 390)
            tab.get_by_role("button", name="Keep this one").click()
            self.until(lambda: chosen == [False])
            self.robot.now["approved"]["new"]["kept"] = True
            tab.get_by_text("Ben Ito approved another job.").wait_for()
            tab.get_by_role("button", name="Take that one").click()
            self.until(lambda: chosen == [False, True])

    def until(self, test, seconds=6):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, self.robot.pressed)
            time.sleep(0.05)
