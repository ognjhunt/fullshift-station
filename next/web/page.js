/* What every screen shares: the state, calling the program, going somewhere. */

export const screens = {};
/** screen("measure", {title, show(root, ctx) → {update(state), leave()}}) */
export function screen(name, definition) { screens[name] = { name, ...definition }; }

/** What Station gave this browser when it opened the window. */
export const pass = localStorage.getItem("station") || "0";

export const page = { state: null };

class Told extends Error { constructor(text, status) { super(text); this.told = true; this.status = status; } }

async function answer(response) {
  let body = {};
  try { body = await response.json(); } catch { if (response.ok) throw new Told("Station's answer could not be read. Try it once more.", 0); }
  if (!response.ok) throw new Told(body.error || "Station did not answer. Open it again from its icon.", response.status);
  return body;
}

async function send(path, options) {
  try { return await fetch(path, options); }
  catch { throw new Told("Station has stopped. Open it again from its icon. Everything saved is still there.", 0); }
}

/** Ask the program to do something. Throws an error whose message can be shown as it is. */
export async function call(name, body = {}) {
  const binary = body instanceof Blob || body instanceof ArrayBuffer;
  const response = await send("/api/" + name, { method: "POST", headers: { "X-Station": pass, "Content-Type": binary ? "application/octet-stream" : "application/json" }, body: binary ? body : JSON.stringify(body) });
  const out = await answer(response);
  // During a shift the server already wakes our long poll on each job edge.
  if (!polling || !["watch.look", "run.start", "run.finish", "records.read"].includes(name)) refresh();
  return out;
}

/** Exports use the same one-session authorization as every other page action. */
export async function downloadRecords(body) {
  const response = await send("/api/records.export", { method: "POST",
    headers: { "X-Station": pass, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) return answer(response);
  if (response.headers.get("Content-Type") !== "application/zip") throw new Told("No record was downloaded.", 0);
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = "Fullshift-" + body.mode + ".zip";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

/** The same, with a picture or a file as the body and the rest in the address. */
export async function sendFile(name, blob, rest = {}) {
  const query = new URLSearchParams(Object.entries(rest).filter(([, value]) => value !== undefined && value !== null));
  const response = await send(`/api/${name}?${query}`, { method: "POST", headers: { "X-Station": pass, "Content-Type": "application/octet-stream" }, body: blob });
  return answer(response);
}

/** This window of the page. Two windows must not count the same run twice. */
export const tab = Math.random().toString(36).slice(2, 10);
/** What this window has to say when it closes. */
export const last = { words: () => ({}) };
// A window that closes says so, and another one can take over at once.
addEventListener("pagehide", () => { fetch("/api/page.bye", { method: "POST", keepalive: true, headers: { "X-Station": pass, "Content-Type": "application/json" }, body: JSON.stringify({ tab, ...last.words() }) }).catch(() => {}); });
const listeners = new Set();
let wake = null, polling = false;

export const onState = fn => { listeners.add(fn); return () => listeners.delete(fn); };

async function fetchState(after, signal) {
  return answer(await fetch(`/api/state?tab=${tab}${after ? "&unchanged=1&after=" + encodeURIComponent(after) : ""}`, { signal, headers: { "X-Station": pass } }));
}

/** Two answers can overtake each other on their way. The older one is of no use any more. */
const older = (state, last) => last && last.read && state.read && last.read[0] === state.read[0] && state.read[1] < last.read[1];

function take(state) {
  if (older(state, page.state)) return;
  page.state = state;
  for (const fn of [...listeners]) { try { fn(state); } catch (error) { report(error); } }
}

/** Read the state again now, because we just changed something. Whoever waits for it has a state from after that change, also when another question was asked meanwhile. */
export async function refresh() {
  try { take(await fetchState()); return page.state; }
  catch (error) { if (error.told) throw error; return page.state; }
}

export async function poll(lost) {
  if (polling) return; polling = true;
  let failures = 0;
  for (;;) {
    wake = new AbortController();
    const limit = setTimeout(() => wake.abort(), 40000);
    try {
      const before = page.state && page.state.n;
      const state = await fetchState(before, wake.signal);
      if (!state.unchanged && (!page.state || state.n !== page.state.n)) take(state);
      if (failures) { failures = 0; lost(false); }
    } catch (error) {
      if (error.status === 401) { lost("out"); return; }
      failures++; if (failures > 1) lost(true);
      await new Promise(done => setTimeout(done, Math.min(500 * failures, 4000)));
    } finally { clearTimeout(limit); }
  }
}

export function go(place) {
  const next = "#/" + (place || "");
  if (location.hash === next || (!place && !location.hash)) dispatchEvent(new HashChangeEvent("hashchange")); else location.hash = next;
}

let told = 0;
/** Keep an error of the page itself in the program's log. */
export function report(error) {
  console.error(error);
  if (told++ < 20) fetch("/api/page.trouble", { method: "POST", headers: { "X-Station": pass, "Content-Type": "application/json" }, body: JSON.stringify({ what: String(error && error.stack || error).slice(0, 3000) }) }).catch(() => {});
}
