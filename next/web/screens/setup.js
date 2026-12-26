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
    const view = live(), words = h("div.words"); let key = "";
    put(root, h("div.stage", {}, words, view.el));
    const update = state => {
      const { setup, connected } = state.fullshift;
      const list = [["Job", state.job ? state.job.title : "Not said yet", () => go(state.job ? "job/edit" : "job")],
        ["Cameras", capital(listed(rolesOf(state).map(role => nameOf(role).toLowerCase()))) || "None", () => go("cameras")],
        ["Example photos", setup.ready ? "Fullshift can tell them apart" : setup.ready === false ? "They do not show it" : setup.practice && setup.mistake ? "Not tried yet" : "Not taken yet", () => setup.practice ? examples(setup) : go("")],
        ["Fullshift", connected ? "Connected" : "Not connected", () => go("connect/again")]];
      const next = JSON.stringify([list.map(one => one.slice(0, 2)), state.station.name, state.history.length]); if (next === key) return; key = next;
      put(words, headline(state.station.name.replace(/\.?$/, ".")),
        h("ul.rows", {}, list.map(([name, value, act]) => name === "Job" && state.fullshift.managed ? h("li", {}, h("p.small", {}, value)) : h("li", {}, h("button.row-button", { type: "button", onclick: act }, h("span.name", {}, name), h("span.value.small", {}, value))))),
        state.fullshift.retention && h("p.small", {}, "Photo retention · " + state.fullshift.retention + " days"),
        more("What happened here", rows([...state.history].reverse().slice(0, 25).map(one => [one.what, h("span.small", {}, clock(one.at))]))),
        !state.fullshift.managed && quiet("Rename it, or open another station", stations));
    };
    update(ctx.state);
    return { update, leave: view.leave };
  },
});
