/* The cameras, as this page sees them. Everything here is about honest pictures:
 *   - a picture is handed out only if a frame arrived after it was asked for;
 *   - its time is a pair [earliest, latest] for when the browser received that frame. The light hit the sensor a little
 *     earlier, by a delay no browser reports;
 *   - a camera that stopped, froze or went dark says so by itself. */

// ideal, never exact: a camera that cannot do this still opens and says what it really gives. resizeMode none asks for a real
// camera mode, not a crop or an enlargement made by the browser. 30 a second on purpose: raw 720p cannot go that fast over USB 2,
// so the camera has to compress, which leaves room for the next camera on the same hub. The smaller size stays above 640 x 480,
// because up to there Chrome on Linux prefers raw pictures.
const mode = (width, height) => ({ width: { ideal: width }, height: { ideal: height }, frameRate: { ideal: 30 }, resizeMode: { ideal: "none" } });
const WANT = mode(1280, 720), LESS = mode(800, 600);
const PATCH = 96;                       // three unscaled windows are compared; scaling would average the sensor's noise away
const PERSONAL = /facetime|built[ -]?in|internal camera|integrated|iphone|ipad|android|phone camera|pixel [0-9]|desk ?view|continuity|laptop|surface camera|virtual|obs|snap ?camera|mmhmm|ndi|epoccam|camo/i;

/** Chrome adds the maker's numbers to a camera's name. A person never sees them, and one name must be the same name everywhere. */
const plain = label => String(label || "").replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, "");
const now = () => performance.now();
const epoch = t => Date.now() - (now() - t);      // taken fresh each time: performance.now() may stand still while a computer sleeps
const wait = ms => new Promise(done => setTimeout(done, ms));
const within = (promise, ms) => Promise.race([promise, wait(ms).then(() => { throw Object.assign(new Error("no answer"), { name: "TimeoutError" }); })]);
// How many pictures a camera has given so far. Chrome counts by itself, also behind other windows. Firefox and Safari say 0 for a
// live camera and only tell through a callback per picture, so both are kept and the larger one counts.
// `before` are those that came through an earlier video of the same camera.
const counted = cam => { const q = cam.video.getVideoPlaybackQuality && cam.video.getVideoPlaybackQuality(); return q && q.totalVideoFrames ? cam.before + q.totalVideoFrames : 0; };
const frames = cam => Math.max(cam.before + cam.given, counted(cam));
/** After a standstill only the third new picture counts. A single one may trickle in, and a new video may begin with one that the camera took long ago. */
const goes = cam => !cam.stuck || frames(cam) - cam.stuck > 2;

/** What went wrong, as far as the browser tells us, and what to do about it. */
export function explain(error) {
  const name = (error && error.name) || "Error", message = String((error && error.message) || "");
  const out = (code, say, again) => Object.assign(new Error(say), { told: true, code, again: !!again, detail: name + ": " + message });
  if (error && error.told) return error;
  if (!isSecureContext || !navigator.mediaDevices) return out("address", "This browser does not allow cameras on this page. Open Station in Chrome, Edge or Firefox.");
  if (name === "NotAllowedError" && /system/i.test(message)) return out("computer", "This computer does not let the browser use cameras. Allow the browser under Camera in the computer's privacy settings, then start the browser again.");
  if (name === "NotAllowedError" && /dismiss/i.test(message)) return out("unanswered", "The browser's question was closed without an answer. Press the button again and choose Allow.", true);
  if (name === "NotAllowedError" || name === "SecurityError") return out("blocked", "The browser is blocking cameras for this page. Click the camera sign next to the address, choose Allow, and load the page again.", true);
  if (name === "NotFoundError") return out("none", "No camera was found. Check that one is plugged in, and that this computer lets the browser use cameras.", true);
  if (name === "OverconstrainedError") return out("gone", "That camera is not plugged in.", true);
  if (name === "NotReadableError" && /in use/i.test(message)) return out("busy", "Another program is using this camera. Close that program and try again.", true);
  if (name === "NotReadableError") return out("refused", "This camera did not open. Another program may be using it, or too many cameras share one USB hub. Close other camera programs, or plug it straight into the computer.", true);
  if (name === "AbortError" || name === "TimeoutError") return out(error.silent ? "silent" : "slow", "This camera did not start. Unplug it, plug it in again and try once more.", true);
  return out("unknown", "This camera did not open (" + name + ").", true);
}

const starting = new Set();             // a live stream can still be waiting for play or resize
const turnedOff = () => Object.assign(new Error("The cameras were turned off meanwhile."), { told: true, code: "off", again: true });
const cams = new Map();                  // role, or the device id while it has no role yet → camera
const own = new Map(), opening = new Set();   // role → {device, label}: the cameras of this station, also the ones that are not on
let assignedOnly = false;
let turning = null, era = 0, made = 0;        // the station's cameras are being turned on; how often everything was turned off; how many streams there were
const listeners = { state: new Set(), change: new Set() };
const tell = (what, ...rest) => { for (const fn of [...listeners[what]]) try { fn(...rest); } catch (error) { console.error(error); } };

function element(stream) {
  const el = document.createElement("video");
  el.muted = true; el.playsInline = true; el.srcObject = stream;        // no `autoplay`: on a Mac that saves power, Safari lays dark controls over such a video
  return el;
}

/** Keep a video going. Browsers pause one that changes its place in the page, or that they think nobody looks at. */
function goOn(el, cam) {
  el.addEventListener("pause", () => setTimeout(() => { if (cam && !cam.stopped && el.srcObject && el.isConnected && el.paused) el.play().catch(() => {}); }, 0));
}

/** The video that this page reads a camera from, in place of the one before. It has to be in the page to be told about new frames, so it sits unseen in the
 *  corner. The visible ones are copies. */
function read(cam) {
  const el = element(cam.stream), old = cam.video;
  Object.assign(el.style, { position: "fixed", right: "0", bottom: "0", width: "2px", height: "2px", opacity: ".01", pointerEvents: "none" });
  document.body.append(el); goOn(el, cam);
  if (old) { cam.before = frames(cam); old.srcObject = null; old.remove(); }
  cam.video = el; cam.given = 0;
  if (el.requestVideoFrameCallback) { const each = (t, info) => { if (cam.stopped || cam.video !== el) return; cam.given = info.presentedFrames; el.requestVideoFrameCallback(each); }; el.requestVideoFrameCallback(each); }
  return el.play();
}

async function begin(stream, more) {
  const track = stream.getVideoTracks()[0];
  const cam = { n: ++made, stream, track, before: 0, small: document.createElement("canvas"), label: plain(track.label), state: "on", since: Date.now(), seen: { n: 0, t: now() }, ...more };
  let cancel;
  const closed = new Promise((resolve, reject) => { cancel = () => { stop(cam); reject(turnedOff()); }; });
  starting.add(cancel);
  try {
    await within(Promise.race([read(cam), closed]), 10000).catch(error => {                                // the camera is on, but this browser shows a video only after a click
      throw error.name === "NotAllowedError" ? Object.assign(new Error("The browser waits for a click before it shows a camera. Press the button once more."), { told: true, code: "tap", again: true }) : error;
    });
    if (!cam.video.videoWidth) await within(Promise.race([new Promise(done => cam.video.addEventListener("resize", done, { once: true })), closed]), 6000);
  } catch (error) { if (!cam.stopped) stop(cam); throw error; } finally { starting.delete(cancel); }
  cam.seen = { n: frames(cam), t: now(), changed: now(), print: null };
  track.addEventListener("ended", () => set(cam, "lost"));
  return cam;
}

function stop(cam) { cam.stopped = true; cam.stream.getTracks().forEach(track => track.stop()); cam.video.srcObject = null; cam.video.remove(); if (cam.end) cam.end(); }

function set(cam, state) {
  if (cam.stopped || cam.state === state) return;
  cam.state = state; cam.since = Date.now();
  tell("state", cam.key, state, cam); tell("change");
}

/** The plugged-in camera that this one is: by its id, or by its name as long as no other camera of the station could be meant by it.
 *  Of two alike, a missing one must never be replaced by its twin. */
function meant(list, { device, label }, role, strict = false) {
  if (strict) list = list.filter(one => !one.personal && !one.nameless);
  const here = list.find(one => one.id === device); if (here) return here;
  // A replacement camera can share the old model name. It needs its own
  // installation reference. Never silently inherit approvals from that name.
  if (strict) throw Object.assign(new Error("Check the assigned work camera. Choose it again if it changed."), { told: true, code: "gone" });
  const others = [...own].filter(([other]) => other !== role).map(([, one]) => one);
  const free = list.filter(one => one.label === plain(label) && !others.some(other => other.device === one.id));
  const alike = others.some(other => plain(other.label) === plain(label) && !list.some(one => one.id === other.device));
  if (free.length === 1 && !alike) return free[0];
  throw free.length ? Object.assign(new Error("Two cameras have this name. Say which one it is."), { told: true, code: "which" }) : Object.assign(new Error("This camera is not plugged in."), { told: true, code: "gone", again: true });
}

/** From when on a camera has to answer, and how long it has, in ms. 0 while the person may still be asked: they may take their time. Not every browser says
 *  whether it has their yes. It shows in the names of the cameras then, but such a browser may be asking about this one camera, so it has twice as long. */
async function patience() {
  if (await eyes.allowed() === "granted") return eyes.limit;
  return (await eyes.list().catch(() => [])).some(one => !one.nameless) ? 2 * eyes.limit : 0;
}

/** What comes of asking for a camera. One that never answers is given up, or the others would wait for it. */
async function answer(asked) {
  let over = false, since = 0, most = 0; const done = asked.then(() => { over = true; }, () => { over = true; });
  for (;;) {
    await Promise.race([done, wait(300)]);
    if (over) return asked;
    if (!since && (most = await patience())) since = now();
    if (since && now() - since > most) { asked.then(late => late.getTracks().forEach(track => track.stop()), () => {}); throw Object.assign(new Error("no answer"), { name: "TimeoutError", silent: true }); }
  }
}

async function openDevice(id) {
  let last; const tried = [], since = era;
  for (const [name, want, pause] of [["1280 x 720", WANT, 0], ["1280 x 720 again", WANT, 700], ["800 x 600", LESS, 300]]) {
    if (pause) await wait(pause);
    if (since !== era) throw turnedOff();
    tried.push(name);
    try {
      const stream = await answer(navigator.mediaDevices.getUserMedia({ audio: false, video: { ...want, ...(id ? { deviceId: { exact: id } } : {}) } }));
      if (since !== era) { stream.getTracks().forEach(track => track.stop()); throw turnedOff(); }
      const track = stream.getVideoTracks()[0], device = track.getSettings().deviceId;
      if (id && device && device !== id) {
        stream.getTracks().forEach(one => one.stop());
        throw Object.assign(new Error("The camera changed. Choose it again."), { told: true, code: "gone" });
      }
      const cam = await begin(stream, { device, tried });
      if (since !== era) { stop(cam); throw turnedOff(); }
      return cam;
    } catch (error) { last = explain(error); if (!["refused", "slow", "busy"].includes(last.code)) break; }
  }
  throw last;
}

/** The first frame that reached the browser at or after `after`; use() runs while that frame is the current one. Null when time is up. */
function nextFrame(cam, after, deadline, use) {
  const v = cam.video, began = now();
  return new Promise(done => {
    let over = false, handle = 0, timer = 0, seen = counted(cam), quiet = began, before = began, picture = null;
    const detach = () => { over = true; clearTimeout(timer); if (handle) v.cancelVideoFrameCallback(handle); };
    const finish = found => {
      detach();
      try { if (found) use(); }
      catch { found = null; }       // A frame can disappear between the callback and drawImage.
      done(found);
    };
    const current = () => {
      if (over) return false;
      if (cam.stopped || cam.track.readyState !== "live" || now() >= deadline) { finish(null); return false; }
      if (v === cam.video) return true;
      // The same live camera now has a new video. Wait for a fresh frame on that one, keeping the original deadline.
      detach(); done(nextFrame(cam, after, deadline, use)); return false;
    };
    const onFrame = (t, info) => {
      if (!current()) return;
      const exact = typeof info.captureTime === "number" && info.captureTime > 0;
      const lo = exact ? info.captureTime : before, hi = exact ? info.captureTime : now(); before = now();
      if (lo >= after && goes(cam)) finish({ lo, hi }); else handle = v.requestVideoFrameCallback(onFrame);
    };
    if (v.requestVideoFrameCallback) handle = v.requestVideoFrameCallback(onFrame);
    (function look() {
      if (!current()) return;
      const t = now(), n = counted(cam);
      // The callbacks do the work while they come. A page behind another one gets none or few, and a sleeping display can silence
      // them too, so after a moment without one look for a new picture directly.
      if (v.requestVideoFrameCallback && document.visibilityState === "visible" && t - began < 1200) { seen = n; quiet = t; picture = null; }
      else if (n) {                      // two more than at the last quiet look, because the picture can lag the counter by one
        if (n - seen >= 2 && quiet >= after && goes(cam)) return finish({ lo: quiet, hi: t });
        if (n - seen >= 2 || quiet < after) { seen = n; quiet = t; }
      } else {                           // no counter at all: a picture that changed is a new picture
        const print = windows(cam.video), changed = picture && !same(print, picture);
        if (changed && quiet >= after && goes(cam)) return finish({ lo: quiet, hi: t });
        if (!picture || changed || quiet < after) { picture = print; quiet = t; }
      }
      timer = setTimeout(look, 40);
    })();
  });
}

// A synchronous scratch surface. getImageData gives each caller its own snapshot.
let patches;
function windows(v) {
  if (!patches) {
    const pad = document.createElement("canvas");
    pad.width = 3 * PATCH; pad.height = PATCH;
    patches = pad.getContext("2d", { willReadFrequently: true });
  }
  const g = patches, w = v.videoWidth, h = v.videoHeight;
  g.clearRect(0, 0, 3 * PATCH, PATCH);
  [[w / 2, h / 2], [w / 5, h / 5], [w * 4 / 5, h * 4 / 5]].forEach(([x, y], i) => g.drawImage(v, Math.round(x - PATCH / 2), Math.round(y - PATCH / 2), PATCH, PATCH, i * PATCH, 0, PATCH, PATCH));
  return g.getImageData(0, 0, 3 * PATCH, PATCH).data;
}
/** Compare every pixel when the smaller windows match. One scratch canvas per camera check. */
export function frameSum(v, c) {
  const used = c.width === v.videoWidth && c.height === v.videoHeight;
  if (!used) { c.width = v.videoWidth; c.height = v.videoHeight; }
  const g = c.getContext("2d", { willReadFrequently: true });
  if (used) g.clearRect(0, 0, c.width, c.height);
  g.drawImage(v, 0, 0);
  const all = new Uint32Array(g.getImageData(0, 0, c.width, c.height).data.buffer); let sum = 0;
  for (let i = 0; i < all.length; i += 1) sum = (Math.imul(sum, 31) + all[i]) | 0;
  return sum;
}
const same = (a, b) => { for (let i = 0; i < a.length; i += 1) if (a[i] !== b[i]) return false; return true; };
/** Nothing was drawn at all: the video has no picture to show at this moment. That says nothing about the light. */
const empty = print => !print.some((value, i) => i % 4 === 3 && value);

/** Every two seconds: is each camera still sending, does its picture still change, and is there any light. */
function watch() {
  let canvas;
  for (const cam of cams.values()) {
    if (cam.stopped || cam.state === "lost" || opening.has(cam.key)) continue;
    const n = frames(cam), t = now(), was = cam.seen;
    if (cam.track.readyState !== "live") { set(cam, "lost"); continue; }
    const print = n && n === was.n ? null : windows(cam.video);
    if (!print || empty(print)) {
      const quiet = t - was.t, tried = t - cam.renewed;
      // WebKit can leave even a replacement video on its first frame. Try once more after three looks so a waiting
      // practice photo can still arrive. Then leave ten seconds between tries. Always reuse the same stream.
      const retry = cam.repairs === 1 ? 5500 : 10000;
      if (!document.hidden && quiet > 3000 && !(tried < retry)) {
        cam.renewed = t; cam.repairs = (cam.repairs || 0) + 1; cam.stuck = n; read(cam).catch(() => {});
      }
      else if (quiet > (document.hidden ? 15000 : 5000) && !(tried < 1500)) { if (cam.state !== "frozen") cam.stuck = n; set(cam, "frozen"); }
      continue;
    }
    if (!goes(cam)) { cam.seen = { ...was, n }; continue; }
    cam.stuck = 0; cam.repairs = 0;
    cam.fps = n > was.n && t > was.t ? (n - was.n) / (t - was.t) * 1000 : null;
    let lo = 255, hi = 0;
    for (let i = 1; i < print.length; i += 4) { if (print[i] < lo) lo = print[i]; if (print[i] > hi) hi = print[i]; }
    // New frames, but the same pixels to the last one. A camera that has shown its noise for twenty seconds on end and then shows
    // none is stuck. One that has been this still before and moved again by itself is just a clean camera, and is never accused again.
    const alike = was.print && same(print, was.print);
    if (alike && !canvas) canvas = document.createElement("canvas");
    const sum = alike ? frameSum(cam.video, canvas) : null, still = alike && (was.sum === null || was.sum === sum);
    if (still) cam.streak = 0;
    else { cam.streak = (cam.streak || 0) + 1; if (cam.streak >= 10) cam.noisy = true; if (t - was.changed > 6000) cam.clean = true; }
    cam.seen = { n, t, changed: still ? was.changed : t, print, sum };
    set(cam, hi < 16 ? "dark" : cam.noisy && !cam.clean && t - cam.seen.changed > 12000 ? "frozen" : "on");
  }
}
setInterval(watch, 2000);

// A camera that was unplugged and is back opens again by itself, if it is one of this station's. Nothing else is ever opened alone.
// One plug makes several events, and Firefox tells nothing until its page is in front again.
let settling = 0;
function plugged() {
  clearTimeout(settling);
  settling = setTimeout(async () => {
    tell("change");                      // one after another: together they would fight for the hub
    for (const role of [...own.keys()]) if (!eyes.has(role)) await eyes.reopen(role).catch(() => {});
  }, 500);
}
if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) navigator.mediaDevices.addEventListener("devicechange", plugged);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible" && [...own.keys()].some(role => !eyes.has(role))) plugged(); });

export const eyes = {
  limit: 20000,                          // ms. Most cameras answer within three seconds, some need ten

  /** Has this browser already been told yes? "granted", "denied" or "prompt". Firefox and Safari may not say. */
  async allowed() { try { return (await navigator.permissions.query({ name: "camera" })).state; } catch { return "prompt"; } },

  /** The cameras plugged in. Two of one model have one name; `twins` counts them, so the page can show both pictures and ask. */
  async list() {
    if (!navigator.mediaDevices) return [];
    const all = (await within(navigator.mediaDevices.enumerateDevices(), 5000)).filter(one => one.kind === "videoinput" && one.deviceId);
    return all.map(one => ({ id: one.deviceId, label: plain(one.label) || "Camera", model: one.label, nameless: !one.label, twins: all.filter(other => other.label === one.label).length, personal: PERSONAL.test(one.label) }));
  },

  /** First use, from a click. The browser asks once. Leaves open only cameras that belong to a station, unless there is nothing else. */
  async ask() {
    let first;
    try { first = await openDevice(null); } catch (error) {
      const no = explain(error), rest = no.code === "silent" ? await this.list() : [];
      if (rest.length > 1 && !rest.every(one => one.nameless)) return rest;                           // the browser chose one that never answers. The others are asked for by name
      throw no;
    }
    const list = await this.list(), work = list.filter(one => !one.personal);
    const known = list.find(one => one.id === first.device);
    if (known && known.personal && work.length) { stop(first); await wait(150); } else keep(first.device, first);
    return list;
  },

  /** Open one camera. `key` is its role, or its device id while it has none. */
  async open(key, { device, role } = {}) {
    const old = cams.get(key); if (old && !old.stopped && old.state !== "lost") return old;
    const cam = await openDevice(device || key).catch(error => { throw explain(error); });
    if (old) stop(old);
    return keep(key, Object.assign(cam, { role }));
  },

  /** Open the cameras this station uses, one after another, by id or by a name only one camera has. */
  openStation(parts, strict = false) { return turning = turning || this.each(parts, strict).finally(() => { turning = null; }); },
  async each(parts, strict = false) {
    const since = era, out = {}, wanted = Object.entries(parts).filter(([name, part]) => name.startsWith("camera:") && !part.gone && part.source && part.source.kind === "browser").map(([name, part]) => [name.slice(7), part]);
    assignedOnly = strict;
    own.clear(); for (const [role, part] of wanted) own.set(role, this.has(role) ? cams.get(role) : { device: part.source.device, label: part.label });
    const before = new Set(cams.keys()), hidden = () => list.every(one => one.nameless); let list = await this.list(), asked = false;
    for (const [role, part] of wanted) {
      if (since !== era) break;                                                                  // everything was turned off, or another station is open now
      if (this.has(role)) { out[role] = cams.get(role); continue; }
      // Browsers hide their cameras until they have the person's yes, and Safari forgets the yes with every load of the page. So ask for
      // this station's own camera by the id it had, and no other one lights up. Only when that id is gone, ask for any.
      if (strict && (!part.source.device || PERSONAL.test(part.label || ""))) {
        out[role] = Object.assign(new Error("Choose a dedicated work camera."), { told: true, code: "gone" });
        continue;
      }
      if (hidden() && !asked) {
        let no = null; asked = true;
        try { out[role] = await this.open(role, { device: part.source.device, role }); } catch (error) { no = error; }
        if (since !== era) break;
        if (!strict && no && no.code === "gone") { try { await this.ask(); no = null; } catch (error) { no = error; } }
        list = await this.list();
        if (since !== era) break;
        if (strict && !no && (out[role]?.device !== part.source.device || PERSONAL.test(out[role]?.label || ""))) {
          this.close(role);
          no = Object.assign(new Error("Check the assigned work camera."), { told: true, code: "gone" });
          delete out[role];
        }
        if (no && hidden()) { for (const [other] of wanted) out[other] = out[other] || no; break; }                    // the answer was no, and that goes for all of them
        if (no) out[role] = no;
        if (out[role]) continue;
      }
      try {
        const { id } = meant(list, own.get(role), role, strict);
        if (cams.has(id) && !before.has(id)) { this.name([[id, role]]); out[role] = cams.get(role); } else out[role] = await this.open(role, { device: id, role });
      } catch (error) { out[role] = error; }
    }
    for (const [role, one] of Object.entries(out)) if (one.code === "silent" && since === era) try { out[role] = await this.open(role, { device: meant(list, own.get(role), role, strict).id, role }); } catch (error) { out[role] = error; }      // the others are on: once more
    if (since !== era) return {};
    for (const [key, cam] of [...cams]) if (!cam.role && !before.has(key)) { stop(cam); cams.delete(key); }                // opened by the browser's question only
    for (const [role, one] of Object.entries(out)) if (one.code === "off") delete out[role];
    tell("change");
    return out;
  },

  /** Get one of this station's cameras back, also one that has not been on since the page was loaded. */
  async reopen(key) {
    if (turning) { await turning.catch(() => {}); if (this.has(key)) return cams.get(key); }              // a plug event while they are being turned on: this one has its turn already
    const cam = cams.get(key), mine = cam || own.get(key); if (!mine || opening.has(key)) return cam;
    // Enumeration and device release may take seconds. Do not reopen the
    // old device after the key was removed, reassigned or moved to a new station.
    const since = era, current = () => since === era && (cams.get(key) || own.get(key)) === mine;
    opening.add(key);
    try {
      const list = await this.list();
      if (!current()) throw turnedOff();
      const { id } = meant(list, mine, key, assignedOnly);
      if (cam && cam.track.readyState === "live") { cam.track.stop(); await wait(400); }                    // one that hangs starts afresh only when nobody holds it any more
      if (!current()) throw turnedOff();
      const fresh = await openDevice(id);
      if (!current()) { stop(fresh); throw turnedOff(); }
      if (cam) stop(cam);
      keep(key, Object.assign(fresh, { role: cam ? cam.role : key }));
      tell("state", key, "on", fresh);
      return fresh;
    } catch (error) { throw explain(error); } finally { opening.delete(key); }
  },

  /** Give open cameras their roles, [[key, role], …], all at once because two of them may swap places. With its device id for a role it has none again. */
  name(pairs, strict = assignedOnly) {
    assignedOnly = strict;
    const found = pairs.map(([key, role]) => [cams.get(key), role]).filter(([cam]) => cam);
    for (const [cam] of found) { cams.delete(cam.key); own.delete(cam.key); }
    for (const [cam, role] of found) { const old = cams.get(role); if (old) stop(old); cam.role = role === cam.device ? undefined : role; keep(role, cam); }
  },

  keepRoles(roles) {
    // Even a camera missing at startup can be waiting for a plug event.
    for (const role of new Set([...own.keys(), ...this.roles()])) if (!roles.includes(role)) this.close(role);
  },
  close(key) { own.delete(key); const cam = cams.get(key); if (cam) { stop(cam); cams.delete(key); tell("change"); } },
  async closeAll() {
    era++; assignedOnly = false; own.clear();
    for (const cancel of starting) cancel();
    starting.clear();
    for (const cam of cams.values()) stop(cam);
    cams.clear(); tell("change"); await wait(50);
  },

  get: key => cams.get(key),
  has: key => cams.has(key) && cams.get(key).state !== "lost",
  ready(key) {
    const cam = cams.get(key);
    return !!cam && !cam.stopped && cam.state === "on" && cam.track.readyState === "live" && cam.video.videoWidth > 0;
  },
  keys: () => [...cams.keys()],
  roles: () => [...cams.values()].filter(cam => cam.role).map(cam => cam.role),
  on(what, fn) { listeners[what].add(fn); return () => listeners[what].delete(fn); },

  /** Something to show: a new video element playing this camera. */
  video(key) { const cam = cams.get(key), el = element(cam ? cam.stream : null); el.setAttribute("aria-hidden", "true"); goOn(el, cam); el.play().catch(() => {}); return el; },

  /** A retired preview must not keep playing. The hidden camera reader and tracks stay on. */
  releasePreviews(container) {
    for (const video of container.querySelectorAll("video")) {
      video.pause();
      video.srcObject = null;
    }
  },

  /** One picture with its capture interval, or {ok: false, say}. Only a view check can request just the canvas. */
  async still(key, { settle = 200, limit = document.hidden ? 12000 : 5000, quality = 0.9, wide = Infinity, pixels = true, inspectOnly = false, onFrame } = {}) {
    const cam = cams.get(key); if (!cam) return { ok: false, camera: key, say: "This camera is not on." };
    if (cam.track.readyState !== "live") { set(cam, "lost"); return { ok: false, camera: key, say: "This camera was unplugged." }; }
    const asked = now();
    let canvas;
    const frame = await nextFrame(cam, asked + settle, asked + limit, () => {
      const v = cam.video, share = Math.min(1, wide / v.videoWidth);
      const w = Math.round(v.videoWidth * share), h = Math.round(v.videoHeight * share);
      if (!w || !h) throw new Error("No picture");
      // Only JPEG-only callers can borrow the encoder. It is unavailable until toBlob finishes.
      canvas = (!pixels && cam.encoder) || document.createElement("canvas");
      if (!pixels) cam.encoder = null;
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      const g = canvas.getContext("2d");
      g.clearRect(0, 0, w, h);
      g.drawImage(v, 0, 0, w, h);
      onFrame?.(key);
    });
    if (!frame) return { ok: false, camera: key, say: "This camera has stopped sending pictures. Unplug it and plug it in again." };
    if (inspectOnly && pixels) return { ok: true, camera: key, canvas, at: [epoch(frame.lo), epoch(frame.hi)] };
    const blob = await new Promise(done => canvas.toBlob(done, "image/jpeg", quality));
    if (!blob) return { ok: false, camera: key, say: "The browser could not save this picture." };
    const shot = { ok: true, camera: key, blob, width: canvas.width, height: canvas.height, at: [epoch(frame.lo), epoch(frame.hi)], state: cam.state };
    if (pixels) shot.canvas = canvas;
    else if (!cam.stopped && !cam.encoder) cam.encoder = canvas;
    return shot;
  },

  /** All of them at once. Separate cameras are never exactly in step; `spread` says by how much, in ms. */
  async stills(keys = [...cams.keys()], options) {
    const all = await Promise.all(keys.map(key => this.still(key, options))), times = all.filter(one => one.ok).flatMap(one => one.at);
    all.spread = times.length ? Math.max(...times) - Math.min(...times) : null;
    return all;
  },

  /** A small grey copy of the current frame, for noticing movement. Null when there is no picture. */
  grey(key, w = 96, height = 54) {
    const cam = cams.get(key); if (!cam || cam.state === "lost" || !cam.video.videoWidth) return null;
    const c = cam.small; if (c.width !== w || c.height !== height) { c.width = w; c.height = height; }
    const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(cam.video, 0, 0, w, height);
    const data = g.getImageData(0, 0, w, height).data, out = new Uint8ClampedArray(w * height);
    for (let i = 0, j = 0; i < out.length; i++, j += 4) out[i] = (data[j] * 77 + data[j + 1] * 150 + data[j + 2] * 29) >> 8;
    return out;
  },
};

function keep(key, cam) {
  const before = cams.get(key); if (before && before !== cam && !before.stopped) stop(before);              // or it would stay on with nobody holding it
  cam.key = key; cams.set(key, cam); if (cam.role && cam.device) own.set(cam.role, { device: cam.device, label: cam.label });
  tell("change"); return cam;
}
