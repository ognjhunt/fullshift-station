"""The portable offline preview exercises the normal Records screen without granting access to a device."""

import json
import os
import unittest
from pathlib import Path
from zipfile import ZipFile

from examples.records_preview import workspace
from tests.browser import drive


@unittest.skipUnless(drive.sync_playwright, "Install the browser test dependencies")
class Preview(unittest.TestCase):
    def test_isolated_records(self):
        browser = drive.browser()
        with workspace() as (app, url):
            home = app.station.home
            page = browser.new_page(viewport={"width": 1360, "height": 980})
            page.set_default_timeout(7500)
            errors, outside = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on(
                "request",
                lambda r: outside.append(r.url) if not r.url.startswith("http://127.0.0.1:") else None,
            )
            page.add_init_script(
                "navigator.mediaDevices.getUserMedia = () => {throw new Error('No devices in example')}"
            )
            try:
                page.goto(url)
                page.get_by_text("110", exact=True).first.wait_for()
                self.assertEqual(
                    page.locator(".record-stats dd").all_text_contents(), ["110", "27.5", "$0.6781 est.", "4"]
                )
                self.assertIn("fictional", page.locator("body").inner_text())
                page.get_by_text("Assisted finishes", exact=True).wait_for()
                self.assertFalse(page.locator("video").count())

                def shot(name):
                    if os.environ.get("STATION_SHOTS"):
                        page.screenshot(
                            path=Path(os.environ["STATION_SHOTS"]) / (name + ".png"), full_page=True
                        )

                shot("example-performance")
                page.get_by_role("button", name="Equipment & versions", exact=True).click()
                page.get_by_text("Configuration history").wait_for()
                shot("example-versions")
                page.get_by_text("+9", exact=True).wait_for()
                self.assertEqual(page.get_by_text("Met", exact=True).count(), 2)
                page.get_by_label("Version to review").select_option(index=2)
                self.assertEqual(page.get_by_label("Compare with").count(), 0)
                page.get_by_role("button", name="Edit targets").click()
                page.get_by_label("Minimum accepted per hour").fill("38")
                page.get_by_role("button", name="Save targets").click()
                page.get_by_text("≥ 38", exact=True).wait_for()
                self.assertEqual(page.get_by_text("Missed", exact=True).count(), 1)
                page.get_by_role("button", name="Activity", exact=True).click()
                page.get_by_text("Replaced the gripper pads").wait_for()
                page.get_by_role("button", name="Performance", exact=True).click()
                page.locator(".record-filter select").select_option("test")
                page.get_by_text("20", exact=True).first.wait_for()
                with page.expect_download() as download:
                    page.get_by_role("button", name="Download ZIP").click()
                with ZipFile(download.value.path()) as files:
                    report = json.loads(files.read("production.json"))
                    self.assertEqual(report["totals"]["production"]["accepted"], 110)
                    self.assertEqual(report["totals"]["production"]["assisted"], 1)
                    self.assertEqual(report["totals"]["test"]["accepted"], 20)
                    self.assertTrue(report["example"])
                    self.assertIn(b"FICTIONAL EXAMPLE", files.read("shifts.csv"))
                    summary = files.read("Summary.txt").decode()
                    self.assertTrue(summary.startswith("FICTIONAL EXAMPLE"))
                    self.assertRegex(summary, r"Accepted units +110 +20")
                    self.assertRegex(summary, r"Cost per accepted unit +\$0.6781 est\. +\$0.924 est\.")
                    self.assertEqual(report["targets"]["acceptedPerHour"], 38)
                page.set_viewport_size({"width": 390, "height": 844})
                page.locator(".record-filter select").select_option("production")
                page.get_by_text("110", exact=True).first.wait_for()
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertTrue(
                    page.locator(".scroll").evaluate_all(
                        "els => els.every(e => e.scrollWidth <= e.clientWidth)"
                    )
                )
                shot("example-mobile")
                page.get_by_role("button", name="Equipment & versions", exact=True).click()
                page.get_by_text("+9", exact=True).wait_for()
                self.assertTrue(
                    page.locator(".scroll").evaluate_all(
                        "els => els.every(e => e.scrollWidth <= e.clientWidth)"
                    )
                )
                shot("example-mobile-versions")
                self.assertEqual(errors, [])
                self.assertEqual(outside, [])
            finally:
                page.close()
        self.assertFalse(home.exists())
