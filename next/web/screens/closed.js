import { h, put, headline, button, rows } from "../ui.js";
import { screen, call, go } from "../page.js";

/** The station that was used last cannot be read: its disk is not plugged in, or its file is damaged. It comes back by itself when it can be read again. */
screen("closed", {
  title: "Your stations",
  show(root, ctx) {
    let drawn = "";
    const draw = () => {
      const { trouble, app: { stations } } = ctx.state, key = JSON.stringify([trouble, stations]); if (!trouble || key === drawn) return; drawn = key;
      const rest = stations.filter(one => one.path !== trouble.path), turn = work => async () => { await work(); go(""); };
      put(root, h("div.words", {}, headline(`${trouble.name} did not open.`), h("p.lead", {}, trouble.why),
        rest.length > 0 && rows(rest.map(one => h("li", {}, h("button.row-button", { type: "button", onclick: turn(() => call("station.open", { path: one.path })) }, h("span.name", {}, one.name), h("span.value.small", {}, "Open"))))),
        button("Set up a new station", turn(() => call("station.make", { name: "Station " + (stations.length + 1) })))));
    };
    draw();
    return { update: draw };
  },
});
