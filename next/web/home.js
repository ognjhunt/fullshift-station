/* The app's own page: which robot is this, and what is still missing before its page can open. */
import { h, put, headline, button, quiet, field, rows, mark, ask } from "./ui.js";
import { act, heard } from "./foot.js";

const now = document.getElementById("now"), more = document.getElementById("more");
let state = null, shown = "", hidden = false;
const added = {};      // `joining` and `move`, where these parts are built in

heard.push(async answer => {
  state = answer;
  for (const name of ["join", "move"]) if (state[name] && !added[name]) Object.assign(added, { [name]: true }, await import(`./${name}.js`));
  const key = JSON.stringify([state.chosen, state.choices, state.steps, state.ask, state.trouble, state.told, state.old, state.join, state.move, hidden]);
  if (key === shown || now.querySelector("button:active")) return;
  shown = key; draw();
});
const press = what => act("join", { do: what });
const hide = yes => { hidden = yes; shown = ""; heard.at(-1)(state); };

function draw() {
  document.getElementById("which").textContent = state.chosen || "";
  if (state.chosen) { put(now, getting()); put(more, list()); return; }
  if (state.join && !state.join.off && !hidden) {      // this computer asks to be let in, or somebody has just said yes
    const { words, side } = added.joining(state.join, press);
    put(now, words, state.join.where === undefined && quiet("Another robot", () => hide(true))); put(more, side); return;
  }
  put(now, which()); put(more, state.move ? added.move(state.move, { act }) : leftover());
}

/** Nothing is set up here yet. */
function which() {
  const own = state.choices.filter(one => !one.drawn), drawn = state.choices.filter(one => one.drawn);
  const row = one => h("li", {}, h("span.name", {}, one.title, h("span.small", {}, one.words)), quiet("Choose", () => act("app/choose", { name: one.name })));
  return [headline("Which robot is this?"),
    state.trouble && h("p.trouble", { role: "alert" }, state.trouble),
    state.told && h("p.good", { role: "status" }, state.told),
    state.join && h("div.stack.tight", {}, h("h2", {}, "The robot of a site"), h("p.small", {}, "Fullshift looks after it, and sends its job and its AI."),
      button("Connect to Fullshift", async () => { await press("start"); hide(false); })),
    own.length > 0 && h("div.stack.tight.wide-list", {}, h("h2", {}, "Just my own robot"), h("p.small", {}, "Nobody but you and the AI that you choose has to do with it."), rows(own.map(row))),
    h("div.stack.tight.wide-list", {}, h("h2", {}, "Practise without a robot"), rows(drawn.map(row)))];
}

const leftover = () => state.old ? [h("div.asks", {}, h("strong", {}, "The Office of the earlier Fullshift app is still on this computer. "),
  "Its jobs and customers lie in ", h("span.path", {}, state.old), ". This app leaves them exactly as they are.")] : [];

/** A robot is chosen, and its page opens as soon as everything is there. */
function getting() {
  const wants = state.ask, missing = state.steps.find(one => one.how === "missing");
  if (!wants) return [headline("Getting ready."), h("p.lead", {}, "Nothing moves while this looks for the arm, the cameras and the AI.")];
  if (missing) return [headline("Something is missing."), h("p.lead.as-said", {}, missing.words), button(wants.yes, () => say(true)),
    wants.without && quiet(wants.without, () => say("without"))];
  const secret = wants.field && field(wants.field, { type: "password", autocomplete: "off", spellcheck: "false" });
  const ticks = (wants.checks || []).map(text => h("label.guard-check", {}, h("input", { type: "checkbox", onchange: () => { go.disabled = !ticks.every(one => one.firstChild.checked); } }), h("span", {}, text)));
  const go = button(wants.yes, () => say(secret ? secret.input.value : true), { disabled: ticks.length > 0 });
  if (secret) secret.input.addEventListener("keydown", event => { if (event.key === "Enter") go.click(); });
  return [headline(wants.title), h("p.lead", {}, wants.words), secret, ticks.length > 0 && h("div", {}, ticks), go];
}
const say = value => act("app/answer", { id: state.ask.id, value });

const list = () => rows(state.steps.map(one => h("li", {}, h("span.name", {}, one.name, h("span.small.path", {}, { doing: "looking", missing: "not yet", "left out": "left out" }[one.how] || one.words)),
  one.how !== "doing" && mark({ there: "yes", missing: "no" }[one.how] || "off"))));
