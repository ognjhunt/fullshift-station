"""The front of the robot's page in a real browser: its job, one button, one line, one Stop."""

import threading
import time

from station import robot
from tests.browser import drive, states
from tests.browser.drive import unittest

SMALL, PHONE = (1366, 641), (390, 664)  # a common laptop and a phone, with what the browser takes of their screens
WINDOW, TABLET = (1280, 720), (820, 1060)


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

    def starts(self):
        return [one for one in self.robot.pressed if one[0] == "start"]

    def test_a_job_that_is_there_is_the_heading_and_nobody_types(self):
        tab = self.show("1-the-job-is-there")
        self.assertEqual(tab.locator("#now h1").inner_text().replace("\n", " "), "I put the jars into the tray, six in each.")
        self.assertEqual([one.inner_text() for one in tab.locator("#now button").all()], ["Start"])
        self.assertEqual(tab.locator("#now input, #now textarea, #now select").count(), 0)
        tab.get_by_text("Press when everybody is one big step away from me.").wait_for()
        self.button(tab, "Start").click()
        self.until(lambda: self.starts() == [("start", None, True, False)])
        self.assertEqual(self.wrong, [])

    def test_before_an_ai_has_read_it_the_job_stands_as_it_was_written(self):
        job = {**states.JOB, "says": "", "out": ""}
        tab = self.show("1-the-job-is-there", job=job)
        self.assertEqual(tab.locator("#now h1").inner_text().replace("\n", " "), job["do"])

    def test_start_hears_nothing_in_its_first_second_and_never_the_enter_key(self):
        tab = self.show("1-the-job-is-there")
        tab.evaluate("""() => { window.at = 0; new MutationObserver(() => {
            const one = [...document.querySelectorAll("#now button")].find(one => one.innerText === "Start");
            if (one && !window.at) { window.at = performance.now(); one.click(); const look = setInterval(() => { if (!one.disabled) { window.woke = performance.now(); clearInterval(look); } one.click(); }, 20); }
            }).observe(document.getElementById("now"), { childList: true, subtree: true }); }""")
        self.robot.now["why"] = "The motors are still warm. Give them a few minutes."  # so that all of it is drawn anew
        tab.wait_for_function("() => window.woke")
        self.assertGreater(tab.evaluate("window.woke - window.at"), 950)
        self.until(self.starts)
        self.robot.pressed.clear()
        start = self.button(tab, "Start")
        tab.wait_for_function("() => [...document.querySelectorAll('#now button')].every(one => !one.disabled)")
        start.focus()
        tab.keyboard.press("Enter")
        time.sleep(.4)
        self.assertEqual(self.starts(), [])
        tab.keyboard.press("Space")  # whoever has no mouse
        self.until(self.starts)

    def test_a_robot_without_a_job_asks_and_enter_only_begins_a_line(self):
        tab = self.show("10-what-should-i-do")
        words = tab.get_by_label("What should I do?")
        self.button(tab, "Start").click()
        tab.get_by_text("Say first what I should do.").wait_for()
        words.click()
        tab.keyboard.type("stack 3 of")
        tab.keyboard.press("Enter")
        tab.keyboard.type("the cubes pls")
        tab.keyboard.press("Control+Enter")
        self.robot.now["why"] = "The motors are still warm. Give them a few minutes."
        tab.get_by_text("still warm").wait_for()
        self.assertEqual((words.input_value(), self.starts()), ("stack 3 of\nthe cubes pls", []))
        self.button(tab, "Start").click()
        self.until(lambda: self.starts() == [("start", "stack 3 of\nthe cubes pls", True, False)])

    def test_do_it_differently_and_back(self):
        tab = self.show("1-the-job-is-there")
        self.button(tab, "Do it differently").click()
        words = tab.get_by_label("What should I do differently?")
        self.assertEqual(tab.evaluate("document.activeElement.id"), "words")
        self.button(tab, "Back").click()
        self.button(tab, "Do it differently").click()
        words.type("only four in each tray today")
        self.button(tab, "Start").click()
        self.until(lambda: self.starts() == [("start", "only four in each tray today", True, True)])

    def test_stop_stands_whole_at_the_lower_edge_and_the_keyboard_stops_it(self):
        for name in ("2-working", "5-stopping", "6-going-back", "12-reading", "13-thinking", "15-a-question", "16-a-question-in-words", "31-looking-around", "41-guard-working", "50-knowing", "51-batch"):
            for size in (SMALL, PHONE, (1366, 768)):
                tab = self.show(name, size)
                for _ in range(2):  # and also far down in Details
                    box = self.button(tab, "Stop").bounding_box()
                    self.assertTrue(0 <= box["x"] and box["x"] + box["width"] <= size[0] and size[1] * .6 < box["y"] and box["y"] + box["height"] <= size[1] and box["height"] >= 80, (name, size, box))
                    self.assertGreater(box["width"], size[0] * .85)
                    self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0], (name, size))
                    tab.locator("#details > summary").click()
                    tab.evaluate("scrollTo(0, 1e6)")
                tab.keyboard.press("Escape")
                self.until(lambda: ("stop",) in self.robot.pressed)
                self.assertEqual(self.wrong, [])
                tab.close()

    def test_nothing_that_moves_the_arm_stands_where_stop_was_or_hears_the_second_press(self):
        for size in (SMALL, WINDOW, TABLET, PHONE):
            for after, label in (("5-stopped", "Bring my arm back"), ("3-done", "Start"), ("4-could-not", "Go on")):
                tab = self.show("2-working", size)
                stop = self.button(tab, "Stop").bounding_box()
                tab.evaluate("""label => { window.presses = 0; new MutationObserver(() => {       // a finger that is quicker than any eye
                    const next = [...document.querySelectorAll("#now button")].find(one => one.innerText === label);
                    if (next && !window.presses++) { next.click(); setTimeout(() => next.click(), 300); } }).observe(document.getElementById("now"), { childList: true, subtree: true }); }""", label)
                self.robot.now = {**self.robot.now, "phase": "ready", "events": [], **states.STATES[after]}  # the arm has stopped by itself in this very moment
                self.button(tab, label).wait_for()
                tab.wait_for_function("() => window.presses > 0")
                time.sleep(.5)
                self.assertEqual([one for one in self.robot.pressed if one[0] in ("back", "start")], [], label)
                box = self.button(tab, label).bounding_box()
                self.button(tab, label).click()  # once somebody has seen it, it works
                self.until(lambda: any(one[0] in ("back", "start") for one in self.robot.pressed))
                if size != PHONE:
                    self.assertLessEqual(box["y"] + box["height"], stop["y"] + 1, (label, size))
                tab.close()

    def test_the_line_changes_and_nothing_else(self):
        tab = self.show("2-working")
        self.assertEqual(tab.locator("#now h1").inner_text().replace("\n", " "), "Putting jar 4 into the tray.")
        tab.get_by_text("Two more after this one. About three minutes.").wait_for()
        tab.evaluate("document.querySelector('#now button.stop').dataset.same = 'yes'")
        for change, words in ((dict(simple=dict(line="Letting go", left="")), "Letting go."), (dict(question="Which one?"), "Which one?"), (dict(question=None, ending=True), "Stopping."), (dict(ending=False, phase="back"), "My arm goes back.")):
            self.robot.now = {**self.robot.now, **change, "simple": {**self.robot.now["simple"], **change.get("simple", {})}}
            tab.get_by_role("heading", name=words, exact=True).wait_for()
        self.assertEqual(tab.locator("#now [data-same]").count(), 1)  # the button under the finger is still the same one

    def test_stopped_only_when_it_stands_still_and_then_what_to_do(self):
        tab = self.show("5-stopping")
        tab.get_by_text("Keep your hands away.", exact=True).wait_for()
        self.assertEqual((tab.get_by_text("Stopped").count(), self.button(tab, "Bring my arm back").count()), (0, 0))
        self.robot.now = states.STATES["5-stopped"]
        tab.get_by_text("My arm has power and can come down.").wait_for()
        tab.get_by_text("My switch is at the back of my foot.").wait_for()
        self.button(tab, "Bring my arm back").click()
        self.until(lambda: ("back", True) in self.robot.pressed)

    def test_a_small_message_never_lies_on_stop(self):
        for size in (SMALL, WINDOW, TABLET, PHONE):
            tab = self.show("2-working", size)
            box = self.button(tab, "Stop").bounding_box()
            tab.evaluate("import(new URL('ui.js', location.href)).then(ui => ui.say('“What I should do” is saved, and it counts from the next try on.'))")
            tab.locator("#said > div").wait_for()
            said = tab.locator("#said > div").bounding_box()
            self.assertLessEqual(said["y"] + said["height"], box["y"], size)
            tab.close()

    def test_details_are_not_cut_by_stop(self):
        for size in (SMALL, WINDOW, TABLET, (768, 1024), (1920, 1080)):
            tab = self.show("2-working", size)
            stop, details = self.button(tab, "Stop").bounding_box(), tab.locator("#details > summary").bounding_box()
            self.assertGreaterEqual(details["y"], stop["y"] + stop["height"], size)
            tab.close()

    def test_when_the_watcher_stopped_it_the_page_says_why(self):
        hand = "The AI that watches along saw a hand near the robot and stopped it."
        tab = self.show("20-i-stopped", simple={**states.SIMPLE, "held": "program", "seen": hand}, why=hand)
        tab.get_by_role("heading", name="I stopped.").wait_for()
        tab.get_by_text(hand).wait_for()
        self.button(tab, "Bring my arm back").wait_for()

    def test_an_answer_is_a_press_too(self):
        tab = self.show("15-a-question")
        tab.get_by_text("Press when everybody is one big step away from me.").wait_for()
        self.button(tab, "In the left box").click()
        self.until(lambda: ("tell", "In the left box") in self.robot.pressed)
        tab = self.show("16-a-question-in-words")
        tab.get_by_label("Your answer").type("The big one")
        tab.keyboard.press("Enter")
        time.sleep(.4)
        self.assertEqual(self.robot.pressed, [])
        self.robot.now["seconds"] = 200
        self.button(tab, "Answer").click()
        self.until(lambda: ("tell", "The big one") in self.robot.pressed)

    def test_on_somebodys_own_bench_it_asks_for_the_next_thing(self):
        tab = self.show("11-own-done")
        self.button(tab, "Start").click()
        self.until(lambda: self.starts() == [("start", None, True, False)])  # nothing written: the same again
        tab = self.show("11-own-done")
        tab.get_by_label("What should I do next?").type("a bit more gently")
        self.button(tab, "Start").click()
        self.until(lambda: self.starts() == [("start", "a bit more gently", True, False)])

    def test_when_nobody_can_stop_it_any_more_the_page_says_so_by_itself(self):
        tab = self.show("2-working")
        time.sleep(1.5)  # the drawing for this moment has come
        self.robot.slow = 20
        self.button(tab, "Stop").click()
        tab.get_by_role("heading", name="Cut my power now.").wait_for()
        tab.get_by_text("Pull my power plug out of the wall.").wait_for()
        self.assertTrue(tab.evaluate("(async () => { const one = document.querySelector('#picture img'); await one.decode(); return one.naturalWidth > 0; })()"))
        self.robot.slow = 0  # it hears again: the Stop that was owed comes first, and the page is as it was
        self.button(tab, "Stop").wait_for()
        self.until(lambda: ("stop",) in self.robot.pressed)
        self.assertEqual(self.wrong, [])

    def test_a_robot_that_rests_and_does_not_answer_is_no_alarm(self):
        tab = self.show("1-the-job-is-there")
        self.robot.slow = 20
        tab.get_by_role("heading", name="I do not answer any more.").wait_for()
        self.assertEqual(tab.locator("body.alarm").count(), 0)
        self.robot.slow = 0

    def test_an_answer_that_broke_off_is_no_answer(self):
        tab = self.show("2-working")
        said = []
        tab.on("console", lambda one: said.append(one.text))
        tab.route("**/state", lambda route: route.fulfill(status=200, content_type="application/json", body='{"phase": "run'))
        tab.get_by_role("heading", name="Cut my power now.").wait_for()
        self.assertEqual([one for one in said if "TypeError" in one], [])
        tab.unroute("**/state")
        self.button(tab, "Stop").wait_for()

    def test_each_page_for_hands_has_its_drawing(self):
        for name in ("23-motor", "24-unplugged", "25-cut-my-power"):
            tab = self.show(name)
            tab.wait_for_function("() => document.querySelector('#picture img').naturalWidth > 0")
            self.assertEqual(self.button(tab, "Start").count(), 0, name)
        tab = self.show("1-the-job-is-there")
        tab.get_by_role("button", name="Before you switch me off").click()
        tab.get_by_role("heading", name="Switch me off like this.").wait_for()
        tab.wait_for_function("() => document.querySelector('#picture img').naturalWidth > 0")
        self.button(tab, "Back").click()
        self.button(tab, "Start").wait_for()

    def test_an_arm_that_hangs_and_has_no_job_asks_for_one(self):
        tab = self.show("22-hangs", job=states.NONE)
        tab.get_by_label("What should I do?").fill("stack the cubes")
        self.button(tab, "Start").click()
        self.until(self.starts)
        self.assertEqual(self.starts()[0][1], "stack the cubes")

    def test_an_arm_that_brings_no_words_gets_no_made_up_ones(self):
        bare = {**states.DESK, "words": {}}
        for name in ("1-the-job-is-there", "2-working", "5-stopped"):
            tab = self.show(name, desk=bare)
            self.assertNotRegex(tab.locator("#main").inner_text(), "(?i)plug|switch|USB|big step")
            self.assertEqual(self.wrong, [])
        tab = self.show("25-cut-my-power", desk={**bare, "broken": "lost", "fault": "x"})
        tab.get_by_role("heading", name="Cut my power now.").wait_for()

    def test_the_first_time(self):
        tab = self.show("30-empty")
        tab.get_by_text("Take everything away in front of me.").wait_for()
        self.assertEqual(tab.get_by_text("Esc").count(), 1)  # what stops it is said once
        self.button(tab, "Start").click()
        self.until(lambda: ("look_around", True) in self.robot.pressed)
        self.robot.now = states.STATES["32-put-out"]
        tab.get_by_text("Put the jars and an empty tray inside the white line in the picture.").wait_for()
        for wide, high in (WINDOW, TABLET, PHONE):  # the line lies on the picture itself, also where there is little room
            tab.set_viewport_size(dict(width=wide, height=high))
            box, line = (tab.locator(f"#picture {one}").bounding_box() for one in ("img", "svg.draw"))
            self.assertAlmostEqual(box["width"] / box["height"], 4 / 3, 2, (wide, high))
            self.assertEqual([round(box[key]) for key in box], [round(line[key]) for key in box], (wide, high))

    def test_before_the_first_time_a_camera_is_missed_only_while_it_is_out(self):
        tab = self.show("30-empty")
        words = tab.get_by_text("Please plug this camera in again.")
        for why, how in (("Please plug this camera in again.", "visible"), (None, "detached")):
            self.robot.now["why"] = why
            words.wait_for(state=how)
        self.button(tab, "Start").wait_for()

    def test_a_look_around_that_did_not_help_is_no_dead_end(self):
        tab = self.show("30-empty")
        self.button(tab, "Start").wait_for()
        self.assertEqual(self.button(tab, "Skip it").count(), 0)
        why = "I did not see my arm well enough."
        self.robot.now = {**states.STATES["30-empty"], "why": why}
        tab.get_by_text(why).wait_for()  # also when it is said while this page is there already
        self.robot.now = {**states.STATES["30-empty"], "why": why, "desk": dict(states.DESK, first="empty", skip=True, guess=dict(above="above"))}
        tab.get_by_text("then I go by sight, and that is less exact.").wait_for()
        self.button(tab, "Skip it").click()
        tab.get_by_role("heading", name="Which camera is which?").wait_for()
        self.button(tab, "Back").click()
        self.robot.now["desk"]["guess"] = dict(wrist="above")  # it hung on the hand in this look around, so the name that its plug had on an earlier day is wrong
        time.sleep(1.5)
        self.button(tab, "Skip it").click()
        self.assertEqual(tab.get_by_label("Where this camera is").evaluate_all("all => all.map(one => one.value)")[0], "wrist")
        self.button(tab, "Back").click()
        self.robot.now["desk"]["guess"] = dict(above="above")
        time.sleep(1.5)
        self.button(tab, "Skip it").click()
        self.robot.cameras = self.robot._press("cameras")
        self.button(tab, "This is right").click()
        self.until(lambda: any(one[0] == "cameras" for one in self.robot.pressed))
        self.robot.now = states.STATES["1-the-job-is-there"]
        tab.get_by_role("heading", name="I put the jars into the tray").wait_for()

    def test_the_first_time_without_a_job(self):
        tab = self.show("33-put-out-without-a-job")
        tab.get_by_text("Put the things inside the white line in the picture. I stay still until you press.").wait_for()
        self.assertEqual(tab.locator("#picture svg.draw").count(), 1)  # the camera from above, though there is one at the side
        self.robot.now = {**states.STATES["33-put-out-without-a-job"], "desk": states.DESK}
        tab.get_by_text("Put the things").wait_for(state="detached")
        tab = self.show("34-stopped-while-looking-around")
        tab.get_by_role("heading", name="My arm goes back.").wait_for()
        self.assertNotIn("the job", tab.locator("#main").inner_text())
        self.robot.now["job"]["do"] = "Put the jars into the tray."  # it is there already, but the next press looks around first
        time.sleep(1.5)
        self.assertNotIn("the job", tab.locator("#now").inner_text())

    def seen(self, tab):
        """Which cameras the page asks for in the next moments."""
        found = []
        hear = lambda request: "/view/" in request.url and found.append(request.url.rpartition("/")[2].partition("?")[0])
        tab.on("request", hear)
        tab.wait_for_timeout(2500)
        tab.remove_listener("request", hear)
        return set(found)

    def test_it_shows_the_camera_that_the_words_speak_of_and_then_the_usual_one(self):
        tab = self.show("1-the-job-is-there")
        self.assertEqual(self.seen(tab), {"side"})
        self.assertEqual(tab.locator("#picture img").get_attribute("decoding"), "sync")
        self.robot.now["desk"]["view"] = "above"
        tab.wait_for_timeout(1200)
        self.assertEqual(self.seen(tab), {"above"})
        self.robot.now["desk"]["view"], views = None, self.robot.now["views"]
        self.robot.now["views"] = ["wrist", "above"]  # the usual two
        tab.wait_for_timeout(1200)
        self.assertEqual(self.seen(tab), {"above"})
        self.robot.now["views"] = views
        tab.wait_for_timeout(1200)
        tab.locator("#details > summary").click()
        self.button(tab, "On the arm").click()  # one that a person took stays
        self.assertEqual(self.seen(tab), {"wrist"})

    def test_a_camera_that_is_out_shows_no_old_picture_and_nobody_is_sent_to_it_while_the_arm_is_out(self):
        tab = self.show("35-a-camera-is-out")
        tab.locator("#picture").get_by_text("Please plug this camera in again.").wait_for()
        tab.locator("#picture").get_by_text("On the arm").wait_for()
        self.assertEqual((tab.locator("#picture img").count(), self.seen(tab)), (0, set()))
        self.robot.now["late"] = []
        tab.locator("#picture img").wait_for(state="attached")
        self.assertEqual(self.seen(tab), {"side"})
        for name in ("36-a-camera-is-out-while-it-works", "5-stopped"):
            tab = self.show(name, late=["side"])
            tab.locator("#picture").get_by_text("There is no picture from this camera.").wait_for()
            self.assertEqual((tab.get_by_text("plug this camera").count(), tab.locator("#picture .live img").count()), (0, 0))
        self.assertEqual(self.wrong, [])

    def test_in_fullshifts_own_window_nobody_has_to_keep_the_page_in_front(self):
        for name in ("1-the-job-is-there", "42-guard-stopped"):
            tab = self.show(name)
            self.assertEqual(tab.get_by_text("Keep this page in front").count(), 1)
            tab.add_init_script("window.fullshiftWindow = true")
            tab.reload()
            tab.locator("#now button").first.wait_for()
            self.assertEqual(tab.get_by_text("Keep this page in front").count(), 0)

    def test_a_full_disk_is_said_as_it_is(self):
        tab = self.show("28-the-disk-is-full")
        tab.get_by_role("heading", name="This computer's disk is full.").wait_for()
        self.assertEqual((tab.get_by_text("motor").count(), self.button(tab, "Start").count()), (0, 0))

    def test_who_says_that_a_piece_is_right_goes_on_with_the_same_press(self):
        tab = self.show("45-first-piece")
        tab.get_by_text("1 of 3 right in a row. After that I go on by myself.").wait_for()
        self.assertEqual([one.inner_text() for one in tab.locator("#now button").all()], ["Yes, next one", "No"])
        self.assertEqual(tab.get_by_text("Do it differently").count(), 0)  # that is what No is for
        self.button(tab, "Yes, next one").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], True, None), ("start", None, True, False)])
        tab = self.show("46-third-piece")
        self.button(tab, "Yes, do the rest").wait_for()
        tab.get_by_text("I go on by myself until nothing is left.").wait_for()
        self.button(tab, "No").click()
        tab.get_by_role("heading", name="What should I do differently?").wait_for()
        tab.get_by_label("What should I do differently?").type("let go lower")
        self.button(tab, "Start").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], False, None), ("start", "let go lower", True, True)])
        self.assertEqual(self.wrong, [])

    def test_when_nothing_is_left_a_yes_starts_nothing(self):
        tab = self.show("47-last-piece")
        self.button(tab, "Yes").click()
        self.until(lambda: self.robot.pressed == [("judge", states.TRY["id"], True, None)])
        self.robot.now["simple"]["over"]["right"] = True
        self.robot.now["batch"].update(earned=2)
        tab.get_by_text("Put out the two blocks, the can and the tray for the next ones.").wait_for()
        self.button(tab, "Next one").click()
        self.until(lambda: self.robot.pressed[1:] == [("start", None, True, False)])

    def test_without_its_second_look_it_never_promises_to_go_on_alone(self):
        tab = self.show("46-third-piece", batch=states.rounds(earned=2, checked=False))
        self.button(tab, "Yes, next one").wait_for()
        self.assertEqual(tab.get_by_text("by myself").count(), 0)

    def test_many_from_one_press_and_what_it_asks(self):
        tab = self.show("51-batch")
        tab.get_by_text("5 right").wait_for()
        self.button(tab, "Stop after this one").click()
        self.until(lambda: self.robot.batch.enough)
        tab = self.show("52-is-this-right")
        self.button(tab, "Yes, go on").click()
        self.until(lambda: self.robot.pressed == [("answer", True), ("start", None, True, False, True)])
        self.robot.pressed.clear()
        self.button(tab, "No").click()
        self.until(lambda: self.robot.pressed == [("answer", False)])
        tab = self.show("54-batch-stopped")
        tab.get_by_text("Something fell down").wait_for()
        self.button(tab, "Go on").click()
        self.until(lambda: self.robot.pressed == [("start", None, True, False, True)])
        tab = self.show("53-batch-over")
        tab.get_by_text("Nothing is left.").wait_for()
        self.button(tab, "Start").click()
        self.until(lambda: self.robot.pressed == [("start", None, True, False, False)])
        self.assertEqual(self.wrong, [])

    def test_a_robot_behind_a_guard_keeps_its_words(self):
        tab = self.show("40-guard-first")
        self.button(tab, "Start").click()
        tab.get_by_text("Look first, then tick the box above.").wait_for()
        self.assertEqual(self.starts(), [])
        tab.get_by_role("checkbox").check()
        self.button(tab, "Start").click()
        self.until(self.starts)
        self.robot.now = states.STATES["44-guard-done"]
        tab.get_by_text("Press when the guard is shut and nobody is near me.").wait_for()  # hands were in there for the next things
        self.robot.now = states.STATES["41-guard-working"]
        tab.get_by_text("In danger use the red button on the guard, never this one.").wait_for()
        self.robot.now = states.STATES["42-guard-stopped"]
        tab.get_by_text("Look from outside that nobody is near").wait_for()
        self.assertEqual(tab.get_by_text("Somebody pressed Stop").count(), 0)

    def test_a_site_sees_no_ai_and_no_price_and_the_owner_sees_both(self):
        for own in (False, True):
            tab = self.show("11-own-done", **({} if own else dict(desk=None, views=["above"])))
            self.assertNotRegex(tab.locator("#now").inner_text(), r"\$|Gemini|Helium")
            tab.locator("#details > summary").click()
            tab.locator("#tries summary").click()
            (self.assertRegex if own else self.assertNotRegex)(tab.locator("body").inner_text(), r"(?s)Gemini 4 Helium.*\$0\.040" if own else r"\$|Gemini|Helium")

    def test_a_finger_and_a_screen_reader_find_everything(self):
        for name in ("1-the-job-is-there", "2-working", "3-done", "5-stopped", "10-what-should-i-do", "11-own-done", "16-a-question-in-words", "40-guard-first", "55-another-job"):
            tab = self.show(name, PHONE)
            found = tab.evaluate("""() => { const seen = el => el.checkVisibility() && !el.closest("details:not([open]) > :not(summary)");
                return [...document.querySelectorAll("button, input, textarea, select, summary")].filter(seen).map(el => ({
                    name: el.getAttribute("aria-label") || el.labels?.[0]?.innerText || el.innerText,
                    tall: (el.type === "checkbox" ? el.closest("label") : el).getBoundingClientRect().height })) }""")
            for one in found:
                self.assertTrue(one["name"], (name, one))
                self.assertGreaterEqual(one["tall"], 24, (name, one))
            self.assertEqual(tab.locator("h1").count(), 1, name)
            tab.close()


if __name__ == "__main__":
    unittest.main()
