/* The front of the robot's page: one field, one button. While it works one line and one red Stop. After it Done, or why not.
   Everything else lies under Details, which `robot.js` draws. `robot.js` also gives what is needed here as `kit`.
   Where other parts of Station are built in, their fields are shown here too: `knowing` (it measures itself), `batch`, `approved` (a job
   from the Office), `watch` (what an AI that watches along sees) and `join`. Without them nothing of that is drawn. */
import * as desk from "./desk.js";
import { held as called } from "./bell.js";
import { h, headline, button, quiet, field, sentence, say, trouble, lasting } from "./ui.js";

const $ = id => document.getElementById(id);
const REST = 1500;      // for so long a button that moves the arm does not hear a press that was meant for the Stop before it
let state = null, typed = null, other = 0, fresh = false, looked = false, moved = 0, left = "", sent = {};      // `other`: how often somebody began something else. `sent`: the lesson of each try

export const moving = state => ["running", "back", "showing", "knowing", "between"].includes(state.phase) || state.simple.reading;

/** Which of the few faces the page has now. */
function face(state) {
  const { phase, simple, batch } = state;
  if (moving(state)) return "works";
  if (phase !== "ready") return phase;                                                 // held, hands, opening
  if (state.desk?.looking) return "opening";
  if (!state.ready || state.join || Object.keys(state.setup?.measure || {}).length || state.desk && desk.busy(state)) return "setup";
  if (batch?.state === "asks") return "asks";
  if (fresh) return "ready";
  if (batch?.state && !simple.over && left !== batch.id + batch.round) return "batch";
  return simple.over ? "over" : "ready";
}
/** For a job that is done with one thing after the other: how many a person has called right in a row, of how many it takes until
    the same press starts all the rest. */
const rounds = ({ batch }) => batch && batch.earned !== null ? { yes: batch.earned, of: batch.of, on: !batch.missing, checked: batch.checked } : null;

/** Where a person writes, the words come first. Everywhere else the picture does, where there is no room for both. */
export const front = state => ["ready", "setup"].includes(face(state));
/** The picture would only be in the way. */
export const alone = state => ["setup", "opening"].includes(face(state));

/** The page is drawn anew only when this changes. What changes every second is put in by `beat`, so that nobody loses a word or a press. */
export function key(state) {
  const now = face(state), { simple, batch, desk: on } = state, why = [state.why, simple.why, simple.trouble];
  return [now, ...{ ready: [other, simple.clear, why, state.approved, state.unseen, rounds(state)], over: [simple.over?.id, simple.over?.words, simple.over?.right, simple.clear, why, rounds(state)],
    setup: [state.setup, state.join, state.ready, state.linked, on && [on.confirmed, on.shots, on.blind]], held: [why, on?.fault, simple.clear, state.bell, state.help, state.fallen], hands: [why], batch: [batch, simple.clear, why], asks: [batch, simple.clear, why] }[now] || []];
}

export function now(state, kit) {
  return { works, held, hands, ready, over, batch, asks, setup: () => kit.setup(), opening: () => [headline("Getting ready."), h("p.lead", {}, "It looks which camera is which. Nothing moves yet.")] }[face(state)](state, kit);
}

const told = words => Object.assign(new Error(words), { told: true });
const big = (label, act, options = {}) => { const one = button(label, act, options); one.classList.add("big"); return one; };
const why = ({ why, simple }) => { const words = simple.trouble || (simple.why ?? why); return words && h("p.bad", { role: "status" }, words); };

/** A button that moves the arm. Where Stop was a moment ago it is deaf, so that whoever presses Stop twice starts nothing. */
function careful(label, act) {
  const one = big(label, act), wait = moved + REST - Date.now();
  if (wait > 0) { one.disabled = true; setTimeout(() => { one.disabled = false; }, wait); }
  return one;
}

/** Before the first movement of a session somebody looks. [the box, whether it may start] */
function look({ simple, desk: on }) {
  if (simple.clear) return [null, () => true];
  const box = h("input", { type: "checkbox", checked: looked, onchange: () => { looked = box.checked; } });
  return [h("label.guard-check", {}, box, h("span", {}, on ? "My hands are away from the arm, only what it needs is on the desk, and I can reach the arm's switch."
    : "The guard is shut, nobody is near, and only what it needs is inside.")),
    () => { if (!box.checked) { box.focus(); throw told("Look first, then tick the box above."); } return true; }];
}

// ---------------------------------------------------------------- one field, one button

function ready(at, kit) {
  const [box, seen] = look(at), title = headline("What should it do?"); title.id = "ask-job";
  const words = h("textarea.big", { id: "job-words", rows: 3, maxlength: 4000, "aria-labelledby": "ask-job", placeholder: "Put the red cube on the blue one", spellcheck: "true" });
  words.value = typed ?? (fresh ? "" : at.job.do);
  words.addEventListener("input", () => { typed = words.value; beat(state); });
  let soon = 0;
  const read = async () => {      // the AI may read it before Start is pressed, so that what it takes for right stands here in time
    if (!words.isConnected || !words.value.trim() || words.value.trim() === state.job.do) return;
    try { await kit.act("words", { do: words.value, other: fresh }); } catch (error) { if (words.isConnected) trouble(words, error.message); }
  };
  words.addEventListener("change", () => { soon = setTimeout(read, 250); });      // not when it was left for a press on Start, which brings the words itself
  return [title, words, box,
    careful("Start", async () => {
      if (!words.value.trim()) { words.focus(); throw told("Say first what it should do."); }
      const clear = seen();
      clearTimeout(soon);
      await kit.act("start", { do: words.value, other: fresh, clear });
      typed = null; fresh = looked = false;
    }),
    why(at), h("div.right-when", { id: "right-when" }), at.approved && approved(at, kit),
    at.unseen && h("p.small", {}, "First it gets to know the place, for about three minutes. There is nothing for you to do."),
    rounds(at)?.on && h("p.small", {}, "It goes on by itself until nothing is left.")];
}

/** A job that the customer approved on Fullshift's page. Only where somebody wrote another one here a person has to choose. */
function approved({ approved: { by, changed, new: next } }, kit) {
  if (!next) return h("p.small", {}, `${changed ? "Changed here since it was approved" : "Approved"} by ${by}.`);
  const take = use => () => kit.act("job/approved", { use });
  if (!changed || next.kept) return h("p.small", {}, `${next.by} approved another job. `, changed ? quiet("Use that one", take(true)) : "It comes after this one.");
  return h("div.asks.stack.tight", {}, h("strong", {}, `${next.by} approved another job:`), h("p", {}, next.words.do), h("div.line", {}, button("Use that one", take(true), { kind: "less" }), quiet("Keep this one", take(false))));
}

// ---------------------------------------------------------------- it works

/** The line and the button stay the same ones from the first second to the last, so that no press on Stop falls between two of them. */
const works = ({ desk: on }, kit) => [h("h1", { id: "doing", "aria-live": "polite", tabindex: "-1" }), kit.stop(), h("div.words", { id: "question" }), h("div.words", { id: "along" }),
  h("p.small", {}, on ? "The Esc key stops it too. So does the arm's own switch, and the arm then sinks down." : "Stop holds both arms where they are. In danger use the red button on the guard, never this one.")];

/** What stands under Stop for a while. */
function along({ phase, knowing, batch, simple, job, watch }, kit) {
  if (phase === "knowing") return [knowing && h("progress", { max: knowing.steps, value: knowing.step, "aria-label": "How far it is" }), h("p", {}, "This takes about three minutes. Then it starts by itself.")];
  if (batch?.running) return [h("p.lead", {}, h("strong", {}, `${batch.right} right`), batch.wrong > 0 && `, ${batch.wrong} not right`),
    !batch.ending && quiet("Stop after this one", () => kit.act("batch/enough"))];
  return phase === "running" && [simple.filled && h("p", {}, h("span.muted", {}, "Right when: "), job.right), watch && h("p.small", { role: "status" }, watch)];
}

/** The one line: what it does now. */
function line({ phase, simple, ending, question, batch, desk: on }) {
  if (ending) return on ? "Stopping" : "Going back";
  if (question) return "It has a question";
  if (simple.reading) return simple.line;
  return { back: "Going back", showing: "Looking at the desk", knowing: "Getting to know this place", between: batch?.doing === "rests" ? "Resting, the motors are warm" : batch?.round ? "Looking at the result" : "Looking at the place" }[phase] || simple.line || "Working";
}

/** What changes while nothing is drawn anew. */
export function beat(at, kit) {
  state = at;
  if (moving(at)) moved = Date.now();
  const doing = $("doing"), time = $("time"), right = $("right-when"), words = line(at);
  if (doing && doing.dataset.words !== words) { doing.dataset.words = words; doing.replaceChildren(words, h("span.stop", {}, ".")); }
  if (doing && kit) {
    kit.part("question", at.question, () => at.question && [h("div.asks", { role: "status" }, h("strong", {}, at.question)), kit.talk("Your answer", "Say it")]);
    kit.part("along", [at.phase, at.knowing, at.batch, at.watch, at.simple.filled && at.job.right], () => along(at, kit));
  }
  if (time) { time.hidden = !moving(at) || !at.seconds; time.textContent = lasting(at.seconds); }
  if (!right || right.contains(document.activeElement)) return;
  const same = ($("job-words")?.value.trim() === at.job.do && at.job.right) || "";
  if (right.dataset.words === same) return;
  right.dataset.words = same;
  right.replaceChildren(...same ? [h("span.small", {}, "Right when"), sentence(same, words => change({ right: words }), "Right when")] : []);
}
let change = () => {};
/** How a part of the job is saved. */
export const use = save => { change = save; };

// ---------------------------------------------------------------- after it

const else_ = kit => big("Something else", () => { other += 1; fresh = true; typed = null; left = state.batch ? state.batch.id + state.batch.round : ""; kit.redo(); $("job-words")?.focus(); }, { kind: "plain" });

function over(at, kit) {
  const { how, words, id, right, lesson: said = "" } = at.simple.over, [box, seen] = look(at), many = rounds(at);
  if (many && ["done", "unsure"].includes(how) && right !== false) return piece(at, kit, many);
  const should = field("It should have …", { maxlength: 300, autocomplete: "off", placeholder: "gone lower before it closed the hand" });
  let kept = should.input.value = said || sent[id] || "";
  let saving = Promise.resolve();
  const keep = (yes = null) => saving = saving.catch(() => {}).then(async () => {      // one after the other, so that a new try has the lesson. It counts also when nobody says yes or no
    const lesson = should.input.value.trim();
    const fresh = lesson !== kept ? lesson : "", before = kept;
    if (yes === null && !fresh) return;
    kept = sent[id] = lesson;
    try { await kit.act("judge", { id, right: yes, lesson: fresh }); } catch (error) { kept = sent[id] = before; throw error; }
    if (fresh) say("It remembers that.");
  });
  const again = careful("Try again", async () => { const clear = seen(); await keep(); await kit.act("start", { clear }); looked = false; });
  should.input.addEventListener("change", () => keep().catch(error => trouble(should, error.message)));
  should.input.addEventListener("keydown", event => { if (event.key === "Enter") should.input.blur(); });
  if (many) return [headline(right === false && how !== "not" ? "Not right." : { not: "I could not do it.", stopped: "It was stopped." }[how]), words && how !== "done" && h("p.lead", {}, words), should, box,
    h("div.two-ways", {}, again, else_(kit)), why(at)];
  return [headline({ done: "Done.", not: "I could not do it.", unsure: "Is it done?", stopped: "It was stopped." }[how]), words && h("p.lead", {}, words), box,
    h("div.two-ways", {}, again, else_(kit)),
    why(at), h("p.small", {}, "Put the things back before you press Try again. It starts at once."), should,
    ["done", "unsure"].includes(how) && (right === undefined ? h("div.line.was", {}, h("span", {}, "Was it right?"), button("Yes", () => keep(true), { kind: "plain less" }), button("No", () => keep(false), { kind: "plain less" }))
      : h("p", { role: "status" }, right ? "You said it was right. Thank you." : "You said it was not right. Thank you."))];      // when it could not, there is nothing to ask
}

/** One of many was done. Whoever says that it is right goes on with the same press, and after a few of them it does the rest alone. */
function piece(at, kit, { yes, of, on, checked }) {
  const { words, id, right, left } = at.simple.over, [box, seen] = look(at), count = yes + (right ? 0 : 1), rest = on || checked && count >= of;
  const judge = right => kit.act("judge", { id, right, lesson: "" }), no = big("No", async () => { await judge(false); kit.redo(); }, { kind: "plain" });
  const go = async () => { const clear = seen(); if (!right) await judge(true); await kit.act("start", { clear }); looked = false; };
  return [headline(right ? "Done." : "Is it right?"), words && h("p.lead", {}, words), left === false && h("p.lead", {}, "I see nothing more to do."), box,
    right ? h("div.two-ways", {}, careful(rest ? "Do the rest" : "Next one", go), else_(kit))
      : left === false ? h("div.two-ways", {}, big("Yes, it is right", async () => { await judge(true); kit.redo(); }), no)
        : h("div.two-ways", {}, careful(rest ? "Yes, do the rest" : "Yes, next one", go), no), why(at),
    h("p.small", {}, right && left === false && "Put new things out first. ", rest ? "It goes on by itself until nothing is left." : checked && `${count} of ${of} right in a row. Then it goes on by itself.`)];
}

/** Many rounds from one press, and how they ended. */
function batch(at, kit) {
  const { state: how, say: words, right, wrong, unsure, on } = at.batch, [box, seen] = look(at), go = again => async () => { await kit.act("batch", { on: again, clear: seen() }); looked = false; };
  return [headline(how !== "over" ? "It stopped." : right ? "All done." : "Nothing to do."), h("p.lead", {}, words),
    right + wrong + unsure > 0 && h("p.lead", {}, h("strong", {}, `${right} right`), wrong > 0 && `, ${wrong} not right`, unsure > 0 && `, ${unsure} not sure`), box,
    h("div.two-ways", {}, on ? careful("Go on", go(true)) : careful("Start again", go(false)), else_(kit)), why(at), !on && h("p.small", {}, "Put new things out first. It starts at once.")];
}
function asks(at, kit) {
  const { batch: { round } } = at, [box, seen] = look(at), say = right => () => kit.act("batch/answer", { right });
  const go = async () => { const clear = seen(); await say(true)(); await kit.act("batch", { on: true, clear }); looked = false; };
  return [headline("Is this right?"), h("p.lead", {}, `This is number ${round}. I am not sure about it.`), box, h("div.two-ways", {}, careful("Yes, go on", go), big("No", say(false), { kind: "plain" })), why(at)];
}

// ---------------------------------------------------------------- it was stopped

function held(at, kit) {
  const { desk: on } = at;
  if (on?.fault) return [headline("Switch the arm off."), h("p.lead", {}, "Hold it while you do, because it sinks down. Pull out its USB cable and look at it. Then close Fullshift and open it again: power first, wait for its screen, USB cable last."),
    h("p.small", {}, on.fault)];
  const known = !on && called(at);      // the first rule at a robot behind a guard, how hot it gets, and who has been called
  if (at.fallen) return [headline("The arms have dropped."), known, big("Fold them by hand", kit.fold), why(at)];
  return [headline(at.simple.clear ? "Stopped." : "First bring it back."), h("p.lead", {}, on ? "Take your hands away and see that nothing is in the way, then bring the arm back."
    : "Look from outside that nobody is near and nothing is caught, then bring the arms back."),
    careful("Bring it back", () => kit.act("back", { confirmed: true })), !/pressed Stop|rest pose/.test(at.why) && why(at), known];
}
const hands = (at, kit) => [headline("Fold the arms."), h("p.lead", {}, "Fold both arms back until they rest on their stops, open the hands and step away."), why(at), big("They are folded", () => kit.act("ready"))];
