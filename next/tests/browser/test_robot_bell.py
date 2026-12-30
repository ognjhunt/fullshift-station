"""The red button and a hold on the robot's own page, in a real browser with a pretend robot behind it."""

import threading
import time
from types import SimpleNamespace

from station import robot
from station.files import Trouble
from tests.browser import drive, test_robot_page
from tests.browser.drive import unittest

RED, CARD = "Somebody is hurt, smoke or fire", "Leave the door shut. If you open it, the arms can drop."


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class RobotBell(unittest.TestCase):
    show, until = test_robot_page.RobotPage.show, test_robot_page.RobotPage.until

    def setUp(self):
        self.browser = drive.browser()
        self.robot = test_robot_page.Pretend()
        self.robot.bell = SimpleNamespace(press=self.press, calm=self.calm)
        self.robot.now.update(alarm=None, bell={}, byhand=False, help={"emergency": "911", "site": "Ana · +1 555 0100", "fullshift": "+1 555 0199"})
        self.served = robot.Page(self.robot)
        threading.Thread(target=self.served.server.serve_forever, daemon=True).start()
        self.addCleanup(self.served.server.shutdown)
        self.wait = 0

    def press(self, kind):
        self.robot.pressed.append(("alarm", kind))
        time.sleep(self.wait)
        self.robot.now["alarm"] = dict(at=time.time(), kind=kind, told=False, called=False)

    def calm(self, name, over):
        if not name or over is not True:
            raise Trouble("Write your name, and tick that the emergency is over.")
        self.robot.pressed.append(("calm", name))
        self.robot.now["alarm"] = None

    def test_the_words_stand_there_before_anything_is_sent(self):
        self.wait = 3
        tab = self.show()
        tab.get_by_role("button", name=RED).click()
        tab.get_by_role("button", name="Somebody is hurt", exact=True).click()
        box = tab.get_by_role("alert", name="Emergency")
        box.get_by_text("Call 911 now.").wait_for(timeout=1500)
        self.assertIsNone(self.robot.now["alarm"])
        for words in ("Press the red button on the guard. Keep your hands out of the box: the arms can drop.", "Then call: Ana · +1 555 0100",
                      "Fullshift: +1 555 0199. We are being called now."):
            self.assertTrue(box.get_by_text(words, exact=True).is_visible(), words)
        self.assertTrue(tab.get_by_role("button", name="Stop", exact=True).is_visible())
        self.until(lambda: self.robot.now["alarm"])
        # The rest of the page draws itself again every second. The words and a half-written name stay.
        name = box.get_by_label("Your name")
        name.type("An")
        self.robot.now.update(phase="held", why="Somebody pressed Stop on the page.")
        tab.get_by_text(CARD).wait_for()
        self.robot.now["alarm"]["told"] = True
        time.sleep(1.5)
        name.type("a")
        box.get_by_role("button", name="End the emergency").click()
        box.get_by_text("Write your name, and tick that the emergency is over.").wait_for()
        box.get_by_label("The emergency is over.").check()
        box.get_by_role("button", name="End the emergency").click()
        self.until(lambda: ("calm", "Ana") in self.robot.pressed)
        tab.get_by_role("button", name=RED).wait_for()
        self.assertFalse(box.is_visible())

    def test_smoke_has_other_words_and_a_wrong_press_can_be_taken_back(self):
        tab = self.show()
        tab.get_by_role("button", name=RED).click()
        tab.get_by_role("button", name="Nothing. Go back").click()
        tab.get_by_role("button", name=RED).click()
        self.assertEqual(self.robot.pressed, [])
        tab.get_by_role("button", name="Smoke or fire", exact=True).click()
        tab.get_by_text("only if you can do it from a safe place. Leave the room and follow the site's fire plan.").wait_for()
        self.until(lambda: self.robot.pressed == [("alarm", "smoke")])
        self.robot.now["alarm"]["at"] -= 60  # nobody at Fullshift has heard of it for a minute
        tab.get_by_text("This robot could not tell Fullshift. Please call us.").wait_for()
        self.robot.now["alarm"]["told"] = True  # the Office knows, but its phone service does not work
        tab.get_by_text("Fullshift knows of it, but none of our phones has rung. Please call us.").wait_for()
        self.robot.now["alarm"]["called"] = True
        tab.get_by_text("Our phones are ringing.").wait_for()
        other = self.show()  # it stands on every screen, also after a new start
        other.get_by_text("Call 911 now.").wait_for()

    def test_it_helps_too_when_the_program_has_ended(self):
        tab = self.show()
        tab.route("**/*", lambda route: route.abort())
        tab.get_by_role("button", name=RED).click()
        tab.get_by_role("button", name="Somebody is hurt", exact=True).click()
        tab.get_by_text("Call 911 now.").wait_for()
        tab.get_by_text("This robot could not tell Fullshift. Please call us.").wait_for()
        tab.get_by_text("Press the red button on the guard now.").wait_for(timeout=12000)
        self.assertTrue(tab.get_by_text("Call 911 now.").is_visible())

    def test_a_hold_says_what_to_do_first_and_who_knows(self):
        self.robot.now.update(phase="held", why="The left arm does not follow at its elbow. Look for something in its way.", bell={"called": time.time()})
        tab = self.show()
        tab.get_by_text(CARD).wait_for()
        tab.get_by_text("Fullshift has been called.").wait_for()
        tab.get_by_text("Fullshift: +1 555 0199").wait_for()
        self.assertEqual(tab.get_by_text("Somebody from Fullshift has it.").count(), 0)
        tab.get_by_text("Details", exact=True).click()
        self.assertEqual(tab.get_by_role("button", name="by hand").count(), 0)  # nobody has tried it at this robot
        self.robot.now["bell"] = {"called": time.time(), "taken": time.time(), "heat": 71, "minutes": 4}
        tab.get_by_text("Somebody from Fullshift has it.").wait_for()
        tab.get_by_text("The hottest motor is at 71 degrees. At this pace it is 75 in about 4 minutes. The motors get warm. Look from outside, then bring the arms back.").wait_for()
        self.robot.now["bell"] = {"heat": 75, "minutes": None}
        tab.get_by_text("The hottest motor is at 75 degrees. Keep everybody away from the box. The arms can drop.").wait_for()
        # An opened guard has cut the power of both. Then "leave the door shut" is no help any more, and hands are the only way.
        self.robot.now.update(byhand=True, fallen=True, bell={})
        tab.get_by_role("button", name="Fold them by hand").wait_for()
        tab.get_by_text("The arms have no power and drop. Stay clear until they lie still.").wait_for()
        self.assertEqual(tab.get_by_text(CARD).count(), 0)

    def test_it_is_in_sight_and_fits_on_every_screen(self):
        for size in ((1366, 641), (1280, 720), (390, 664)):
            self.robot.now["alarm"] = None
            tab = self.show(*size)
            red = tab.get_by_role("button", name=RED)
            box = red.bounding_box()
            self.assertLess(box["y"] + box["height"], size[1] / 4, size)
            red.click()
            tab.get_by_role("button", name="Somebody is hurt", exact=True).click()
            tab.get_by_text("Call 911 now.").wait_for()
            self.assertLess(tab.get_by_text("We are being called now.").bounding_box()["y"], size[1] * 0.75, size)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
