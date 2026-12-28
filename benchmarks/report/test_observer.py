"""A Mac may stop the browser's monotonic clock while asleep."""
import json
import shutil
import subprocess
import unittest

from pair import BENCH


@unittest.skipUnless(shutil.which("node"), "requires Node to replay the observer")
class ObserverTests(unittest.TestCase):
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
