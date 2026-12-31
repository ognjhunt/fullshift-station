"""The normal Station UI with drawn cameras, an isolated local receiver and actual ZIP downloads."""

from datetime import datetime
import json
import time
from zipfile import ZipFile

from station import checkin, fullshift, operations, runs
from tests.browser.drive import Browser


class Records(Browser):
    def attempt(self, finish):
        run = self.do("run.start", kind="work", tab="one")["run"]
        for when, scene in (("before", "start"), ("after", finish)):
            for role, device in (("above", "dev-a"), ("side", "dev-b")):
                self.do("run.photo", run=run, when=when, camera=role, data=self.picture(device, scene))
        self.do("run.finish", run=run)
        self.send()
        return run

    def test_shift_corrections_and_download(self):
        self.prepared()
        operations.agreement(
            self.station,
            reference="test-agreement",
            recordings=True,
            training=True,
            aggregate=False,
            until=int(time.time()) + 600,
        )
        run = self.attempt("done")
        self.attempt("one left")
        self.attempt("done")
        end = (int(time.time()) // 60 + 1) * 60
        page = self.open()
        page.set_default_timeout(8000)
        page.get_by_role("link", name="Records").click()
        page.get_by_text("No hours recorded yet").wait_for()
        self.tap("Record a shift")
        for field, stamp in [("Scheduled start", end - 3600), ("Scheduled end", end)]:
            page.get_by_label(field).fill(datetime.fromtimestamp(stamp).isoformat(timespec="minutes"))
        for label, value in [
            ("Times someone helped", "2"),
            ("Minutes of help", "3.5"),
            ("Robot downtime", "5"),
            ("Units reworked", "1"),
            ("AI costs in USD", "0.75"),
            ("Other operating costs", "15.25"),
            ("Maintenance performed", "Replaced a pad"),
        ]:
            page.get_by_label(label).fill(value)
        page.get_by_label("AI cost source").select_option("estimated")
        page.get_by_label("Other cost source").select_option("actual")
        self.shot("records-edit")
        self.tap("Save shift")
        page.get_by_text("$8.00 est.", exact=True).first.wait_for()
        page.get_by_text("Maintenance · Replaced a pad").wait_for()
        self.assertEqual(page.locator(".record-stats dd").all_text_contents(), ["2", "2", "$8.00 est.", "1"])
        self.shot("records-performance")
        self.tap("Edit shift details")
        page.get_by_label("AI cost source").select_option("actual")
        self.tap("Save shift")
        page.get_by_text("$8.00", exact=True).first.wait_for()
        one = runs.read(self.station, run)
        checkin.apply_answers(
            self.station,
            fullshift.link(self.station),
            [
                dict(
                    sequence=1,
                    number=one["sent"]["number"],
                    answer="not finished",
                    because="A cube fell",
                    kept=[p["sha256"] for p in one["photos"]],
                )
            ],
        )
        self.tap("Refresh")
        page.get_by_text("$16.00", exact=True).first.wait_for()
        self.tap("Attempts")
        page.get_by_text("Attempt history").wait_for()
        self.assertEqual(page.get_by_text("Failed", exact=True).count(), 2)
        self.tap("Equipment & versions")
        page.get_by_text("Configuration history").wait_for()
        self.tap("Data access")
        page.get_by_text("Your data").wait_for()
        for label, media in (("Download ZIP", False), ("Download labeled examples", True)):
            with page.expect_download() as downloading:
                self.tap(label)
            with ZipFile(downloading.value.path()) as archive:
                payload = json.loads(archive.read("production.json"))
                self.assertEqual(payload["shifts"][0]["accepted"], 1)
                self.assertEqual(payload["shifts"][0]["costPerAcceptedUsd"], 16)
                self.assertIn("attempts.csv", archive.namelist())
                self.assertEqual("training.jsonl" in archive.namelist(), media)
                self.assertEqual(len([p for p in archive.namelist() if p.endswith(".jpg")]), 12 if media else 0)
        page.get_by_text("Turn off one permission", exact=True).click()
        self.tap("Turn off training use")
        self.tap("Turn off", exact=True)
        page.get_by_role("button", name="Download labeled examples").wait_for(state="detached")
        page.get_by_role("button", name="Include photos").wait_for()
        self.tap("Withdraw optional uses")
        self.tap("Withdraw", exact=True)
        page.get_by_role("button", name="Include photos").wait_for(state="detached")
        self.assertNotIn("Include photos", page.locator("main").inner_text())

    def test_log_help_from_the_shift_without_navigation_and_void_in_records(self):
        self.prepared()
        scope = self.look("recordScope")
        now = int(time.time() * 1000)
        self.do("records.shift", scope=scope, kind="production", start=now - 3600000, end=now + 60000)
        page = self.open()
        page.set_default_timeout(8000)
        self.reads("Waiting for the next job", "h2", seconds=15)
        page.get_by_text("Log help, downtime or maintenance").click()
        page.get_by_label("Minutes", exact=True).fill("2.5")
        page.get_by_label("Customer note").fill("Replaced a dropped piece")
        self.tap("Save activity")
        page.get_by_text("Saved in Records under Activity.").wait_for()
        self.assertEqual(page.locator("dialog").count(), 0)
        self.reads("Waiting for the next job", "h2", seconds=5)
        page.get_by_role("link", name="Records").click()
        page.locator(".record-filter select").select_option(index=2)
        page.get_by_text("2.5 min", exact=True).wait_for()
        self.tap("Edit shift details")
        self.assertEqual(page.get_by_label("Minutes of help").get_attribute("placeholder"), "2.5 from log")
        self.tap("Cancel")
        self.tap("Activity", exact=True)
        page.get_by_text("Replaced a dropped piece").wait_for()
        self.shot("records-activity")
        self.tap("Void", exact=True)
        self.tap("Void entry")
        page.get_by_text("No activity recorded yet.").wait_for()

    def test_version_selection_and_return_are_idle_choices_only(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from station import deployments, dream_control, production, qualification
        from station.files import write_json
        from tests.test_workcell import PLAN

        self.prepared()
        kit = dict(id="HW-000000000001", name="Fixture", driver="ur5e", views=["above", "side"], workcell=PLAN)
        with self.station.edit() as facts:
            facts["equipment"] = kit
        home = self.station.home
        write_json(home / qualification.VIEWS, {"features": {"above": {"a": 1}, "side": {"b": 2}}})
        runner = SimpleNamespace(
            folder=home, job=self.station.facts["name"], setup=kit["id"], profile=kit, plan=PLAN
        )
        options = dict(
            guard=MagicMock(),
            checkpoint="example/sort",
            prompts={"red": "Sort a piece"},
            views={"overhead": "above"},
            limits=[(-1, 1)] * 7,
            step=[0.1] * 7,
            hz=20,
            horizon=3,
            max_age=0.6,
            calls=3,
            revision="example-cell",
            asset="Workcell-A",
            camera="above",
            read_setup=lambda: dict(parts={"tool": "demo"}, settings={"version": 1}, limits={"limit": 1}),
            crop=[0, 0, 1, 1],
            classes={"idle": [0, 0, 0], "red": [240, 10, 2]},
            tolerance=30,
            margin=30,
        )
        keys = []
        for version in ("v1", "v2"):
            from tests.field_fixtures import describe
            profile,_ = describe(runner,dream_control.DreamRun,dict(options,model_version=version))
            keys.append(
                deployments.register(
                    self.station,
                    profile,
                    by="Offline",
                    physical="trial-only",
                    sharing="test-consent",
                    commercial="fixture-license",
                    until=int(time.time()) + 3600,
                )
            )
        page = self.open()
        page.set_default_timeout(8500)
        page.get_by_role("link", name="Records").click()
        self.tap("Equipment & versions")
        self.reads("Managed versions", "h2", seconds=8)
        for key, label, confirm in (
            (keys[0], "Select version", "Confirm selection"),
            (keys[1], "Select version", "Confirm selection"),
            (keys[0], "Roll back", "Confirm rollback"),
        ):
            self.tap(label, exact=True)
            page.get_by_label("Your name").fill("Site lead")
            self.tap(confirm, exact=True)
            page.locator("li").filter(has_text="v1" if key == keys[0] else "v2").filter(
                has_text="Selected until"
            ).first.wait_for()
            self.assertEqual(deployments.selected(home)[0], key)
            self.assertFalse((home / production.COMMAND).exists())
        self.tap("Data access", exact=True)
        page.get_by_text("Dream Labs · v1", exact=True).wait_for()
        self.assertNotIn("test-consent", page.locator("body").inner_text())

    def test_monitoring_uses_the_confirmed_schedule(self):
        self.prepared()
        there = fullshift.link(self.station)
        end = (int(time.time()) // 60 - 1) * 60000
        start = end - 3000000
        self.station.memory["local_shift"] = dict(link=there["id"], start=start)
        operations.observe(self.station, there, dict(monitoring=True, until=end))
        self.station.memory.pop("local_shift")
        page = self.open()
        page.set_default_timeout(8500)
        page.get_by_role("link", name="Records").click()
        page.get_by_text("Monitoring without scheduled hours").wait_for()
        self.tap("Check hours")
        page.get_by_label("Scheduled start").fill(
            datetime.fromtimestamp(end / 1000 - 3600).isoformat(timespec="minutes")
        )
        self.tap("Save shift")
        page.locator(".record-stats").wait_for()
        self.assertEqual(page.locator(".record-stats dd").all_text_contents(), ["0", "0", "—", "1"])
        self.tap("Edit shift details")
        self.tap("Void shift")
        self.tap("Confirm void")
        page.get_by_text("No hours recorded yet").wait_for()
        page.get_by_text("Monitoring without scheduled hours").wait_for()

    def test_narrow_record_and_shift_dialog(self):
        self.prepared()
        self.attempt("done")
        page = self.open(size=(390, 844))
        page.set_default_timeout(8000)
        page.get_by_role("link", name="Records").click()
        page.get_by_text("No hours recorded yet").wait_for()
        for tab in (
            "Performance",
            "Attempts",
            "Activity",
            "Equipment & versions",
            "Data access",
            "Performance",
        ):
            self.tap(tab, exact=True)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"), tab)
        self.tap("Record a shift")
        self.assertTrue(page.locator("dialog").evaluate("el => el.scrollWidth <= el.clientWidth"))
        self.shot("records-mobile-edit")
        self.tap("Cancel")
        page.get_by_role("link", name="Shift", exact=True).click()
        self.reads("Waiting for the next job", "h2", seconds=15)
