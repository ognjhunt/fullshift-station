/* The app's own page: which robot is this, and what is still missing before its page can open. */
import { h, put, headline, button, quiet, field, rows, mark, ask } from "./ui.js";
import { act, heard } from "./foot.js";

const now = document.getElementById("now"), more = document.getElementById("more");
let state = null, shown = "", joining = false;
const part = name => import(`./${name}.js`).then(found => found[name]);      // what other builds add: `join` and `move`
const added = {};

heard.push(async answer => {
  state = answer;
  for (const name of ["join", "move"]) if (state[name] && !added[name]) added[name] = await part(name);
  const key = JSON.stringify([state.chosen, state.choices, state.steps, state.ask, state.trouble, state.told, state.old, state.join, state.move, joining]);
  if (key === shown || now.querySelector("button:active")) return;
  shown = key; draw();
});
const kit = { act, redo: () => { shown = ""; heard.at(-1)(state); }, back: () => { joining = false; kit.redo(); } };

function draw() {
  document.getElementById("which").textContent = state.chosen || "";
  put(now, state.chosen ? getting() : joining ? added.join(state.join, kit) : which());
  put(more, state.chosen ? list() : [...leftover(), ...(added.move && state.move ? added.move(state.move, kit) : [])]);
}

/** Nothing is set up here yet. */
function which() {
  const own = state.choices.filter(one => !one.drawn), drawn = state.choices.filter(one => one.drawn);
  const row = one => h("li", {}, h("span.name", {}, one.title, h("span.small", {}, one.words)), quiet("Choose", () => act("app/choose", { name: one.name })));
  return [headline("Which robot is this?"),
    state.trouble && h("p.trouble", { role: "alert" }, state.trouble),
    state.told && h("p.good", { role: "status" }, state.told),
    added.join && h("div.stack.tight", {}, h("h2", {}, "It works for a site"), h("p.small", {}, "The site has Fullshift look after its robot."),
      button("Connect to Fullshift", async () => { await act("join/begin"); joining = true; kit.redo(); })),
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
