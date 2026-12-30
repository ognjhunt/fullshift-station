"""The app's page on a computer that gets connected to Fullshift, and on one where the Office of the earlier app still lies."""

import os
import sqlite3
import time
from unittest import mock

from station import app, autostart, brains, fullshift, join, move
from station.facts import Station
from tests.browser import drive
from tests.browser.drive import unittest
from tests.browser.test_app_page import AppCase, Arm
from tests.test_join import CODE, JOB, OFFICE, RECEIPT, WAIT, YES, Office


@unittest.skipUnless(drive.sync_playwright, "Playwright is not installed")
class Connecting(AppCase):
    def setUp(self):
        self.office = Office(WAIT)
        for change in (mock.patch.object(fullshift, "ADDRESS", OFFICE), mock.patch.object(fullshift, "GIVEN", OFFICE), mock.patch.object(fullshift, "ask", self.office),
                       mock.patch.object(join, "EVERY", 0.1), mock.patch.dict(os.environ)):
            change.start()
            self.addCleanup(change.stop)
        super().setUp()
        app.write_json(self.app.site / brains.PEOPLE, {"fullshift": "512 555 0199"})
        self.app.kinds["fullshift"] = app.Kind("fullshift", "The robot of this site", "", lambda app_, folder: Arm())

    def show(self, link="none"):
        """The app in a browser. `link` is what Fullshift's page sends back: a receipt when the private link is open in this browser."""
        tab, went = super().show(go=False), []

        def office(route):
            went.append(route.request.url)
            back = f"http://127.0.0.1:{route.request.url.rsplit('/', 1)[1]}/joined/{link}"
            route.fulfill(content_type="text/html", body=f'<meta http-equiv="refresh" content="0;url={back}">')
        tab.route(OFFICE.split("/api")[0] + "/**", office)
        tab.goto(self.app.page.url)
        self.went = went
        return tab

    def test_from_an_empty_computer_to_a_connected_robot_without_a_press(self):
        tab = self.show()
        tab.get_by_text("blue lamp").wait_for()
        self.assertEqual([one.split("/join/")[1].split("/")[0] for one in self.went], [CODE])  # it asked once whether a private link is open here
        tab.get_by_role("img", name="A picture for the camera of your phone").wait_for()
        self.shot("join-scan")
        self.assertIn(f"/join/{CODE}", tab.get_by_role("link", name="My private link is open on this computer").get_attribute("href"))
        self.assertEqual(tab.get_by_text("An arm of your own?").count(), 0)  # a customer's app knows none
        self.app.kinds["one"].there = lambda: False
        tab.get_by_text("An arm of your own? Switch it on and plug in its cable.").wait_for()
        self.assertEqual(tab.get_by_role("button", name="Something else").count(), 0)  # and no list of robots, which only leads to a page for a key
        tab.get_by_text("Call Fullshift (512 555 0199) and read out the two words.").wait_for()
        self.office.answers = [YES]
        self.on_its_page()
        self.more("Cameras, shift and records").wait_for()
        self.assertEqual(tab.get_by_role("button", name="Another robot").count(), 0)
        self.shot("join-robot")
        # One yes connected both: the robot knows its setup, and the program that watches has its job in the same folder.
        folder = app.data() / "robots/fullshift"
        station = Station(folder)
        self.assertEqual((brains.told(folder), station.facts["name"], station.job()["title"]), ("two-yams", JOB, YES["title"]))
        self.assertTrue(fullshift.link(station) and brains.linked(folder))
        self.assertTrue(autostart.on())
        # Whoever stands there can say that it is the wrong robot. Then it shows a picture again.
        self.office.answers = [{}, WAIT]
        away = tab.get_by_role("button", name="This is not the robot of Packing table 3, Alder Goods")
        away.click()
        tab.get_by_text("It stops working until Fullshift connects it again.").wait_for()
        self.shot("join-really")
        tab.get_by_role("button", name="Keep it").click()
        self.assertTrue(brains.linked(folder))
        away.click()
        tab.get_by_role("button", name="Let it go").click()
        tab.get_by_text("blue lamp").wait_for()
        self.assertFalse(brains.linked(folder) or autostart.on())

    def test_whoever_has_the_office_gets_its_button_first(self):
        app.write_json(app.data() / "app.json", {"office": "https://office.example.test"})
        tab = self.show()
        go = tab.get_by_role("main").get_by_role("link", name="Open the Office")
        go.wait_for()
        self.assertEqual(go.get_attribute("href"), "https://office.example.test")
        self.assertEqual(tab.get_by_text("blue lamp").count(), 0)
        self.shot("join-office")
        tab.get_by_role("button", name="Connect this computer to the robot of a site").click()
        tab.get_by_text("blue lamp").wait_for()

    def test_a_private_link_in_this_browser_connects_it_unseen(self):
        tab = self.show(link=RECEIPT)
        end = time.monotonic() + 8
        while not any(RECEIPT in str(one) for one in self.office.asked):
            self.assertLess(time.monotonic(), end)
            tab.wait_for_timeout(50)

    def test_an_old_office_comes_first_and_then_waits_below(self):
        folder = self.home / ".local/share/fullshift-v2"
        folder.mkdir(parents=True)
        with sqlite3.connect(folder / "business.sqlite") as db:
            db.executescript("CREATE TABLE cases(data TEXT); CREATE TABLE proof(id TEXT); INSERT INTO cases VALUES('{\"site\": \"Alder Goods\"}')")
        opened, tab = [], self.show()
        with mock.patch.object(move, "_open", lambda: opened.append(1)):
            go = tab.get_by_role("button", name="Move it")
            go.wait_for()
            self.assertEqual(tab.get_by_role("button", name="It is there now").count(), 0)
            self.shot("move")
            go.click()  # one press makes the file and opens the website
            tab.get_by_role("heading", name="Choose this file on the website.").wait_for()
            self.shot("move-made")
        self.assertEqual(opened, [1])
        move.made = None  # the app was closed before the file was taken in
        tab.get_by_role("button", name="Move it").wait_for()
        tab.get_by_role("button", name="Later").click()
        tab.get_by_text("blue lamp").wait_for()
        self.more("The old Office on this computer").wait_for()  # on the first page
        self.app.page.robot = self.robot
        self.on_its_page()
        self.more("The old Office on this computer").click()  # and beside a robot
        box = tab.get_by_role("dialog")
        box.get_by_role("button", name="Move it").wait_for()
        self.shot("move-later")
        box.get_by_role("button", name="It is there now").click()
        box.wait_for(state="hidden")
        tab.get_by_role("button", name="The old Office on this computer").wait_for(state="hidden")


if __name__ == "__main__":
    unittest.main()
