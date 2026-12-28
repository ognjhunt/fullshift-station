/* The watching. It goes on behind every screen once Fullshift has passed the example photos: something moves, it stops, the photos are taken
 * and sent. Use a matching signal pair when available, otherwise follow visible movement. */
import { eyes } from "./eyes.js";
import { call, last, onState, page, report, tab } from "./page.js";
import { Recording } from "./runs.js";
import { prepare } from "./sight.js";
import { drift } from "./drift.js";
import { file } from "./ui.js";
import { cameraKey, fixedRoles, rolesOf, stayAwake, turnOnQuietly } from "./views.js";
import { inspectViews, watch } from "./watch.js";

/** What the page shows of it. `phase`: "off", "elsewhere" (another window watches), "waiting" or "working". `hidden`: {role: why} of cameras that do not show it all.
 *  `why`: what keeps this window from watching. `blind`: it would watch, but no camera shows the work. `unsaved`: why the last job was not kept, until the next one is. */
export const shift = { phase: "off", since: 0, hidden: {}, why: "", blind: false, unsaved: "" };
const listeners = new Set();
export const onShift = fn => { listeners.add(fn); return () => listeners.delete(fn); };
const tell = more => { Object.assign(shift, more); for (const fn of [...listeners]) try { fn(); } catch (error) { report(error); } };

const said = error => error.told ? error.message : (report(error), "Something went wrong on this page.");

/** The cameras a job can be seen with: they stand still, they send pictures, and these show the work. With none of them nobody watches, and that time is told. */
const NOTHING = ["dark", "covered", "other"];
const seeing = () => fixedRoles(page.state).filter(role => eyes.has(role) && eyes.get(role).state === "on" && !NOTHING.includes(shift.hidden[role]));

let going = null, asking = false, tried = 0, blindSince = null;       // from when on no camera showed the work. The next look tells it, however short it was
// Report missed sampling intervals in the existing heartbeat. A page behind another one may
// have many delays. Keep one count and worst interval, with no new timer or network retry.
let delayed, delayHome;
const combine = (a, b) => !a || !b ? a || b :
  { count: a.count + b.count, worst: Math.max(a.worst, b.worst) };
last.words = () => ({ since: blindSince, delayed });

/** Tell the program that this window sees the work, and since when it had not. What does not arrive is told the next time. */
async function here() {
  const since = blindSince, sending = delayed, home = page.state.home; blindSince = null; delayed = undefined;
  try {
    return (await call("watch.look", { tab, since, delayed: sending, fault: !!shift.unsaved,
      hidden: rolesOf(page.state).filter(role => !eyes.has(role) || eyes.get(role).state !== "on" || shift.hidden[role]) })).mine;
  } catch (error) {
    if (page.state.home === home) { blindSince = since || blindSince; delayed = combine(sending, delayed); }
    throw error;
  }
}

/** Begin or end, as things are now. Called whenever anything changed. */
async function check() {
  const state = page.state, other = state && state.watch && state.watch.tab !== tab;
  if (state && delayHome !== state.home) { delayed = undefined; delayHome = state.home; }
  const able = state && state.station && state.step === "watch" && (!state.fullshift.scheduled || state.fullshift.monitoring) && !other && fixedRoles(state).some(role => eyes.has(role));
  const key = able ? JSON.stringify([state.home, state.hardware?.id, state.hardware?.cycle, state.fullshift.setup.number, cameraKey(state)]) : "";
  if (going && going.key !== key) { going.stop(); going = null; if (!able) blindSince = blindSince || new Date().toISOString(); }
  if (!able) {
    if (state && state.step === "watch" && (!state.fullshift.scheduled || state.fullshift.monitoring) && !other && Date.now() - tried > 15000) { tried = Date.now(); turnOnQuietly(); }
    return tell({ phase: other ? "elsewhere" : "off", hidden: {}, blind: false });
  }
  if (going || asking) return;
  asking = true;
  try {
    const mine = await here();
    if (cameraKey(page.state) !== cameraKey(state)) { queueMicrotask(check); return; }
    if (mine) going = begin(key, page.state);
    else tell({ phase: "elsewhere" });
  }
  catch (error) { tell({ phase: "off", why: said(error) }); setTimeout(check, 10000); } finally { asking = false; }
}
onState(state => {
  check();
  if (state?.timing) going?.receive();
});
eyes.on("change", check);

function begin(key, state) {
  const { longest_pause_s, practice } = state.fullshift.setup, awake = stayAwake();
  // An approved setup has no separate practice recording. Keep the first
  // ordinary pair in memory for the same camera drift check during this shift.
  const reference = new Map(), ready = new Map(), compare = drift();
  let initial = [];
  let run = null, turn = 0, told = Date.now(), seen = 0, busy = false, unsure = {};          // {role: how many looks in a row were not sure that it still shows this place}

  // Waiting too short shows one job as two, and everybody sees that. Waiting too long melts two jobs into one, and nobody sees that. So rather a little too short.
  const watching = watch({ roles: seeing, timing: () => page.state?.timing,
    needsPixels: () => !practice && fixedRoles(page.state).some(role => !reference.has(role)),
    still: Math.min(90, Math.max(4, longest_pause_s * 1.6)),
    onstart(before, buffered) { initial = before; run = new Recording("work"); run.start(before, buffered?.at).catch(() => {}); tell({ phase: "working", since: watching.signal?.start ?? buffered?.at ?? Date.now() }); },            // what went wrong here comes out at the end
    async onstill() {
      const mine = ++turn, signal = watching.signal?.id, ended = new Date(watching.quiet).toISOString(), after = await watching.after();
      if (mine !== turn || !run) return;                                   // it went on before the photos were there: still the same job
      const firstViews = initial; initial = [];
      if (!practice) {
        for (const photo of after) {
          if (!fixedRoles(page.state).includes(photo.camera)) continue;
          const first = firstViews.find(p => p.camera === photo.camera);
          if (first?.canvas && photo.canvas && !reference.has(photo.camera)) {
            try { reference.set(photo.camera, [prepare(first.canvas), prepare(photo.canvas)]); }
            catch (error) { report(error); }
          }
        }
      }
      const one = run, during = watching.during; run = null;
      watching.again(after); seen = Date.now(); tell({ phase: "waiting", captured: false });
      try {
        one.add("during", during); one.add("after", after).catch(() => {}); await look(after).catch(report);
        // A start and finish delivered together may leave no observation
        // of the work between them. Report the missed view to Fullshift.
        const missed = signal && !during.length && fixedRoles(state)[0];
        const unseen = rolesOf(state).filter(role => role === missed || !firstViews.some(p => p.camera === role) ||
          !after.some(p => p.camera === role) || eyes.get(role)?.state !== "on" || shift.hidden[role]);
        await one.finish({ ended, signal, unseen });
        tell({ unsaved: "" });
      } catch (error) { lose(one, said(error)); }
    },
    onagain() { turn += 1; },
    onlost(reason) { const one = run; run = null; initial = []; turn += 1; tell({ phase: "waiting", captured: false }); if (one) lose(one, reason || "The computer was asleep in the middle of it."); },
    ondelay({ ms, from, slept, phase }) {
      // A recording interrupted by sleep already reports the gap from its own, earlier start.
      if (slept && phase === "waiting") blindSince = blindSince || new Date(from).toISOString();
      const one = { count: 1, worst: ms };
      delayed = combine(delayed, one);
      tell({ delays: combine(shift.delays, one) });
    },
    onreset() { if (shift.captured) tell({ captured: false }); },
    ontick({ phase, blind, before }) {
      if (phase === "waiting") {
        const captured = !blind && before.length > 0 && rolesOf(page.state).every(role =>
          eyes.get(role)?.state === "on" && before.some(photo => photo.camera === role));
        if (captured !== shift.captured) tell({ captured });
      }
      const t = Date.now(); if (blind !== shift.blind) tell({ blind });
      if (blind) blindSince = blindSince || new Date(t).toISOString();
      else if (blindSince || t - told > 10000) { told = t; here().then(mine => { if (!mine) check(); }, () => {}); }
      // Also in the middle of a movement that no camera sees any more, or nobody would notice its end.
      if ((phase === "waiting" || blind) && !busy && t - seen > (Object.keys({ ...shift.hidden, ...unsure }).length ? 4000 : 20000)) { seen = t; busy = true; inspectViews().then(look).catch(report).finally(() => { busy = false; }); }
    } });
  tell({ phase: "waiting", captured: false, hidden: {}, why: "", blind: false, delays: null });

  /** This job is not sent. The program remembers since when, and the next job tells it. */
  async function lose(one, why) { const { kept } = await one.drop().catch(() => ({})); if (!kept) tell({ unsaved: why }); }

  /** Does each camera that stands still show the whole job? One look that is not sure changes nothing: somebody may stand in front of it. The third in a row says that it shows something else. */
  async function look(pictures) {
    if (!pictures.length) return;                                          // none came, so this was no look
    const hidden = {}, again = {};
    for (const one of pictures) {
      const of = (list, when) => (list || []).filter(photo => photo.when === when && photo.camera === one.camera).pop();
      if (!fixedRoles(page.state).includes(one.camera)) continue;
      const start = of(practice, "before"), end = of(practice, "after");
      const pair = start && end ? [await known(start.path), await known(end.path)] : reference.get(one.camera);
      if (!pair) continue;
      let why = await compare.check(one.camera, pair, one.canvas);
      if (why === "unsure") { again[one.camera] = (unsure[one.camera] || 0) + 1; why = again[one.camera] > 2 ? "other" : shift.hidden[one.camera]; }
      if (why) hidden[one.camera] = why;
    }
    unsure = again;
    if (going && going.key === key) tell({ hidden });
  }

  // Per shift. Two stations may use the same relative path for very different practice photos.
  function known(path) {
    if (!ready.has(path)) {
      ready.set(path, (async () => { const image = new Image(); image.src = file(path); await image.decode(); return prepare(image); })().catch(error => { ready.delete(path); throw error; }));
    }
    return ready.get(path);
  }

  return { key, receive: watching.receive, stop() { watching.stop(); compare.close(); awake(); if (run) run.drop().catch(() => {}); run = null; turn += 1; } };
}
