"""Choosing what Fullshift may see of a camera, on the robot's own page in a real browser with a pretend robot behind it."""

import io
import os
import threading
from types import SimpleNamespace

from station import robot
from station.files import Trouble
from tests.browser import drive, test_robot_page
from tests.browser.drive import unittest


@unittest.skipUnless(drive.sync_playwright and test_robot_page.Image, "Playwright or Pillow is not installed")
class RobotInside(unittest.TestCase):
    show, until = test_robot_page.RobotPage.show, test_robot_page.RobotPage.until

    def setUp(self):
        self.browser = drive.browser()
        self.robot = test_robot_page.Pretend()
        self.setup = dict(title="Two YAMs", cameras=[], tellers=["wrist"], measure={}, uncut=["above"])
        self.robot.now.update(phase="ready", setup=self.setup)
        self.robot.bell = SimpleNamespace(past=SimpleNamespace(cut=self.cut))
        self.robot.still = {}
        self.served = robot.Page(self.robot)
        threading.Thread(target=self.served.server.serve_forever, daemon=True).start()
        self.addCleanup(self.served.server.shutdown)
        self.near = False

    def cut(self, view, corners):
        if self.near:
            raise Trouble("Click two corners that are further apart.")
        self.robot.pressed.append(("cut", view, corners))
        self.setup["uncut"] = []

    def test_two_clicks_make_a_frame_and_only_then_it_can_be_saved(self):
        out = io.BytesIO()
        test_robot_page.Image.new("RGB", (640, 480), "grey").save(out, "JPEG")
        for size in ((1366, 900), (390, 664)):
            self.robot.pressed.clear()
            self.setup["uncut"] = ["above"]
            self.robot.still = {}
            tab = self.show(*size)
            tab.locator("#details > summary").click()
            choose = tab.get_by_role("button", name="Choose what Fullshift may see of “above”")
            choose.click()
            tab.get_by_text("No picture came from “above”. Check the camera and try again.").wait_for()
            self.robot.still = {"above": out.getvalue()}
            choose.click()
            box = tab.get_by_role("dialog")
            save, picture = box.get_by_role("button", name="Show only this part"), box.get_by_alt_text("What “above” sees")
            box.get_by_text("Click one corner of the inside of the box.").wait_for()
            self.assertTrue(save.is_disabled())
            whole = picture.bounding_box()
            spots = lambda *parts: [picture.click(position={"x": whole["width"] * x, "y": whole["height"] * y}) for x, y in parts]
            spots((0.9, 0.8))
            box.get_by_text("Now click the corner across from it.").wait_for()
            self.assertTrue(save.is_disabled())
            spots((0.2, 0.1), (0.95, 0.9))  # the third click begins again
            self.assertTrue(save.is_disabled())
            spots((0.25, 0.2))
            frame = box.locator(".shade").bounding_box()
            self.assertAlmostEqual((frame["x"] - whole["x"]) / whole["width"], 0.25, delta=0.02)
            self.assertAlmostEqual(frame["height"] / whole["height"], 0.7, delta=0.03)
            self.assertLessEqual(tab.evaluate("document.documentElement.scrollWidth"), size[0])
            if os.environ.get("HELPER_PREVIEW"):
                tab.screenshot(path=f"{os.environ['HELPER_PREVIEW']}/robot-corners-{size[0]}.png")
            self.near = True
            save.click()
            box.get_by_text("Click two corners that are further apart.").wait_for()
            self.near = False
            save.click()
            self.until(lambda: any(one[0] == "cut" for one in self.robot.pressed))
            _, view, corners = next(one for one in self.robot.pressed if one[0] == "cut")
            self.assertEqual(view, "above")
            for given, wanted in zip(corners, ((0.95, 0.9), (0.25, 0.2))):
                self.assertAlmostEqual(given[0], wanted[0], delta=0.01)
                self.assertAlmostEqual(given[1], wanted[1], delta=0.01)
            tab.get_by_role("button", name="Start", exact=True).wait_for()
            choose.wait_for(state="hidden")


if __name__ == "__main__":
    unittest.main()
