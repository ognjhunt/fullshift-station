/* The app's own page, before a robot's page can open: what is still missing, or the picture that connects this computer. */
import { h, put, headline, button, quiet, field, rows, mark } from "./ui.js";
import { act, heard } from "./foot.js";

const now = document.getElementById("now"), more = document.getElementById("more");
let state = null, shown = "", list = false, later = false, site = false, read = "";
const added = {};      // `joining` and `move`, where these parts are built in

heard.push(async answer => {
  if (answer.visit) { sessionStorage.setItem("page", location.href); return location.replace(answer.visit); }      // is a private link open in this browser? Then nobody has to press anything
  state = answer;
  for (const name of ["join", "move"]) if (state[name] && !added[name]) Object.assign(added, { [name]: true }, await import(`./${name}.js`));
  const key = JSON.stringify([state.chosen, state.place, state.own, state.choices, state.steps, state.moves, state.ask, state.trouble, state.told, state.join, state.move, state.office, list, later, site, read]);
  if (key === shown || now.querySelector("button:active")) return;
  shown = key; draw();
});
const go = change => () => { change(); shown = ""; heard.at(-1)(state); };
const other = () => state.choices.length > 0 && quiet("Something else", go(() => { list = true; }));

function draw() {
  const news = state.trouble || state.told;
  document.getElementById("which").textContent = state.place || state.chosen || "";
  if (state.chosen) { put(now, getting()); put(more, steps()); }
  else if (list || news && news !== read) { put(now, which(news)); put(more); }
  else if (state.move && !later) { put(now, added.move(state.move, { act }), quiet("Later", go(() => { later = true; }))); put(more); }
  else if (state.office && !site && state.join?.where === undefined) {      // the computer of whoever has the Office. Nobody there has a private link to scan something with
    put(now, headline("Your Office is on the website."), h("a.button", { href: state.office, target: "_blank", rel: "noopener" }, "Open the Office"),
      state.own && h("p.small", {}, "An arm of your own? Switch it on and plug in its cable. It opens here by itself."),
      state.join && !state.join.off && quiet("Connect this computer to the robot of a site", go(() => { site = true; })), other()); put(more);
  }
  else if (state.join && !state.join.off) {
    const { words, side } = added.joining(state.join, what => act("join", { do: what }));
    put(now, words, state.own && h("p.small", {}, "An arm of your own? Switch it on and plug in its cable. It opens here by itself."), other()); put(more, side);
  }
  else { put(now, headline("Plug in the robot."), h("p.lead", {}, "Switch it on, then put its USB cable into this computer. It opens here by itself."), other()); put(more); }
}

/** For whoever wants something else than what the app found by itself. */
function which(news) {
  const some = drawn => rows(state.choices.filter(one => one.drawn === drawn).map(one =>
    h("li", {}, h("span.name", {}, one.title, h("span.small", {}, one.words)), quiet("Open", () => act("app/choose", { name: one.name })))));
  return [headline(state.choices.length ? "Which robot is this?" : "This did not work."),
    news && h(state.trouble ? "p.trouble" : "p.good", { role: state.trouble ? "alert" : "status" }, news),
    some(false), state.choices.some(one => one.drawn) && [h("h2", {}, "Try it without a robot"), some(true)], quiet("Back", go(() => { list = false; read = news; }))];
}

/** A robot is chosen, and its page opens as soon as everything is there. */
function getting() {
  const wants = state.ask, missing = state.steps.find(one => one.how === "missing");
  if (state.moves) return [headline("The hands close and open now."), h("p.lead", {}, "Keep away until this page changes. To stop them, press the red button on the guard.")];
  if (!wants) return [headline("Getting ready."), h("p.lead", {}, "Nothing moves.")];
  if (missing) return [headline("Something is missing."), h("p.lead.as-said", {}, missing.words), button(wants.yes, () => say(true)),
    wants.without && quiet(wants.without, () => say("without"))];
  const secret = wants.field && field(wants.field, { type: "password", autocomplete: "off", spellcheck: "false" });
  const yes = button(wants.yes, () => say(secret ? secret.input.value : true));
  if (secret) secret.input.addEventListener("keydown", event => { if (event.key === "Enter") yes.click(); });
  return [headline(wants.title), h("p.lead", {}, wants.words), secret, yes];
}
const say = value => act("app/answer", { id: state.ask.id, value });

const steps = () => rows(state.steps.map(one => h("li", {}, h("span.name", {}, one.name),
  one.how !== "doing" && mark({ there: "yes", missing: "no" }[one.how] || "off"))));
