"""The app's page on a computer that gets connected to Fullshift, and on one where the Office of the earlier app still lies."""

import os
import sqlite3
from unittest import mock

from station import app, brains, fullshift, join
from station.facts import Station
from tests.browser import drive
from tests.browser.drive import unittest
from tests.browser.test_app_page import AppCase, Arm
from tests.test_join import CODE, JOB, OFFICE, WAIT, YES, Office


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class Connecting(AppCase):
    def setUp(self):
        self.office = Office(WAIT)
        for change in (mock.patch.object(fullshift, "ADDRESS", OFFICE), mock.patch.object(fullshift, "GIVEN", OFFICE), mock.patch.object(fullshift, "ask", self.office),
                       mock.patch.object(join, "EVERY", 0.1), mock.patch.dict(os.environ)):
            change.start()
            self.addCleanup(change.stop)
        super().setUp()
        self.app.kinds["fullshift"] = app.Kind("fullshift", "The robot of this site", "", lambda app_, folder: Arm())

    def test_from_an_empty_computer_to_a_connected_robot_without_typing_anything(self):
        tab = self.show()
        tab.get_by_role("button", name="Connect to Fullshift").wait_for()
        self.shot("join-which")
        self.assertEqual(self.office.asked, [])
        tab.get_by_role("button", name="Connect to Fullshift").click()
        tab.get_by_text("blue lamp").wait_for()
        tab.get_by_role("img", name="A picture for the camera of your phone").wait_for()
        self.shot("join-scan")
        self.assertIn(f"/join/{CODE}", tab.get_by_role("link", name="My private link is open on this computer").get_attribute("href"))
        tab.get_by_role("button", name="Another robot").click()  # another thought, and back again
        tab.get_by_role("button", name="Connect to Fullshift").click()
        tab.get_by_text("blue lamp").wait_for()
        self.office.answers = [YES]
        tab.get_by_text("Packing table 3, Alder Goods").wait_for()
        self.shot("join-connected")
        self.assertIsNone(self.app.robot)  # nothing opens before somebody has read where it belongs
        tab.get_by_role("button", name="That is right").click()
        tab.get_by_role("button", name="Start one try").wait_for()
        tab.get_by_role("button", name="Cameras, shift and records").wait_for()
        tab.get_by_role("button", name="Opens by itself when this computer starts: on").wait_for()
        self.assertEqual(tab.get_by_role("button", name="Another robot").count(), 0)
        self.shot("join-robot")
        # One yes connected both: the robot knows its setup, and the program that watches has its job in the same folder.
        folder = app.data() / "robots/fullshift"
        station = Station(folder)
        self.assertEqual((brains.told(folder), station.facts["name"], station.job()["title"]), ("two-yams", JOB, YES["title"]))
        self.assertTrue(fullshift.link(station) and brains.linked(folder))

    def test_a_robot_of_ones_own_is_never_asked_to_connect(self):
        tab, self.there = self.show(), True
        tab.get_by_role("listitem").filter(has_text="NexArm").get_by_role("button", name="Choose").click()
        tab.get_by_label("Paste the key").fill("a-secret-key")
        tab.get_by_role("button", name="Use this key").click()
        go = tab.get_by_role("button", name="Connect the arms")
        go.wait_for()
        for box in tab.get_by_role("checkbox").all():
            box.check()
        go.click()
        tab.get_by_role("button", name="Start one try").wait_for()
        self.assertIsNone(self.robot.join)
        self.assertEqual(self.office.asked, [])

    def test_an_old_office_can_be_taken_to_the_website(self):
        folder = self.home / ".local/share/fullshift-v2"
        folder.mkdir(parents=True)
        with sqlite3.connect(folder / "business.sqlite") as db:
            db.executescript("CREATE TABLE cases(data TEXT); CREATE TABLE proof(id TEXT); INSERT INTO cases VALUES('{\"site\": \"Alder Goods\"}')")
        tab = self.show()
        tab.get_by_role("button", name="Move it to the website").wait_for()
        self.shot("move")


if __name__ == "__main__":
    unittest.main()
