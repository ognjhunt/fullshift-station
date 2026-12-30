/* The rules for when something goes wrong, under Details on the robot's own page: those that count here, how a new one gets in, and what
   happened. What is wrong now stands on the front, in its own words (`simple.js`, `station/plain.py`). Nothing here decides anything.
   What a rule will do, and which one is refused, comes in words from the robot's program. An arm on a desk has no rules and shows nothing. */
import { h, put, button, quiet, field, rows, more, say, clock, listed, plural } from "./ui.js";

const WHO = { here: "the person here", manager: "the manager", fullshift: "Fullshift" };
const box = h("section.stack.rules", { id: "rules", "aria-label": "When something goes wrong" }), past = h("div.stack", { id: "past" });
let state = null, tools = null, shown = {}, found = null, words = "";

/** Once a second, with what the program says now. `given` are the page's own ways to ask it: act, call, pick, jpeg. */
export function follow(now, given) {
  state = now; tools = given;
  if (!state.rules) return;
  if (!box.isConnected) document.getElementById("work").append(box, past);
  part(box, [state.rules.list, state.rules.asks, state.rules.basics, state.rules.aside, state.rules.mute, state.rules.reader, state.rules.trouble, busy()], draw);
  const last = state.tries?.[state.tries.length - 1];
  part(past, [state.wrong, state.rules.changed, state.rules.unsaved, last?.look, state.rules.looking], () => [second(last), history()]);
}
const busy = () => ["running", "back", "knowing", "between"].includes(state.phase);

function part(el, key, make) {
  key = JSON.stringify(key);
  if (shown[el.id] === key || el.querySelector("button:active") || el.contains(document.activeElement?.closest?.("textarea, input, select"))) return;
  shown[el.id] = key; put(el, make());
}
const again = () => { shown[box.id] = JSON.stringify([]); put(box, draw()); };

// ---------------------------------------------------------------- the rules

function draw() {
  const { list = [], asks, basics = [], aside, reader, mute, trouble: wrong } = state.rules;
  if (wrong) return [h("h2", {}, "When something goes wrong"), h("p.bad", {}, wrong)];
  return [h("h2", {}, "When something goes wrong"),
    list.length > 0 && h("ul.lessons", {}, list.map(rule => h("li", {}, h("span", {}, h("strong" + (rule.known ? "" : ".bad"), {}, rule.line),
      h("span.small.block", {}, `${counts(rule)} ${rule.says}`)),
      !busy() && quiet("Remove", async () => { await tools.act("rules/drop", { where: rule.where, line: rule.line }); again(); })))),
    mute && h("p.warn", {}, "No message can leave this robot now. If something cannot wait, call the manager yourself."),
    aside && h("p.small", {}, `Things are set aside here: ${aside}`),
    asks && !found && h("p.asks", {}, h("strong", {}, "It happened that " + asks.means + "."), " What should the robot do next time?"),
    busy() ? h("p.small", {}, "Rules can be changed when this try is over.") : found ? proposals() : ask(reader),
    more("What the robot does if you say nothing", rows(basics.map(basic => h("li", {}, h("span.name", {}, h("strong", {}, basic.word), h("span.small.block", {}, basic.says))))))];
}
const counts = rule => rule.where === "house" ? "For every job here." : "Only for this job.";

/** Say it or show the sheet. An AI makes rules of it, and nobody fills in a form. */
function ask(reader) {
  const text = field("Say what it should do then", { maxlength: 4000, placeholder: "If a case drops, pick it up before the next one." }, "textarea");
  text.input.value = words;
  text.input.addEventListener("input", () => { words = text.input.value; });
  const read = async (path, body, kind) => { found = (await tools.call(path, body, kind)).read; again(); };
  return [text, h("div.line", {}, button("Add", () => read("rules/read", { words }), { kind: "plain" }),
    reader && tools.pick("Add a photo of your sheet", "image/*", async file => read("rules/photo", await tools.jpeg(file, 2000), "image/jpeg")))];
}

/** What the program made of it. Only a person's yes makes a rule, and one yes is enough for all that is still there. */
function proposals() {
  const over = () => { found = null; again(); }, good = found.rules.filter(rule => !rule.why);
  const gone = rule => { found.rules = found.rules.filter(one => one !== rule); for (const one of found.rules) if (one.clash === rule.line) one.clash = ""; again(); };
  return [h("p.lead", {}, good.length || found.aside ? "Is this what you mean?" : "None of this can be a rule for the robot."),
    good.map(rule => h("div.receipt.stack.tight", {}, h("p", {}, h("strong", {}, counts(rule)), " " + rule.says),
      rule.instead && h("p.small", {}, `This takes the place of: “${rule.instead}”`), rule.clash && h("p.warn", {}, `Another one says something else: “${rule.clash}” Take one of them away.`),
      rule.rests && h("p.small", {}, `From: “${rule.rests}”`), quiet("Not this one", () => gone(rule)))),
    found.aside && h("div.receipt.stack.tight", {}, h("p", {}, `Things are set aside here: ${found.aside}`), quiet("Not this one", () => { found.aside = ""; again(); })),
    h("div.line", {}, (good.length > 0 || found.aside) && button("Yes, do it like this", async () => {
      await tools.act("rules/keep", { rules: good.map(({ line, where }) => ({ line, where })), aside: found.aside || "" });
      words = ""; say("The robot keeps to it from the next try on."); over(); }), quiet(good.length ? "No, say it again" : "Back", over)),
    found.rules.length + found.left.length > good.length && h("div.stack.tight", {}, h("h3", {}, "Not taken"), h("p.small", {}, "The robot does not follow this. It is still for people."),
      rows([...found.rules.filter(rule => rule.why).map(rule => ({ words: rule.rests || rule.line, why: rule.why })), ...found.left].map(one => h("li", {}, h("span.name", {}, `“${one.words}”`, h("span.small.block", {}, one.why))))))];
}

// ---------------------------------------------------------------- what went wrong

const names = to => listed(to.map(one => WHO[one]));

function history() {
  const all = [...(state.wrong || [])].reverse(), { changed, unsaved } = state.rules;
  const how = row => [row.state === "person" ? "Waits for a person" : row.state === "open" ? "Not settled yet" : row.how === "noted" ? "" : row.how, row.to.length && "for " + names(row.to), row.seen && "seen",
    row.to.some(to => to !== "here") && !row.sent && !state.practice && "not sent yet",
    row.kept && `a second look: rule kept, ${row.kept}`].filter(Boolean).join(" · ");
  return [unsaved && h("p.bad", {}, "What goes wrong cannot be written down now: the disk is full or cannot be reached. No new try starts."),
    all.length > 0 && h("details", {}, h("summary", {}, `What went wrong (${all.length})`), h("div.stack", {},
      changed && h("p.bad", {}, "This list was changed from outside, or a part of it got lost."),
      rows(all.map(row => h("li", {}, h("div.name", {}, h("strong", {}, row.word), " " + row.words, h("span.small.block", {}, [clock(row.at * 1000), how(row)].filter(Boolean).join(" · ")),
        row.pictures.length > 0 && more(`${row.pictures.length} ${plural("picture", row.pictures.length)}`, h("div.prints", {}, row.pictures.map(name =>
          h("a", { href: "log/" + name, target: "_blank" }, h("img", { src: "log/" + name, loading: "lazy", alt: `${row.word}, ${name.split("-")[1].split(".")[0]}` }))))))))),
      h("a", { href: "log.zip", download: "what-went-wrong.zip" }, "Save as a file"),
      h("p.small", {}, "The file holds what the robot noticed and did, with pictures, for the site’s own records. It reports nothing to anybody outside.")))];
}

/** What an AI that did not do the work says of the last try. Only the person's own word counts. */
function second(last) {
  const look = last?.look, bad = (look?.rules || []).filter(rule => rule.kept !== "yes");
  return look ? h("p.small", {}, [`A second look at the last try says: ${look.job}.`, look.why, ...bad.map(rule => `Rule kept: ${rule.kept}. ${rule.why}`), ...look.other].filter(Boolean).join(" "))
    : last && state.rules.looking === last.id && h("p.small", {}, "A second look at the last try is on its way.");
}
