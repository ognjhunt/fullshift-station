"""From an empty computer to a shift, the way a person does it: reading, tapping, typing. The photos are judged by what they really show."""
import errno
import os
import subprocess
import sys
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

from station import api, files, fullshift, place, runs, server
from station.facts import Station
from station.files import when
from tests.bench import ROOT
from tests.browser.drive import Browser


def load_tests(loader, tests, pattern):
    """All of them, or a part, so that several computers can share the work: STATION_PART=2/4 is every fourth test from the second on."""
    part, parts = map(int, os.environ.get("STATION_PART", "1/1").split("/"))
    return unittest.TestSuite([test for case in tests for test in case][part - 1::parts])


class FirstDay(Browser):
    def test_the_measurement_script_reads_the_live_page_after_reload(self):
        page = self.open(new=True)
        probe = ROOT.parent / "benchmarks" / "instrument.js"
        page.add_init_script(script=probe.read_text(encoding="utf-8"))
        page.reload()
        self.reads("Set up your work cell")
        self.assertEqual(page.evaluate("async () => { await observeStation(); return cameraRates() }"), [])

    def cameras(self):
        self.tap("Choose the cameras")
        self.reads("Which camera is which?")
        self.page.locator(".tile").nth(2).get_by_role("button", name="From above").wait_for()

    def test_from_nothing_to_the_first_job(self):
        page = self.open(new=True, allowed=False)
        self.reads("Set up your work cell")
        self.shot("1-first")
        self.cameras()
        self.assertEqual(self.bench("return bench.opened.filter(id => id === 'dev-f').length;"), 1)      # the browser's own question, and never again
        self.assertIn("FaceTime HD Camera", page.locator(".resting").inner_text())
        page.locator(".tile").nth(0).get_by_role("button", name="From above").click()
        page.locator(".tile").nth(1).get_by_role("button", name="From the side").click()                 # the last one names itself
        self.shot("2-cameras")
        self.tap("Use these")
        self.reads("What should it do?")
        page.get_by_label("What should the robot do?").fill("Stack all the cubes into one tower")
        self.shot("3-job")
        self.tap("Continue")
        self.reads("Is this right?")
        self.shot("4-words")
        self.tap("That is right")
        self.reads("Do the job once")
        self.shot("5-practice")
        self.work("fallen")
        self.reads("Is this one finished?")
        self.tap("No", exact=True)                                                                       # it went wrong: that is the example of a mistake
        self.reads("Do the job once")
        self.assertIn("That run was incomplete", page.locator("main").inner_text())
        self.bench("bench.scene = 'start';")
        page.wait_for_timeout(1500)
        self.work()
        self.reads("Is this one finished?")
        self.shot("6-finished")
        self.tap("Yes, it is finished")
        self.reads("Connect it to Fullshift")
        self.shot("7-connect")
        page.get_by_label("The code").fill("0123 4567 89AB CDEF")
        self.tap("Connect")
        self.reads("Waiting for the next job", "h2")
        self.shot("8-waiting")
        page.wait_for_timeout(2500)
        self.bench("bench.scene = 'start';")                                                              # somebody puts the cubes back
        self.until(lambda: len(self.fullshift.jobs) == 1, say="putting things back was not sent")
        self.work()
        page.locator(".fact.huge dd", has_text="1").wait_for()
        self.shot("9-shift")
        first, second = self.fullshift.jobs[1], self.fullshift.jobs[2]
        self.assertEqual({one["camera"] for one in second["photos"] if one["when"] == "after"}, {"above", "side", "robot"})
        self.assertTrue(any(one["when"] == "during" for one in second["photos"]))
        self.assertLess(runs.moment(first["ended"]), runs.moment(second["started"]))

    def test_cameras_change_places(self):
        self.do("camera.use", cameras=[{"role": role, "device": device, "label": "Work Camera"} for role, device in (("above", "dev-a"), ("side", "dev-b"), ("robot", "dev-c"))])
        self.job()
        page = self.open()
        self.reads("Do the job once")
        page.locator(".views video").nth(2).wait_for()
        page.goto(self.base + "/#/cameras")
        self.reads("Which camera is which?")
        page.locator(".tile video").nth(2).wait_for()
        page.locator(".tile").nth(0).get_by_role("button", name="From the side").click()
        page.locator(".tile").nth(1).get_by_role("button", name="From above").click()
        page.locator(".tile").nth(2).get_by_role("button", name="Leave out").click()
        real = server.App.state
        with mock.patch.object(server.App, "state", lambda *more: (real(*more), time.sleep(.5))[0]):         # a slow computer: the page hears late what it has just changed
            self.tap("Use these")
            self.reads("Do the job once")
        self.assertEqual({one["role"]: self.station.facts["parts"]["camera:" + one["role"]]["source"]["device"] for one in self.look("cameras")}, {"side": "dev-a", "above": "dev-b"})
        self.until(lambda: self.bench("return ['dev-a', 'dev-b', 'dev-c'].map(bench.live).join();") == "1,1,0", say="a camera that is left out is still on")
        found = "async () => { const { eyes } = await import('/eyes.js'); return eyes.roles().sort().join(); }"
        self.bench("bench.unplug('dev-c'); bench.plug('dev-c');")                                          # the browser looks at all cameras again
        page.wait_for_timeout(1500)
        self.assertEqual((page.evaluate(found), self.bench("return bench.live('dev-c');")), ("above,side", 0))

    def test_an_open_page_releases_a_view_reassigned_in_another_window(self):
        self.prepared(cameras=[("main", "dev-a")])
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        self.assertEqual(self.bench("return bench.live('dev-a')"), 1)
        # The other window saves a different device for the same role and
        # label. The old page must not keep using the previous stream.
        self.bench("""
          const media = navigator.mediaDevices, open = media.getUserMedia.bind(media);
          bench.overlap = [];
          media.getUserMedia = want => {
            bench.overlap.push(bench.live('dev-a'));
            return open(want);
          };
        """)
        self.do("camera.use", cameras=[dict(role="main", device="dev-b", label="Work Camera")])
        page.evaluate("import('/page.js').then(m => m.refresh())")
        # getUserMedia can resolve before WebKit plays the first frame.
        # Wait for Station to install the new stream and check both ends.
        self.until(lambda: page.evaluate("""async () => {
          const {eyes} = await import('/eyes.js');
          return eyes.ready('main') && eyes.get('main').device === 'dev-b';
        }"""), seconds=8, say="The old page has not switched to the saved camera")
        self.assertEqual(self.bench("return bench.overlap"), [0])
        self.assertEqual(self.bench("return ['dev-a','dev-b'].map(bench.live)"), [0, 1])
        self.bench("bench.unplug('dev-a'); bench.plug('dev-a');")
        page.wait_for_timeout(850)
        self.assertEqual(self.bench("return ['dev-a','dev-b'].map(bench.live)"), [0, 1])

    def test_a_camera_taken_off_the_list_while_unplugged_stays_off(self):
        self.prepared()
        page = self.open(allowed=False)
        self.bench("bench.plugged.delete('dev-b'); bench.allowed = 'granted';")
        missing = page.evaluate("import('/views.js').then(async m => Object.keys(await m.turnOn()))")
        self.assertEqual(missing, ["side"])
        self.do("camera.use", cameras=[dict(role="above", device="dev-a", label="Work Camera")])
        page.evaluate("import('/page.js').then(m => m.refresh())")
        self.bench("bench.plug('dev-b');")
        page.evaluate("import('/eyes.js').then(({eyes}) => eyes.reopen('side').then(() => null))")
        self.assertEqual(self.bench("return ['dev-a','dev-b'].map(bench.live)"), [1, 0])

    def test_a_slow_reconnect_cannot_undo_a_new_camera_assignment(self):
        self.prepared(cameras=[("main", "dev-a")])
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        page.evaluate("""async () => {
            const {eyes} = await import('/eyes.js'), list = eyes.list;
            const original = await eyes.list();
            eyes.list = () => new Promise(resolve => {
                eyes.list = list;
                window.resumeList = () => resolve(original);
            });
            window.restarting = eyes.reopen("main").then(() => null, () => null);
        }""")
        self.until(lambda: page.evaluate("!!window.resumeList"), seconds=6)
        self.do("camera.use", cameras=[dict(role="main", device="dev-b", label="Work Camera")])
        page.evaluate("import('/page.js').then(m => m.refresh())")
        self.until(lambda: self.bench("return bench.live('dev-b')") == 1, seconds=8)
        page.evaluate("async () => { resumeList(); await restarting; }")
        self.assertEqual(self.bench("return ['dev-a','dev-b'].map(bench.live)"), [0, 1])

    def test_a_second_camera_during_the_shift(self):
        """The first one gets another name then. It is on already, so nobody turns it on once more under the old one."""
        self.prepared(cameras=[("main", "dev-a")])
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        page.goto(self.base + "/#/cameras")
        self.reads("Which camera is which?")
        page.locator(".tile video").nth(2).wait_for()
        for tile, name in enumerate(("From above", "From the side", "Leave out")):
            page.locator(".tile").nth(tile).get_by_role("button", name=name).click()
        self.sleep()                                                                                       # the page looks for missing cameras every 15 seconds at most
        self.tap("Use these")
        self.reads("Do the job once")
        page.wait_for_timeout(1500)
        self.assertEqual(page.evaluate("import('/eyes.js').then(({ eyes }) => eyes.roles().sort().join())"), "above,side")
        self.assertEqual(self.bench("return ['dev-a', 'dev-b', 'dev-c'].map(bench.live).join();"), "1,1,0")

    def test_who_waits_for_the_state_gets_one_that_knows_the_change(self):
        """Also when something else asks for it meanwhile."""
        page = self.open()
        real = server.Handler.send
        with mock.patch.object(server.Handler, "send", lambda answer, *more: ("after=" in answer.path and time.sleep(2), real(answer, *more))):          # the question that waits for news would bring it too
            name = page.evaluate("""async () => { const { call, page, refresh } = await import('/page.js'); await call('station.name', { name: 'Cell 2' });
                const first = refresh(); refresh(); await first; return page.state.station.name; }""")
        self.assertEqual(name, "Cell 2")

    def test_one_good_run_goes_directly_to_connection(self):
        self.do("camera.use", cameras=[{"role": "above", "device": "dev-a", "label": "Work Camera"}, {"role": "side", "device": "dev-b", "label": "Work Camera"}])
        self.job()
        self.open()
        self.reads("Do the job once")
        self.page.locator(".views video").nth(1).wait_for()
        self.work()
        self.reads("Is this one finished?")
        self.tap("Yes, it is finished")
        self.assertNotIn("make a mistake", self.page.locator("main").inner_text())
        self.reads("Connect it to Fullshift")
        self.fullshift.ready = False                                                                      # and Fullshift cannot tell them apart
        self.page.get_by_label("The code").fill(self.fullshift.code)
        self.page.keyboard.press("Enter")
        self.reads("These photos do not show it")
        self.assertIn("The finish is unclear", self.page.locator("main").inner_text())
        self.shot("11-failed")
        self.tap("Take the photos again")
        self.reads("Do the job once")

    def test_somebody_looks_at_the_work_after_the_practice_run(self):
        """The robot's longest stop decides how long the shift waits. The time until a person comes to look at finished work is no stop of the robot's."""
        self.do("camera.use", cameras=[{"role": role, "device": device, "label": "Work Camera"} for role, device in (("above", "dev-a"), ("side", "dev-b"))])
        self.job()
        page = self.open()
        self.reads("Do the job once")
        page.locator(".views video").nth(1).wait_for()
        self.work("one left")
        self.reads("Is this one finished?")                    # the robot itself stops with the work half done, long enough for the question
        self.bench("bench.moving = true;")
        self.reads("Watching.")
        page.wait_for_timeout(1000)
        self.bench("bench.moving = false; bench.scene = 'done';")
        self.reads("Is this one finished?")
        page.wait_for_timeout(8000)
        for stands in ("done", "fallen"):                      # somebody walks past. Then somebody stands in the picture for a while, so that it looks different
            self.bench(f"bench.moving = true; bench.scene = {stands!r};")
            self.reads("Watching.")
            self.bench("bench.moving = false;")
            self.reads("Is this one finished?")
        self.bench("bench.moving = true; bench.scene = 'done';")
        self.reads("Watching.")
        self.bench("bench.moving = false;")
        self.reads("Is this one finished?")
        self.tap("Yes, it is finished")
        self.reads("Connect it to Fullshift")
        pause = self.look("fullshift")["setup"]["longest_pause_s"]
        self.assertGreater(pause, 3.9, "the robot's own stop counts, also a long one")
        self.assertLess(pause, 7.9, "the time until somebody came to look does not")

    def test_something_else_keeps_moving(self):
        self.do("camera.use", cameras=[{"role": "side", "device": "dev-b", "label": "Work Camera"}])
        self.job()
        page = self.open()
        self.reads("Do the job once")
        page.locator(".views video").first.wait_for()
        page.wait_for_timeout(1500)
        self.bench("bench.fan = true;")
        self.reads("Watching")
        page.wait_for_timeout(1000)
        self.tap("It has stopped already")
        page.get_by_text("Something in the picture still moves").wait_for()
        self.assertEqual(page.locator("h1", has_text="Is this one finished?").count(), 0, "a setup nobody can watch must not pass")
        self.bench("bench.fan = false;")
        self.reads("Is this one finished?")

    def test_the_computer_sleeps_in_the_middle_of_the_practice_run(self):
        self.do("camera.use", cameras=[{"role": "above", "device": "dev-a", "label": "Work Camera"}, {"role": "side", "device": "dev-b", "label": "Work Camera"}])
        self.job()
        page = self.open()
        self.reads("Do the job once")
        page.locator(".views video").nth(1).wait_for()
        page.wait_for_timeout(1500)
        self.bench("bench.moving = true;")
        self.reads("Watching")
        page.wait_for_timeout(1000)
        self.bench("bench.moving = false;")
        self.sleep()
        self.reads("Do the job once")
        self.assertIn("does not count", page.locator("main").inner_text())
        self.until(lambda: not runs.everything(self.station), say="its photos are still there")
        self.work()
        self.reads("Is this one finished?")
        self.tap("Yes, it is finished")
        self.reads("Connect it to Fullshift")

    def test_a_camera_that_needs_a_moment(self):
        """It is on and gives no picture for a while. The page tries again by itself, and nobody has to press twice."""
        self.do("camera.use", cameras=[{"role": "above", "device": "dev-a", "label": "Work Camera"}, {"role": "side", "device": "dev-b", "label": "Work Camera"}])
        self.job()
        page = self.open()
        self.reads("Do the job once")
        page.locator(".views video").nth(1).wait_for()
        self.work()
        self.reads("Is this one finished?")
        self.bench("bench.frozen.add('dev-b'); setTimeout(() => bench.frozen.delete('dev-b'), 7000);")
        self.tap("Yes, it is finished")
        self.reads("Connect it to Fullshift", seconds=30)

    def test_granted_setup_never_starts_the_personal_default_camera(self):
        page = self.open(new=True)
        self.bench("bench.hangs['dev-f'] = 9;")
        self.cameras()
        self.assertEqual(page.evaluate("bench.opened"), ["dev-a", "dev-b", "dev-c"])
        self.assertEqual(page.evaluate("bench.hangs['dev-f']"), 9)
        self.assertIn("FaceTime HD Camera", page.locator(".resting").inner_text())

    def test_the_browser_says_no(self):
        page = self.open(new=True, allowed=False)
        self.bench("bench.allowed = 'denied';")
        self.tap("Choose the cameras")
        self.reads("The camera did not open")
        self.assertIn("allow", page.locator(".lead").first.inner_text().lower())
        self.bench("bench.allowed = 'prompt';")
        self.tap("Try again")
        self.reads("Which camera is which?")

    def test_without_a_mouse(self):
        forward = "Tab"
        if sys.platform == "darwin" and self.browser.browser_type.name == "webkit":
            # macOS WebKit can use Option-Tab for controls. Probe a plain
            # button outside Station, then use the same key for the whole flow.
            probe = self.browser.new_page()
            try:
                probe.set_content("<button>Next</button>")
                probe.keyboard.press(forward)
                if not probe.locator("button:focus").count():
                    forward = "Alt+Tab"
                    probe.keyboard.press(forward)
                    self.assertEqual(probe.locator("button:focus").count(), 1)
            finally:
                probe.close()
        page, presses = self.open(new=True, allowed=False), 0

        def press(want, key="Enter", at=None):
            nonlocal presses
            for _ in range(20):
                here = self.focus()
                if want in here and here.split(" ")[0] in ("BUTTON", "TEXTAREA", "INPUT") and (at is None or page.evaluate(at)):
                    break
                page.keyboard.press(forward)
                presses += 1
            else:
                self.fail(f"{forward} never reaches {want!r}")
            page.keyboard.press(key)
        press("Choose the cameras")
        page.locator(".tile").nth(2).get_by_role("button", name="From above").wait_for()
        press("From above")
        press("From the side", at="[...document.querySelectorAll('.tile')].indexOf(document.activeElement.closest('.tile')) === 1")
        self.assertEqual(self.focus(), "BUTTON Use these")
        page.keyboard.press("Enter")
        self.reads("What should it do?")
        self.assertIn("TEXTAREA", self.focus())
        page.keyboard.type("Stack all the cubes into one tower")
        press("Continue")
        self.reads("Is this right?")
        press("That is right")
        self.reads("Do the job once")
        self.work()
        self.reads("Is this one finished?")
        press("Yes, it is finished")
        self.reads("Connect it to Fullshift")
        self.assertLess(presses, 20)


class Shift(Browser):
    def setUp(self):
        super().setUp()
        self.prepared()

    def start(self):
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        runs = "import('/eyes.js').then(({ eyes }) => eyes.keys().every(key => { const { stuck, seen } = eyes.get(key); return !stuck && seen.n > 2; }))"
        self.until(lambda: page.evaluate(runs), say="a camera never came")      # one whose first video stands still takes a few seconds more
        page.wait_for_timeout(2500)
        return page

    def test_open_setup_history_follows_a_full_journal_without_losing_focus(self):
        for n in range(45):
            self.station.note(f"Fixture event {n}.")
        page = self.open()
        page.locator('nav a[href="#/setup"]').click()
        details = page.locator(".screen.setup details").filter(has_text="What happened here")
        title = details.locator("summary")
        title.focus()
        page.keyboard.press("Enter")
        details.get_by_text("Fixture event 44.", exact=True).wait_for()
        self.assertEqual(details.locator("li").count(), 25)
        self.assertTrue(page.evaluate("""async () => {
            const {clock} = await import('/ui.js'), formats = {};
            return [new Date(), '2021-03-14T06:20:00Z', '2021-03-14T08:20:00Z', 'invalid']
                .every(at => clock(at, formats) === clock(at));
        }"""))
        self.station.note("A new station event.")
        page.evaluate("async () => (await import('/page.js')).refresh()")
        details.get_by_text("A new station event.", exact=True).wait_for(timeout=10000)
        self.assertEqual(details.locator("li").count(), 25)
        self.assertTrue(title.evaluate("el => document.activeElement === el"))
        page.keyboard.press("Enter")
        self.assertFalse(details.evaluate("el => el.open"))
        self.station.note("While the list was closed.")
        page.evaluate("async () => (await import('/page.js')).refresh()")
        title.click()
        details.get_by_text("While the list was closed.", exact=True).wait_for(timeout=10000)

    def test_setup_warns_on_first_photo(self):
        """Show the office decision while the Shift page is already open, with no extra click."""
        from station import checkin
        original = api.PIECES["fullshift"]
        there = {"id": "practice"}

        def office(station):
            test = checkin.setup_test(station, there) or {"state": "testing", "text": "Unpaid setup test in progress"}
            return dict(original(station), scheduled=True, monitoring=test["state"] == "testing", setupTest=test)

        with mock.patch.dict(api.PIECES, {"fullshift": office}):
            page = self.open()
            page.get_by_text("Unpaid setup test in progress").wait_for(timeout=15000)
            checkin.remember_test(self.station, there, {"state": "failed", "text": "First photo unclear. Check the camera view and lighting, then retry the unpaid test."})
            page.get_by_role("alert").filter(has_text="First photo unclear").wait_for(timeout=5000)
            self.shot("first-photo")
            checkin.remember_test(self.station, there, {"state": "testing", "text": "New test in progress"})
            page.get_by_text("New test in progress").wait_for(timeout=5000)
            self.assertEqual(page.get_by_text("First photo unclear", exact=False).count(), 0)

    def test_repeated_frame_check_matches_every_pixel_and_clears_the_previous_camera(self):
        page = self.open(new=True, allowed=False)
        self.assertTrue(page.evaluate("""async () => {
            const { frameSum } = await import('/eyes.js');
            const scratch = document.createElement("canvas");
            // Repeated sizes, transparent and opaque pixels, odd dimensions and all tail lengths.
            for (const width of [1, 2, 3, 4, 301, 301, 300, 300, 1280, 1920]) {
                const frame = document.createElement("canvas");
                frame.videoWidth = frame.width = width;
                frame.videoHeight = frame.height = 103;
                const ctx = frame.getContext("2d");
                const pixels = ctx.createImageData(width, 103);
                for (let i = 0; i < pixels.data.length; i += 4) {
                    pixels.data[i] = i % 251;
                    pixels.data[i+1] = i >> 7 & 255;
                    pixels.data[i+2] = 255 - pixels.data[i];
                    pixels.data[i+3] = 255;
                }
                ctx.putImageData(pixels, 0, 0);
                const data = new Uint32Array(pixels.data.buffer);
                const original = data.reduce((sum, n) => (Math.imul(sum, 31) + n) | 0, 0);
                if (frameSum(frame, scratch) !== original) return false;
                ctx.clearRect(0, 0, width, 103);
                if (frameSum(frame, scratch) !== 0) return false;
            }
            return true;
        }"""))

    def test_view_check_does_not_encode_or_replace_photos(self):
        page = self.start()
        checked = page.evaluate("""async () => {
          const { take, inspectViews } = await import('/watch.js');
          const { eyes } = await import('/eyes.js');
          const original = HTMLCanvasElement.prototype.toBlob;
          const calls = new Map();
          try {
            HTMLCanvasElement.prototype.toBlob = function(...args) {
              calls.set(this, (calls.get(this) || 0) + 1);
              return original.apply(this, args);
            };
            const inspected = await inspectViews();
            const pictures = await take();
            const roles = eyes.roles();
            return roles.length > 0 && roles.every(key => {
              const a = inspected.find(p => p.camera === key), b = pictures.find(p => p.camera === key);
              return a?.ok && b?.ok && a.canvas !== b.canvas && !a.blob && !calls.has(a.canvas) &&
                a.canvas.width === b.width && a.canvas.height === b.height && a.at[0] <= b.at[1] &&
                b.blob.type === 'image/jpeg' && b.blob.size > 0 && calls.get(b.canvas) === 1;
            });
          } finally { HTMLCanvasElement.prototype.toBlob = original; }
        }""")
        self.assertTrue(checked)

    def test_jpeg_encoder_is_exclusive_and_never_changes_a_stored_picture(self):
        page = self.start()
        results = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js");
          const options = {settle: 0, quality: .864, pixels: false};
          const first = await eyes.still("side", {settle: 0});
          const pixels = first.canvas.toDataURL(), retained = first.canvas;
          const encode = HTMLCanvasElement.prototype.toBlob;
          const borrowed = [];
          let release, wait;
          const pending = new Promise(resolve => wait = resolve);
          try {
            HTMLCanvasElement.prototype.toBlob = function(done, type, quality) {
              if (quality !== options.quality) return encode.call(this, done, type, quality);
              borrowed.push(this);
              if (borrowed.length > 1) return encode.call(this, done, type, quality);
              release = () => encode.call(this, done, type, quality);
              wait();
            };
            const before = eyes.still("side", options);
            await Promise.race([pending, new Promise((_, reject) => setTimeout(() => reject(Error("no JPEG")), 10000))]);
            bench.scene = "done";
            const after = await eyes.still("side", options);
            release();
            const original = await before;
            const small = await eyes.still("side", {...options, wide:640});
            const all = [original, after, small];
            const colour = async one => {
              const url = URL.createObjectURL(one.blob), image = new Image(); image.src = url;
              await image.decode(); URL.revokeObjectURL(url);
              const pad = document.createElement("canvas"), g = pad.getContext("2d");
              const k = image.naturalWidth / 1280;
              g.drawImage(image, 657*k, 627*k, 1, 1, 0, 0, 1, 1);
              const [r, green] = g.getImageData(0, 0, 1, 1).data;
              return [image.naturalWidth, r - green > 80];
            };
            return [pixels === retained.toDataURL(), !borrowed.includes(retained),
                    borrowed[0] !== borrowed[1], borrowed.slice(0, 2).includes(borrowed[2]),
                    all.every(p => p.ok && !p.canvas), await Promise.all(all.map(colour))];
          } finally { HTMLCanvasElement.prototype.toBlob = encode; }
        }""")
        self.assertEqual(results, [True, True, True, True, True, [[1280, False], [1280, True], [640, True]]])

    def test_the_last_job_loads_on_keyboard_focus_and_a_removed_picture_cannot_return(self):
        page = self.start()
        self.work()
        self.comes("finished")
        page.locator(".strip button img").first.wait_for()
        page.evaluate("""async () => {
          const { strip } = await import("/runs.js"), { page } = await import("/page.js");
          const data = page.state.recent[0];
          const jobs = window.testJobs = Array.from({length:40}, (_,i) => ({...data, run:String(i)}));
          const line = window.testStrip = strip(jobs);
          const frame = document.createElement("div");
          frame.style.cssText = "position:fixed;top:0;left:0;width:360px;z-index:2";
          frame.id = "many";
          document.body.append(frame); frame.append(line);
        }""")
        self.until(lambda: page.evaluate("testStrip.querySelector('img').naturalWidth > 0"), say="no newest picture")
        last = page.locator("#many button").last
        self.assertEqual(page.locator("#many button").count(), 40)
        self.assertIsNone(last.locator("img").get_attribute("src"))
        page.evaluate("""async () => {
          const { strip } = await import("/runs.js");
          window.expiredImage = testStrip.children[38].firstElementChild;
          testJobs[38] = { ...testJobs[38], photos: [] };
          strip(testJobs, testStrip);
        }""")
        last.focus()
        self.until(lambda: page.evaluate("document.activeElement.querySelector('img')?.naturalWidth > 0"),
                   say="the focused photo did not load")
        self.assertTrue(page.evaluate("!expiredImage.isConnected && !expiredImage.hasAttribute('src')"))
        self.assertEqual(page.locator("#many .no-picture").count(), 1)
        last.press("Enter")
        self.assertEqual(page.locator("dialog[open] .two img").count(), 4)
        self.assertEqual(page.locator("dialog[open] img").count(), len(self.look("recent")[0]["photos"]))
        page.keyboard.press("Escape")
        fallback = page.evaluate("""async () => {
          const { strip } = await import("/runs.js"), original = window.IntersectionObserver;
          try {
            window.IntersectionObserver = undefined;
            const other = strip(testJobs);
            return !!other.lastChild.firstChild.getAttribute("src");
          } finally { window.IntersectionObserver = original; }
        }""")
        self.assertTrue(fallback)

    def test_retired_jobs_release_their_buttons_and_only_current_jobs_can_open(self):
        page = self.open()
        page.locator(".screen.shift").wait_for()
        state = page.evaluate("""async () => {
          const { strip } = await import("/runs.js");
          const jobs = [], line = strip(jobs), retired = [];
          document.body.append(line);
          for (let i = 0; i < 120; i++) {
            jobs.unshift({ run: String(i), answer: "finished", started: new Date().toISOString(),
                           because: "Job " + i, photos: [] });
            if (jobs.length > 40) { jobs.pop(); retired.push(line.lastElementChild); }
            strip(jobs, line);
          }
          const state = { visible: line.children.length,
                          retained: retired.filter(el => el.onclick !== null).length };
          retired[0].click();
          state.stale = !!document.querySelector("dialog[open]");
          if (!state.stale) line.firstElementChild.click();
          return state;
        }""")
        self.assertEqual(state, {"visible": 40, "retained": 0, "stale": False})
        page.locator("dialog[open]", has_text="Job 119").wait_for()
        page.keyboard.press("Escape")

    def test_thumbnail_survives_correction_but_not_expiry(self):
        page = self.start()
        self.work()
        self.comes("finished")
        photo = page.locator(".strip button img").first
        photo.wait_for()
        page.evaluate("""() => { window.keptImage = document.querySelector(".strip button img");
                         keptImage.parentElement.focus(); }""")
        name = self.look("recent")[0]["run"]
        runs.edit(self.station, name, lambda row: row.update(answer="not finished", because="One cube is missing."))
        page.locator('.strip button[aria-label^="Not finished"]').wait_for()
        self.assertTrue(page.evaluate("keptImage.isConnected && document.activeElement === keptImage.parentElement"))
        runs.edit(self.station, name, lambda row: row.update(because="Two cubes are missing."))
        self.until(lambda: page.evaluate("async () => (await import('/page.js')).page.state.recent[0].because") == "Two cubes are missing.", say="the correction never arrived")
        page.locator(".strip button").first.click()
        page.locator("dialog", has_text="Two cubes are missing.").wait_for()
        page.keyboard.press("Escape")
        runs.edit(self.station, name, lambda row: row.update(v2_expired="expired"))
        page.locator(".strip button .no-picture").wait_for()
        self.assertFalse(page.evaluate("keptImage.isConnected"))

    def test_navigation_shows_the_screen_on_activation_and_keeps_history(self):
        page = self.open()
        page.locator(".screen.shift").wait_for()
        link = page.locator('nav a[href="#/setup"]')
        self.assertTrue(link.evaluate("""link => {
            for (const opts of [{ctrlKey:true}, {metaKey:true}, {shiftKey:true}, {altKey:true}, {button:1}]) {
                let native;
                link.addEventListener("click", e => { native = !e.defaultPrevented; e.preventDefault(); }, {once:true});
                link.dispatchEvent(new MouseEvent("click", {...opts, bubbles:true, cancelable:true}));
                if (!native || !link.isConnected) return false;
            }
            const cancelled = new MouseEvent("click", {bubbles:true, cancelable:true});
            cancelled.preventDefault();
            link.dispatchEvent(cancelled);
            return link.isConnected;
        }"""))
        page.evaluate("""() => {
            window.activated = false;
            document.addEventListener("click", () => {
                activated = !!document.querySelector(".screen.setup") &&
                    document.querySelector('nav [aria-current="page"]')?.hash === "#/setup";
            }, {once:true});
        }""")
        link.focus()
        page.keyboard.press("Enter")
        page.locator(".screen.setup").wait_for()
        self.assertTrue(page.evaluate("activated"))
        self.assertTrue(page.evaluate("document.activeElement.matches('main h1, main h2')"))
        page.go_back()
        page.locator(".screen.shift").wait_for()
        page.go_forward()
        page.locator(".screen.setup").wait_for()

    def test_navigating_releases_the_discarded_previews_only(self):
        page = self.start()
        self.assertTrue(page.evaluate("""() => {
          window.oldViews = [...document.querySelectorAll(".views video")];
          window.tracks = oldViews.map(video => video.srcObject.getVideoTracks()[0]);
          return tracks.length === 2;
        }"""))
        page.locator('nav a[href="#/setup"]').click()
        page.locator(".screen.setup").wait_for()
        page.wait_for_function("oldViews.every(v => v.isConnected && v.videoWidth && !v.paused)")
        page.evaluate("location.hash = '#/connect'")
        page.locator(".screen.connect").wait_for()
        self.assertTrue(page.evaluate("oldViews.every(v => !v.srcObject) && tracks.every(t => t.readyState === 'live')"))
        page.locator('nav a[href="#/shift"]').click()
        page.wait_for_function("""() => [...document.querySelectorAll(".views video")].filter(v =>
            v.videoWidth && !v.paused && tracks.includes(v.srcObject.getVideoTracks()[0])).length === 2""")

    def test_single_local_start_and_end(self):
        """Exercise the real tab and camera loop with a simulated office and controller."""
        state = {"start": 0, "active": False}
        history = []
        original = api.PIECES["fullshift"]

        def office(station):
            return dict(original(station), scheduled=True, monitoring=bool(state["start"]),
                        setupTest={"key": "1-1-0", "state": "ready", "text": "Unpaid setup test"})

        def control(station):
            return dict(allowed=bool(state["start"]), active=state["active"], cycles=0,
                        camera="above", crop=[0, 0, 1, 1], phase="ready", fingerprint="a" * 64,
                        local={"start": state["start"], "cycle": 0, "ready": True})

        def window(station, body):
            history.append(body["op"])
            state["start"] = 101 if body["op"] == "start" else 0
            return {"start": state["start"]}

        def command(station, body):
            history.append("robot")
            state["active"] = True
            return {"token": "local"}

        def withdraw(station, body):
            history.append("withdraw")
            state["active"] = False

        with mock.patch.dict(api.PIECES, {"fullshift": office, "execution": control}), mock.patch.dict(api.CALLS, {
            "shift.local": (window, True), "production.start": (command, True),
            "production.pulse": (lambda *_: {}, True), "production.stop": (withdraw, True),
        }):
            page = self.open()
            page.set_default_timeout(18000)
            self.tap("Start", exact=True)
            self.until(lambda: state["active"], say="no local robot request")
            self.assertEqual(page.get_by_role("button", name="Start unpaid test").count(), 0)
            self.tap("End early", exact=True)
            self.until(lambda: not state["start"], say="shift was not ended")
            self.assertEqual(history, ["start", "robot", "withdraw", "end"])

    def answers(self):
        return [one["answer"] for one in reversed(self.look("recent"))]

    def comes(self, *answers):
        self.until(lambda: self.answers() == list(answers), say=f"it should have been {answers}, and is {self.answers()}")

    def test_a_shift_nobody_touches(self):
        page = self.start()
        self.work()                                            # finished
        self.comes("finished")
        self.work("done")                                      # somebody walks past the finished one
        self.comes("finished", "not a job")
        self.work("start")                                     # and puts the cubes back for the next one
        self.comes("finished", "not a job", "not a job")
        self.work("one left")
        self.comes("finished", "not a job", "not a job", "not finished")
        self.work("start")
        self.work()
        self.until(lambda: self.answers()[-1:] == ["finished"] and self.answers().count("finished") == 2)
        self.until(lambda: page.locator(".fact.huge dd").inner_text() == "2")
        self.assertIn("Not finished", page.locator("main").inner_text())
        page.locator(".strip button").first.click()
        page.locator("dialog h2", has_text="Finished").wait_for()
        self.shot("12-one-job")
        self.assertEqual(page.locator("dialog button").count(), 1, "nobody at the site can change the answer")
        self.assertEqual([len(one.get("unwatched", [])) for one in self.fullshift.jobs.values()], [1] + [0] * (len(self.fullshift.jobs) - 1), "only what was before the shift")

    def signal_source(self):
        from station.timing import Program
        with self.station.edit() as facts:
            facts["name"] = "FS-0123456789AB"
            facts["equipment"] = dict(name="Test", id="HW-0123456789AB", driver="vendor",
                                      alignment="scene", views=["above", "side"])
        self.serve(self.station.home)
        self.station.memory.update(kit=self.station.facts["equipment"], shift_end=time.time()+300)
        source = Program(self.station.facts["name"], self.station.facts["equipment"]["id"], folder=self.station.home)
        page = self.start()
        page.get_by_text("Starting views captured.", exact=False).wait_for()

        return page, source

    def test_incoming_edges_request_photos_without_moving_the_observer_clock(self):
        page = self.start()
        result = page.evaluate("""async () => {
          const { watch } = await import('/watch.js');
          let sample, ticks = 0, starts = 0, finish = 0;
          const watching = watch({ roles: () => ["above"], timing: () => sample,
            onstart: () => starts++, onstill: () => finish++, ontick: () => ticks++ });
          try {
            const start = Date.now();
            const one = { id: "same", start };
            sample = { spans: [one], until: start+12000 };
            watching.receive(); watching.receive();
            const a = [starts, finish, ticks];
            sample = { ...sample, spans: [{...one, end: start+1}] };
            watching.receive(); watching.receive();
            const b = [starts, finish, ticks];
            watching.stop();
            watching.again();
            sample = { ...sample, spans: [{id: "new", start: start+2}] };
            watching.receive();
            return [a, b, [starts, finish, ticks]];
          } finally { watching.stop(); }
        }""")
        self.assertEqual(result, [[1, 0, 0], [1, 1, 0], [1, 1, 0]])

    def test_a_photo_delayed_until_the_next_tray_is_not_sent(self):
        page, source = self.signal_source()
        # Stall just the attempt's full-size end cameras while a reset arrives.
        page.evaluate("""async () => {
          const { eyes } = await import('/eyes.js'), { shift } = await import('/shift.js');
          const original = eyes.stills.bind(eyes);
          eyes.stills = async (roles, opts) => {
            if (shift.phase === 'working' && !opts.inspectOnly) {
              eyes.stills = original;
              await new Promise(done => window.resumePhoto = done);
            }
            return original(roles, opts);
          };
        }""")
        source.tick("running", "one", at=time.time(), simulated=False)
        self.reads("A job is going on", "h2")
        self.bench("bench.scene = 'done';")
        page.wait_for_timeout(400)
        source.tick("completed", "one", at=time.time(), simulated=False)
        self.until(lambda: page.evaluate("typeof window.resumePhoto === 'function'"), say="the last shot did not start")
        source.tick("ready", None, at=time.time(), simulated=False)
        self.bench("bench.scene = 'start';")
        self.until(lambda: page.evaluate("async () => !!(await import('/page.js')).page.state.timing?.ready"),
                   say="the tray reset never arrived")
        page.evaluate("window.resumePhoto()")
        self.comes("can't tell")
        job, = runs.work(self.station)
        self.assertCountEqual(job["unseen"], ["above", "side"])
        self.assertNotIn("after", [p["when"] for p in job["photos"]])
        self.assertNotIn("withheld", job)  # never even offered to the local server
        self.assertNotIn("after", [p["when"] for p in self.fullshift.jobs[1]["photos"]])
        self.assertEqual(self.look("today")["finished"], 0)
        page.get_by_text("Starting views captured.", exact=False).wait_for(timeout=7000)

    def test_missed_movement_keeps_the_job_uncounted(self):
        page, source = self.signal_source()
        # Both edges reach Station after the work. A finished tray alone
        # cannot prove what happened during a sampling gap.
        source.clock.sample((source.job, source.setup, "vendor", source.connection),
                            "running", "one", time.time())
        self.bench("bench.scene = 'done';")
        page.wait_for_timeout(160)
        source.tick("completed", "one", at=time.time(), simulated=False)
        self.until(lambda: bool(self.fullshift.jobs), say="the held job never reached the receiver")
        sent = self.fullshift.jobs[1]
        self.assertNotIn("during", [p["when"] for p in sent["photos"]])
        self.assertTrue(sent.get("unseen"))
        self.comes("can't tell")
        self.assertEqual(self.look("today")["finished"], 0)

    def test_a_ready_tray_replaces_the_finished_scene_before_a_short_job(self):
        from tests.browser.drive import tower
        page, source = self.signal_source()

        def signal(phase, key=None):
            at = time.time()
            source.tick(phase, key, at=at, simulated=False)
            return at

        signal("running", "first")
        self.reads("A job is going on", "h2")
        self.bench("bench.scene = 'done';")
        page.wait_for_timeout(350)
        signal("completed", "first")
        self.until(lambda: len(runs.work(self.station)) == 1)
        self.reads("Waiting for the next job", "h2")
        # The immediate picture after the last finish can still show a full tower.
        page.wait_for_timeout(300)
        self.bench("bench.scene = 'start';")
        ready = signal("ready")
        self.until(lambda: page.evaluate("import('/page.js').then(m => !!m.page.state.timing?.ready)"))
        page.wait_for_timeout(650)
        signal("running", "second")
        self.reads("A job is going on", "h2")
        self.bench("bench.scene = 'one left';")
        page.wait_for_timeout(400)
        signal("completed", "second")
        self.until(lambda: len(runs.work(self.station)) == 2)
        one, two = runs.work(self.station)
        for job, when, finished in ((one, "after", True), (two, "before", False)):
            shot = next(s for s in job["photos"] if s["camera"] == "side" and s["when"] == when)
            photo = self.station.home / "runs" / job["run"] / shot["file"]
            self.assertEqual(tower(photo.read_bytes()) == 6, finished)
            if not finished:
                self.assertGreaterEqual(runs.moment(shot["at"]), ready - .001)
                self.assertLessEqual(runs.moment(shot["at"]), runs.moment(two["started"]))
        during = [runs.moment(s["at"]) for s in two["photos"] if s["when"] == "during"]
        self.assertTrue(during)
        self.assertTrue(all(runs.moment(two["started"]) <= t <= runs.moment(two["ended"]) for t in during))

    def test_motion_during_the_ready_photo_retries_only_before_the_next_job(self):
        # The last fixed camera can see a tray change a frame later than the first.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { roles, grey, still, stills } = eyes;
          let clock, now, frame, release;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => now + 100000;
            eyes.grey = () => frame;
            eyes.roles = () => ["above", "side"];
            eyes.still = async () => ({ ok: false });
            const flush = () => new Promise(resolve => setTimeout(resolve));
            async function run(motion, start, lost = false) {
              now = 0;
              const shots = [], starts = [], ready = 100250;
              let sample = { until: ready + 12000, spans: [] };
              eyes.stills = async keys => {
                const asked = Date.now();
                shots.push(asked);
                if (shots.length === 1) await new Promise(done => { release = done; });
                return keys.map(camera => ({ ok: true, camera, at: [asked, Date.now()] }));
              };
              const observer = watch({ roles: eyes.roles, timing: () => sample,
                onstart: before => starts.push(before.map(p => p.at)) });
              const tick = (at, value) => {
                now = at; frame = [value, 0, 0, 0]; clock.onmessage();
              };
              tick(0, 0);
              sample.ready = ready;
              tick(250, 0); tick(500, motion);
              release(); await flush();
              if (lost) sample = null;
              tick(750, motion); await flush();
              tick(1000, motion); await flush();
              sample = { until: 113000, spans: [{ id: "second", ready, start }] };
              now = 1100; observer.receive(); observer.stop();
              return {shots, starts};
            }
            return [await run(0, 101100), await run(255, 101100), await run(255, 100700), await run(255, 101100, true)];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { roles, grey, still, stills });
          }
        }""")
        self.assertEqual(result[0], dict(shots=[100250], starts=[[[100250, 100500]] * 2]))
        self.assertEqual(result[1], dict(shots=[100250, 100750], starts=[[[100750, 100750]] * 2]))
        self.assertEqual(result[2], dict(shots=[100250, 100750], starts=[[]]))
        self.assertEqual(result[3], dict(shots=[100250], starts=[[]]))

    def test_a_staggered_tray_is_refreshed_before_the_next_signal(self):
        # The side camera is a frame behind. The first photo finishes before
        # this is visible on the motion sample. No further idle heartbeat.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { roles, grey, still, stills } = eyes;
          let clock, now, frame;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => now + 100000;
            eyes.roles = () => ["above", "side"];
            eyes.grey = role => [frame[role], 0, 0, 0];
            eyes.still = async () => ({ ok: false });
            eyes.stills = async keys => keys.map(camera => ({
              ok: true, camera, tag: frame[camera], at: [Date.now(), Date.now() + 25]
            }));
            async function run(start, stagger) {
              now = 0;
              const batched = stagger === "batched", ready = batched ? 100970 : 100200;
              const starts = [], available = [], resets = [];
              let sample = { until: 112200, spans: [], stream: "one" };
              const observer = watch({ roles: eyes.roles, timing: () => sample,
                onreset: () => resets.push(now),
                ontick: ({before}) => available.push(before.length),
                onstart: before => starts.push(before.map(p => [p.at[0], p.tag])) });
              const tick = async (at, above, side = above) => {
                now = at; frame = {above, side}; clock.onmessage();
                await new Promise(resolve => setTimeout(resolve));
              };
              await tick(0, 0);
              if (batched) {
                // The status with ready and start arrives together. The
                // previous status has no ready timestamp or idle heartbeat.
                await tick(1000, 0);
                await tick(1250, 255, 0);
                await tick(1500, 0, 255);
              } else {
                sample.ready = sample.seen = ready;
                now = 215; observer.receive();
                const slow = stagger === "slow", twice = stagger === "twice";
                await tick(250, twice ? 0 : 255, stagger === true || slow || twice ? 0 : 255);
                await tick(500, 255, slow ? 0 : 255);
                const final = stagger === "late" || twice ? 0 : 255;
                await tick(750, final);
                await tick(1000, final);
              }
              sample = start ? { until: 113000, spans: [{ id: "next", ready, start }] } : null;
              now = batched ? 1600 : 1100; observer.receive();
              if (!start) await tick(1250, 255);
              observer.stop();
              return { starts, available, resets };
            }
            return [await run(100980, true), await run(100600, true), await run(100440, false),
                    await run(100980, false), await run(null, true), await run(100690, "late"),
                    await run(100440, true), await run(100690, "slow"), await run(100690, "twice"),
                    await run(101300, "batched")];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { roles, grey, still, stills });
          }
        }""")
        self.assertEqual(result[0]["starts"], [[[100750, 255]] * 2])
        self.assertEqual(result[0]["available"], [0, 0, 0, 0, 2])
        self.assertEqual(result[0]["resets"], [215])  # before the next camera tick
        self.assertEqual(result[1]["starts"], [[]])  # started before a whole new picture
        self.assertEqual(result[2]["starts"], [[[100250, 255]] * 2])
        self.assertEqual(result[3]["starts"], [[[100250, 255]] * 2])
        self.assertEqual(result[4]["starts"], [[]])  # no new photo can backfill a silent job
        self.assertEqual(result[5]["starts"], [[[100250, 255]] * 2])  # queued start before later motion
        self.assertEqual(result[6]["starts"], [[]])  # only one camera had caught up
        self.assertEqual(result[7]["starts"], [[]])  # a quiet look between the two changes
        self.assertEqual(result[8]["starts"], [[]])  # first change before start, second after it
        self.assertEqual(result[9]["starts"], [[]])  # ready and start delivered together

    def test_a_ready_signal_can_reach_the_observer_before_either_new_picture(self):
        # The 250 ms detector and the two cameras do not share a clock.
        # A tray can finish arriving between a motion sample and the still.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { roles, grey, still, stills } = eyes;
          let clock, now, frame;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => 100000 + now;
            eyes.roles = () => ["above", "side"];
            eyes.grey = role => [frame[role], 0, 0, 0];
            eyes.still = async () => ({ ok: false });
            async function run(mode) {
              now = 0;
              const starts = [], first = {id: "one", start: 100300, end: 100500}, ready = 100800;
              let sample = {stream: "s", spans: [], until: 112000};
              eyes.stills = async (keys, options) => keys.map(camera => {
                if (mode === "caught" && now === 810 && camera === "side") frame.side = 255;
                options.onFrame?.(camera);
                return {ok: true, camera, tag: frame[camera], at: [Date.now(), Date.now()+25]};
              });
              const watcher = watch({roles: eyes.roles, timing: () => sample,
                onstart: before => starts.push(before.map(v => [v.at[0], v.tag])),
                onstill: async () => watcher.again(await watcher.after())});
              async function tick(t, above = 0, side = above) {
                now = t; frame = {above, side}; clock.onmessage();
                await new Promise(done => setTimeout(done));
              }
              await tick(0); await tick(250);
              sample.spans = [first];
              await tick(500); await tick(750);
              sample.ready = sample.seen = ready;
              await tick(810, mode === "caught" ? 255 : 0, 0);
              let start = 100950;
              if (mode === "caught") {
                await tick(1060, 255); await tick(1310, 0);
                start = 101100;
              } else if (mode === "same") {
                for (const t of [1060, 1310, 1560, 1810, 2060]) await tick(t);
                start = 102200;
              }
              sample = {stream: "s", spans: [first, {id: "two", ready, start}], until: 113000};
              now = Math.max(now, start - 100000) + 10;
              watcher.receive(); watcher.stop();
              return starts;
            }
            return [await run("old"), await run("caught"), await run("same")];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { roles, grey, still, stills });
          }
        }""")
        self.assertEqual(result[0], [[], []])
        self.assertEqual(result[1], [[], [[100810, 255]] * 2])
        self.assertEqual(result[2], [[], [[101810, 0]] * 2])

    def test_a_confirmed_tray_change_is_not_work_after_disconnect(self):
        # The ready photo can finish while one camera still sees the old
        # tray. Only a later idle confirmation covers that movement.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { roles, grey, stills } = eyes;
          let clock, now, frame;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => now + 100000;
            eyes.roles = () => ["above", "side"];
            eyes.grey = role => [frame[role], 0, 0, 0];
            eyes.stills = async keys => keys.map(camera => ({
              ok: true, camera, at: [Date.now(), Date.now() + 25]
            }));
            async function run(seen, stagger, next) {
              now = 0;
              let sample = { until: 112200, seen: 100200, spans: [], stream: "one" };
              const starts = [];
              const observer = watch({ roles: eyes.roles, timing: () => sample,
                onstart: before => starts.push(before.map(p => p.at[0])) });
              const tick = async (at, above, side = above) => {
                now = at; frame = {above, side}; clock.onmessage();
                await new Promise(resolve => setTimeout(resolve));
              };
              await tick(0, 0);
              sample.ready = 100200;
              await tick(250, 0);
              await tick(500, 255, stagger ? 0 : 255);
              await tick(750, 255);
              sample = {...sample, seen, until: seen + 12000};
              if (next === "batch") {
                sample.spans = [{ id: "next", ready: 100200, start: 100440, end: 100840 }];
                sample.ready = 100860;
                now = 1000; observer.receive(); observer.stop();
                return starts;
              }
              if (next === "different") sample.stream = "other";
              if (next === "received") { now = 990; observer.receive(); sample = null; }
              await tick(1000, 255);
              sample = null;
              await tick(1250, next === true ? 0 : 255);
              await tick(1500, 255);
              await tick(1750, 255);
              observer.stop();
              return starts;
            }
            return [await run(100950, false), await run(100950, true),
                    await run(100350, true), await run(100950, true, true),
                    await run(100950, true, "batch"), await run(100950, true, "different"),
                    await run(100950, true, "received")];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { roles, grey, stills });
          }
        }""")
        self.assertEqual(result, [[], [], [[100250, 100250]], [[101000, 101000]],
                                  [[100250, 100250]], [[100250, 100250]], []])

    def test_a_silent_program_keeps_the_last_whole_tray_before_movement(self):
        # A ready picture can land between the two ticks that confirm
        # motion. Keep the possible job, never pass that off as its start.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { roles, grey, stills } = eyes;
          let clock, now, frame;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => now + 100000;
            eyes.roles = () => ["above", "side"];
            eyes.grey = () => frame;
            eyes.stills = async keys => keys.map(camera => ({
              ok: true, camera, at: [Date.now(), Date.now() + (camera === "above" ? 55 : 25)]
            }));
            async function run(change, live) {
              now = 0;
              let sample = { until: 112000, spans: [] };
              const seen = [];
              const observer = watch({ roles: eyes.roles, timing: () => sample,
                onstart: (before, pending) => seen.push([pending?.at ?? null, before.map(p => p.at[1])]) });
              const tick = async (at, value) => {
                now = at; frame = [value, 0, 0, 0]; clock.onmessage();
                await new Promise(resolve => setTimeout(resolve));
              };
              await tick(0, 0);
              sample.ready = 100200;
              await tick(250, 0);
              if (change === "batch") {
                // The latest ready belongs after this job. Its own ready is earlier.
                sample.spans = [{ id: "one", ready: sample.ready, start: 100450, end: 100750 }];
                sample.ready = 100810;
                now = 850; observer.receive(); observer.stop();
                return seen;
              }
              if (change === "late" || change === "drop") sample.ready = 100490;
              await tick(500, 255);
              if (change === "new") sample.ready = 100650;
              if (change === "drop") sample = null;
              await tick(765, 0);
              sample = live ? { ...sample, until: 113000 } : null;
              await tick(1020, 0);
              await tick(1275, 0);
              observer.stop();
              return seen;
            }
            return [await run("same"), await run("late"), await run("new"), await run("late", true), await run("drop"), await run("batch")];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { roles, grey, stills });
          }
        }""")
        self.assertEqual(result, [[[100500, [100305, 100275]]], [[100500, []]], [[100500, []]],
                                  [], [[None, []]], [[None, [100305, 100275]]]])

    def test_recovery_on_either_side_of_the_camera_pause(self):
        # A brief unreadable signal may rejoin this job. After a camera
        # finish the same signal must never open or count a second job.
        result = self.open(new=True, allowed=False).evaluate("""async () => {
          const { watch } = await import("/watch.js"), { eyes } = await import("/eyes.js");
          const Worker = window.Worker, date = Date.now, { grey, still } = eyes;
          let clock, now, frame;
          try {
            window.Worker = class { constructor() { clock = this; } terminate() {} };
            Object.defineProperty(performance, "now", { value: () => now, configurable: true });
            Date.now = () => now + 100000;
            eyes.grey = () => frame;
            eyes.still = async () => ({ ok: false });
            function run(delay) {
              now = 0;
              const seen = [], edge = { id: "same", start: 100500 };
              let sample;
              const observer = watch({
                roles: () => ["above"], timing: () => sample, still: 4,
                onstart() { seen.push("start"); },
                ondelay({ms}) { seen.push(ms); },
                onlost() { seen.push("lost"); },
                onstill() { seen.push(observer.signal ? "robot" : "camera"); observer.again(); },
              });
              const tick = (at, pixel) => {
                now = at; frame = [pixel, 0, 0, 0]; clock.onmessage();
              };
              tick(0, 0); tick(250, 0);
              sample = { until: 112500, spans: [edge] };
              tick(500, 128); tick(750, 255);
              sample = null;
              tick(750 + delay, 255);
              sample = { until: 112500, spans: [edge] };
              observer.receive();
              now += 250;
              sample = { until: 112500, spans: [{ ...edge, end: Date.now() }] };
              observer.receive(); tick(now + 250, 255);
              observer.stop();
              return seen;
            }
            return [run(3900), run(4390)];
          } finally {
            window.Worker = Worker; Date.now = date; delete performance.now;
            Object.assign(eyes, { grey, still });
          }
        }""")
        self.assertEqual(result, [["start", 3900, "robot"], ["start", 4390, "camera"]])

    def test_missing_update_in_the_window_cannot_count_the_next_tray(self):
        from station.timing import Program
        with self.station.edit() as facts:
            facts["name"] = "FS-0123456789AB"
            facts["equipment"] = dict(name="Test", id="HW-0123456789AB", driver="vendor",
                                      alignment="scene", views=["above", "side"])
        # Only the page misses the feed. The station still has the local program's clock.
        missing = mock.patch.dict(api.PIECES, timing=lambda station: None)
        missing.start()
        self.addCleanup(missing.stop)
        self.serve(self.station.home)
        self.station.memory.update(kit=self.station.facts["equipment"], shift_end=time.time()+300)
        source = Program(self.station.facts["name"], self.station.facts["equipment"]["id"], folder=self.station.home)
        page = self.start()
        page.get_by_text("Starting views captured.", exact=False).wait_for()
        source.tick("running", "first", at=time.time(), simulated=False)
        self.work("one left")
        self.reads("A job is going on", "h2")
        source.tick("completed", "first", at=time.time(), simulated=False)
        page.wait_for_timeout(500)
        source.tick("ready", None, at=time.time(), simulated=False)
        # The next tray looks successful. The camera pause is still in progress.
        self.bench("bench.scene = 'done';")
        def received():
            source.tick("ready", None, at=time.time(), simulated=False)
            return self.look("recent")
        self.until(lambda: received() and self.look("recent")[0]["answer"] != "waiting")
        self.assertEqual([row["answer"] for row in self.look("recent")], ["can't tell"])
        saved, = runs.work(self.station)
        self.assertEqual(saved["timing"], {"source": "camera"})
        self.assertEqual({p["camera"] for p in saved["withheld"] if p["when"] == "after"}, {"above", "side"})
        self.assertFalse(any(p["when"] == "after" for p in saved["photos"]))

    def test_robot_timing_pauses_close_jobs_and_camera_fallback(self):
        # Use the real page, local receiver, signal writer and drawn work cameras.
        from station.timing import Program
        with self.station.edit() as facts:
            facts["name"] = "FS-0123456789AB"
            facts["equipment"] = dict(name="Test", id="HW-0123456789AB", driver="vendor",
                                      alignment="scene", views=["above", "side"])
        self.serve(self.station.home)
        self.station.memory.update(kit=self.station.facts["equipment"], shift_end=time.time()+300)
        source = Program(self.station.facts["name"], self.station.facts["equipment"]["id"], folder=self.station.home)
        page = self.start()
        page.get_by_text("Starting views captured.", exact=False).wait_for()
        page.get_by_text("Job timing · Camera movement").wait_for()
        self.shot("timing-camera")
        def signal(phase, key):
            source.tick(phase, key, at=time.time(), simulated=False)
        signal("running", "one")
        page.get_by_text("Job timing · Robot signals").wait_for()
        self.reads("A job is going on", "h2")
        self.work("one left")
        # The status becomes unreadable, then recovers with the original
        # start still present. Re-attach that pair before a long pause.
        files.write_json(source.path, {}, private=True)
        page.get_by_text("Job timing · Camera movement").wait_for()
        signal("running", "one")
        page.get_by_text("Job timing · Robot signals").wait_for()
        page.wait_for_timeout(5250)  # longer than a camera-only job end
        self.assertEqual(self.look("recent"), [])
        self.shot("timing-robot")
        self.bench("bench.scene = 'done';")
        page.wait_for_timeout(400)
        signal("completed", "one")
        self.reads("Waiting for the next job", "h2")
        self.bench("bench.scene = 'start';")
        page.wait_for_timeout(500)
        signal("running", "two")
        self.reads("A job is going on", "h2")
        page.wait_for_timeout(600)
        signal("completed", "two")
        self.until(lambda: len(self.look("recent")) == 2)
        self.assertEqual([one["timing"] for one in self.look("recent")], ["robot", "robot"])
        self.assertEqual(len(runs.work(self.station)), 2)
        first, second = runs.work(self.station)
        self.assertLess(runs.moment(first["ended"]), runs.moment(second["started"]))
        last = {p["camera"]: p for p in first["photos"] if p["when"] == "after"}
        before = {p["camera"]: p for p in second["photos"] if p["when"] == "before"}
        for role, previous in last.items():
            if role not in before:
                self.assertIn(role, second.get("unseen", []))
                continue
            self.assertGreater(runs.moment(before[role]["at"]), runs.moment(previous["at"]))
            self.assertLessEqual(runs.moment(before[role]["at"]), runs.moment(second["started"]))
        signal("running", "three")
        self.reads("A job is going on", "h2")
        self.work("one left")
        source.disconnect()
        page.get_by_text("Job timing · Camera movement").wait_for()
        self.until(lambda: len(self.look("recent")) == 3)
        self.assertEqual(self.look("recent")[0]["timing"], "camera")
        self.assertEqual(len(runs.work(self.station)), 3)
        # Signals come back. A subsequent silent failure (no disconnect)
        # must not swallow a short camera job during the heartbeat timeout.
        signal("running", "four")
        self.reads("A job is going on", "h2")
        self.work("done")
        signal("completed", "four")
        self.until(lambda: len(runs.work(self.station)) == 4)
        self.assertEqual(self.look("recent")[0]["timing"], "robot")
        signal("ready", None)
        self.work("start")
        stopped = time.time()
        page.get_by_text("Job timing · Camera movement").wait_for()
        self.until(lambda: len(runs.work(self.station)) == 5)
        last = runs.work(self.station)[-1]
        self.assertEqual(last["timing"]["source"], "camera")
        self.assertLess(runs.moment(last["started"]), stopped)
        self.assertTrue(any(photo["when"] == "during" for photo in last["photos"]))

    def test_a_short_stop_does_not_end_the_job(self):
        self.start()
        self.work("one left")
        self.page.wait_for_timeout(1500)                       # less than the four seconds that end a job
        self.bench("bench.moving = true;")
        self.page.wait_for_timeout(1500)
        self.bench("bench.moving = false; bench.scene = 'done';")
        self.comes("finished")

    def test_a_camera_that_moved(self):
        page = self.start()
        self.bench("bench.shift['dev-a'] = [9, -6];")          # a nudge: everything is still in the picture
        self.comes("not a job")
        self.assertNotIn("unseen", self.fullshift.jobs[1])
        self.bench("bench.shift['dev-a'] = [520, 0];")         # turned away: half of the table is outside
        self.comes("not a job", "can't tell")
        self.assertEqual(self.fullshift.jobs[2]["unseen"], ["above"])
        page.get_by_role("alert").filter(has_text="does not show the whole job any more").wait_for()
        self.shot("13-moved")
        self.bench("bench.shift['dev-a'] = [0, 0];")           # put back: nobody has to press anything
        self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says that the camera moved")
        self.until(lambda: 3 in self.fullshift.jobs)
        self.assertNotIn("unseen", self.fullshift.jobs[3])

    def test_a_camera_that_is_covered_or_dark(self):
        page = self.start()
        for how in ("covered", "dark"):
            self.bench(f"bench.{how}.add('dev-a');")
            page.get_by_role("alert").filter(has_text={"covered": "is covered", "dark": "sees only black"}[how]).wait_for()
            self.until(lambda: self.fullshift.jobs and self.fullshift.jobs[max(self.fullshift.jobs)].get("unseen") == ["above"], say="the job went as if nothing was wrong")
            self.bench(f"bench.{how}.delete('dev-a');")
            self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says so")

    def test_a_camera_is_pulled_out_and_comes_back(self):
        page = self.start()
        self.bench("bench.moving = true;")
        page.wait_for_timeout(1500)
        self.bench("bench.unplug('dev-b');")
        page.get_by_role("button", name="Get it back").wait_for()
        self.bench("bench.moving = false; bench.scene = 'done';")
        self.comes("can't tell")
        self.assertNotIn("side", [one["camera"] for one in self.fullshift.jobs[1]["photos"] if one["when"] == "after"])
        self.bench("bench.plug('dev-b');")
        self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says that the camera is gone")
        self.assertNotIn("dev-f", self.bench("return bench.opened;"), "a personal camera is never a stand-in")

    def test_a_camera_that_is_stuck(self):
        page = self.start()
        self.bench("bench.frozen.add('dev-b');")
        page.get_by_role("alert").filter(has_text="is stuck on one picture").wait_for()
        # A startup stall in the other stream can trigger the same alert.
        self.until(lambda: page.evaluate("""async () => {
          const { eyes } = await import('/eyes.js');
          return eyes.ready('above') && eyes.get('side')?.state === 'frozen';
        }"""), say="the side camera alone should be stuck")
        self.work()
        self.comes("can't tell")
        self.assertEqual(self.fullshift.jobs[1]["unseen"], ["side"], "the page said that these jobs are not counted")

    def test_new_photos_are_only_taken_after_a_question(self):
        page = self.start()
        self.bench("bench.shift['dev-a'] = [520, 0];")
        page.get_by_role("alert").filter(has_text="does not show the whole job any more").wait_for()
        self.tap("Take the photos again")
        self.reads("The example photos", "dialog h2")
        self.assertIn("Nothing is watched until the new ones are done", page.locator("dialog").inner_text())
        self.shot("15-again")
        page.locator("dialog").get_by_role("button", name="Close").click()
        page.locator("dialog").wait_for(state="detached")
        self.assertEqual(self.look("step"), "watch")
        self.tap("Take the photos again")
        self.tap("Take them again")
        self.reads("Do the job once")

    def test_an_example_photo_that_is_gone_costs_no_job(self):
        run = runs.example(self.station, "practice", self.station.facts)["run"]
        (self.station.home / "runs" / run / "after-side.jpg").unlink()
        self.start()
        self.work()
        self.comes("finished")
        self.assertTrue(self.troubles)                                                                    # it is said in the log
        self.troubles.clear()

    def test_the_disk_is_full(self):
        page = self.start()
        with mock.patch.object(files, "write_bytes", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            self.work()
            alert = page.get_by_role("alert").filter(has_text="The last job could not be saved")
            alert.wait_for()
            self.assertIn("disk is full", alert.inner_text())
            self.shot("16-full")
            page.reload()
            self.reads("Nobody is watching", "h2")
            page.get_by_text("disk is full").wait_for()
        self.reads("Waiting for the next job", "h2")
        page.wait_for_timeout(2500)
        self.work("start")
        self.comes("not a job")
        self.assertEqual(page.get_by_role("alert").count(), 0)
        times = self.fullshift.jobs[1]["unwatched"]
        self.assertEqual(len(times), 2)
        self.assertGreater(runs.moment(times[1]["to"]) - runs.moment(times[1]["from"]), 3, "the job that was lost is in it")

    def test_a_photo_that_could_not_be_saved(self):
        page, save = self.start(), runs.write_bytes

        def once(path, data):
            if "after-" in str(path):
                raise OSError(errno.EIO, "Input/output error")
            save(path, data)
        with mock.patch.object(runs, "write_bytes", once):
            self.work()
            page.get_by_role("alert").filter(has_text="The last job could not be saved").wait_for()
        self.troubles.clear()                                                                             # the browser notes the answer 500
        self.assertEqual([one for one in runs.everything(self.station) if one["kind"] == "work"], [], "its photos go away again")
        self.work("start")
        self.comes("not a job")
        self.until(lambda: page.get_by_role("alert").count() == 0, say="the next one was saved, and it still says so")
        self.assertEqual(len(self.fullshift.jobs[1]["unwatched"]), 2)

    def test_a_short_sampling_delay_is_visible_and_logged(self):
        page = self.start()
        page.evaluate("() => { const until = performance.now()+690; while (performance.now() < until) {} }")
        page.get_by_text("Camera sampling was delayed", exact=False).first.wait_for()
        self.until(lambda: any(row.get("longest_ms", 0) >= 650 for row in self.station.history()), seconds=20)
        self.assertEqual(self.look("recent"), [])

    def test_the_computer_sleeps_in_the_middle_of_a_job(self):
        self.start()
        self.bench("bench.moving = true;")
        self.reads("A job is going on", "h2")
        began = [one["started"] for one in runs.everything(self.station) if one["state"] == "running"]
        self.until(lambda: began or began.extend(one["started"] for one in runs.everything(self.station) if one["state"] == "running"))
        self.page.wait_for_timeout(1500)
        with self.page.expect_request("**/api/run.drop") as dropped:
            self.sleep()
            self.bench("bench.moving = false; bench.scene = 'done';")
        self.until(lambda: not [one for one in runs.everything(self.station) if one["started"] == began[0] and one["kind"] == "work"], say="a job with a hole in it was kept")
        self.page.wait_for_timeout(6000)
        self.work("start")
        self.until(lambda: self.fullshift.jobs, say="the next one was not sent")
        # The browser can see the movement a second before Station saves the run.
        # The gap must cover the earlier of the two starts, even across a second boundary.
        browser_start = runs.moment(dropped.value.post_data_json["began"])
        self.assertGreater(browser_start, 0)
        expected = runs.stamp(min(browser_start, runs.moment(began[0])))
        self.assertIn(expected, [one["from"] for one in self.fullshift.jobs[1]["unwatched"]])

    def test_no_internet(self):
        page = self.start()
        self.fullshift.away = True
        self.work()
        page.get_by_text("Fullshift has not answered since").wait_for()
        self.until(lambda: "1 job waits here" in page.locator("main").inner_text())
        self.shot("14-no-internet")
        self.fullshift.away = False
        self.comes("finished")
        self.until(lambda: "has not answered" not in page.locator("main").inner_text())

    def test_a_second_window_goes_on_when_the_first_one_closes(self):
        first = self.start()
        second = self.open()
        self.reads("Another window is watching", "h2")
        first.evaluate("bench.moving = true")
        first.wait_for_timeout(2000)
        cut = [one["started"] for one in runs.everything(self.station) if one["state"] == "running"]
        first.context.close()
        self.reads("Waiting for the next job", "h2")
        second.wait_for_timeout(2500)
        self.work()
        self.comes("finished")
        self.assertEqual([one["from"] for one in self.fullshift.jobs[1]["unwatched"]][1:], cut, "the job nobody saw the end of leaves a gap")

    def test_the_disk_is_almost_full(self):
        """It is said while jobs are still saved, and it goes away by itself."""
        page, usage = self.start(), namedtuple("usage", "total used free")
        with mock.patch.object(server.shutil, "disk_usage", lambda path: usage(10**12, 10**12, 60_000_000)):
            page.get_by_role("alert").filter(has_text="The disk is almost full").wait_for()
            self.shot("17-almost-full")
            self.work()
            self.comes("finished")
        self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says that the disk is almost full")

    def test_a_camera_that_is_stuck_starts_afresh(self):
        page = self.start()
        self.bench("bench.frozen.add('dev-b');")
        page.get_by_role("alert").filter(has_text="is stuck on one picture").wait_for()
        self.bench("bench.frozen.delete('dev-b'); bench.opened.length = 0;")
        self.tap("Get it back")
        self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says so")
        self.assertEqual(self.bench("return ['dev-a', 'dev-b'].map(bench.live).join() + ' ' + bench.opened.join();"), "1,1 dev-b")
        self.assertEqual(page.evaluate("[...document.querySelectorAll('.views video')].map(one => one.srcObject.getVideoTracks()[0].readyState).join()"), "live,live", "the page still shows the old picture")


class OneCamera(Browser):
    """With no second camera, a job that this one cannot see is seen by nobody. Then that time is told, so a quiet hour is never made up."""

    def nobody(self, how, says):
        self.prepared(cameras=[("main", "dev-a")])
        with mock.patch.object(runs, "LOST", 12):                                                       # instead of 40 seconds. The page tells every 10 that it sees the work
            page = self.open()
            self.reads("Waiting for the next job", "h2")
            page.wait_for_timeout(2500)
            self.bench(f"bench.{how}.add('dev-a');")
            alert = page.get_by_role("alert").filter(has_text=says)
            alert.wait_for()
            self.until(lambda: time.time() - runs.watched_until(self.station) > 14, seconds=30, say="it goes on telling that it sees the work")
            alert.filter(has_text="nobody sees the jobs").wait_for()
            self.reads("Nobody is watching", "h2")
            blind, had = runs.watched_until(self.station), len(self.fullshift.jobs)                      # putting something in front of a camera is a movement too
            self.work()
            page.wait_for_timeout(6000)
            self.assertEqual(len(self.fullshift.jobs), had, "it did see one")
            back = time.time()
            self.bench(f"bench.{how}.delete('dev-a');")
            self.until(lambda: page.get_by_role("alert").count() == 0, say="it still says so")
            page.wait_for_timeout(3000)
            self.work("start")
            self.until(lambda: len(self.fullshift.jobs) > had, say="the next job was not seen")
        self.told(blind, back)

    def told(self, began, ended):
        times = [(when(one["from"]).timestamp(), when(one["to"]).timestamp()) for job in self.fullshift.jobs.values() for one in job.get("unwatched", [])]
        self.assertTrue([one for one in times if one[0] <= began + 1 and one[1] >= ended - 1], (began, ended, times))

    def test_it_is_stuck(self):
        self.nobody("frozen", "is stuck on one picture")

    def test_it_sees_only_black(self):
        self.nobody("dark", "sees only black")

    def test_something_is_in_front_of_it(self):
        self.nobody("covered", "is covered")

    def test_it_was_turned_right_away(self):
        self.nobody("away", "shows something else")

    def asked(self):
        """The page with one camera. What a look finds comes from `bench.finds` here and not from the pictures, and its clock only goes on when the test says so."""
        self.prepared(cameras=[("main", "dev-a")])
        real = server.Handler.send

        def send(answer, code, body=b"", *more):
            if "/sight.js" in answer.path:
                body = body.replace(b"export function hides(", b"export const hides = () => (bench.finds || []).shift() || '';\nfunction unused(")
            return real(answer, code, body, *more)
        with mock.patch.object(server.Handler, "send", send):
            page = Shift.start(self)
        page.evaluate("""import('/eyes.js').then(({ eyes }) => { let now = Date.now(); const real = eyes.stills; Date.now = () => now; bench.later = ms => { now += ms; };
            eyes.stills = async (...all) => { const none = bench.none, got = await real.apply(eyes, all); await new Promise(done => setTimeout(done, bench.slow || 0)); return none ? [] : got; }; })""")
        return page

    def looks(self, *finds):
        """What the page says after each look. While something is wrong or in doubt, the next one comes soon."""
        said = []
        for find in finds:
            self.bench(f"bench.finds = ['{find}']; bench.later({5000 if said else 21000});")
            self.until(lambda: not self.bench("return bench.finds.length;"), seconds=20, say=f"it did not look again after {said}")
            said.append(self.page.evaluate("import('/shift.js').then(({ shift }) => shift.hidden.main || '')"))
        return said

    def test_a_view_it_does_not_know(self):
        """That can also be somebody who stands in front of it. So the page says it at the third look in a row, and until then what it said before."""
        page = self.asked()
        self.assertEqual(self.looks("unsure", "unsure", ""), ["", "", ""])
        self.assertEqual(self.looks("unsure", "unsure", ""), ["", "", ""], "these are not three in a row")
        self.assertEqual(self.looks("outside", "unsure", "unsure", "unsure", ""), ["outside", "outside", "outside", "other", ""])
        self.looks("unsure", "unsure")
        self.bench("bench.none = true; bench.later(5000);")                                              # no photo comes
        page.wait_for_timeout(1000)
        self.bench("bench.none = false;")
        self.assertEqual(self.looks("unsure"), ["other"], "a look without a photo is none")

    def test_somebody_stands_in_front_of_it_when_a_job_ends(self):
        """The photos of its end are one look, and not two."""
        page = self.asked()
        self.looks("unsure")
        self.bench("bench.finds = ['unsure', 'unsure'];")
        self.work()
        self.bench("bench.later(5000);")
        self.until(lambda: self.fullshift.jobs, say="the job was not seen")
        page.wait_for_timeout(1000)
        self.assertEqual(self.bench("return bench.finds;"), ["unsure"])

    def test_somebody_stood_in_front_of_it_and_walks_off(self):
        """That happens just while the third look is taken. Now no camera sees this movement end, so the page has to look again before it does."""
        self.asked()
        self.looks("unsure", "unsure")
        self.bench("bench.slow = 2000; bench.finds = ['unsure']; bench.moving = true; bench.later(5000);")
        self.reads("Nobody is watching", "h2")
        self.bench("bench.moving = false; bench.later(5000);")
        self.reads("Waiting for the next job", "h2")

    def test_it_is_back_soon(self):
        """Stuck, and then pulled out, each time for less than the 40 seconds. A whole job fits into that, and here nothing shows afterwards that there was one."""
        self.prepared(cameras=[("main", "dev-a")])
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        self.bench("bench.unplug('dev-b');")                                                            # the only other one with this name, or it would take its place
        page.wait_for_timeout(2500)
        blind = []
        for gone, back in (("bench.frozen.add('dev-a');", "bench.frozen.delete('dev-a');"), ("bench.unplug('dev-a');", "bench.plug('dev-a');")):
            self.bench(gone)
            self.reads("Nobody is watching", "h2")
            began = time.time()
            self.work()
            self.bench("bench.scene = 'start';")
            blind.append((began, time.time()))
            self.bench(back)
            self.reads("Waiting for the next job", "h2")
            page.wait_for_timeout(2500)
        had = len(self.fullshift.jobs)
        self.work()
        self.until(lambda: len(self.fullshift.jobs) > had, say="the next job was not seen")
        for began, ended in blind:
            self.told(began, ended)


    def test_it_is_back_and_the_program_does_not_hear_it(self):
        """The page tells it once and is not heard. The time that nobody saw is told with the next look instead."""
        self.prepared(cameras=[("main", "dev-a")])
        page, (real, needs), deaf = self.open(), api.CALLS["watch.look"], []

        def look(station, body):
            if body.get("since") and not deaf:
                deaf.append(body["since"])
                raise OSError(errno.EIO, "Input/output error")
            return real(station, body)
        with mock.patch.dict(api.CALLS, {"watch.look": (look, needs)}):
            self.reads("Waiting for the next job", "h2")
            page.wait_for_timeout(2500)
            self.bench("bench.frozen.add('dev-a');")
            page.get_by_role("alert").filter(has_text="is stuck on one picture").wait_for()              # before that it tries a new video, and a slow page sees nothing for a moment
            self.reads("Nobody is watching", "h2")
            began = time.time()
            self.work()
            self.bench("bench.scene = 'start';")
            ended = time.time()
            self.bench("bench.frozen.delete('dev-a');")
            self.until(lambda: deaf, say="it never told that it had seen nothing")
            self.reads("Waiting for the next job", "h2")
            page.wait_for_timeout(2500)
            self.work()
            self.until(lambda: self.fullshift.jobs, say="the next job was not seen")
        self.troubles.clear()                                                                             # the browser notes the answer 500
        self.told(began, ended)


    def test_the_page_is_loaded_again(self):
        """Somebody sees that nobody is watching and loads the page again. It watches before the 40 seconds are over, and a job had fitted into the time before."""
        self.reload_camera()

    def test_reload_loses_the_close_request(self):
        """Discarding the old page before its final request arrives must not lose the time without pictures."""
        self.reload_camera(drop_close=True)

    def reload_camera(self, drop_close=False):
        self.prepared(cameras=[("main", "dev-a")])
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        page.wait_for_timeout(2500)
        self.bench("bench.frozen.add('dev-a');")
        page.get_by_role("alert").filter(has_text="is stuck on one picture").wait_for()                  # before that it tries a new video, and a slow page sees nothing for a moment
        self.reads("Nobody is watching", "h2")
        began = time.time()
        self.work()
        ended = time.time()
        if drop_close:
            page.evaluate("""() => {
              const send = window.fetch.bind(window);
              window.fetch = (url, options) => url === "/api/page.bye" ? new Promise(() => {}) : send(url, options);
            }""")
        page.reload()
        self.reads("Waiting for the next job", "h2")
        page.wait_for_timeout(2500)
        self.work()
        self.until(lambda: self.fullshift.jobs, say="the next job was not seen")
        self.told(began, ended)


class Cameras(Browser):
    """Every camera of the station is on once, none is on for nobody, and none belongs to another station."""

    def setUp(self):
        super().setUp()
        self.prepared()

    def waiting(self):
        """The browser has no yes to the cameras yet, so the page waits for a press."""
        page = self.open(allowed=False)
        page.get_by_role("button", name="Turn on the cameras").wait_for()
        return page

    def on(self):
        return self.bench("return ['dev-a', 'dev-b', 'dev-c', 'dev-f'].map(bench.live).join();")

    def test_monitoring_and_the_full_camera_report_share_the_same_view(self):
        page = self.waiting()
        result = page.evaluate("""async () => {
          const { prepare, hides, compare } = await import("/sight.js");
          async function photo(scene) {
            const image = new Image();
            image.src = "data:image/jpeg;base64," + bench.photo("dev-a", scene);
            await image.decode(); return prepare(image);
          }
          const start = await photo("start"), end = await photo("done"), now = await photo("done");
          const visible = hides(start, end, now), measured = !!now.fine;
          const detail = compare(end, now, { table: false });
          bench.dark.add("dev-a");
          const dark = await photo("done");
          return [visible, measured, detail.view, Number.isFinite(detail.sharp), hides(start, end, dark),
                  compare(end, dark).view, hides(start, end, now)];
        }""")
        self.assertEqual(result, ["", False, "same", True, "dark", "dark", ""])

    def test_camera_comparison_worker_and_fallback_agree(self):
        page = self.waiting()
        result = page.evaluate("""async () => {
          const { prepare, hides } = await import("/sight.js"), { drift } = await import("/drift.js");
          async function view(scene, move) {
            const image = new Image(); bench.shift["dev-a"] = [move, 0];
            image.src = "data:image/jpeg;base64," + bench.photo("dev-a", scene);
            await image.decode(); return image;
          }
          const first = await view("start", 0), end = await view("done", 0);
          const frames = [await view("done", 0), await view("done", 520), await view("start", 0)];
          const Original = window.Worker;
          let answers = 0;
          window.Worker = class extends Original {
            constructor(url, options) {
              super(url, options);
              this.addEventListener("message", () => answers++);
            }
          };
          const pair = [prepare(first), prepare(end)];
          const test = async () => {
            const worker = drift();
            try { return await Promise.all(frames.map(frame => worker.check("above", pair, frame))); }
            finally { worker.close(); }
          };
          try {
            const threaded = await test();
            window.Worker = class { constructor() { throw new Error("No module workers"); } };
            const local = await test();
            window.Worker = class { postMessage() { this.onerror({preventDefault(){}}); } terminate() {} };
            const stopped = await test();
            return [answers, threaded, local, stopped, frames.map(frame => hides(...pair, frame))];
          } finally { window.Worker = Original; }
        }""")
        self.assertEqual(result, [3] + [["", "outside", ""]] * 4)

    def test_one_that_was_turned_along_a_straight_edge(self):
        """The edge of a table fits itself wherever the camera turned along it. That alone does not say that the camera stayed."""
        said = self.open().evaluate("""async () => {
          const { hides, prepare } = await import("/sight.js"), out = {};
          const photo = async (scene, by = [0, 0]) => { bench.shift["dev-a"] = by; const image = new Image(); image.src = "data:image/jpeg;base64," + bench.photo("dev-a", scene); bench.shift["dev-a"] = [0, 0]; await image.decode(); return prepare(image); };
          const start = await photo("start"), end = await photo("done");
          for (const scene of ["start", "done", "fallen"]) for (const by of [[0, 0], [9, -6], [60, 0], [120, 0], [0, -60], [250, 0], [-250, 0], [380, 0], [520, 0], [-520, 0], [0, 300], [0, -300], [0, 560], [0, -580]]) out[`${scene} ${by}`] = hides(start, end, await photo(scene, by));
          return out;
        }""")
        self.assertEqual(len(said), 42)
        for name, why in said.items():
            far = max(abs(int(by)) for by in name.split()[1].split(","))
            self.assertEqual(why, "other" if far > 550 else "outside" if far > 200 else "", name)          # with none of the work left in it, it shows as little as a covered one

    def test_one_that_shows_hardly_anything_of_the_old_view(self):
        """That is too little to be sure. Station only doubts it when nothing speaks for the work being in the picture. Behind something large, or in the dark, it is still there.
        But a light wall above a dark floor speaks for nothing: the other end of a hall has them too."""
        said = self.open().evaluate("""async () => {
          const { hides, prepare } = await import("/sight.js");
          const camera = (seed, wall, floor) => (work, { turned = 0, front = 0, dark = 0 } = {}) => {                    // things of many shades in a hall twice as wide as the picture, and the work on the left
            const data = new Uint8ClampedArray(640 * 360 * 4), some = most => (seed = seed * 16807 % 2147483647) % most, first = seed;
            const box = (x, y, w, h, grey) => { for (let j = y; j < Math.min(360, y + h); j++) if (x + w > 0 && x < 640) data.fill(grey, (j * 640 + Math.max(0, x)) * 4, (j * 640 + Math.min(640, x + w)) * 4); };
            const things = from => {
              box(from, 0, 1280, 180, wall); box(from, 180, 1280, 180, floor);
              for (let i = 0; i < 180; i++) { const [x, y, w, h, grey] = [1240, 360, 40, 40, 140].map(one => some(one)); box(from + x, y, 14 + w, 14 + h, (y < 180 ? wall : floor) - 70 + grey); }
            };
            things(-turned); box(10 - turned, 160, 50, 50, work); if (front) things(640 - front);
            if (dark) for (let y = 0; y < 360; y += 2) for (let x = 0; x < 640; x += 2) box(x, y, 2, 2, data[(y * 640 + x) * 4] / dark + some(75));          // a camera shows more grain then
            seed = first; return prepare({ data, width: 640, height: 360 });
          };
          return [camera(17, 128, 128), camera(35, 170, 70)].map(photo => [{}, { front: 550 }, { dark: 6 }, { turned: 560 }].map(how => hides(photo(20), photo(230), photo(230, how))));
        }""")
        self.assertEqual(said, [["", "", "", "unsure"]] * 2)

    def test_a_browser_that_pauses_the_video_nobody_sees(self):
        """Station reads each camera from a tiny video in the corner. A browser that pauses it must not make Station say that the camera is stuck."""
        page = self.open()
        page.locator(".views video").nth(1).wait_for()
        said = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js"), cam = eyes.get("side"), el = cam.video; el.pause(); const was = el.paused;
          await new Promise(done => setTimeout(done, 500));                        // whatever was on its way has arrived
          const { ok } = await eyes.still("side", { settle: 0, limit: 8000 });
          return [was, ok, cam.video.paused, cam.state].join();                    // when the paused one does not go on, Station has a new video by now
        }""")
        self.assertEqual(said, "true,true,false,on")

    def test_a_video_that_stands_still_while_its_camera_goes_on(self):
        """WebKit now and then leaves a video on its first picture for good. Nobody is told to unplug a camera that works, and until pictures come again there is none."""
        page = self.open()
        page.locator(".views video").nth(1).wait_for()
        said = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js"), cam = eyes.get("side"), said = [], wait = ms => new Promise(done => setTimeout(done, ms));
          eyes.on("state", (key, state) => said.push(key + " " + state));
          const other = document.createElement("canvas"), g = other.getContext("2d"); other.width = 1280; other.height = 720; g.fillStyle = "#888"; g.fillRect(0, 0, 1280, 720);
          const first = cam.video; first.srcObject = other.captureStream(15); first.play().catch(() => {}); await wait(500);
          const { ok } = await eyes.still("side", { settle: 0, limit: 1500 });
          for (let i = 0; i < 60 && cam.video === first; i++) await wait(200);                      // one picture, and then none
          const from = performance.now(), again = await eyes.still("side", { settle: 0, limit: 15000 }), slow = performance.now() - from > 1500, greys = new Set(eyes.grey("side")).size;
          await wait(4500);                                                                        // two more looks at all cameras
          if (slow && said.join() === "side frozen,side on") said.length = 0;                      // this browser needed longer for a new video than Station waits, so it had to say so
          return [ok, cam.video !== first, again.ok, greys > 5, eyes.get("side").state, ...said, document.querySelectorAll("body > video").length === eyes.keys().length].join();
        }""")
        self.assertEqual(said, "false,true,true,true,on,true")

    def test_recover_when_the_first_replacement_video_also_freezes(self):
        """A picture already requested can still come from the same camera, without opening the device again."""
        page = self.open()
        page.locator(".views video").nth(1).wait_for()
        result = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js"), cam = eyes.get("side"), wait = ms => new Promise(done => setTimeout(done, ms));
          const live = await eyes.still("side", { limit: 15000 }), first = cam.video, asked = bench.asked;
          bench.frozen.add("dev-b");
          for (let i = 0; i < 150 && cam.video === first; i++) await wait(100);
          const second = cam.video, blank = document.createElement("canvas");
          blank.width = 1280; blank.height = 720; blank.getContext("2d").fillRect(0, 0, 1280, 720);
          second.srcObject = blank.captureStream(15); second.play().catch(() => {});
          await wait(300);
          bench.frozen.delete("dev-b");                           // camera works again, but this video still has only its first picture
          const [short, shot] = await Promise.all([1200, 9000].map(limit => eyes.still("side", { settle: 0, limit })));
          return [live.ok, second !== first, !short.ok, cam.video !== second, cam.video.srcObject === cam.stream,
            shot.ok && new Set(eyes.grey("side")).size > 5, bench.asked === asked];
        }""")
        self.assertEqual(result, [True] * 7)

    def test_a_page_that_had_no_time_to_look(self):
        """A busy computer can keep the page from looking for longer than a camera may stand still. It still reads the camera anew before it tells anybody to unplug it."""
        page = self.open()
        page.locator(".views video").nth(1).wait_for()
        said = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js"), cam = eyes.get("side"), said = [], first = cam.video;
          eyes.on("state", (key, state) => said.push(key + " " + state));
          first.srcObject = new MediaStream();
          const end = performance.now() + 5500; while (performance.now() < end);
          for (let i = 0; i < 200 && cam.video === first; i++) await new Promise(done => setTimeout(done, 50));
          return [cam.video !== first, ...said].join();
        }""")
        self.assertEqual(said, "true")

    def test_a_video_without_a_picture_is_not_a_dark_camera(self):
        """A video can have nothing to show for a moment. That says nothing about the light at the table."""
        page = self.open()
        page.locator(".views video").nth(1).wait_for()
        said = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js"), cam = eyes.get("side"), said = [], first = cam.video, wait = ms => new Promise(done => setTimeout(done, ms));
          eyes.on("state", (key, state) => said.push(key + " " + state));
          first.srcObject = new MediaStream();
          for (let i = 0; i < 60 && cam.video === first; i++) await wait(200);
          const from = performance.now(), again = await eyes.still("side", { settle: 0, limit: 20000 }), slow = performance.now() - from > 1500;
          await wait(4500);                                                                        // two more looks at all cameras
          if (slow && said.join() === "side frozen,side on") said.length = 0;                      // WebKit can leave the new video on its first picture until Station reads the camera once more, and then it had to say so
          return [cam.video !== first, again.ok, cam.state, ...said].join();
        }""")
        self.assertEqual(said, "true,true,on")

    def test_a_look_that_ends_the_watching(self):
        """A look can be what finds out that a camera is gone. Whoever hears that stops the watching in the middle of it, and then nothing more is said, not even by this look."""
        said = self.open().evaluate("""async () => {
          const { watch } = await import("/watch.js"), said = [];
          const names = ["onstart", "onstill", "onagain", "onlost", "ontick"], told = Object.fromEntries(names.map(name => [name, () => said.push(name)]));
          let looks = 0; const watching = watch({ ...told, roles: () => { looks += 1; if (looks === 3) { said.push("stop"); watching.stop(); } return ["above"]; } });
          await new Promise(done => setTimeout(done, 2000)); return said;
        }""")
        self.assertEqual(said, ["ontick", "ontick", "stop"])

    def test_a_plug_while_they_turn_on_opens_each_only_once(self):
        """Somebody plugs a camera in and presses the button at once. The page hears of the plug while it is turning them on."""
        page = self.waiting()
        self.bench("bench.wait = 900; bench.allowed = 'granted';")
        self.tap("Turn on the cameras")
        self.bench("bench.plug('dev-c');")
        page.locator(".views video").nth(1).wait_for()
        page.wait_for_timeout(1500)
        self.assertEqual(self.bench("return bench.opened.join();"), "dev-a,dev-b")
        page.evaluate("bench.allowed = 'prompt'; import('/eyes.js').then(({ eyes }) => eyes.closeAll())")
        self.assertEqual(self.on(), "0,0,0,0", "one was left on with nobody holding it")

    def test_one_that_opens_after_everything_was_turned_off_is_let_go(self):
        page = self.waiting()
        self.bench("bench.wait = 400;")
        self.tap("Turn on the cameras")
        page.wait_for_timeout(200)
        self.assertEqual(page.evaluate("import('/eyes.js').then(async ({ eyes }) => { await eyes.closeAll(); await new Promise(done => setTimeout(done, 1500)); return eyes.keys().join(); })"), "")
        self.assertEqual(self.on(), "0,0,0,0")

    def hurry(self):
        """A camera has two seconds to answer here."""
        self.page.evaluate("import('/eyes.js').then(({ eyes }) => { eyes.limit = 2000; })")

    def test_one_that_never_answers_does_not_hold_up_the_other(self):
        """Also when it is the very first, right after the person said yes, and when the browser does not say whether they did."""
        for silent in (False, True):
            with self.subTest(silent=silent):
                page = self.waiting()
                if silent:
                    page.evaluate("() => { navigator.permissions.query = async () => { throw new TypeError('camera is not a permission'); }; }")
                self.hurry()
                self.bench("bench.hangs['dev-a'] = 9;")
                self.tap("Turn on the cameras")
                self.reads("Waiting for the next job", "h2")
                self.until(lambda: self.on() == "0,1,0,0")
                page.context.close()

    def test_one_that_answers_the_second_time(self):
        self.waiting()
        self.hurry()
        self.bench("bench.hangs['dev-a'] = 1;")
        self.tap("Turn on the cameras")
        self.until(lambda: self.on() == "1,1,0,0")

    def test_a_person_may_take_their_time_to_say_yes(self):
        page = self.waiting()
        self.hurry()
        self.bench("const real = navigator.mediaDevices.getUserMedia; navigator.mediaDevices.getUserMedia = async want => { await new Promise(done => { bench.yes = done; }); return real(want); };")
        self.tap("Turn on the cameras")
        page.wait_for_timeout(5000)
        self.assertEqual(page.get_by_text("did not start").count(), 0)
        self.bench("bench.allowed = 'granted'; bench.yes(); setInterval(() => bench.yes(), 50);")
        self.until(lambda: self.on() == "1,1,0,0")

    def test_a_new_station_where_the_first_one_never_answers(self):
        page = self.open(new=True, allowed=False)
        self.hurry()
        self.bench("bench.hangs['dev-f'] = 9;")
        self.tap("Choose the cameras")
        self.reads("Which camera is which?")
        self.until(lambda: self.on() == "1,1,1,0")
        self.assertEqual(page.get_by_text("FaceTime HD Camera stays off.").count(), 1)

    def test_one_that_opens_after_the_person_has_left_the_screen(self):
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        self.until(lambda: self.on() == "1,1,0,0")
        self.bench("bench.wait = 1500;")
        page.goto(self.base + "/#/cameras")
        self.reads("Which camera is which?")
        page.goto(self.base + "/#/shift")
        self.reads("Waiting for the next job", "h2")
        page.wait_for_timeout(3000)
        self.assertEqual(self.on(), "1,1,0,0")

    def test_another_station_has_its_own_cameras(self):
        """Another window opened another station. This one still has the cameras of the first, under the same names."""
        self.open()
        self.until(lambda: self.on() == "1,1,0,0")
        photos = "performance.getEntriesByType('resource').filter(one => one.name.includes('/files/')).length"
        self.until(lambda: self.page.evaluate(photos) >= 4, say="the page never looked at the practice photos")          # it asks for them once, and not in the middle of what follows
        other = place.make("Another one").resolve()
        with Station(other).edit() as facts:
            facts["parts"] = {"camera:side": {"rev": 1, "mount": "fixed", "label": "Small USB Camera", "source": {"kind": "browser", "device": "dev-c"}}}
        api.call("station.open", None, {"path": str(other)})
        self.reads("What should it do?")
        self.until(lambda: self.on() == "0,0,1,0", say="the cameras of the station before are still on")
        side = "import('/eyes.js').then(({ eyes }) => eyes.has('side') && eyes.get('side').device)"          # the camera is open a moment before its first picture is there
        self.until(lambda: self.page.evaluate(side) == "dev-c", say="the side camera is not the one of this station")


class Door(Browser):
    def test_somebody_types_the_address(self):
        self.open()
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        page.add_init_script(path=str(Path(__file__).with_name("cameras.js")))
        page.goto(self.base)
        page.locator("h1", has_text="Open Station from its icon.").wait_for()
        self.assertEqual((page.evaluate("bench.asked"), page.locator("button, a").count()), (0, 0))

    def program(self, port):
        """Station the way it runs for a person: a program of its own. → (it, the address it says)"""
        it = subprocess.Popen([sys.executable, str(ROOT / "desktop.py"), "--serve", "--port", str(port), "--say"], stdout=subprocess.PIPE, text=True, env={**os.environ, "FULLSHIFT_ADDRESS": fullshift.ADDRESS})
        self.addCleanup(it.stdout.close)
        self.addCleanup(it.wait, 10)
        self.addCleanup(it.kill)
        return it, it.stdout.readline().split("/open")[0]

    def test_a_window_from_before_station_was_started_again(self):
        """Its words are no good any more, because another program may have heard them meanwhile. It says so, and lets its cameras go. The new window has them."""
        self.prepared()
        first, self.base = self.program(0)
        old = self.open()
        states, live = "import('/page.js').then(({ page }) => page.state.cameras.map(one => one.state).join())", "['dev-a', 'dev-b'].map(bench.live).join()"
        self.until(lambda: old.evaluate(states) == "on,on")
        first.kill()
        first.wait(10)
        old.get_by_role("alert").filter(has_text="Station has stopped").wait_for()
        old.evaluate("() => { const real = Date.now; Date.now = () => real() + 60000; }")          # it has been open for a while
        self.troubles.clear()                                  # a browser notes every question that nobody answers
        second, base = self.program(self.base.rsplit(":", 1)[1])
        self.assertEqual(base, self.base)
        old.get_by_role("heading", name="Open Station from its icon.").wait_for()
        self.assertEqual(old.get_by_role("alert").count(), 0)
        new = self.open()
        self.until(lambda: new.evaluate(states) == "on,on", say="the new program does not hear what the cameras do")
        self.reads("Waiting for the next job", "h2")
        self.assertEqual((old.evaluate(live), new.evaluate(live)), ("0,0", "1,1"))
        self.troubles.clear()


class Closed(Browser):
    """The station cannot be read. The page says why, and what else there is."""

    def test_a_damaged_one_and_the_way_to_another(self):
        self.prepared()
        other = place.make("Cell 2")
        for name in ("station.json", "station.json.before"):
            (other / name).write_text("{", encoding="utf-8")
        self.serve(None)
        page = self.open()
        self.reads("Cell-2 did not open.")
        self.assertIn("damaged", page.locator("main").inner_text())
        self.tap("Bench")
        self.reads("Waiting for the next job", "h2")

    def test_unreadable_history_is_visible_until_the_disk_recovers(self):
        from station import run_index
        self.prepared()
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        top, stamp = self.station.home / "runs", run_index.stamp

        def unavailable(path, *opened):
            if path == top:
                raise PermissionError("cannot read the run folder")
            return stamp(path, *opened)

        with mock.patch.object(run_index, "stamp", unavailable):
            self.reads("Bench did not open.")
            self.assertIn("cannot read the run history", page.locator("main").inner_text())
            self.until(lambda: self.bench("return ['dev-a', 'dev-b'].map(bench.live).join();") == "0,0")
        self.reads("Waiting for the next job", "h2")
        self.until(lambda: self.bench("return ['dev-a', 'dev-b'].map(bench.live).join();") == "1,1")

    def test_its_folder_goes_away_during_the_shift_and_comes_back(self):
        """Somebody pulls out the disk that it is on. Whatever screen is showing."""
        self.prepared()
        page = self.open()
        self.reads("Waiting for the next job", "h2")
        page.goto(self.base + "/#/setup")
        self.until(lambda: self.bench("return ['dev-a', 'dev-b'].map(bench.live).join();") == "1,1")
        home, away = self.station.home, self.temp / "away"
        home.rename(away)
        self.reads("Bench did not open.")
        self.assertIn("Plug in the disk", page.locator("main").inner_text())
        self.assertEqual(page.get_by_role("alert").count(), 0, "Station has not stopped")
        self.assertEqual(self.bench("return ['dev-a', 'dev-b'].map(bench.live).join();"), "0,0")
        away.rename(home)
        self.troubles.clear()                                  # a browser notes every picture that is not there any more
        page.get_by_role("link", name="Shift", exact=True).click()
        self.reads("Waiting for the next job", "h2")
        self.until(lambda: self.bench("return ['dev-a', 'dev-b'].map(bench.live).join();") == "1,1")

    def test_close_while_the_first_frame_is_pending(self):
        """A track already belongs to the page even while video.play is waiting."""
        page = self.open(new=True, allowed=False)
        self.reads("Set up your work cell")
        result = page.evaluate("""async () => {
          const { eyes } = await import("/eyes.js");
          const play = HTMLMediaElement.prototype.play;
          let started, resume;
          const waiting = new Promise(done => started = done);
          HTMLMediaElement.prototype.play = function () {
            started();
            return new Promise((done, reject) => resume = () => reject(new Error("Closed")));
          };
          try {
            const opening = eyes.open("dev-b").catch(() => {});
            await Promise.race([waiting, opening.then(() => { throw new Error("No pending video"); })]);
            const live = bench.live("dev-b");
            const closed = eyes.closeAll();
            const left = bench.live("dev-b");
            resume();
            await Promise.all([opening, closed]);
            return [live, left, bench.live("dev-b"), eyes.has("dev-b")];
          } finally { HTMLMediaElement.prototype.play = play; }
        }""")
        self.assertEqual(result, [1, 0, 0, False])


if __name__ == "__main__":
    unittest.main()
