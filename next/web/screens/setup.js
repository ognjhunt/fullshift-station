import { h, put, headline, quiet, rows, clock, more, listed, capital } from "../ui.js";
import { screen, go } from "../page.js";
import { live, rolesOf, nameOf } from "../views.js";
import { examples } from "../runs.js";
import { stations } from "../app.js";

/** One line for each thing that can be changed. The words on the right say what is true now. */
screen("setup", {
  title: "Setup",
  show(root, ctx) {
    if (!ctx.state.station) { go(""); return {}; }
    const view = live(), words = h("div.words"), events = h("div");
    const history = more("What happened here", events);
    let key = "", lastEvents = "", currentSetup;
    put(root, h("div.stage", {}, words, view.el));
    const update = state => {
      const { setup, connected, managed, retention } = state.fullshift;
      currentSetup = setup;
      // The journal is a rolling window. A new event can replace an old one
      // without changing its length. Keep the open disclosure and focus intact.
      const recent = state.history.slice(-25).reverse();
      const changed = JSON.stringify([new Date().toDateString(), recent.map(one => [one.at, one.what])]);
      if (changed !== lastEvents) {
        const formats = {};
        put(events, rows(recent.map(one => [one.what, h("span.small", {}, clock(one.at, formats))])));
        lastEvents = changed;
      }
      const list = [["Job", state.job ? state.job.title : "Not said yet", () => go(state.job ? "job/edit" : "job")],
        ["Cameras", capital(listed(rolesOf(state).map(role => nameOf(role).toLowerCase()))) || "None", () => go("cameras")],
        ["Example photos", setup.ready ? "Views checked" : setup.ready === false ? "They do not show it" : setup.practice ? "Not tried yet" : "Not taken yet", () => currentSetup.practice ? examples(currentSetup) : go("")],
        ["Fullshift", connected ? "Connected" : "Not connected", () => go("connect/again")]];
      const next = JSON.stringify([list.map(one => one.slice(0, 2)), state.station.name, managed, retention]); if (next === key) return; key = next;
      put(words, headline(state.station.name.replace(/\.?$/, ".")),
        h("ul.rows", {}, list.map(([name, value, act]) => managed && name === "Fullshift" ? null : name === "Job" && managed ? h("li", {}, h("p.small", {}, value)) : h("li", {}, h("button.row-button", { type: "button", onclick: act }, h("span.name", {}, name), h("span.value.small", {}, value))))),
        retention && h("p.small", {}, "Photo retention · " + retention + " days"),
        history,
        !managed && quiet("Rename it, or open another station", stations));
    };
    update(ctx.state);
    return { update, leave: view.leave };
  },
});
