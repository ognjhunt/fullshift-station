"""The front of the robot's page in a real browser: one field, one button, one line, one Stop."""

import threading
import time

from station import robot
from tests.browser import drive, states
from tests.browser.drive import unittest

SMALL, PHONE = (1366, 641), (390, 664)  # a common laptop and a phone, with what the browser takes of their screens


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class FrontPage(unittest.TestCase):
    def setUp(self):
        self.browser = drive.browser()

    def show(self, name, size=SMALL, **more):
        self.robot = states.Pretend({**states.STATES[name], **more})
        served = robot.Page(self.robot)
        threading.Thread(target=served.server.serve_forever, daemon=True).start()
        self.addCleanup(served.server.shutdown)
        tab = self.browser.new_page(viewport={"width": size[0], "height": size[1]})
        self.addCleanup(tab.close)
        tab.set_default_timeout(20000)
        self.wrong = []
        tab.on("pageerror", lambda problem: self.wrong.append(str(problem)))
        tab.goto(served.url)
        tab.locator("#now h1").wait_for()
        return tab

    def until(self, test, seconds=20):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end, self.robot.pressed)
            time.sleep(0.05)

    def button(self, tab, name):
        return tab.get_by_role("button", name=name, exact=True)

    def test_one_field_one_button_and_nothing_starts_by_accident(self):
        tab = self.show("1-ready-first")
        self.assertEqual([one.inner_text() for one in tab.locator("#now button").all()], ["Start"])
        self.assertEqual(tab.locator("#now textarea, #now input:not([type=checkbox]), #now select").count(), 1)
        words = tab.get_by_label("What should it do?")
        start = self.button(tab, "Start")
        start.click()
        tab.get_by_text("Say first what it should do.").wait_for()
        words.click()
        tab.keyboard.type("Put the red cube")
        tab.keyboard.press("Enter")
        tab.keyboard.type("on the blue one")
        tab.keyboard.press("Control+Enter")
        time.sleep(.3)
        self.assertNotIn("start", [one[0] for one in self.robot.pressed])
        start.click()
        tab.get_by_text("Look first, then tick the box above.").wait_for()
        self.assertNotIn("start", [one[0] for one in self.robot.pressed])
        tab.get_by_role("checkbox").check()
        start.click()
        self.until(lambda: ("start", "Put the red cube\non the blue one", False, True) in self.robot.pressed)
        self.assertEqual(self.wrong, [])

    def test_the_ai_reads_the_sentence_as_soon_as_somebody_leaves_the_field(self):
        tab = self.show("1-ready-first")
        tab.get_by_label("What should it do?").type("Put the red cube on the blue one")
        self.assertEqual(self.robot.pressed, [])
        tab.get_by_role("checkbox").check()
        self.until(lambda: self.robot.pressed == [("words", "Put the red cube on the blue one", False)])

    def test_what_is_typed_stays_while_the_robot_reports(self):
        tab = self.show("1-ready-first")
        words = tab.get_by_label("What should it do?")
        words.type("Put the red")
        self.robot.now["why"] = "The motors are still warm. Give them a few minutes."
        tab.get_by_text("still warm").wait_for()
        self.assertEqual(words.input_value(), "Put the red")

    def test_what_the_ai_takes_for_right_can_be_changed_where_it_stands(self):
        tab = self.show("2-ready")
        right = tab.get_by_label("Right when", exact=True)
        self.assertEqual(right.input_value(), states.JOB["right"])
        right.fill("The blue cube lies in the middle of the tray.")
        right.press("Enter")
        self.until(lambda: self.robot.now["job"]["right"] == "The blue cube lies in the middle of the tray.")
        tab.get_by_label("What should it do?").fill("Something quite different")
        self.assertEqual(tab.get_by_label("Right when", exact=True).count(), 0)  # it belonged to the other sentence

    def test_stop_is_always_in_sight_and_the_keyboard_stops_it(self):
        for name in ("3-reading", "4-working", "5-asks", "10-going-back", "21-guard-working", "30-getting-to-know", "31-batch"):
            for size in (SMALL, (1366, 768), PHONE):
                tab = self.show(name, size)
                for _ in range(2):  # and also far down in Details
                    box = self.button(tab, "Stop").bounding_box()
                    self.assertTrue(0 <= box["y"] and box["y"] + box["height"] <= size[1] and box["height"] >= 70, (name, size, box))
                    self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
                    tab.locator("#details > summary").click()
                    tab.evaluate("scrollTo(0, 1e6)")
                tab.keyboard.press("Escape")
                self.until(lambda: ("stop",) in self.robot.pressed)
                tab.close()

    def test_who_presses_stop_twice_starts_nothing(self):
        for name, after, label in (("4-working", dict(phase="held"), "Bring it back"), ("4-working", states.STATES["6-done"], "Try again")):
            tab = self.show(name)
            tab.evaluate("""label => { window.presses = 0; new MutationObserver(() => {       // a finger that is quicker than any eye
                const next = [...document.querySelectorAll("#now button")].find(one => one.innerText === label);
                if (next && !window.presses++) { next.click(); setTimeout(() => next.click(), 300); } }).observe(document.getElementById("now"), { childList: true, subtree: true }); }""", label)
            self.robot.now = {**self.robot.now, **after}  # the arm has stopped by itself in this very moment
            self.button(tab, label).wait_for()
            tab.wait_for_function("window.presses > 0")
            time.sleep(.5)
            self.assertEqual([one for one in self.robot.pressed if one[0] in ("back", "start")], [], label)
            self.button(tab, label).click()  # once somebody has seen it, it works
            self.until(lambda: any(one[0] in ("back", "start") for one in self.robot.pressed))
            tab.close()

    def test_the_line_changes_and_nothing_else(self):
        tab = self.show("4-working")
        self.assertEqual(tab.locator("#now h1").inner_text(), "Carrying the blue cube to the tray.")
        tab.evaluate("document.querySelector('#now .stop.big').dataset.same = 'yes'")
        self.robot.now["simple"]["line"] = "Letting go"
        self.robot.now["seconds"] = 65
        tab.get_by_text("Letting go.").wait_for()
        tab.get_by_text("1 min 5 s").wait_for()
        self.assertEqual(tab.locator("#now [data-same]").count(), 1)  # the button under the finger is still the same one

    def test_an_answer_that_broke_off_is_no_answer(self):
        tab = self.show("4-working")
        said = []
        tab.on("console", lambda one: said.append(one.text))
        tab.route("**/state", lambda route: route.fulfill(status=200, content_type="application/json", body='{"phase": "run'))
        tab.get_by_text("No answer.").wait_for()
        self.assertTrue(self.button(tab, "Stop").is_visible())
        self.assertEqual([one for one in said if "TypeError" in one], [])
        tab.unroute("**/state")
        tab.get_by_text("Carrying the blue cube to the tray.").wait_for()

    def test_after_it_a_lesson_counts_without_yes_or_no(self):
        tab = self.show("6-done")
        tab.get_by_label("It should have …").type("gone lower")
        self.robot.now["count"]["all"] = 3
        time.sleep(1.2)
        self.assertEqual(tab.get_by_label("It should have …").input_value(), "gone lower")
        self.button(tab, "Try again").click()
        self.until(lambda: any(one[0] == "start" for one in self.robot.pressed))
        self.assertEqual(self.robot.pressed, [("judge", states.TRY["id"], None, "gone lower"), ("start", None, False, True)])
        self.button(tab, "Yes").click()
        self.until(lambda: ("judge", states.TRY["id"], True, "") in self.robot.pressed)
        self.robot.now["simple"]["over"]["right"] = True
        tab.get_by_text("You said it was right.").wait_for()
        self.assertEqual(tab.get_by_label("It should have …").input_value(), "gone lower")  # and does not seem to be lost

    def test_something_else_begins_with_an_empty_field(self):
        tab = self.show("7-could-not", PHONE)
        tab.get_by_text("The cube slipped out of the hand twice.").wait_for()
        self.assertEqual((tab.get_by_text("Was it right?").count(), tab.get_by_label("It should have …").count()), (0, 1))  # there is nothing to ask
        self.button(tab, "Something else").click()
        words = tab.get_by_label("What should it do?")
        self.assertEqual((words.input_value(), tab.evaluate("document.activeElement.id")), ("", "job-words"))
        words.type("Put the pen in the cup")
        self.button(tab, "Start").click()
        self.until(lambda: ("start", "Put the pen in the cup", True, True) in self.robot.pressed)

    def test_who_says_that_a_piece_is_right_goes_on_with_the_same_press(self):
        tab = self.show("24-first-piece")
        tab.get_by_text("1 of 3 right in a row. Then it goes on by itself.").wait_for()
        self.assertEqual([one.inner_text() for one in tab.locator("#now button").all()], ["Yes, next one", "No"])
        self.button(tab, "Yes, next one").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], True, ""), ("start", None, False, True)])
        self.robot.now = states.STATES["25-third-piece"]
        self.robot.pressed.clear()
        self.button(tab, "Yes, do the rest").wait_for()
        tab.get_by_text("It goes on by itself until nothing is left.").wait_for()
        self.button(tab, "No").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], False, "")])
        self.robot.now = states.STATES["27-not-right"]
        tab.get_by_role("heading", name="Not right.").wait_for()
        tab.get_by_label("It should have …").type("let go lower")
        self.button(tab, "Try again").click()
        self.until(lambda: self.robot.pressed[1:] == [("judge", states.TRY["id"], None, "let go lower"), ("start", None, False, True)])
        self.assertEqual(self.wrong, [])

    def test_when_nothing_is_left_a_yes_starts_nothing(self):
        tab = self.show("26-last-piece")
        self.button(tab, "Yes, it is right").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], True, "")])
        self.robot.now["simple"]["over"]["right"] = True
        self.robot.now["batch"].update(earned=2)
        tab.get_by_text("Put new things out first.").wait_for()
        self.button(tab, "Next one").click()
        self.until(lambda: self.robot.pressed[1:] == [("start", None, False, True)])

    def test_without_its_second_look_it_never_promises_to_go_on_alone(self):
        tab = self.show("25-third-piece", batch=states.rounds(earned=2, checked=False))
        self.button(tab, "Yes, next one").wait_for()
        self.assertEqual(tab.get_by_text("by itself").count(), 0)

    def test_many_from_one_press_and_what_it_asks(self):
        tab = self.show("31-batch")
        tab.get_by_text("5 right").wait_for()
        self.button(tab, "Stop after this one").click()
        self.until(lambda: self.robot.batch.enough)
        self.robot.now = states.STATES["32-is-this-right"]
        self.button(tab, "Yes, go on").click()
        self.until(lambda: self.robot.pressed == [("answer", True), ("start", None, False, True, True)])
        self.robot.pressed.clear()
        self.button(tab, "No").click()
        self.until(lambda: self.robot.pressed == [("answer", False)])
        self.robot.now = states.STATES["34-batch-stopped"]
        tab.get_by_text("Something fell down").wait_for()
        self.button(tab, "Go on").click()
        self.until(lambda: self.robot.pressed[1:] == [("start", None, False, True, True)])
        self.robot.pressed.clear()
        self.robot.now = states.STATES["33-batch-over"]
        tab.get_by_role("heading", name="All done.").wait_for()
        self.button(tab, "Start again").click()
        self.until(lambda: self.robot.pressed == [("start", None, False, True, False)])
        self.assertEqual(self.wrong, [])

    def test_a_robot_behind_a_guard_keeps_its_words(self):
        tab = self.show("20-guard-ready-first")
        tab.get_by_text("The guard is shut, nobody is near").wait_for()
        self.robot.now = states.STATES["21-guard-working"]
        tab.get_by_text("In danger use the red button on the guard, never this one.").wait_for()
        self.robot.now = states.STATES["22-guard-stopped"]
        tab.get_by_text("Look from outside that nobody is near").wait_for()
        self.assertEqual(tab.get_by_text("Somebody pressed Stop").count(), 0)

    def test_a_site_sees_no_ai_and_no_price_and_the_owner_sees_both(self):
        tab = self.show("6-done", desk=None, views=["above"])
        tab.locator("#details > summary").click()
        tab.locator("#tries summary").click()
        self.assertNotRegex(tab.locator("body").inner_text(), r"\$|Gemini|Helium")
        tab = self.show("6-done")
        self.assertNotRegex(tab.locator("#now").inner_text(), r"\$|Gemini|Helium")
        tab.locator("#details > summary").click()
        tab.locator("#tries summary").click()
        self.assertRegex(tab.locator("#details").inner_text(), r"(?s)Gemini 4 Helium.*\$0\.040")

    def test_a_finger_and_a_screen_reader_find_everything(self):
        for name in ("1-ready-first", "4-working", "6-done", "9-stopped", "20-guard-ready-first", "35-new-job"):
            tab = self.show(name, PHONE)
            found = tab.evaluate("""() => { const seen = el => el.checkVisibility() && !el.closest("details:not([open]) > :not(summary)");
                return [...document.querySelectorAll("button, input, textarea, select, summary")].filter(seen).map(el => ({
                    name: el.getAttribute("aria-label") || el.labels?.[0]?.innerText || document.getElementById(el.getAttribute("aria-labelledby"))?.innerText || el.innerText,
                    tall: (el.type === "checkbox" ? el.closest("label") : el).getBoundingClientRect().height })) }""")
            for one in found:
                self.assertTrue(one["name"], (name, one))
                self.assertGreaterEqual(one["tall"], 24, (name, one))
            self.assertEqual(tab.locator("h1").count(), 1, name)
            tab.close()


if __name__ == "__main__":
    unittest.main()
