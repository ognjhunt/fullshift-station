/* The front of the robot's page. The robot speaks: its job, one line of what it does now, Stop, and how it went. Where it has no job yet
   it asks for one. Everything else lies under Details, which `robot.js` draws. `robot.js` also gives what is needed here as `kit`.

   No word about a job is fixed here: it comes with the job. Nor is a word about a switch, a plug or how far away people have to stay: it
   comes with the arm (`state.desk.words`), and where an arm says nothing the sentence is left out. Where other parts of Station are built
   in, their fields are shown here too: `knowing` (it measures itself), `batch`, `approved` (a job from the Office), `watch` (what an AI
   that watches along sees), `join`, `desk.first` and what went wrong by the rules of a site (`simple.wrong`, `news` and `waits`). Without them
   nothing of that is drawn. */
import * as desk from "./desk.js";
import { held as called } from "./bell.js";
import { h, headline as heading, button, quiet, field, lasting } from "./ui.js";

const $ = id => document.getElementById(id);
const DEAF = 1000, AFTER = 1500;      // for so long a button that moves the arm hears nothing: after it was drawn, and after a movement
let page = "", typed = "", looked = false, moved = 0, left = "", seen = "";      // `page`: "change" or "off", where a person went. `seen`: the try whose end was read

export const moving = state => ["running", "back", "showing", "knowing", "between"].includes(state.phase) || state.simple.reading;
const words = state => state.desk?.words || {};
/** On somebody's own bench it asks what to do next. At a site the job comes from Fullshift. */
const own = state => !!state.desk && !state.approved;
/** The job as the robot says it. Before an AI has read it, as it was written. */
export const says = ({ job }) => job.says || [job.do, job.do.match(/^[^\n]*?[.!?](?=\s)/)?.[0] || ""].find(one => one && one.length <= 120) || job.title;

/** For a job that is done with one thing after the other: how many a person has called right in a row, and of how many it takes until the
 *  same press does all the rest. `on`: that is so now. `checked`: a second AI looks after each one, without which it never goes on alone. */
const rounds = ({ batch }) => batch && batch.earned !== null ? { yes: batch.earned, of: batch.of, on: !batch.missing, checked: batch.checked } : null;
/** One of many is done, and nobody has said yet that it is not right. */
const piece = state => !!rounds(state) && ["done", "unsure"].includes(state.simple.over?.how) && state.simple.over.right !== false;

/** Which of the few faces the page has now. */
function face(state) {
  const { phase, simple, batch, desk: on } = state;
  if (moving(state)) return "works";
  if (on?.broken) return "broken";
  if (phase !== "ready" && !simple.hangs) return phase;                               // held, hands, opening
  if (on?.looking && !desk.picking()) return "opening";
  if (!state.ready || state.join || Object.keys(state.setup?.measure || {}).length || on && desk.busy(state)) return "setup";
  if (page === "off") return "off";
  if (on?.first === "empty") return "empty";
  if (simple.waits) return "wrong";
  if (batch?.state === "asks") return "asks";
  if (page === "change") return "change";
  if (simple.hangs) return state.job.do ? "main" : "none";
  if (batch?.state && !simple.over && left !== batch.id + batch.round) return "batch";
  if (simple.over && simple.over.id !== seen) return "over";
  return state.job.do ? "main" : "none";
}
/** On a narrow window the picture comes first while the arm moves, and a drawing always. While it rests or asks something the words do: so
 *  no button that moves the arm comes near the place where Stop stands, or stood a moment before. */
export const front = state => (!moving(state) || !!state.question) && !drawing(state);
/** The picture would only be in the way. */
export const alone = state => ["setup", "opening"].includes(face(state));
/** The drawing that stands in the place of the picture: how this kind of arm is held and switched off. */
export function drawing(state) {
  const about = words(state), name = { off: "off", broken: { motor: "motor", unplugged: "unplugged", lost: "cut" }[state.desk?.broken] }[face(state)];
  return about.pictures?.[name] ? { src: "arm/" + about.pictures[name], alt: about[name]?.shows || "" } : null;
}
export const alarm = state => face(state) === "broken" && state.desk.broken === "lost";

/** The page is drawn anew only when this changes. What changes every second is put in by `beat`, so that nobody loses a word or a press. */
export function key(state) {
  const now = face(state), { simple, batch, desk: on, job } = state, why = [state.why, simple.trouble, simple.unmoved, simple.news, state.health?.guard];
  return [now, ...{ main: [job, state.place, simple.clear, simple.hangs, why, state.approved, state.unseen, on?.first, rounds(state)], none: [simple.clear, why, state.approved, on?.first], change: [simple.clear, why, job.do],
    over: [simple.over?.id, simple.over?.title, simple.over?.words, simple.over?.right, simple.clear, why, rounds(state)], broken: [on?.broken], held: [why, simple.held, simple.seen, on?.fault, state.bell, state.help, state.fallen], hands: [why],
    setup: [state.setup, state.join, state.ready, state.linked, on && [on.confirmed, on.shots, on.blind]], opening: [on?.needs], empty: [why, on?.skip], batch: [batch, simple.clear, why], asks: [batch, simple.clear, why], wrong: [simple.waits] }[now] || []];
}

export function now(state, kit) {
  return { works, held, hands, main, none, change, over, batch, asks, wrong, empty, off, broken, setup: () => kit.setup(), ready: () => [],
    opening: ({ desk: on }) => on?.needs ? [headline("I need a camera above me, looking down."), lead("When I see one, I go on by myself. I do not move yet.")]
      : [headline("Getting ready."), lead("I look which camera is which. I do not move yet.")] }[face(state)](state, kit);
}

const LONG = 60;      // letters of a heading that has to be smaller
const headline = text => heading(text, text.length > LONG);
const told = words => Object.assign(new Error(words), { told: true });
const lead = text => text && h("p.lead", {}, text);
const why = ({ why, simple, health }) => { const words = simple.trouble || why; return words && words !== health?.guard && h("p.bad", { role: "status" }, words); };
/** The guard was seen not to cut the power. Whoever stopped the robot, and also at rest: nobody may go near it. */
const power = ({ health }) => health?.guard && h("p.bad", { role: "status" }, health.guard);
const go = (kit, to) => () => { page = to; typed = ""; kit.redo(); (to === "change" ? $("words") : $("now").querySelector("h1"))?.focus(); };

/** A button that moves the arm. It hears nothing in its first second, and never the Enter key: nobody may start an arm by accident, by a
 *  press that was meant for what stood there before, or while they write. */
function starts(label, act, kind = "") {
  const one = button(label, act, { kind }), wait = Math.max(DEAF, moved + AFTER - Date.now());
  one.classList.add("big");
  one.addEventListener("keydown", event => { if (event.key === "Enter") event.preventDefault(); });
  one.disabled = true; setTimeout(() => { one.disabled = false; }, wait);
  return one;
}

const KEEP = "Keep this page in front: then Esc stops me too.";
/** Fullshift's own window around this page hears Esc from wherever somebody is, and says so to the page before it is loaded. */
const everywhere = () => window.fullshiftWindow === true;

/** What has to be so before every press, and the button, or what else stands beside it. Behind a guard somebody ticks it once in each session. */
const also = ({ job }) => job.press ? " " + job.press.replace(/\.$/, "") : "";
const away = state => h("p", {}, state.desk ? `Press when everybody is ${words(state).far ? words(state).far + " away from me" : "away from me"}${also(state)}.`
  : `Press when the guard is shut and nobody is near me${also(state)}.`);
function press(state, ...buttons) {
  const { desk: on, simple } = state;
  const box = !on && !simple.clear && h("input", { type: "checkbox", checked: looked, onchange: () => { looked = box.checked; } });
  const keep = face(state) === "empty" && words(state).three || !everywhere() && KEEP;
  const look = () => { if (box && !box.checked) { box.focus(); throw told("Look first, then tick the box above."); } return true; };
  return h("div.press", {}, power(state), box ? h("label.guard-check", {}, box, h("span", {}, `The guard is shut, nobody is near${also(state)}, and only what I need is inside.`)) : away(state),
    h("div.line", {}, buttons.map(one => { if (one instanceof Node) return one; const [label, act, kind] = one; return starts(label, async () => { const clear = look(); await act(clear); looked = false; }, kind); })),
    keep && h("p.small", {}, keep), why(state));
}
const run = (state, kit, more = {}) => async clear => { const { over } = state.simple; await kit.act("start", { clear, ...(typeof more === "function" ? more() : more) }); page = typed = ""; seen = over?.id || seen; };

function asked(label, hint) {
  const one = field(label, { id: "words", maxlength: 4000, placeholder: hint, rows: 2, spellcheck: "true" }, "textarea");
  one.input.classList.add("big"); one.input.value = typed;
  one.input.addEventListener("input", () => { typed = one.input.value; });
  return one;
}

// ---------------------------------------------------------------- it rests

const LINE = "inside the white line in the picture. I stay still until you press.";
function main(state, kit) {
  const { job, simple, approved: from, desk: on } = state, out = job.out.replace(/[.!]$/, "");
  const title = simple.hangs ? "I get up first, then I go on." : simple.unmoved ? "Stopped." : says(state);
  return [(simple.hangs || simple.unmoved) && h("p.job", {}, says(state)), headline(title),
    simple.unmoved && lead("I had not moved yet."),
    on?.first === "out" && lead(`Put ${out ? out[0].toLowerCase() + out.slice(1) : "the things"} ${LINE}`),
    state.place && h("p.small.installation", {}, state.place),
    state.practice && h("p.small", {}, "Simulation · No real equipment"),
    from?.version && h("p.small", {}, job.title + " · Version " + from.version + " · Approved by " + from.by),
    from && approved(from, kit), news(state),
    press(state, ["Start", run(state, kit)]),
    state.unseen && h("p.small", {}, "First I look around, for about three minutes."), rounds(state)?.on && h("p.small", {}, "I go on by myself until nothing is left.")];
}

const none = (state, kit) => {
  const what = asked("What should I do?", "In your own words");
  what.firstChild.className = "off-sight";
  return [headline("What should I do?"), what, state.desk?.first === "out" && lead(`Put the things ${LINE}`), state.approved && approved(state.approved, kit),
    press(state, ["Start", run(state, kit, () => { if (!typed.trim()) { what.input.focus(); throw told("Say first what I should do."); } return { do: typed }; })])];
};

const change = (state, kit) => {
  const what = asked("What should I do differently?", "In your own words");
  what.firstChild.className = "off-sight";
  return [h("p.job", {}, says(state)), headline("What should I do differently?"), what,
    press(state, ["Start", run(state, kit, () => { if (!typed.trim()) { what.input.focus(); throw told("Say first what I should do differently."); } return { do: typed, differently: true }; })])];
};

/** A job that the customer approved on Fullshift's page. Only where somebody wrote another one here a person has to choose. */
function approved({ by, changed, new: next }, kit) {
  if (!next || !changed || next.kept) return next && changed && h("p.small", {}, `${next.by} approved another job. `, quiet("Take that one", () => kit.act("job/approved", { use: true })));
  const take = use => () => kit.act("job/approved", { use });
  return h("div.asks", {}, h("strong", {}, `${next.by} approved another job:`), h("p", {}, next.words.says || next.words.do),
    h("div.line", {}, button("Take that one", take(true), { kind: "less" }), quiet("Keep this one", take(false))));
}

// ---------------------------------------------------------------- it works

/** The line and the button stay the same ones from the first second to the last, so that no press on Stop falls between two of them. */
function works(state, kit) {
  const stop = kit.stop(), last = state.desk ? words(state).last : "In danger use the red button on the guard, never this one.";
  stop.replaceChildren(h("strong", {}, "Stop"), h("span", {}, h("span", {}, "or press Esc, top left on the keyboard"), last && h("small", {}, last)));
  stop.setAttribute("aria-label", "Stop");
  if (last) stop.setAttribute("aria-description", last);
  return [h("p.job", { id: "job-now" }), h("h1", { id: "doing", "aria-live": "polite", tabindex: "-1" }), h("p.lead", { id: "left" }), h("div.words", { id: "question" }), h("div.words", { id: "along" }),
    h("p.hands", { id: "hands" }), stop];
}

/** What stands under the line for a while. */
function along({ phase, knowing, batch, watch, simple }, kit) {
  watch = simple.wrong || watch;
  if (phase === "knowing") return knowing && h("progress", { max: knowing.steps, value: knowing.step, "aria-label": "How far it is" });
  return [batch?.running && h("p", {}, h("strong", {}, `${batch.right} right`), batch.wrong > 0 && `, ${batch.wrong} not right`),
    batch?.running && !batch.ending && quiet("Stop after this one", () => kit.act("batch/enough")), watch && h("p", { role: "status" }, /^Nobody/.test(watch) ? h("span.small", {}, watch) : h("strong", {}, watch))];      // small when there is nothing to do about it
}

/** The one line, and what is said about it: [what it does now, how much is left, what a person does meanwhile]. */
function line(state) {
  const { phase, simple, ending, question, batch, desk: on } = state, arms = on || state.one ? "My arm goes" : "My arms go";
  const stay = on ? "Keep your hands away. Stay where you can press Stop." : "Keep the guard shut. Stay where you can press Stop.";
  if (ending && (on || /pressed Stop/.test(state.why))) return ["Stopping", on ? "Keep your hands away." : "", ""];
  if (phase === "back" && state.health?.busy) return ["I check myself", "About a minute, with small slow movements of one joint after the other.", stay];
  if (ending || phase === "back") return [arms + " back", simple.reading ? "Then I go on with the job." : `A few seconds. Then press Start${on?.first === "empty" || !state.job.do ? "" : ", and I go on with the job"}.`, stay];
  if (question) return [question.replace(/\.$/, ""), on ? "I stay still until you answer." : "", ""];      // what counts then stands over the answers
  if (phase === "showing" || on?.first === "looking") return ["I look around", "About three minutes. Then I tell you what I need.", stay];
  if (phase === "knowing") return ["I look around", "About three minutes. Then I start with the job.", stay];
  if (phase === "between") return [batch?.doing === "rests" ? "My motors are warm, I rest" : batch?.round ? "Looking at the result" : "Looking at what is there", "", stay];
  return [simple.line, simple.left, stay];
}

/** What changes while nothing is drawn anew. */
export function beat(state, kit) {
  if (moving(state)) moved = Date.now();
  const doing = $("doing"), time = $("time");
  if (time) { time.hidden = !moving(state) || !state.seconds; time.textContent = lasting(state.seconds); }
  if (!doing) return;
  const [now, more, hands] = line(state), end = /[?!]$/.test(now), job = moving(state) && state.phase !== "showing" ? says(state) : "";
  if (doing.dataset.words !== now) { doing.dataset.words = now; doing.classList.toggle("long", now.length > LONG); doing.replaceChildren(now, ...end ? [] : [h("span.stop", {}, ".")]); }
  for (const [id, text] of [["left", more], ["hands", hands], ["job-now", job]]) { const one = $(id); if (one.textContent !== text) one.textContent = text; one.hidden = !text; }
  kit.part("question", [state.question, state.answers], () => state.question && answer(state, kit));
  kit.part("along", [state.phase, state.knowing, state.batch, state.watch, state.simple.wrong], () => along(state, kit));
}

/** The arm goes on with the answer, so this is a press like Start. */
function answer(state, kit) {
  const { answers } = state, say = text => kit.act("tell", { words: text });
  if (answers?.length) return h("div.press", {}, away(state), h("div.line", {}, answers.map((text, i) => starts(text, () => say(text), i ? "plain" : ""))));
  const one = field("Your answer", { maxlength: 500, autocomplete: "off" });
  return h("div.press", {}, away(state), h("div.line", {}, one, starts("Answer", () => { if (!one.input.value.trim()) { one.input.focus(); throw told("Write your answer first."); } return say(one.input.value); })));
}

// ---------------------------------------------------------------- after it

/** One of many is done. Whoever says that it is right goes on with the same press, and after a few of them it does the rest alone. */
function one(state, kit) {
  const { words: what, id, right, left: more } = state.simple.over, { yes, of, on, checked } = rounds(state), count = yes + (right ? 0 : 1), rest = on || checked && count >= of;
  const judge = right => kit.act("judge", { id, right }), no = button("No", async () => { await judge(false); go(kit, "change")(); }, { kind: "plain big" });
  const next = async clear => { if (!right) await judge(true); await run(state, kit)(clear); };
  const out = state.job.out.replace(/[.!]$/, "");
  return [headline(right ? "Done." : "Is it right?"), lead(what), more === false && lead(right && out ? `Put out ${out[0].toLowerCase() + out.slice(1)} for the next ones.` : "I see nothing more to do."), news(state),
    right ? press(state, [rest ? "Do the rest" : "Next one", next]) : more === false ? h("div.line", {}, button("Yes", async () => { await judge(true); kit.redo(); }, { kind: "big" }), no)
      : press(state, [rest ? "Yes, do the rest" : "Yes, next one", next], no),
    h("p.small", {}, rest ? "I go on by myself until nothing is left." : checked && `${count} of ${of} right in a row. After that I go on by myself.`)];
}

function over(state, kit) {
  if (piece(state)) return one(state, kit);
  const { how, title, words: what, id, right } = state.simple.over, out = state.job.out;
  const again = { done: "Start", unsure: "Start", not: "Go on", broke: "Start", stopped: "Start" }[how], next = own(state) && ["done", "unsure"].includes(how) && asked("What should I do next?", "Something new, or what was not right");
  return [headline(title), lead(what), news(state),
    how === "unsure" && (right === undefined ? h("div.line.was", {}, button("Yes", () => kit.act("judge", { id, right: true }), { kind: "plain less" }), button("No", () => kit.act("judge", { id, right: false }), { kind: "plain less" }))
      : h("p", { role: "status" }, right ? "You said yes. Thank you." : "You said no. Thank you.")),
    next || lead([how === "done" && out && `Put out ${out[0].toLowerCase() + out.slice(1).replace(/[.!]$/, "")} for the next one.`, "I stay still until you press."].filter(Boolean).join(" ")),
    press(state, [again, run(state, kit, () => next && typed.trim() ? { do: typed } : {})])];
}

/** Many rounds from one press, and how they ended. */
function batch(state, kit) {
  const { state: how, say: words, right, wrong, unsure, on } = state.batch;
  return [headline(how !== "over" ? "I stopped." : right ? "Done." : "There is nothing to do."), lead(words),
    right + wrong + unsure > 0 && h("p", {}, h("strong", {}, `${right} right`), wrong > 0 && `, ${wrong} not right`, unsure > 0 && `, ${unsure} not sure`),
    how === "over" && lead(state.job.out ? `Put out ${state.job.out[0].toLowerCase() + state.job.out.slice(1).replace(/[.!]$/, "")} for the next ones.` : "Put the next things out."), state.batch.why !== "trouble" && news(state),
    press(state, [on ? "Go on" : "Start", clear => kit.act("batch", { on: !!on, clear })])];
}
function asks(state, kit) {
  const say = right => kit.act("batch/answer", { right });
  return [headline("Is this right?"), lead(`This is number ${state.batch.round}. I stay still until you answer.`), news(state),
    press(state, ["Yes, go on", async clear => { await say(true); await kit.act("batch", { on: true, clear }); }], button("No", () => say(false), { kind: "plain big" }))];
}

/** What went wrong on the way and is dealt with. Nobody has to press for having read it: the next press says so. */
const news = ({ simple }) => simple.news?.length > 0 && h("div.words", { id: "news", role: "status" }, simple.news.map(text => h("p", {}, text)));

/** What somebody has to deal with before anything starts again. */
const WHO = { manager: "the manager", fullshift: "Fullshift" };
function wrong(state, kit) {
  const { id, title, words: what, care, tell, sent } = state.simple.waits, them = tell.map(one => WHO[one]).join(" and ");
  return [headline(title), what && what !== title && lead(what), care && lead(care), h("p", {}, "Keep to the safety rules of this place before you reach in. I stay still until you press."),
    them && !state.practice && h("p.small", {}, sent ? `Fullshift has the message for ${them}.` : `No message has left me yet. If it cannot wait, call ${them} yourself.`),
    h("div.press", {}, h("div.line", {}, button("It is put right", () => kit.act("trouble/done", { id }), { kind: "big" })))];
}

/** Before it looks around for the first time. */
const empty = (state, kit) => [headline("Take everything away in front of me."), lead("The camera stays. When you press, I get up and look around, about three minutes."),
  press(state, ["Start", clear => kit.act("first", { clear })]),
  state.desk?.skip && h("p.small", {}, quiet("Skip it", () => desk.pick(kit)), ": then I go by sight, and that is less exact.")];

// ---------------------------------------------------------------- it was stopped

function held(state, kit) {
  const { desk: on, simple } = state, about = words(state);
  if (on?.fault) return [headline("My arm does not answer."), lead("Keep your hands away. Close Fullshift and open it again."), h("p.small", {}, on.fault)];
  const person = simple.held === "person";
  if (state.fallen) return [headline("My arms have dropped."), called(state), h("div.press", {}, h("div.line", {}, button("Fold them by hand", kit.fold, { kind: "big" }))), why(state)];
  if (!on) return [headline(person ? "Stopped." : "I stopped."), person && power(state), lead("Look from outside that nobody is near and nothing is caught."), called(state),
    h("div.press", {}, h("div.line", {}, starts(state.one ? "Bring my arm back" : "Bring my arms back", () => kit.act("back", { confirmed: true }))),
      !everywhere() && h("p.small", {}, KEEP), !person && why(state))];
  return [headline(person ? "Stopped." : "I stopped."), simple.seen && h("p", {}, simple.seen), lead(person && about.held || "My arm is still out. Keep your hands away until it is back."), about.caught && h("p", {}, about.caught),
    press({ ...state, why: "" }, ["Bring my arm back", () => kit.act("back", { confirmed: true })])];
}
/** Where the switch is, under the picture, as long as somebody may need it. */
export const beside = state => { const about = words(state); return face(state) === "held" && !state.desk?.fault && about.switch && about.pictures?.switch && h("div.line.switch", {}, h("img", { src: "arm/" + about.pictures.switch, alt: "" }), h("p", {}, about.switch)); };

const hands = (state, kit) => [headline("Fold my arms."), lead("Fold both arms back until they rest on their stops, open the hands and step away."), why(state), h("div.press", {}, h("div.line", {}, starts("They are folded", () => kit.act("ready"))))];

/** Steps for a person's hands, as this kind of arm wants them. */
const steps = ({ title, words: say = [], steps: list = [], after }) => [headline(title), say.map(lead), list.length > 0 && h("ol.steps", {}, list.map(text => h("li", {}, text))), after && h("p", {}, after)];
const off = state => steps(words(state).off);
const FULL = { title: "This computer's disk is full.", words: ["I make no more moves, but my arm can come down. Keep your hands away from under it.", "Delete something on this computer that you do not need. Then close Fullshift and open it again."] };
function broken(state) {
  if (state.desk.broken === "disk") return steps(FULL);
  const about = words(state)[{ motor: "motor", unplugged: "unplugged", lost: "cut" }[state.desk.broken]];
  return about ? steps(about) : steps({ title: state.desk.broken === "lost" ? "Cut my power now." : "Switch me off.", words: ["Keep your hands away from under my arm: it can come down.", "Then close Fullshift and open it again."] });
}

// ---------------------------------------------------------------- the line below

export function links(state, kit) {
  const now = face(state), about = words(state).off;
  if (["change", "off"].includes(now)) return quiet("Back", go(kit, ""));
  if (now === "over" && piece(state) && state.simple.over.right === undefined) return null;      // that is what its No is for
  if (now === "over" && own(state) && ["done", "unsure"].includes(state.simple.over.how)) return null;      // there is a field already
  return ["main", "over", "batch"].includes(now) && state.job.do && quiet(now === "over" && state.simple.over.how === "done" ? "Not right? Do it differently" : "Do it differently", go(kit, "change"));
}
export const offlink = (state, kit) => ["main", "none", "over", "batch"].includes(face(state)) && words(state).off && quiet(words(state).off.link, go(kit, "off"));

/** Under Details: what a person says about the last try. */
export function verdict(state, kit) {
  const last = state.tries[state.tries.length - 1];
  if (!last || moving(state)) return null;
  const should = field("It should have …", { maxlength: 300, autocomplete: "off" }), keep = right => kit.act("judge", { id: last.id, right, lesson: should.input.value });
  should.input.value = last.lesson || "";
  should.input.addEventListener("change", () => { if (should.input.value.trim()) keep(null).catch(() => {}); });
  return h("div.stack.tight", {}, h("h3", {}, "The last try"), "right" in last && h("p", {}, last.right ? "It counts as right." : "It counts as not right."),
    h("div.line.was", {}, h("span", {}, "Was it right?"), button("Yes", () => keep(true), { kind: "plain less" }), button("No", () => keep(false), { kind: "plain less" })), should);
}
