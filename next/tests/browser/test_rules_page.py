"""Rules on the robot's own page, in a real browser: how a person adds and takes away one, and what they see when something goes wrong."""

import io
import json
import re
import threading
import time
from types import SimpleNamespace

try:
    from PIL import Image
except ImportError:
    Image = None

from station import robot
from tests import toy
from tests.browser import drive, states
from tests.browser.drive import unittest

LEAVE = "Dropped: leave it. Tell the manager."


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class RulesPage(unittest.TestCase):
    def show(self, act=None, width=1366, height=900, **given):
        self.browser = drive.browser()
        self.robot = toy.make(self, act, **given)
        served = robot.Page(self.robot)
        threading.Thread(target=served.server.serve_forever, daemon=True).start()
        self.addCleanup(served.server.shutdown)
        tab = self.browser.new_page(viewport={"width": width, "height": height})
        self.addCleanup(tab.close)
        tab.set_default_timeout(30000)  # a busy computer
        tab.goto(served.url)
        tab.locator("#now h1").wait_for()
        return tab

    def reader(self, **answer):
        call = {"function": {"name": "rules", "arguments": json.dumps(answer)}}
        self.asked = []
        return SimpleNamespace(name="reader", wrong=None, _ask=lambda talk, *_: (self.asked.append(talk), (dict(tool_calls=[call]), (1, 1)))[1])

    def rules(self):
        return self.robot.desk.house.read()["rules"], self.robot.job.read()["trouble"]

    def test_a_person_says_it_in_their_words_and_says_yes_to_what_the_program_will_do(self):
        tab = self.show(brain=self.reader(rules=[{"line": "Dropped: pick it up first. Tell nobody.", "from": "pick it up before the next one", "everywhere": False}], aside="The yellow mat", left=[]))
        self.assertFalse(tab.get_by_role("region", name="When something goes wrong").is_visible())  # nobody has to look at it
        tab.get_by_text("Details", exact=True).click()
        box = tab.get_by_role("region", name="When something goes wrong")
        self.assertEqual(box.locator("select, input:not([type=file])").count(), 0)  # it is no form
        words = box.get_by_label("Say what it should do then")
        words.type("If a case drops, pick it up before the next one")
        time.sleep(1.5)  # the page asks the robot once a second, and nobody loses what they are typing
        self.assertEqual(words.input_value(), "If a case drops, pick it up before the next one")
        box.get_by_role("button", name="Add", exact=True).click()
        box.get_by_text("When something falls or slips out of a hand: the robot takes nothing else, picks it up, then goes on. Nobody gets a message.").wait_for()
        self.assertEqual(self.rules(), ([], []))  # nothing counts before a person's yes
        box.get_by_role("button", name="Yes, do it like this").click()
        box.get_by_role("button", name="Remove").wait_for()
        self.assertEqual(self.rules(), ([], ["Dropped: pick it up first. Tell nobody."]))
        self.assertIn("## If something goes wrong", self.robot.job.path.read_text(encoding="utf-8"))
        box.get_by_role("button", name="Remove").click()
        self.until(lambda: self.rules() == ([], []))
        self.assertEqual(self.robot.desk.house.read()["aside"], "The yellow mat")

    def test_a_photo_of_their_sheet_makes_proposals_and_no_rules(self):
        tab = self.show(brain=self.reader(rules=[{"line": LEAVE, "from": "Leave dropped goods", "everywhere": True}, {"line": "Broken: pick it up first.", "from": "Pick up shards", "everywhere": True}],
                                          left=[{"words": "Wear gloves", "why": "That is for people."}]))
        out = io.BytesIO()
        Image.new("RGB", (3000, 2000), "white").save(out, "PNG")
        tab.get_by_text("Details", exact=True).click()
        box = tab.get_by_role("region", name="When something goes wrong")
        box.locator("input[type=file]").set_input_files({"name": "sheet.png", "mimeType": "image/png", "buffer": out.getvalue()})
        box.get_by_text("every robot has to stop at least").wait_for()
        box.get_by_text("Wear gloves").wait_for()
        self.assertEqual(self.rules(), ([], []))
        box.get_by_role("button", name="Yes, do it like this").click()
        self.until(lambda: self.rules() == ([LEAVE], []))  # without the one that is too loose

    def test_of_two_that_contradict_each_other_a_person_takes_one_away(self):
        tab = self.show(brain=self.reader(rules=[{"line": LEAVE, "from": "leave it", "everywhere": True}, {"line": "Dropped: pick it up first.", "from": "pick it up", "everywhere": True}], aside="", left=[]))
        tab.get_by_text("Details", exact=True).click()
        box = tab.get_by_role("region", name="When something goes wrong")
        box.get_by_label("Say what it should do then").fill("Leave what drops. Pick up what drops.")
        box.get_by_role("button", name="Add", exact=True).click()
        box.get_by_role("button", name="Yes, do it like this").click()
        box.get_by_text("Two of them say different things about the same").wait_for()
        self.assertEqual(self.rules(), ([], []))
        box.get_by_role("button", name="Not this one").nth(1).click()
        box.get_by_role("button", name="Yes, do it like this").click()
        self.until(lambda: self.rules() == ([LEAVE], []))

    def press(self, tab):
        """What a person does for the next try behind a guard."""
        tick = tab.get_by_label("The guard is shut, nobody is near")
        if tick.count():
            tick.check()
        start = tab.locator("#now").get_by_role("button", name=re.compile("^(Start|Go on)$"))
        start.click()

    def test_what_is_wrong_now_stands_on_the_front_until_somebody_has_put_it_right(self):
        there = threading.Event()

        def act(call):
            call("trouble", what="Broken", words="A jar lies in pieces")
            there.wait(20)
            call("finish", done=False, note="A jar is broken.")
        tab = self.show(act, width=1366, height=641)
        self.press(tab)
        tab.locator("#along").get_by_text("Something is broken. I stop now.").wait_for()
        stop = tab.get_by_role("button", name="Stop", exact=True).bounding_box()
        self.assertLessEqual(stop["y"] + stop["height"], 641)  # and Stop stays whole
        there.set()
        tab.get_by_role("heading", name="Something is broken.").wait_for()
        front = tab.locator("#now")
        front.get_by_text("A jar lies in pieces").wait_for()
        front.get_by_text("Use a brush and a dustpan, not your hands.").wait_for()
        front.get_by_text("No message has left me yet. If it cannot wait, call the manager yourself.").wait_for()  # this robot has no Office
        self.assertEqual([one.inner_text() for one in front.locator("button").all()], ["It is put right"])  # there is no Start before that
        for size in ((1366, 641), (390, 664)):
            tab.set_viewport_size(dict(width=size[0], height=size[1]))
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
        tab.set_viewport_size(dict(width=1366, height=641))
        front.get_by_role("button", name="It is put right").click()
        self.until(lambda: self.robot.desk.rows[0]["state"] == "settled")
        front.get_by_role("button", name="Go on").wait_for()
        tab.get_by_text("Details", exact=True).click()
        tab.get_by_text("What went wrong (1)").click()
        past = tab.locator("#past")
        past.get_by_text("dealt with by a person").wait_for()
        with tab.expect_download() as saved:
            past.get_by_role("link", name="Save as a file").click()
        self.assertEqual(saved.value.suggested_filename, "what-went-wrong.zip")

    def test_what_is_dealt_with_needs_no_press_of_its_own(self):
        def act(call):
            call("trouble", what="Strange", words="A phone lies there")
            call("settle", trouble=1, how="left", note="On the left")
            call("finish", done=True, note="Both blocks are in the tray.")
            call("finish", done=True, note="Both blocks are in the tray.")
        tab = self.show(act)
        self.press(tab)
        tab.get_by_role("heading", name="Done.").wait_for()
        tab.locator("#news").get_by_text("Something lies here that is not part of the job. I left it where it is.").wait_for()
        self.assertEqual(tab.get_by_text("I have seen it").count(), 0)
        self.assertFalse(self.robot.desk.rows[0]["seen"])
        self.press(tab)  # whoever goes on has read it
        self.until(lambda: self.robot.desk.rows[0]["seen"])

    def test_an_arm_on_a_desk_says_nothing_about_rules(self):
        served = robot.Page(states.Pretend(states.STATES["3-done"]))
        threading.Thread(target=served.server.serve_forever, daemon=True).start()
        self.addCleanup(served.server.shutdown)
        tab = drive.browser().new_page()
        self.addCleanup(tab.close)
        tab.goto(served.url)
        tab.get_by_role("heading", name="Done.").wait_for()
        tab.locator("#details > summary").click()
        words = tab.locator("body").inner_text()
        self.assertIn("The file holds the words, photos and lessons.", words)
        for word in ("rule", "goes wrong", "went wrong"):
            self.assertNotIn(word, words.lower())

    def until(self, test, seconds=6):
        end = time.monotonic() + seconds
        while not test():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.05)
