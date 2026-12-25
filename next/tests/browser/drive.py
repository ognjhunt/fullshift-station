"""A browser, a Station and a stand-in for Fullshift for each test. The page may only talk to this computer; anything else fails the test."""
import atexit
import base64
import glob
import io
import os
import threading
import unittest
from pathlib import Path

from tests.bench import Bench, Fullshift

try:
    from PIL import Image
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

HERE = Path(__file__).resolve().parent
ENGINE = os.environ.get("STATION_BROWSER")                        # firefox or webkit instead of chromium
COLOURS = [(0xc4, 0x26, 0x22), (0xee, 0x74, 0x18), (0xf6, 0xc8, 0x26), (0x2a, 0x8e, 0x48), (0x20, 0x54, 0xbc), (0x76, 0x3e, 0xa0)]


def tower(jpeg):
    """How many of the six drawn cubes are in the tower, read from the picture of the side camera."""
    picture = Image.open(io.BytesIO(jpeg)).convert("RGB")
    near = [all(abs(a - b) < 40 for a, b in zip(picture.getpixel((657, 627 - 74 * i)), colour)) for i, colour in enumerate(COLOURS)]
    return near.index(False) if False in near else 6


def judge(sent):
    """What Fullshift would say, from the photos that really arrived."""
    seen = {}
    for one in sent["photos"]:
        if one["camera"] == "side" and one["when"] != "during":
            seen[one["when"]] = tower(base64.b64decode(one["jpeg"]))
    if sent.get("unseen") or "before" not in seen or "after" not in seen:
        return "can't tell"
    if seen["after"] == 6:
        return "not a job" if seen["before"] == 6 else "finished"
    return "not finished" if seen["after"] > seen["before"] else "not a job"                 # taken apart, or nothing changed


_browser = None


def browser():
    """One browser for all tests of a run; each test gets a window of its own. One that is already on this computer when Playwright's own is not."""
    global _browser
    if not _browser:
        play = sync_playwright().start()
        atexit.register(play.stop)
        try:
            _browser = getattr(play, ENGINE or "chromium").launch()
        except Exception:
            if ENGINE:                             # somebody asked for this one, so passing without it would be a lie
                raise
            found = sorted(glob.glob(os.path.expanduser("~/Library/Caches/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell")))
            if not found:
                raise unittest.SkipTest("This Playwright has no browser here. Run: python -m playwright install chromium") from None
            _browser = play.chromium.launch(executable_path=found[-1])
    return _browser


# What the page knows of each camera.
CAMERAS = """import('/eyes.js').then(({ eyes }) => JSON.stringify(eyes.keys().map(key => {
  const { state, fps, stuck, streak, noisy, clean, before, given, seen, video } = eyes.get(key), now = performance.now();
  return { key, state, fps: fps && Math.round(fps), stuck, streak, noisy, clean, paused: video.paused, before, given, counted: video.getVideoPlaybackQuality().totalVideoFrames, n: seen.n, looked: Math.round(now - seen.t), changed: Math.round(now - seen.changed) };
}))).catch(String)"""


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class Browser(Bench):
    """`self.open()` gives a page on this test's own station. `self.page` is Playwright's page."""
    drawn = {}

    def setUp(self):
        super().setUp()
        self.troubles, self.outside, self.base = [], [], None
        self.fullshift = Fullshift(self)
        self.fullshift.answer = judge
        self.browser = browser()

    def tearDown(self):
        self.assertEqual(self.troubles, [], "the browser's console said something went wrong")
        self.assertEqual(self.outside, [], "the page asked another computer for something")

    # ------------------------------------------------------------ the station's own server

    def serve(self, home):
        from station import server
        up = threading.Event()

        def ready(app, base):
            self.app, self.base = app, base
            up.set()
        thread = threading.Thread(target=server.serve, kwargs=dict(home=home, port=0, ready=ready), daemon=True)
        thread.start()
        self.assertTrue(up.wait(30), "Station did not start")
        self.station = self.app.station
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.app.server.shutdown)

    def look(self, name):
        if self.base:
            self.station = self.app.station               # the page may have made one, or opened another
        return super().look(name)

    def open(self, new=False, allowed=True, size=(1280, 800)):
        """`new`: a computer that has no station yet. `allowed`: this browser has the person's yes to the cameras already."""
        from station import server
        if new:
            os.environ.update(FULLSHIFT_APP_HOME=str(self.temp / "new"), FULLSHIFT_STATIONS=str(self.temp / "new stations"))
        if not self.base:
            self.serve(None if new else self.station.home)
        context = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce")
        self.addCleanup(context.close)
        page = context.new_page()
        page.set_default_timeout(60000)
        # 400 is how Station says what a person has to do differently, and the page shows it. A browser notes it as an error all the same.
        page.on("console", lambda said: self.troubles.append(said.text[:400]) if said.type == "error" and "status of 400" not in said.text else None)
        page.on("pageerror", lambda error: self.troubles.append(str(error)[:600]))
        page.on("response", lambda got: self.troubles.append(f"{got.status} {got.url[len(self.base):][:160]}") if got.status == 404 else None)
        page.on("request", lambda ask: self.outside.append(ask.url) if not ask.url.startswith((self.base, "data:", "blob:")) else None)
        page.add_init_script(path=str(HERE / "cameras.js"))
        if allowed:
            page.add_init_script("window.bench.allowed = 'granted';")
        page.goto(server.address(self.base))
        page.locator("h1, h2").first.wait_for()
        self.page = page
        return page

    def picture(self, device, scene):
        """What a drawn camera shows of a scene."""
        if (device, scene) not in self.drawn:
            page = self.browser.new_page()
            page.add_init_script(path=str(HERE / "cameras.js"))
            page.goto("about:blank")
            for one in ("dev-a", "dev-b"):
                for each in ("start", "done", "one left"):
                    self.drawn[one, each] = base64.b64decode(page.evaluate("([id, scene]) => bench.photo(id, scene)", [one, each]))
            page.close()
        return self.drawn[device, scene]

    def prepared(self, cameras=(("above", "dev-a"), ("side", "dev-b"))):
        """A station that has done everything that comes before a shift, with real pictures of the drawn bench."""
        self.do("camera.use", cameras=[{"role": role, "device": device, "label": "Work Camera"} for role, device in cameras])
        self.job()
        for kind, scenes in (("practice", {"before": "start", "after": "done"}), ("mistake", {"after": "one left"})):
            run = self.do("run.start", kind=kind)["run"]
            for when, scene in scenes.items():
                for role, device in cameras:
                    self.do("run.photo", run=run, when=when, camera=role, data=self.picture(device, scene))
            self.do("run.finish", run=run)
        self.do("fullshift.connect", code=self.fullshift.code)
        self.send()
        self.assertEqual(self.look("step"), "watch")

    # ------------------------------------------------------------ what a person does and reads

    def tap(self, name, exact=False):
        self.page.get_by_role("button", name=name, exact=exact).first.click()

    def reads(self, words, tag="h1", seconds=60):
        """Wait until a headline with these words is there."""
        try:
            self.page.locator(tag, has_text=words).first.wait_for(timeout=seconds * 1000)
        except Exception:
            raise AssertionError(f"never said {words!r}. {self.now()}") from None

    def bench(self, code):
        return self.page.evaluate("(() => { const bench = window.bench; " + code + " })()")

    def work(self, ends="done", seconds=2.0):
        """The robot moves for a while and leaves the scene like this."""
        self.page.wait_for_timeout(1500)                       # it stood still before
        self.bench("bench.moving = true;")
        self.page.wait_for_timeout(seconds * 1000)
        self.bench(f"bench.moving = false; bench.scene = {ends!r};")

    def sleep(self):
        """The computer slept for a while: the time went on, and nobody looked."""
        self.page.evaluate("(() => { const real = Date.now.bind(Date); Date.now = () => real() + 20000; })()")

    def until(self, what, seconds=60, say="it never happened"):
        """Wait until what() is true, while the page goes on."""
        for _ in range(int(seconds * 5)):
            if what():
                return
            self.page.wait_for_timeout(200)
        self.fail(f"{say}. {self.now()}")

    def now(self):
        """What the page shows and what its cameras do, for a test that failed on a computer nobody can look at."""
        return f"The page says: {self.page.locator('main').inner_text()[:400]!r}. The cameras: {self.page.evaluate(CAMERAS)}"

    def shot(self, name):
        """A picture of the page, for a person to look at, when STATION_SHOTS names a folder."""
        if os.environ.get("STATION_SHOTS"):
            self.page.evaluate("(async () => { for (let i = 0; i < 20 && [...document.querySelectorAll('video')].some(one => one.readyState < 2); i++) await new Promise(done => setTimeout(done, 100)); await new Promise(done => setTimeout(done, 200)); })()")
            self.page.screenshot(path=os.path.join(os.environ["STATION_SHOTS"], name + ".png"))

    def focus(self):
        return self.page.evaluate("(() => { const e = document.activeElement; return !e || e === document.body ? '' : e.tagName + ' ' + (e.getAttribute('aria-label') || e.textContent || '').trim().slice(0, 60); })()")
