/* Job program edges take priority. Keep watching the fixed cameras throughout, even if the feed drops. */
import { eyes } from "./eyes.js";

const W = 96, H = 54;                              // small grey looks, four a second
const QUIET = 900;                                // ordinary wait before a settled photo, in ms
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
export function take(pixels = true, onFrame) { return fresh({ quality: 0.86, pixels, onFrame }); }

/** A view check only. These pictures never enter a recording. */
export function inspectViews() { return fresh({ inspectOnly: true }); }

async function fresh(options) {
  const asked = Date.now(), all = await eyes.stills(eyes.roles(), { settle: 0, limit: 5000, ...options });
  return Date.now() - asked > ASLEEP ? [] : all.filter(one => one.ok);
}

/**
 * const watching = watch({ roles, still: 4, onstart, onstill, onagain, onlost, ontick }); … watching.stop()
 *   onstart(before, buffered)   a job started. A missed heartbeat can surface an earlier camera observation.
 *   onstill()         the program confirmed the end, or the cameras saw a pause of `still` seconds
 *   onagain()         it moved again after onstill
 *   onlost()          the computer slept in the middle of it, so nobody saw what happened. The next one may begin
 *   ondelay({ms, from, slept, phase})  more than two ordinary intervals passed between looks
 *   onreset()                  a new ready signal invalidated the previous pictures
 *   ontick({phase, seconds, blind, before})   after every look
 * The camera on the robot is never used to decide, because its whole picture moves.
 */
export function watch({ roles, timing = () => null, needsPixels = () => false, still = 4, start = 0.004, onstart = () => {}, onstill = () => {}, onagain = () => {}, onlost = () => {}, onreset = () => {}, ondelay = () => {}, ontick = () => {} }) {
  let last = {}, level = 0, phase = "waiting", hot = 0, quietSince = performance.now(), began = 0, before = [], beforeAt = -1e9, taking = -1;
  let pauses = [], during = [], duringAt = 0, noise = {}, over = false, looked = Date.now(), tick = performance.now(), calm = {}, stops = [];
  let sinceOpen = looked, signal = null, lastPictures = null, movedDuring = false, previous = [], generation = 0;
  let pending = null, missing = null, tray = 0, resetAt = 0, retryReady = false, early = null;
  let trayMotion = null, finished = null, finalLook = null;
  const used = new Set(), validity = new WeakMap(), arriving = new Set();
  const changed = (role, a, b) => moved(a, b, 11) - Math.min(noise[role] * 1.6, 0.012) > start;
  const clock = new Worker("/clock.js"), since = t => (performance.now() - t) / 1000;

  // Sample the exact video frame being saved, using the same small grey
  // image as the observer. Never let the extra look advance its clock.
  function remember(frames) {
    const mine = generation;
    return role => {
      if (!over && mine === generation && last[role]) frames[role] = eyes.grey(role, W, H);
    };
  }
  function finalPicture() {
    finalLook = {};
    return take(true, remember(finalLook));
  }

  /** The newest pictures from while nothing moves. They are ready when something begins to. */
  async function keepBefore(when = "quiet") {
    if (taking === generation) return;
    const mine = taking = generation, asked = performance.now();
    try {
      // Ready can arrive late, after an ordinary photo was already taken.
      const readyShot = when === "ready" || when === "retry";
      const frames = readyShot || (finished && !resetAt && timing()?.until > looked) ? {} : null;
      const list = await take(needsPixels(), frames && remember(frames));
      if (over || mine !== generation || phase !== "waiting") return;
      if (frames) {
        const fixed = roles(), seen = fixed.filter(role => arriving.has(role) || changed(role, last[role], frames[role]));
        // Both views may still show the finished job when ready arrives.
        // Hold a quick start unless every view has caught up. A view that
        // genuinely stays the same can use a later, settled picture.
        const partial = seen.length > 0 && seen.length < fixed.length;
        const uncertain = partial || (!!finished && fixed.some(role => !changed(role, finished[role], frames[role])));
        if (readyShot && (partial || (uncertain && list.some(p => p.at[0] - resetAt <= QUIET)))) {
          retryReady = true;
          return;
        }
        validity.set(list, { frames, uncertain });
      }
      if (when === "quiet" ? since(quietSince) > 0.7 : quietSince <= asked) {
        previous = before; before = list; beforeAt = asked; calm = { ...last };
      } else if (when === "ready" && list.length) retryReady = true;
    } finally { if (taking === mine) taking = -1; }
  }
  /** A few small pictures on the way, from one camera, spread over the whole job however long it takes. */
  const inMotion = () => eyes.still(roles()[0], { settle: 0, limit: 2500, wide: 640, quality: 0.7, pixels: false });
  async function keepDuring() {
    if (taking === generation) return;
    duringAt = performance.now();
    const mine = taking = generation;
    try { const one = await inMotion(); if (mine === generation && phase !== "waiting" && one.ok) { during.push(one); if (during.length > 8) during = during.filter((_, i) => i % 2); } } finally { if (taking === mine) taking = -1; }
  }

  // Keep one whole pre-start sample. Never fill in a view from another tray.
  function beforeStart(started, ready) {
    // A new start can arrive before the next ready heartbeat. Its tray
    // might still have been changing when the first photos came back.
    // Earlier queued starts and a possible camera-only job keep their
    // own preceding pictures.
    const boundary = Math.max(tray, ready || 0);
    return [before, previous].find(group => {
      const info = ready && validity.get(group);
      if (!group.length || info?.until <= started) return false;
      return group.every(p => p.at[0] >= boundary && (!info?.uncertain || p.at[0] - ready > QUIET) &&
        p.at[1] <= started && started - p.at[1] <= ASLEEP);
    }) || [];
  }

  function begin(t, edge, buffered, now) {
    generation++; phase = "moving"; began = edge ? t - (now - edge.start) : t - 500;
    quietSince = t; pauses = []; stops = []; during = []; duringAt = t; movedDuring = !edge;
    const pictures = buffered?.before ?? beforeStart(edge?.start ?? now, edge?.ready);
    if (buffered) {
      began = t - (looked - buffered.at); quietSince = buffered.quiet;
      const mine = generation;
      buffered.early.then(list => {
        if (mine === generation && list.length && phase !== "waiting") during.unshift(list[0]);
      });
    }
    pending = null; trayMotion = null;
    onstart(pictures, buffered);
  }

  // The page can receive several transitions in a single update. Consume them
  // in order, once, and let the final photo finish before opening the next job.
  function observe(t, now = looked) {
    if (signal?.end !== undefined) return true;
    const sample = timing();
    const spans = sample && sample.until > now ? sample.spans : [];
    const next = spans.find(s => s.start >= sinceOpen && !used.has(s.id));
    // A new tray is a boundary even if a camera is still taking a picture.
    // A queued job has its own boundary, before the latest return to ready.
    if (!next && phase === "waiting" && sample?.until > now && sample.ready > tray) {
      tray = sample.ready;
      if (!beforeStart(now, tray).length) onreset();
    }
    const expected = signal || (phase === "moving" && missing);
    if (expected) {
      // A temporary read failure can clear while the cameras are still
      // following this job. Resume only the very same session and start.
      const current = spans.find(s => s.id === expected.id && s.start === expected.start);
      if (current) { signal = current; missing = null; }
      else if (expected.closing || next) {
        again(); onlost("A job signal ended without a matching finish.");
      } else {
        missing = expected; signal = null;
      }
    }
    if (!signal && next && phase !== "still") {
      if (phase === "moving" && Math.abs(now - (t - began) - next.start) > 3000) {
        again(); onlost("The program started a different job before the cameras saw a finish.");
      }
      used.add(next.id);
      if (used.size > 64) used.delete(used.values().next().value);
      signal = next;
      // Camera movement might have arrived first. Adopt that recording,
      // rather than creating a second one for the same attempt.
      if (phase === "waiting") begin(t, next, null, now);
      // Short jobs can end before the first ordinary motion sample. Keep
      // one spare without delaying or replacing any scheduled picture.
      if (next.end === undefined && !next.closing) {
        const mine = generation;
        inMotion().then(one => {
          if (one.ok && !over && mine === generation) early = one;
        }).catch(() => {});   // the ordinary samples still run
      }
    }
    if (signal?.closing && !lastPictures) lastPictures = finalPicture().catch(() => []);
    if (signal?.end !== undefined) {
      phase = "still"; onstill();
      return true;
    }
    return false;
  }

  function confirmTray(sample, now) {
    if (!trayMotion || phase !== "waiting" || !sample || sample.until <= now ||
        sample.stream !== trayMotion.stream || sample.ready !== trayMotion.ready ||
        !(sample.seen > trayMotion.at)) return;
    // The program was still ready *after* that movement. A later loss
    // must not compare the new tray with a picture of the old one.
    // Only the earlier look is covered. Never absorb a new camera start.
    calm = { ...last }; pending = null; hot = 0;
    tray = Math.max(tray, trayMotion.at);
    if (!before.length || before.some(p => p.at[0] < tray)) retryReady = true;
    trayMotion = null;
  }

  clock.onmessage = () => {
    if (over) return;
    const from = looked, lastTick = tick;
    looked = Date.now(); tick = performance.now();
    const delay = Math.max(looked - from, tick - lastTick), slept = delay > ASLEEP;
    if (delay > 500) ondelay({ ms: Math.ceil(delay), from, slept, phase });
    if (slept) { sinceOpen = looked; const lost = phase !== "waiting"; last = {}; again(); if (lost) onlost(); }
    const sample = timing(), live = sample && sample.until > looked;
    confirmTray(sample, looked);
    const fixed = roles();
    let blind = true; level = 0;
    for (const role of fixed) {
      const grey = eyes.grey(role, W, H); if (!grey) { delete last[role]; continue; }
      blind = false;
      if (last[role]) {
        const change = moved(last[role], grey, 11);
        // What this camera shows when nothing happens: grain and flicker. It is learned slowly while waiting and never while working.
        noise[role] = noise[role] === undefined ? change : change < noise[role] ? noise[role] * 0.8 + change * 0.2 : noise[role] * 0.985 + Math.min(change, 0.01) * 0.015;
        const all = phase === "waiting" && !live && !pending && calm[role] ? Math.max(change, moved(calm[role], grey, 11)) : change;          // also what came between two looks, or too slowly for one
        const motion = all - Math.min(noise[role] * 1.6, 0.012);
        if (phase === "waiting" && live && motion > start) arriving.add(role);
        level = Math.max(level, motion);
      }
      last[role] = grey;
    }
    if (over) return;
    const t = performance.now(), moving = level > start;
    const closing = observe(t);
    if (closing || blind) { quietSince = t; return ontick({ phase, blind, before, seconds: began ? since(began) : 0 }); }           // no picture is not a still picture
    hot = moving ? Math.min(hot + 1, 4) : Math.max(hot - 1, 0);
    if (phase === "waiting") {
      // A tray can change between two ticks on one camera and take another
      // few frames to reach the other. Allow an unchanged view once the
      // whole scene has been still for the normal quiet period.
      if (arriving.size && (fixed.every(role => arriving.has(role)) || (!moving && t - quietSince > QUIET))) arriving.clear();
      if (moving) {
        // Keep the first change after each set. A later look can be after
        // a queued start, even though the first change preceded it.
        for (const group of [before, previous]) {
          if (!group.length) continue;
          const info = validity.get(group);
          if (!info?.until && (!info || fixed.some(role => !info.frames[role] || changed(role, info.frames[role], last[role])))) {
            validity.set(group, { ...info, until: looked });
          }
        }
      }
      // Keep one possible start in memory while waiting for a heartbeat.
      // A fresh idle report rules out a job (e.g. the tray was replaced).
      // On silence keep the original views, even for a short job that has
      // already stopped moving before the heartbeat times out.
      if (live && !trayMotion && pending && pending.until !== sample.until) pending = null;
      if (live && moving && sample.seen !== undefined) {
        trayMotion = { stream: sample.stream, ready: sample.ready, at: looked };
        // One view can still show the old tray after a different camera
        // already shows the new one. Refresh the whole set on a quiet look.
        if (sample.ready && sample.ready === resetAt) retryReady = true;
      }
      if (live && moving && hot >= 2 && !pending) {
        // Use the actual preceding look. A ready photo can arrive between
        // these two looks, or still belong to the tray that just left.
        pending = { until: sample.until, at: from, quiet: t, before: beforeStart(from), early: take(false).catch(() => []) };
      }
      if (pending && moving) pending.quiet = t;
      if (!live && (hot >= 2 || pending)) begin(t, null, pending, from);
      else if (live && sample.ready > resetAt && taking !== generation) {
        // The program has returned to ready. Its tray can be different
        // from the still view just after the previous finish.
        resetAt = sample.ready; retryReady = false;
        keepBefore("ready");
      } else if (retryReady && live && sample.ready === resetAt && !moving && taking !== generation) {
        // Movement invalidated the ready picture. Try once on a quiet look at
        // this same tray. A pending camera job has its own before set.
        retryReady = false;
        keepBefore("retry");
      } else if (!moving && t - quietSince > QUIET && t - beforeAt > 2500) keepBefore();
      if (moving) quietSince = t;
    } else if (moving) {
      movedDuring = true;
      const pause = (t - quietSince) / 1000; if (pause > 0.6) pauses.push(+pause.toFixed(1));
      if (phase === "still") { phase = "moving"; onagain(); }
      quietSince = t;
      if (t - duringAt > (during.length ? 2000 + during.length * 1500 : 600)) keepDuring();
    } else if (!signal && phase === "moving" && t - quietSince > still * 1000) {
      if (missing && !movedDuring) {
        again(); onlost("The job signal dropped and the cameras saw no work.");
        return;
      }
      // It looks as it did at an earlier stop: whoever moved since then changed nothing, like a person who came to look. The time until they came was no pause of the robot's.
      const as = stops.find(one => roles().every(role => one.looks[role] && last[role] && moved(one.looks[role], last[role], 11) - Math.min(noise[role] * 1.6, 0.012) <= start));
      if (as) { pauses.length = as.pauses; quietSince = as.since; } else stops.push({ looks: { ...last }, pauses: pauses.length, since: quietSince });
      phase = "still"; onstill();
    }
    // The local start control must only offer the set a new job can use.
    const available = tray && phase === "waiting" ? beforeStart(looked, tray) : before;
    if (!over) ontick({ phase, blind, before: available, seconds: began ? since(began) : 0 });                  // asking for a picture can be what finds out that the camera is gone, and then the watching has ended
  };

  /** Ready for the next one. `pictures` were taken just now, while nothing moved. */
  function again(pictures = []) {
    // A delayed status update for a job already closed by the cameras must
    // never create a second run. A new start at the exact last end is valid.
    if (phase === "still") sinceOpen = Math.max(sinceOpen, signal?.end ?? Date.now() - (performance.now() - quietSince));
    finished = signal?.end && pictures.length ? finalLook : null;
    finalLook = null;
    generation++; pending = null; missing = null; signal = null; lastPictures = null; previous = []; phase = "waiting"; hot = 0; quietSince = performance.now();
    arriving.clear();
    tray = resetAt = 0; trayMotion = null; retryReady = false; early = null;
    // The last view is still a motion reference. It must never become another job's evidence.
    before = []; beforeAt = -1e9; calm = pictures.length ? { ...last } : {}; during = []; began = 0;
    if (pictures.length && !over) keepBefore("between");
  }

  return {
    get phase() { return phase; }, get pauses() { return [...pauses]; },
    get signal() { return signal; },
    /** Start the evidence capture when the program reports an edge.
     * The fixed 250 ms camera observer still owns movement, sleep and gap detection. */
    receive() {
      const now = Date.now(), t = performance.now();
      if (!over && Math.max(now - looked, t - tick) <= ASLEEP) {
        confirmTray(timing(), now);
        observe(t, now);
      }
    },
    async after() {
      const edge = signal, photos = await (lastPictures || (edge ? finalPicture() : take()));
      if (!edge) return photos;
      // An end frame can arrive after a tray reset even before the next
      // start. Do not let it enter this recording or the drift reference.
      const sample = timing(), index = sample?.spans.findIndex(one => one.id === edge.id);
      const next = index >= 0 && sample.spans[index + 1];
      const boundary = next ? next.ready ?? next.start : index >= 0 ? sample.ready : undefined;
      return photos.filter(p => p.at[0] >= edge.end && (boundary === undefined || p.at[1] < boundary));
    },
    /** When the last movement ended, in ms since 1970. */
    get quiet() { return signal?.end ?? Date.now() - (performance.now() - quietSince); },
    /** At most four of the pictures from on the way, evenly spread. */
    get during() {
      const belongs = one => one.at[0] >= signal.start && one.at[1] <= signal.end;
      const shots = signal ? during.filter(belongs) : during;
      if (signal && !shots.length && early && belongs(early)) return [early];
      const n = Math.min(4, shots.length);
      return Array.from({ length: n }, (_, i) => shots[Math.floor((i + 0.5) * shots.length / n)]);
    },
    again, stop() { over = true; clock.terminate(); },
  };
}
