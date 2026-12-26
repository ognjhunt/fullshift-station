/* Starts the page: the top line, which screen is showing, and keeping it fresh. */
import { h, put, ask, button, rows, say, field } from "./ui.js";
import { screens, page, call, go, poll, refresh, onState, report } from "./page.js";
import { eyes } from "./eyes.js";
import "./shift.js";

const main = document.getElementById("main"), top = document.getElementById("top");
let showing = null;

addEventListener("error", event => report(event.error || event.message));
addEventListener("unhandledrejection", event => { if (!(event.reason && event.reason.told)) report(event.reason); });

/** Without a name in the address it is whatever comes next: the step the setup is at, and then the shift. */
const NEXT = { testing: "connect", failed: "connect", watch: "shift" };
const place = () => {
  if (page.state.trouble) return { name: "closed", rest: "" };                     // the station cannot be read, whatever the address says
  const [name, ...rest] = decodeURIComponent(location.hash.replace(/^#\/?/, "")).split("/"), next = page.state.step;
  return { name: screens[name] ? name : NEXT[next] || next, rest: rest.join("/") };
};

function show() {
  if (!page.state) return;                         // an address typed before the first answer is here: opened as soon as it is
  const { name, rest } = place(), key = name + "/" + rest;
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

function drawTop() {
  const state = page.state, here = showing && showing.name, menu = settled(state), name = state.station && state.station.name;
  const seen = JSON.stringify([here, menu, name, state.hardware?.id]); if (drawTop.seen === seen) return; drawTop.seen = seen;
  const link = (to, text) => h("a", { href: "#/" + to, "aria-current": here === to ? "page" : null }, text);
  put(top, h("a.brand", { href: "#/", "aria-label": "Fullshift Station" }, h("img", { src: "/mark.svg", alt: "" }), "Fullshift"),
    name && (state.fullshift.managed ? h("span.where", {}, name) : h("button.where", { type: "button", onclick: stations, title: "Change station" }, name)),
    (menu || state.hardware) && h("nav", { "aria-label": "Station" }, state.hardware && link("hardware", "Hardware"), menu && link("shift", "Shift"), menu && link("setup", "Setup")));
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

let step = null;
onState(state => {
  const next = state.trouble ? "closed" : state.step, shut = next === "closed" || step === "closed";
  const moved = step !== null && step !== next && (shut || !location.hash.replace(/^#\/?/, "")); step = next;
  // On reopening a managed installation, review its cameras before taking examples.
  if (!showing && !location.hash.replace(/^#\/?/, "") && ["practice", "mistake"].includes(next) && state.hardware &&
      (!state.hardware.verified || state.hardware.views.some(k => !state.hardware.aligned.includes(k)))) {
    history.replaceState(null, "", "#/hardware");
  }
  if (!showing || moved) show();                   // the next step came by itself, for instance when Fullshift answered
  if (showing && showing.update) showing.update(state);
  drawTop();
});
addEventListener("hashchange", show);

(async () => {
  try {
    const list = await (await fetch("/screens.json")).json();
    await Promise.all(list.map(name => import("./screens/" + name).catch(report)));
    await refresh();
  } catch (error) { if (!error.told) report(error); }
  show(); poll(lost);
})();
