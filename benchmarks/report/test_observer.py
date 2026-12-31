"""A Mac may stop the browser's monotonic clock while asleep."""
import json
import shutil
import subprocess
import unittest

from pair import BENCH


@unittest.skipUnless(shutil.which("node"), "requires Node to replay the observer")
class ObserverTests(unittest.TestCase):
    def test_a_rejected_finish_is_not_a_save_response(self):
        script = """
        const page = {
          bench: {}, navigator: {mediaDevices: {}}, document: {addEventListener() {}},
          HTMLCanvasElement: class {}, PerformanceObserver: {supportedEntryTypes: []},
          Worker: class {}, performance: {now: () => 1}, Date: {now: () => wall},
          fetch: async (url, status) => ({ok: status === 200, status, headers: {get: () => "42"}})
        };
        let wall = 100;
        page.window = page;
        require("vm").runInNewContext(require("fs").readFileSync("instrument.js", "utf8"), page);
        (async () => {
          await page.fetch("/api/run.finish", 400);
          wall = 200;
          await page.fetch("/api/run.finish", 200);
          wall = 300;
          await page.fetch("/api/run.finish", 500);
          await page.fetch("/api/run.photo?note=private", 404);
          console.log(JSON.stringify(page.measurements().batch));
        })();
        """
        result = subprocess.run(["node", "-e", script], cwd=BENCH, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        batch = json.loads(result.stdout)
        self.assertEqual(batch["save_at_ms"], [200])
        self.assertEqual(batch["failed_finish_at_ms"], [100, 300])
        self.assertEqual(batch["http_error"], [400, 500, 404])
        self.assertEqual(len(batch["run.finish_response_ms"]), 3)
        self.assertNotIn("private", result.stdout.decode())

    def test_each_clock_jump_needs_its_own_notice(self):
        # Dispatch the real instrument's listener before the app, then the
        # confirmation listener after it. The second interval goes unreported.
        script = """
        let tick = 100, wall = 1100, count = 0;
        class Worker {
          constructor() { this.listeners = []; }
          addEventListener(_, fn) { this.listeners.push(fn); }
          fire() { for (const fn of this.listeners) fn(); }
        }
        const page = {
          bench: {}, navigator: {mediaDevices: {}}, document: {addEventListener() {}},
          HTMLCanvasElement: class {}, PerformanceObserver: {supportedEntryTypes: []},
          Worker, queueMicrotask, Date: {now: () => wall}, performance: {now: () => tick},
          samplingDelays: () => ({count})
        };
        page.window = page;
        require("vm").runInNewContext(require("fs").readFileSync("instrument.js", "utf8"), page);
        const clock = new page.Worker("/clock.js");
        clock.addEventListener("message", () => { if (tick === 350) count++; });
        queueMicrotask(() => {
          clock.fire();
          tick += 250; wall += 3807598; clock.fire();
          tick += 670; wall -= 4000; clock.fire();
          tick += 250; wall += 250; clock.fire();
          console.log(JSON.stringify(page.measurements().batch));
        });
        """
        result = subprocess.run(["node", "-e", script], cwd=BENCH, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        batch = json.loads(result.stdout)
        self.assertEqual(batch["observer_ms"], [3807598, 670, 250])
        self.assertEqual(batch["reported_delay_ms"], [3807598])
        self.assertEqual(batch["unreported_delay_ms"], [670])
