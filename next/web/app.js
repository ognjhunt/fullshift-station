/* Starts the page: the top line, which screen is showing, and keeping it fresh. */
import { h, put, ask, button, rows, say, field } from "./ui.js";
import { screens, page, call, go, poll, refresh, onState, report } from "./page.js";
import { eyes } from "./eyes.js";
import { cameraKey } from "./views.js";
import "./shift.js";
import "./calibration.js";

const main = document.getElementById("main"), top = document.getElementById("top");
let showing = null;

addEventListener("error", event => report(event.error || event.message));
addEventListener("unhandledrejection", event => { if (!(event.reason && event.reason.told)) report(event.reason); });

/** Without a name in the address it is whatever comes next: the step the setup is at, and then the shift. */
const NEXT = { testing: "connect", failed: "connect", watch: "shift" };
const place = () => {
  if (page.state.trouble) return { name: "closed", rest: "" };                     // the station cannot be read, whatever the address says
  const [name, ...rest] = decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("/"), next = page.state.step;
  if (name === "records" && page.state.execution?.active) return {name:"shift", rest:""};
  // A saved Shift link follows an outstanding installation check back
  // to Shift. Never interrupt an active session or an explicit inspection.
  const follow = name === "shift" && page.state.fullshift?.managed &&
    !page.state.fullshift.monitoring && !page.state.hardware?.active;
  // All setup screens use the unpinned address to distinguish guided
  // setup from a technician deliberately reopening an individual check.
  if (follow) history.replaceState(history.state, "", "#/");
  if (name && screens[name] && !follow) return { name, rest: rest.join("/") };
  // The unpinned route follows the actual work. Never interrupt an active
  // recording to navigate to setup or take a new reference.
  const { hardware: kit, cameras, fullshift } = page.state;
  if (kit && !kit.active && !fullshift.monitoring && !["testing", "failed", "connect"].includes(next)) {
    const assigned = cameras.length === kit.views.length && kit.views.every(k => cameras.some(c => c.role === k));
    if (!assigned) return { name: "cameras", rest: "" };
    if (!kit.verified || kit.missing.length || kit.views.some(k => !kit.aligned.includes(k) || !eyes.ready(k))
        || (kit.workcell && !["matched","commissioning"].includes(kit.cell?.state))) {
      return { name: "hardware", rest: "" };
    }
  }
  return { name: NEXT[next] || next, rest: "" };
};

function show() {
  if (!page.state) return;                         // an address typed before the first answer is here: opened as soon as it is
  const { name, rest } = place();
  const key = [name, rest, page.state.hardware?.id, ["practice", "mistake"].includes(name) ? cameraKey(page.state) : "",
    name === "records" ? JSON.stringify([page.state.home, page.state.station?.job]) : ""].join("/");
  if (showing && showing.key === key) return;
  if (showing && showing.leave) { try { showing.leave(); } catch (error) { report(error); } }
  document.querySelectorAll("dialog").forEach(box => box.close());
  const root = h("div.screen." + name); put(main, root);
  showing = { key, name };
  try { Object.assign(showing, screens[name].show(root, { get state() { return page.state; }, call, go, refresh, eyes, rest, root }) || {}); }
  catch (error) { report(error); put(root, h("div.words", {}, h("h1.long", {}, "This screen did not open"), h("p.lead", {}, "Nothing was lost. Go back and try again."), button("Go back", () => { showing = null; go(""); }))); }
  document.title = screens[name].title + " – Fullshift Station";
  drawTop();
  if (show.moved) { const first = root.querySelector("h1, h2"); if (first) { first.tabIndex = -1; first.focus({ preventScroll: true }); } scrollTo(0, 0); }
  show.moved = true;
}

/** Someone who is still setting up sees one question at a time and no menu. */
const settled = state => !!state.station && (state.step === "watch" || state.recent.length > 0);

function navigate(event) {
  // Paint on the first available frame. Keep native modified clicks and
  // same-link navigation. Back and Forward still arrive via hashchange.
  const { hash } = event.currentTarget;
  if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || hash === location.hash) return;
  event.preventDefault();
  location.hash = hash;
  show(); // The later hashchange sees the same screen key and keeps it.
}

function drawTop() {
  const state = page.state, here = showing && showing.name, menu = settled(state), name = state.station && state.station.name;
  const records = !!state.job && !state.execution?.active;
  const seen = JSON.stringify([here, menu, name, state.hardware?.id, state.job?.title, state.fullshift?.managed, records]); if (drawTop.seen === seen) return; drawTop.seen = seen;
  const link = (to, text) => h("a", { href: "#/" + to, onclick: navigate, "aria-current": here === to ? "page" : null }, text);
  put(top, h("a.brand", { href: "#/", "aria-label": "Fullshift Station" }, h("img", { src: "/mark.svg", alt: "" }), "Fullshift"),
    name && (state.fullshift.managed ? h("span.where", { title: name }, state.job?.title || name) : h("button.where", { type: "button", onclick: stations, title: "Change station" }, name)),
    (menu || state.hardware || records) && h("nav", { "aria-label": "Station" }, state.hardware && link("hardware", "Hardware"),
      menu && link("shift", "Shift"), records && link("records", "Records"), menu && link("setup", "Setup")));
}

/** The stations on this computer: open one, make one, rename this one. */
export async function stations() {
  const state = page.state, list = state.app.stations;
  const other = async work => { await eyes.closeAll(); await work(); go(""); return true; };
  await ask({ title: "Your stations", body: done => {
    const name = field("Name of this station", { value: state.station.name, maxlength: "60" });
    return [
      h("form.stack.tight", { onsubmit: async event => { event.preventDefault(); await call("station.name", { name: name.input.value }); say("Renamed."); done(true); } }, name, h("div.line", {}, h("button.button.plain.less", {}, "Rename"))),
      list.length > 1 && rows(list.map(one => h("li", {}, one.path === state.home ? h("span.name", {}, one.name)
        : h("button.row-button", { type: "button", onclick: async () => done(await other(() => call("station.open", { path: one.path }))) }, h("span.name", {}, one.name)), h("span.value.small", {}, one.path === state.home ? "open now" : "")))),
    ];
  }, actions: [["Make another station", () => other(() => call("station.make", { name: "Station " + (list.length + 1) })), "plain less"]] });
}

function lost(how) {
  const line = document.querySelector(".lost-link");
  if (how === "out") { page.state = { ...page.state, step: "out" }; eyes.closeAll(); put(top); put(main, h("div.stranger", {}, h("h1", {}, "Open Station from its icon."), h("p", {}, "This page only answers the browser window that Station opened."))); }      // the address was typed, or this is another browser
  if (how !== true) { if (line) line.remove(); return; }
  if (!line) document.body.prepend(h("div.lost-link", { role: "alert" }, "Station has stopped. Open it again from its icon. Everything saved is still there."));
}

onState(state => {
  show();  // Already on the right screen? show keeps the form, focus and live streams.
  if (showing && showing.update) showing.update(state);
  drawTop();
});
addEventListener("hashchange", show);

(async () => {
  try {
    const receipt = /^#install\/([A-Za-z0-9_-]{43}|manual)$/.exec(location.hash);
    if (receipt) history.replaceState(null, "", "/");
    const list = await (await fetch("/screens.json")).json();
    await Promise.all(list.map(name => import("./screens/" + name).catch(report)));
    if (receipt) await call("install.receive", {receipt: receipt[1]}).catch(() => {});
    await refresh();
  } catch (error) { if (!error.told) report(error); }
  show(); poll(lost);
})();
