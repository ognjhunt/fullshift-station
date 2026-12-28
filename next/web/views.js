/* The station's own cameras, live, as large as they fit. Every screen that shows the station uses this. */
import { h, put, button } from "./ui.js";
import { eyes } from "./eyes.js";
import { call, page, report, onState } from "./page.js";

const NAMES = { above: "From above", side: "From the side", robot: "On the robot", main: "Your station",
  opposite: "Second side", front: "From the front", wrist2: "Second wrist" };
export const nameOf = role => NAMES[role] || role.replace(/-/g, " ").replace(/^./, c => c.toUpperCase());
const ORDER = { side: 0, above: 1, main: 0, robot: 9 };
export const inOrder = roles => [...roles].sort((a, b) => (ORDER[a] ?? 5) - (ORDER[b] ?? 5) || a.localeCompare(b));
export const rolesOf = state => inOrder((state.cameras || []).map(one => one.role));
/** The cameras that stand still. They decide when a job begins and ends. */
export const fixedRoles = state => inOrder((state.cameras || []).filter(one => one.mount === "fixed").map(one => one.role));

// The program hears about a camera that stops or returns, and writes it down.
const tell = (role, state) => call("camera.state", { role, state }).catch(() => {});
eyes.on("state", (key, state) => { const cam = eyes.get(key); if (cam && cam.role) tell(cam.role, state); });
// One that was started again while the page stayed open has not heard it yet. And when another station is open now, the cameras of the one before are not its cameras.
let home = null;
onState(state => { if (home && state.home !== home) eyes.closeAll(); home = state.home || null; for (const one of state.cameras || []) { const cam = eyes.get(one.role); if (cam && !one.state) tell(one.role, cam.state); } });

let opening = null;
/** Turn on the cameras this station uses. Resolves with {role: problem} for the ones that did not open. */
export function turnOn() {
  const home = page.state.home; if (opening && opening.home === home) return opening.done;
  const before = opening && opening.done, mine = { home };                                  // of the station that was open until now
  opening = mine; mine.done = (async () => {
    await (before || Promise.resolve()).catch(() => {}); const problems = {}, out = await eyes.openStation(page.state.station.parts, !!page.state.fullshift.managed);
    if (page.state.home !== home) return problems;
    for (const [role, one] of Object.entries(out)) { if (one instanceof Error) problems[role] = one; tell(role, one instanceof Error ? "lost" : one.state); }
    return problems;
  })().finally(() => { if (opening === mine) opening = null; });
  return mine.done;
}

/** On its own only where the browser already has the person's yes, so no question ever comes out of nowhere. */
export async function turnOnQuietly() {
  if (document.querySelector(".screen.cameras") && eyes.roles().length) return;                 // the person is naming them there, and the state still has the names of before
  const roles = page.state && page.state.station ? rolesOf(page.state) : [];
  if (!roles.length || roles.every(role => eyes.has(role))) return;
  const home = page.state.home;
  const allowed = await eyes.allowed();
  // Some browsers have permission but don't implement the camera query.
  // Only use the labels of cameras the operator previously assigned.
  const visible = allowed === "prompt" && page.state.fullshift.managed &&
    (await eyes.list().catch(() => [])).some(d => !d.nameless && !d.personal &&
      roles.some(role => page.state.station?.parts["camera:" + role]?.source?.device === d.id));
  if (page.state.home === home && (allowed === "granted" || visible)) try { await turnOn(); } catch (error) { report(error); }
}

// A synchronous route change can move the same live preview straight to the next
// screen. Never hold a discarded video past this task, or reuse it across stations.
let leaving;

/** live() → {el, leave()}: one large picture and the others small. Tap a small one to make it large. */
export function live() {
  const home = page.state.home;
  if (home && leaving?.home === home && page.state.cameras?.length && rolesOf(page.state).every(role => eyes.ready(role))) {
    const previous = leaving;
    leaving = null;
    previous.taken = true;
    previous.draw();
    return previous.view;
  }
  const box = h("div.pictures");
  let big = localStorage.getItem("big") || null, drawn = "", starting = !!page.state.fullshift.managed;
  const draw = () => {
    const list = rolesOf(page.state), on = list.filter(role => eyes.has(role)); if (!list.length) return;
    const key = JSON.stringify([list, on, big, !on.length && starting, on.map(role => eyes.get(role).n)]);
    if (key === drawn) return; drawn = key;
    eyes.releasePreviews(box);
    if (!on.length && starting) return void put(box, h("div.photo", {}, h("div.waits", {role:"status"}, "Opening work cameras…")));
    if (!on.length) return void put(box, h("div.photo", {}, h("div.waits", {}, button("Turn on the cameras", async () => { const all = Object.values(await turnOn()); if (all.length === list.length) throw all[0]; }))));
    const first = on.includes(big) ? big : on[0], rest = on.filter(role => role !== first);
    put(box, h("div.views.shy" + (rest.length ? rest.length === 1 ? ".with-one" : "" : ".one"), {},
      h("figure.photo", {}, eyes.video(first), h("figcaption", {}, nameOf(first))),
      rest.map(role => h("button.photo", { type: "button", "aria-label": "Show large: " + nameOf(role), onclick: () => { big = role; localStorage.setItem("big", role); draw(); } }, eyes.video(role), h("span.tag", {}, nameOf(role))))));
  };
  const off = [eyes.on("change", draw), onState(draw)];
  if (page.state.fullshift.managed) {
    const retry = () => { if (box.isConnected && !document.hidden) turnOnQuietly().then(draw); };
    window.addEventListener("focus", retry);
    document.addEventListener("visibilitychange", retry);
    off.push(() => window.removeEventListener("focus", retry), () => document.removeEventListener("visibilitychange", retry));
  }
  draw();
  const started = turnOnQuietly().catch(report).then(() => { starting = false; if (box.isConnected) draw(); });
  const view = { el: box, started, leave() {
    const ticket = leaving = { home, draw, view };
    queueMicrotask(() => {
      if (leaving === ticket) leaving = null;
      if (!ticket.taken) {
        off.forEach(stop => stop());
        eyes.releasePreviews(box);
      }
    });
  } };
  return view;
}

/** While Station watches, the computer must not go to sleep. Returns a function that lets it sleep again. */
export function stayAwake() {
  let hold = null, over = false;
  const take = async () => { if (over || document.hidden || !navigator.wakeLock) return; try { hold = await navigator.wakeLock.request("screen"); if (over) hold.release(); } catch { /* the computer's own setting wins */ } };
  document.addEventListener("visibilitychange", take); take();
  return () => { over = true; document.removeEventListener("visibilitychange", take); if (hold) hold.release().catch(() => {}); };
}
