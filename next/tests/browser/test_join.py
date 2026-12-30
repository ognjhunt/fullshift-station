"""Connecting a robot's computer, on its own screen: a picture that a camera reads, two words, and what goes wrong."""
import threading
from types import SimpleNamespace

try:
    import cv2
    import numpy
except ImportError:
    cv2 = None

from station import robot
from tests.browser import drive
from tests.browser.drive import unittest
from tests.browser.test_robot_page import Pretend

WAIT = dict(words="blue lamp", code="AbCd_-0123456789efGHij", office="https://office.example.test", why=None, note=None)


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class JoinPage(unittest.TestCase):
    def setUp(self):
        self.robot, self.pressed = Pretend(), []
        self.robot.now.update(phase="ready", ready=False, linked=False, join=dict(off=True))
        self.robot.join = SimpleNamespace(press=self.pressed.append)
        served = robot.Page(self.robot)
        threading.Thread(target=served.server.serve_forever, daemon=True).start()
        self.addCleanup(served.server.shutdown)
        self.page = drive.browser().new_page(viewport={"width": 1366, "height": 768})
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(8000)
        self.page.goto(served.url)
        self.port = served.server.server_port

    def reads(self, heading, **join):
        if join:
            self.robot.now["join"] = join
        self.page.get_by_role("heading", name=heading).wait_for()

    def test_what_a_person_sees_from_the_first_press_to_the_robot(self):
        page = self.page
        self.reads("Connect this computer.")
        self.assertEqual(page.get_by_role("button", name="Start one try").count(), 0)
        page.get_by_role("button", name="Connect to Fullshift").click()
        self.reads("One moment.", **dict(WAIT, words=None, code=None))
        self.reads("Scan this with your phone.", **WAIT)
        self.assertEqual(page.locator(".two-words").inner_text(), "blue lamp")
        address = f"{WAIT['office']}/join/{WAIT['code']}"
        self.assertEqual(page.get_by_role("link", name="My private link is open on this computer").get_attribute("href"), f"{address}/{self.port}")
        picture = page.get_by_role("img", name="A picture for the camera of your phone")
        self.scan(address)
        # On a small screen and on a phone the words and the picture are still whole.
        for width, height in ((1024, 600), (800, 600), (390, 844)):
            page.set_viewport_size({"width": width, "height": height})
            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 0, width)
            self.assertGreaterEqual(picture.bounding_box()["width"], 300, width)
        page.set_viewport_size({"width": 1366, "height": 768})
        # No internet: the words stay as long as they are good, because the phone may have its own.
        self.robot.now["join"] = dict(WAIT, why="No answer from Fullshift.")
        page.get_by_text("No answer from Fullshift.").wait_for()
        self.assertTrue(picture.is_visible())
        self.reads("Not connected yet.", **dict(WAIT, words=None, code=None, why="No answer from Fullshift."))
        self.assertEqual(picture.count(), 0)
        # A new picture takes the place of the old one.
        self.robot.now["join"] = dict(WAIT, words="old boat", code="Z" * 22)
        page.get_by_text("old boat").wait_for()
        self.scan(f"{WAIT['office']}/join/" + "Z" * 22)
        self.reads("Connected.", where="Packing table 3, Alder Goods <b>")
        page.get_by_text("Packing table 3, Alder Goods <b>").wait_for()
        page.get_by_role("button", name="That is not our robot").click()
        page.get_by_role("button", name="That is right").click()
        self.robot.now.update(join=None, ready=True, linked=True)
        page.get_by_role("button", name="Start", exact=True).wait_for()
        self.assertEqual(self.pressed, ["start", "leave", "right"])

    def scan(self, address):
        """What a camera reads from this screen, near and far away."""
        if cv2:
            self.page.wait_for_timeout(100)
            seen = cv2.imdecode(numpy.frombuffer(self.page.screenshot(full_page=True), numpy.uint8), 1)
            for size in (1, 0.4):
                small = cv2.resize(seen, None, fx=size, fy=size, interpolation=cv2.INTER_AREA)
                self.assertEqual(cv2.QRCodeDetector().detectAndDecode(small)[0], address)
