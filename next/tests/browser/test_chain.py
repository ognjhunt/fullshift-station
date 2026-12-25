"""The whole way: a work cell, Station, Fullshift's own calls and the web page. Only the AI is a stand-in, and it judges what the photos really show.

It needs the trial copy of the website next to this folder, with its packages installed."""
import base64
import importlib.util
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from station import fullshift
from tests.browser.drive import Browser, judge

WEBSITE = Path(__file__).resolve().parents[3] / "website"


@unittest.skipUnless((WEBSITE / "trial/server.ts").is_file() and (WEBSITE / "node_modules").exists() and shutil.which("node"), "The trial copy of the website is not here")
class Chain(Browser):
    def setUp(self):
        super().setUp()
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            self.port = free.getsockname()[1]
        self.site, self.server, self.over, self.slow = f"http://127.0.0.1:{self.port}", None, threading.Event(), threading.Event()
        self.addCleanup(setattr, fullshift, "ADDRESS", fullshift.ADDRESS)
        fullshift.ADDRESS = self.site + "/api/fleet"
        (self.temp / "questions").mkdir()
        self.asked = 0
        looker = threading.Thread(target=self.look_at_photos, daemon=True)
        looker.start()
        self.addCleanup(looker.join, 5)
        self.addCleanup(self.over.set)
        self.addCleanup(self.site_stops)
        self.site_starts()

    # ------------------------------------------------------------ Fullshift's side

    def site_starts(self):
        env = {name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ}
        env.update(TRIAL_DATA=str(self.temp / "data"), TRIAL_PORT=str(self.port), TRIAL_QUESTIONS=str(self.temp / "questions"))
        self.server = subprocess.Popen(["node", "--import", "tsx", "--import", "./trial/redirect.mjs", "trial/server.ts"], cwd=WEBSITE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        said = self.server.stdout.readline()
        self.assertIn("http://", said, "the trial server did not start: " + said)
        threading.Thread(target=self.server.stdout.read, daemon=True).start()

    def site_stops(self):
        if self.server and self.server.poll() is None:
            self.server.send_signal(signal.SIGTERM)
            self.server.wait(20)

    def look_at_photos(self):
        """Stands in for the AI: it counts the cubes in the tower on each photo it was given. While `slow` is set it says nothing."""
        while not self.over.wait(0.1):
            for place in [] if self.slow.is_set() else sorted((self.temp / "questions").iterdir()):
                if place.suffix == ".new" or (place / "answer.json").exists():
                    continue
                photos = [{"when": one.name.split("-")[1], "camera": "side" if "side" in one.name else "", "jpeg": base64.b64encode(one.read_bytes())} for one in sorted(place.glob("*.jpg")) if one.name.split("-")[1] in ("before", "after")]
                fresh = place / "answer.tmp"
                fresh.write_text(json.dumps({"seen": "", "answer": judge({"photos": photos}), "because": "The cubes in the tower were counted."}))
                fresh.rename(place / "answer.json")
                self.asked += 1

    def web(self, path="", at=None):
        """The web page, in a window of its own. `at`: what the clock says there."""
        context = self.browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(60000)
        if at:
            page.clock.install(time=at)
        page.on("pageerror", lambda error: self.troubles.append("web page: " + str(error)[:400]))
        page.goto(self.site + "/" + path)
        page.locator("h1").first.wait_for()
        return page

    def program(self):
        """A robot's own software in place of Station: the example file that shows how, with photos of the drawn bench."""
        spec = importlib.util.spec_from_file_location("robot", str(WEBSITE / "trial/robot.py"))
        robot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(robot)
        ask = urllib.request.Request(self.site + "/trial/code", json.dumps({"name": "Tower site"}).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(ask, timeout=30) as reply:
            cell = robot.Cell.connect(self.site + "/api/fleet", json.load(reply)["code"])
        photos = {}
        for scene in ("start", "done", "one left"):
            for role, device in (("above", "dev-a"), ("side", "dev-b")):
                photos.setdefault(scene, {})[role] = self.temp / f"{scene}-{role}.jpg"
                photos[scene][role].write_bytes(self.picture(device, scene))
        self.assertTrue(cell.setup(1, "Stack all the cubes into one tower", "Every cube is in one tower.", photos["start"], photos["done"], [photos["one left"]])["ready"])
        number = 0

        def job(began, ends="done", unwatched=()):
            """One job of half a minute. Its photos are new ones, as every photo of a camera is. `unwatched`: the times nobody watched before it."""
            nonlocal number
            number += 1
            for role in ("above", "side"):
                photos[ends][role].write_bytes(photos[ends][role].read_bytes() + str(number).encode())
            return cell.job(number, 1, began, began + timedelta(seconds=30), photos["start"], photos[ends], unwatched=[{"from": one.isoformat(), "to": other.isoformat()} for one, other in unwatched])
        return job

    # ------------------------------------------------------------ the web page

    def test_the_web_page_never_waits_for_the_ai(self):
        job = self.program()
        self.slow.set()
        threading.Thread(target=job, args=(datetime.now().astimezone(),), daemon=True).start()
        web = self.web()
        web.get_by_text("1 job is still being looked at").wait_for(timeout=12000)
        self.assertEqual(web.locator("h1").inner_text(), "0 finished.")
        self.slow.clear()
        web.locator("h1", has_text="1 finished.").wait_for(timeout=15000)

    def test_the_web_page_says_that_fullshift_does_not_answer(self):
        self.program()(datetime.now().astimezone())
        with self.assertRaises(urllib.error.HTTPError) as wrong:
            urllib.request.urlopen(self.site + "/trial/state?from=yesterday&to=today", timeout=30)
        self.assertEqual(wrong.exception.code, 400)
        web = self.web()                                              # and the program goes on
        web.locator("h1", has_text="1 finished.").wait_for()
        self.site_stops()
        web.get_by_text("No new numbers since").wait_for(timeout=15000)
        self.assertEqual(web.locator("h1").inner_text(), "1 finished.", "what was known stays")
        self.site_starts()
        web.get_by_text("No new numbers since").wait_for(state="detached", timeout=15000)
        web.route("**/trial/state?*", lambda route: route.abort())
        web.reload()
        web.locator("h1", has_text="Fullshift does not answer").wait_for(timeout=15000)
        web.unroute("**/trial/state?*")
        web.locator("h1", has_text="1 finished.").wait_for(timeout=15000)

    def test_a_shift_that_goes_on_after_midnight(self):
        night = datetime(2026, 12, 22, 23, 30).astimezone()
        self.program()(night)
        web = self.web("?hours=22:00-06:00", at=night + timedelta(hours=1.5))
        self.assertEqual((web.locator("h1").inner_text(), web.get_by_label("Day", exact=True).input_value()), ("1 finished.", "2026-12-22"))
        web.clock.fast_forward("08:00:00")                            # at nine in the morning it is still the one that began last
        web.wait_for_timeout(1000)
        self.assertEqual((web.locator("h1").inner_text(), web.get_by_label("Day", exact=True).input_value()), ("1 finished.", "2026-12-22"))
        web.get_by_label("Shift").select_option("all")                # the whole day is the new one
        web.locator("h1", has_text="0 finished.").wait_for()
        self.assertEqual(web.get_by_label("Day", exact=True).input_value(), "2026-12-23")
        web = self.web(at=night + timedelta(minutes=29))              # a page that stays open goes on with the clock
        self.assertEqual((web.locator("h1").inner_text(), web.get_by_label("Day", exact=True).input_value()), ("1 finished.", "2026-12-22"))
        web.clock.fast_forward("02:00:00")
        web.locator("h1", has_text="0 finished.").wait_for()
        self.assertEqual(web.get_by_label("Day", exact=True).input_value(), "2026-12-23")
        web.get_by_role("button", name="The day before").click()      # a day somebody chose stays
        web.locator("h1", has_text="1 finished.").wait_for()
        web.clock.fast_forward("01:00:00")
        web.wait_for_timeout(500)
        self.assertEqual(web.locator("h1").inner_text(), "1 finished.")

    def test_a_shift_says_when_nobody_watched(self):
        job, day = self.program(), datetime(2026, 12, 21).astimezone()
        at = lambda hour, minute=0, days=0: day + timedelta(days=days, hours=hour, minutes=minute)          # noqa: E731
        job(at(9), unwatched=[(at(-9000), at(6, 10))])
        web = self.web("?day=2026-12-21&hours=06:00-14:00")
        said = lambda: " ".join(web.locator(".sum").inner_text().split())                                   # noqa: E731
        self.assertIn("Nobody was watching from 6:00 AM to 6:10 AM.", said())
        self.assertIn("The last job ended at 9:00 AM. Nothing has arrived since.", said())
        job(at(6, 30, days=1), unwatched=[(at(9, 5), at(6, 20, days=1))])                                   # closed at 9:05, open again the next morning
        web.get_by_text("Nobody was watching from 6:00 AM to 6:10 AM and 9:05 AM to 2:00 PM.").wait_for()
        self.assertNotIn("Nothing has arrived", said())
        web = self.web("?day=2026-12-21&hours=14:00-22:00")
        self.assertIn("Nobody was watching from 2:00 PM to 10:00 PM.", said())
        web = self.web("?day=2026-12-21")                             # nobody expects a watch at midnight
        self.assertIn("Watched since 6:10 AM. The last job ended at 9:00 AM. Watched until 9:05 AM.", said())
        self.assertNotIn("Nobody was watching", said())
        web = self.web("?day=2026-12-23")
        self.assertIn("Nothing has arrived since Tue, Dec 22, 6:30 AM.", said())

    # ------------------------------------------------------------ the day

    def test_from_the_camera_to_the_web_page(self):
        page = self.open(new=True)
        self.tap("Choose the cameras")
        page.locator(".tile").nth(2).get_by_role("button", name="From above").wait_for()
        for tile, place in enumerate(("From above", "From the side")):
            page.locator(".tile").nth(tile).get_by_role("button", name=place).click()
        self.tap("Use these")
        page.get_by_label("What should the robot do?").fill("Stack all the cubes into one tower")
        self.tap("Continue")
        self.tap("That is right")
        self.reads("Do the job once")
        self.work()
        self.tap("Yes, it is finished")
        self.reads("Now make a mistake")
        self.bench("bench.scene = 'one left';")
        page.wait_for_timeout(800)
        self.tap("Take the photo")
        self.reads("Connect it to Fullshift")

        web = self.web()
        self.assertIn("Nothing yet", web.locator("h1").inner_text())
        web.locator("main").get_by_role("button", name="Connect a site").click()
        web.get_by_label("Name of the site").fill("Tower cell")
        web.get_by_role("button", name="Get a code").click()
        code = web.locator(".code").inner_text()
        page.get_by_label("The code").fill(code)
        self.tap("Connect")
        self.reads("Waiting for the next job", "h2")
        self.assertEqual(self.asked, 9, "every example is looked at three times before anything counts")
        page.wait_for_timeout(2500)

        def answers():
            return [one["answer"] for one in reversed(self.look("recent"))]
        self.bench("bench.scene = 'start';")                          # somebody spreads the cubes out again
        self.until(lambda: answers() == ["not a job"], say="job 1")
        self.work()
        self.until(lambda: answers()[1:] == ["finished"], say="job 2")
        self.site_stops()                                             # the internet is gone for a while
        self.work("start")
        self.until(lambda: len(answers()) == 3)
        self.work("one left")
        self.until(lambda: answers()[2:] == ["waiting", "waiting"], say="jobs 3 and 4 wait here")
        self.site_starts()
        self.until(lambda: answers() == ["not a job", "finished", "not a job", "not finished"], 90, "what waited was not sent")

        web = self.web(self.look("fullshift")["page"].split("/")[-1])
        self.assertEqual(web.locator("h1").inner_text(), "1 finished.")
        facts = dict(web.eval_on_selector_all(".sum dl", "all => all.map(one => [one.querySelector('dt').textContent, one.querySelector('dd').textContent])"))
        self.assertEqual((facts["Not finished"], facts["Not a job"], facts["Share finished"]), ("1", "2", "50%of 2"))
        self.assertEqual(web.locator("article.job").count(), 4)
        self.assertNotIn("never arrived", web.locator("main").inner_text())
        self.assertNotIn("Nobody was watching", web.locator("main").inner_text())
        web.get_by_role("button", name="Finished 1", exact=True).click()
        self.assertEqual(web.locator("article.job").count(), 1)
        web.get_by_role("button", name="Open the photos").click()
        web.locator("dialog h2", has_text="Finished").wait_for()
        web.wait_for_function("[...document.querySelectorAll('dialog img')].every(one => one.naturalWidth > 0)")
        self.assertGreaterEqual(web.locator("dialog .all.way img").count(), 1, "no photo from on the way")
        self.assertEqual(web.locator("dialog .all:not(.way) img").count(), 6)
        if os.environ.get("STATION_SHOTS"):
            web.screenshot(path=os.path.join(os.environ["STATION_SHOTS"], "20-web-job.png"))
            web.keyboard.press("Escape")
            web.get_by_role("button", name="All 4").click()
            web.screenshot(path=os.path.join(os.environ["STATION_SHOTS"], "21-web.png"), full_page=True)
        kept = [Path(root) / name for root, _, names in os.walk(self.temp / "data") for name in names if name.endswith(".jpg")]
        mine = [Path(root) / name for root, _, names in os.walk(self.station.home / "runs") for name in names if name.endswith(".jpg")]
        self.assertEqual({one.read_bytes() for one in mine}, {one.read_bytes() for one in kept}, "Fullshift does not have exactly the photos that were taken")

    def test_the_example_week(self):
        """What opens with the trial: one job at each site, and photos behind every number."""
        self.site_stops()
        shutil.copytree(WEBSITE.parent / "example", self.temp / "data", dirs_exist_ok=True)
        self.site_starts()
        web = self.web("?day=2026-12-24")
        rows = web.locator(".groups tbody tr")
        jobs = ["Stack all the cubes into one tower", "Sort the parts by colour", "Move all the parts from the tray into the bin", "Fill the pallet"]
        self.assertEqual(rows.get_by_role("button").all_inner_texts(), [f"Example site {one}" for one in "ABCD"])
        self.assertEqual(rows.locator("small").all_inner_texts(), jobs, "one job at each site, and its name beside the site")
        self.assertEqual(web.locator(".groups h2").all_inner_texts(), ["Each site"], "a table of the jobs would say the same again")
        self.assertIn("New photos are sent to a stand-in", web.locator(".foot").inner_text())
        self.assertNotIn("never arrived", web.locator("main").inner_text())
        for row in range(4):
            rows.nth(row).get_by_role("button").click()
            web.locator(".groups table").wait_for(state="detached")
            self.assertRegex(web.locator("h1").inner_text(), r"^\d+ finished\.$")
            web.wait_for_function("[...document.querySelectorAll('.reel img')].slice(0, 6).every(one => one.naturalWidth > 0)")
            web.get_by_label("Site").select_option("")
            rows.nth(3).wait_for()
        if os.environ.get("STATION_SHOTS"):
            web.screenshot(path=os.path.join(os.environ["STATION_SHOTS"], "22-example.png"), full_page=True)


if __name__ == "__main__":
    unittest.main()
