/* Notices when work starts and when it has stopped, from the cameras that stand still. Nothing else is asked of the robot. */
import { eyes } from "./eyes.js";

const W = 96, H = 54;                              // small grey looks, four a second
const ASLEEP = 10000;                              // so many ms without a look: the computer slept, and what the last look showed is old

/** How much of the picture changed between two looks, leaving out light that changed everywhere at once. */
export function moved(a, b, noise = 9) {
  if (!a || !b || a.length !== b.length) return 0;
  const hist = new Int32Array(511); for (let i = 0; i < a.length; i++) hist[b[i] - a[i] + 255]++;
  let half = a.length / 2, shift = 0; for (let i = 0, sum = 0; i < 511; i++) { sum += hist[i]; if (sum >= half) { shift = i - 255; break; } }
  let changed = 0; for (let i = 0; i < a.length; i++) if (Math.abs(b[i] - a[i] - shift) > noise) changed++;
  return changed / a.length;
}

/** One picture from every camera. A camera that gives none is left out, and so are all of them when the computer slept meanwhile. */
export async function take() {
  const asked = Date.now(), all = await eyes.stills(eyes.roles(), { settle: 0, limit: 5000, quality: 0.86 });
  return Date.now() - asked > ASLEEP ? [] : all.filter(one => one.ok);
}

/**
 * const watching = watch({ roles, still: 4, onstart, onstill, onagain, onlost, ontick }); … watching.stop()
 *   onstart(before)   something began to move; `before` holds the last pictures from when nothing moved
 *   onstill()         nothing has moved for `still` seconds
 *   onagain()         it moved again after onstill
 *   onlost()          the computer slept in the middle of it, so nobody saw what happened. The next one may begin
 *   ontick({phase, seconds, blind, before})   after every look
 * The camera on the robot is never used to decide, because its whole picture moves.
 */
export function watch({ roles, still = 4, start = 0.004, onstart = () => {}, onstill = () => {}, onagain = () => {}, onlost = () => {}, ontick = () => {} }) {
  let last = {}, level = 0, phase = "waiting", hot = 0, quietSince = performance.now(), began = 0, before = [], beforeAt = -1e9, taking = false;
  let pauses = [], during = [], duringAt = 0, noise = {}, over = false, looked = Date.now(), calm = {}, stops = [];
  const clock = new Worker("/clock.js"), since = t => (performance.now() - t) / 1000;

  /** The newest pictures from while nothing moves. They are ready when something begins to. */
  async function keepBefore() {
    if (taking) return; taking = true;
    try { const list = await take(); if (phase === "waiting" && since(quietSince) > 0.7) { before = list; beforeAt = performance.now(); calm = { ...last }; } } finally { taking = false; }
  }
  /** A few small pictures on the way, from one camera, spread over the whole job however long it takes. */
  async function keepDuring() {
    if (taking) return; taking = true; duringAt = performance.now();
    try { const one = await eyes.still(roles()[0], { settle: 0, limit: 2500, wide: 640, quality: 0.7 }); if (phase !== "waiting" && one.ok) { during.push(one); if (during.length > 8) during = during.filter((_, i) => i % 2); } } finally { taking = false; }
  }

  clock.onmessage = () => {
    if (over) return;
    const slept = Date.now() - looked > ASLEEP; looked = Date.now();
    if (slept) { const lost = phase !== "waiting"; last = {}; again(); if (lost) onlost(); }
    let blind = true; level = 0;
    for (const role of roles()) {
      const grey = eyes.grey(role, W, H); if (!grey) { delete last[role]; continue; }
      blind = false;
      if (last[role]) {
        const change = moved(last[role], grey, 11);
        // What this camera shows when nothing happens: grain and flicker. It is learned slowly while waiting and never while working.
        noise[role] = noise[role] === undefined ? change : change < noise[role] ? noise[role] * 0.8 + change * 0.2 : noise[role] * 0.985 + Math.min(change, 0.01) * 0.015;
        const all = phase === "waiting" && calm[role] ? Math.max(change, moved(calm[role], grey, 11)) : change;          // also what came between two looks, or too slowly for one
        level = Math.max(level, all - Math.min(noise[role] * 1.6, 0.012));
      }
      last[role] = grey;
    }
    if (over) return;
    const t = performance.now(), moving = level > start;
    if (blind) { quietSince = t; return ontick({ phase, blind, before, seconds: began ? since(began) : 0 }); }           // no picture is not a still picture
    hot = moving ? Math.min(hot + 1, 4) : Math.max(hot - 1, 0);
    if (phase === "waiting") {
      if (hot >= 2) { phase = "moving"; began = t - 500; quietSince = t; pauses = []; stops = []; during = []; duringAt = t; onstart(before); }
      else if (!moving && t - quietSince > 900 && t - beforeAt > 2500) keepBefore();
      if (moving) quietSince = t;
    } else if (moving) {
      const pause = (t - quietSince) / 1000; if (pause > 0.6) pauses.push(+pause.toFixed(1));
      if (phase === "still") { phase = "moving"; onagain(); }
      quietSince = t;
      if (t - duringAt > (during.length ? 2000 + during.length * 1500 : 600)) keepDuring();
    } else if (phase === "moving" && t - quietSince > still * 1000) {
      // It looks as it did at an earlier stop: whoever moved since then changed nothing, like a person who came to look. The time until they came was no pause of the robot's.
      const as = stops.find(one => roles().every(role => one.looks[role] && last[role] && moved(one.looks[role], last[role], 11) - Math.min(noise[role] * 1.6, 0.012) <= start));
      if (as) { pauses.length = as.pauses; quietSince = as.since; } else stops.push({ looks: { ...last }, pauses: pauses.length, since: quietSince });
      phase = "still"; onstill();
    }
    if (!over) ontick({ phase, blind, before, seconds: began ? since(began) : 0 });                  // asking for a picture can be what finds out that the camera is gone, and then the watching has ended
  };

  /** Ready for the next one. `pictures` were taken just now, while nothing moved. */
  function again(pictures = []) { phase = "waiting"; hot = 0; quietSince = performance.now(); before = pictures; beforeAt = pictures.length ? performance.now() : -1e9; calm = pictures.length ? { ...last } : {}; during = []; began = 0; }

  return {
    get phase() { return phase; }, get pauses() { return [...pauses]; },
    /** When the last movement ended, in ms since 1970. */
    get quiet() { return Date.now() - (performance.now() - quietSince); },
    /** At most four of the pictures from on the way, evenly spread. */
    get during() { const n = Math.min(4, during.length); return Array.from({ length: n }, (_, i) => during[Math.floor((i + 0.5) * during.length / n)]); },
    again, stop() { over = true; clock.terminate(); },
  };
}
