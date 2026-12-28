// An extra report outside one worker dispatch must not hide a missed gap.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

let now = 0, count = 0;
const page = {
  queueMicrotask,
  performance: { now: () => now },
  Worker: EventTarget,
  PerformanceObserver: { supportedEntryTypes: [] },
  HTMLCanvasElement: class {},
  navigator: { mediaDevices: {} },
  document: new EventTarget(),
  bench: {},
  samplingDelays: () => ({ count }),
};
page.window = page;
vm.runInNewContext(readFileSync(new URL("../instrument.js", import.meta.url), "utf8"), page);
const clock = new page.Worker("/clock.js");
clock.addEventListener("message", () => { if (now === 1100) count++; });
const other = new page.Worker("/other.js");
await Promise.resolve();
function tick(t) {
  now = t;
  for (const worker of [clock, other]) worker.dispatchEvent(new Event("message"));
}
tick(250);
tick(500);
tick(1100);
tick(1600);
count++;
tick(2300);
assert.deepEqual(structuredClone(page.measurements().batch), {
  observer_ms: [250, 600, 500, 700],
  reported_delay_ms: [600],
  unreported_delay_ms: [700],
});
assert.deepEqual(structuredClone(page.measurements().batch), {});
tick(2550);
assert.deepEqual(structuredClone(page.measurements().batch), { observer_ms: [250] });
