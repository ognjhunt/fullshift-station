/* The robot's own page. It asks `state` once a second and says what a person presses. Nothing here decides anything.
   The front with its one field and one button is `simple.js`. Here is what lies under Details, and how all of it is drawn. */
import * as desk from "./desk.js";
import * as simple from "./simple.js";
import { red } from "./bell.js";
import { follow } from "./rules.js";
import { inside } from "./inside.js";
import { joining } from "./join.js";
import { h, put, headline, button, quiet, field, rows, choices, mark, ask, say, clock, count, lasting, svg, trouble } from "./ui.js";
import { places as known } from "./places.js";

const $ = id => document.getElementById(id);
let state = null, view = "", chosen = "", shown = {}, drawn = 0;      // `view`: the camera on the page. `chosen`: the one that a person took under Details

/** An answer that was asked for before the one on the page is old news, however late it comes. */
let asked = 0, newest = 0;
async function call(path, body, kind = "application/json") {
  const n = ++asked;
  const signal = ["state", "hidden", "stop"].includes(path) ? AbortSignal.timeout(3000) : undefined;      // a program that hangs must not look like one that works
  const reply = await fetch(path, body === undefined ? { signal } : { signal, method: "POST", headers: { "Content-Type": kind }, body: kind === "application/json" ? JSON.stringify(body) : body });
  const answer = await reply.json().catch(() => null);      // an answer that broke off half way is none
  if (["state", "hidden"].includes(path) && (reply.status === 404 || answer && !answer.phase)) { leave(); return new Promise(() => {}); }      // no robot is open any more: the app shows another page here
  if (!reply.ok || !answer) throw Object.assign(new Error(answer ? answer.trouble || "That did not work." : "The robot's program does not answer. Look at its window."), { told: true });
  if (n < newest && state) return state;
  newest = n;
  return answer;
}
/** Who switches the arm off has just pulled out its plug, as the first step says, and still needs the others. So those stay until "Back". */
const leave = () => document.body.classList.contains("stays") ? setTimeout(leave, 200) : location.reload();
const act = async (path, body = {}, kind) => { state = await call(path, body, kind); draw(!/^(job|photo|snap|tell|words|judge|rules)/.test(path)); };
/** A Stop that the program has not heard is said again until it has. */
let owed = false;
async function halt() {
  owed = true;
  try { await act("stop"); owed = false; }
  catch (error) { if (error.told) { owed = false; throw error; } silent(); }
}

/** Draw a part again only when what it shows has changed, so that nobody loses the place where they type. */
function part(id, key, make) {
  key = JSON.stringify(key);
  if (shown[id] === key && $(id).firstChild || $(id).querySelector("button:active, label:active, input:active")) return;      // never under a finger that is pressing
  shown[id] = key; put($(id), make());
}

// ---------------------------------------------------------------- the job

function job() {
  const { job } = state, busy = simple.moving(state);
  const edit = (key, label, hint, tag = "textarea") => {
    const el = field(label, { placeholder: hint, disabled: busy, maxlength: { title: 90, do: 4000, says: 120, out: 200, press: 120 }[key] || 600 }, tag);
    el.input.value = job[key];
    el.input.addEventListener("change", async () => {
      try { state = await call("job", { [key]: el.input.value }); shown.job = jobKey(); trouble(el, ""); say("Saved."); draw(); } catch (error) { trouble(el, error.message); }
    });
    return el;
  };
  const prints = kind => h("div.stack.tight", {}, h("p.small", {}, kind === "right" ? "Photos of it done right" : "Photos of it done wrong"),
    h("div.prints", {}, job.photos.filter(name => name.startsWith(kind)).map(name => h("div.print", {}, h("img", { src: `photo/${name}?${++drawn}`, alt: `The job done ${kind}` }),
      !busy && quiet("Remove", () => act("photo/remove", { name }))))),
    !busy && h("div.line", {}, quiet("Take one now", () => act("snap/" + kind)), pick("Add a photo", "image/*", async file => act("photo/" + kind, await jpeg(file), "image/jpeg"))));
  return [h("h2", {}, "The job"),
    edit("title", "Name of the job", "Pack jars", "input"),
    edit("do", "What I should do", "Say it as you would to somebody new. Put each jar in the box, label facing out."),
    edit("says", "In one sentence, as I say it", "I put the jars in the box.", "input"),
    edit("out", "What to put out", "The jars and an empty box.", "input"),
    edit("press", "Also before every press", "and the machine stands still", "input"),
    edit("right", "It is right when", "Every jar stands in the box and the lid is shut."),
    edit("wrong", "It is wrong when", "A jar is left over, or a label faces the wrong way."),
    state.batch && [edit("round", "What it does with one of them", "Put one jar in the box."), edit("over", "It is finished when", "No jar is left on the table.")],
    h("div.kinds", {}, prints("right"), prints("wrong")),
    job.lessons.length > 0 && h("div.stack.tight", {}, h("h3", {}, "What it has learned"), h("ul.lessons", {}, job.lessons.map((lesson, i) =>
      h("li", {}, h("span", {}, lesson), !busy && quiet("Forget", () => act("job", { lessons: job.lessons.filter((_, k) => k !== i) })))))),
    h("div.line", {}, h("a", { href: "job.zip", download: "job.zip" }, "Save this job as a file"),
      !busy && pick("Open a job file", ".zip", async file => {
        if (job.do && !await ask({ title: "Replace the job on this robot?", body: "Its words, photos and lessons are replaced. Save it as a file first if you want to keep it.", actions: [["Replace it", () => true]], close: "Not yet" })) return;
        await act("job.zip", file, "application/zip"); say("This robot has the job now. Its cameras and limits stay its own."); })),
    h("p.small", {}, `The file holds the words, photos${state.rules ? ", lessons and the rules for this job" : " and lessons"}. Give it to the next robot, and it starts with what this one learned.`)];
}
const jobKey = () => JSON.stringify([state.job, simple.moving(state)]);

function pick(label, accept, use) {
  const input = h("input", { type: "file", accept, hidden: true }), press = quiet(label, () => input.click());
  input.addEventListener("change", async () => { const file = input.files[0]; input.value = ""; if (file) try { await use(file); } catch (error) { trouble(press, error.told ? error.message : "This file cannot be read."); } });
  return h("span", {}, press, input);
}

/** Any photo as a JPEG that is small enough, without where it was taken. */
async function jpeg(file, most = 1280) {
  const image = await createImageBitmap(file), size = Math.min(1, most / Math.max(image.width, image.height));
  const canvas = h("canvas", { width: Math.round(image.width * size), height: Math.round(image.height * size) });
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise(done => canvas.toBlob(done, "image/jpeg", .85));
}

// ---------------------------------------------------------------- the robot

/** What a person has to do before there can be a job: the first thing that is missing. */
function setup() {
  if (state.join) { const { words, side } = joining(state.join, what => act("join", { do: what })); return [...words, side]; }
  if (state.desk && state.ready) return desk.setup(state, kit);
  const todo = Object.entries(state.setup?.measure || {});
  if (todo.length) return todo[0][0] === "cameras" ? places(todo[0][1]) : sizes(...todo[0]);
  return [headline("Almost ready."), h("p.lead", {}, state.desk ? "This arm has no AI yet." : state.linked ? "Fullshift still has to give this robot its AI. They have been told." : "This copy of Station was not made for Fullshift's Office.")];
}

const fold = async () => { if (await sure("The arms go loose", ["I stand at the arms and hold both of them.", "I have taken out what the hands hold."], "Let them go loose")) await act("free", { confirmed: true }); };

/** Under Details: what somebody who knows this robot may want to press. */
function more() {
  const { phase } = state, { same, right, all, allright } = state.count, seen = state.desk ? desk.names : views;
  return [h("h2", {}, "The robot"),
    state.views.length > 1 && view === usual() && choices(Object.entries(seen).filter(([key]) => state.views.includes(key)), view, key => { chosen = view = key; fresh(); }, "Camera"),
    phase === "running" && !state.ending && talk("Tell it something while it works", "Say it"),
    ["running", "knowing"].includes(phase) && !state.ending && !state.desk && quiet("End this and go back", () => act("end")),
    phase === "held" && state.byhand && !state.fallen && quiet("Fold the arms by hand instead", fold),
    phase === "ready" && !simple.moving(state) && [simple.verdict(state, kit), state.desk && desk.more(state, kit), health(), (state.setup?.cameras || []).map(name => quiet(`Show it where the camera “${name}” stands`, () => stand(name))),
      state.setup && state.views.length > 1 && !state.setup.measure.cameras && quiet("Say again which camera is which", () => act("cameras", { given: null })),
      (state.setup?.uncut || []).map(name => quiet(`Choose what Fullshift may see of “${name}”`, () => inside(name, act)))],
    all > 0 && h("p", {}, same ? `${right} of ${same} right with the job as it is now.` : "Not tried yet since the job was changed.", all > same && ` ${allright} of ${all} right in all.`),
    state.known && h("p.small", {}, state.known),
    h("p.small", {}, "While I work, the pictures go to an AI on the internet."),
    state.practice && [h("p.small", {}, "This is a practice robot. Its table, arms and weights are simulated."), door()]];
}

/** What the check of today found, and what is no longer as it was in the tries before (`station/health.py`). */
function health() {
  const { checked, guard, lines = [], different = [] } = state.health || {};
  if (!state.health) return [];
  return [
    lines.length > 0 && h("div.stack.tight", {}, h("h3", {}, "What the check found"), h("ul.lessons", {}, lines.map(one => h("li", {}, h("span", {}, one.what + ".", h("br"), h("strong", {}, one.do + ".")))))),
    checked && !lines.length && !guard && h("p.good", {}, "Checked today. All fine."),
    different.length > 0 && h("div.stack.tight", {}, h("h3", {}, "Not as in the tries before"), h("ul.lessons", {}, different.map(what => h("li", {}, h("span", {}, what + "."))))),
    h("div.line", {}, quiet(checked ? "Check the robot again" : "Check the robot first, about a minute", async () => { if (await sure("The arms make small slow movements", ["The guard is shut and nobody is near."], "Check it")) await act("check"); }),
      (different.length > 0 || checked && lines.length > 0) && quiet("Take it as usual from now on", async () => {
        if (await ask({ title: "Is the robot right as it is now?", body: "What it does from now on becomes the usual. Say this after a repair, new fingertips or another place, and never to make a warning go away.", actions: [["It is right", () => true]], close: "Not yet" })) await act("usual"); }))];
}

/** Where each camera is. Asked only where the robot could not see it by itself when its hands closed and opened (`station/whichcam.py`). */
function places({ views, places }) {
  const picked = {}, hands = Object.values(places).some(words => words.includes("hand"));
  const say = words => words[0].toUpperCase() + words.slice(1);
  const wrong = text => { throw Object.assign(new Error(text), { told: true }); };
  return [headline("Where is each camera?"), h("p.lead", {}, "I could not see it by myself. Look at each picture and say where that camera is."),
    hands && h("p.small", {}, "Left and right are as you see them with your back to the robot."),
    h("div.kinds", {}, views.map(view => h("figure.photo.live", {}, h("img", { src: `view/${view}?${Date.now()}`, alt: "What this camera sees" }), h("figcaption", {},
      h("select", { "aria-label": "Where this camera is", onchange: event => { picked[view] = event.target.value; } }, h("option", { value: "" }, "Choose"),
        Object.entries(places).map(([place, words]) => h("option", { value: place }, say(words))), views.length > Object.keys(places).length && h("option", { value: "none" }, "Not used")))))),
    button("This is right", async () => {
      if (views.some(view => !picked[view])) wrong("Say it for every picture.");
      const used = Object.entries(picked).filter(([, place]) => place !== "none");
      if (new Set(used.map(([, place]) => place)).size < used.length) wrong("Two pictures have the same place.");
      const missing = Object.keys(places).find(place => !used.some(([, one]) => one === place));
      if (missing) wrong(`Which picture comes from the camera ${places[missing]}?`);
      await act("cameras", { given: Object.fromEntries(used.map(([view, place]) => [place, view])) });
    })];
}

/** Sizes that differ from site to site. The boxes are empty: what the robot was told stands beside them, as a guess. */
let unit = /-US$/i.test(navigator.language) ? "in" : "cm";
function sizes(key, { words, value }) {
  const boxes = [], long = { in: 0.0254, cm: 0.01 };
  const box = (label, number, way = 1) => {      // `way` turns a size to the right or behind into the minus that the robot counts with
    const one = field("", { type: "number", step: "any", required: true }), guess = h("span.small");
    one.append(guess);
    boxes.push(Object.assign(() => one.input.valueAsNumber * way * long[unit], { show() {
      one.firstChild.textContent = `${label}, in ${{ in: "inches", cm: "cm" }[unit]}`; guess.textContent = `My guess: ${+(number * way / long[unit]).toFixed(1)}`; one.input.value = "";
    } })); return one;
  };
  const six = (names, three, ways) => [0, 1, 2].map(i => h("div.two", {}, [0, 1].map(k => box(names[2 * i + k], three[i][k], ways[2 * i + k]))));
  const read = () => boxes.map(one => one() + 0), pairs = list => [0, 2, 4].map(i => [list[i], list[i + 1]]);
  const parts = {
    right_foot: () => [h("div.three", {}, box("Ahead", value[0]), box("To the right", value[1], -1), box("Higher", value[2]))],
    room: () => six(["Room behind", "Room ahead", "Room to the right", "Room to the left", "Height of the table", "Height of the ceiling"], value, [-1, 1, -1, 1, 1, 1]),
    blocks: () => value.map(([name, ...three]) => h("div.stack.tight", {}, h("h3", {}, name),
      six(["How far ahead its back edge is", "How far ahead its front edge is", "How far right its left edge is", "How far right its right edge is", "How high it begins", "How high it ends"], [three[0], [three[1][1], three[1][0]], three[2]], [1, 1, -1, -1, 1, 1]))) };
  const whole = { right_foot: read, room: () => pairs(read()),
    blocks: () => value.map(([name], i) => { const [ahead, [left, right], up] = pairs(read().slice(6 * i, 6 * i + 6)); return [name, ahead, [right, left], up]; }) };
  const all = parts[key]();
  boxes.forEach(one => one.show());
  return [headline("Measure this."), h("p.lead", {}, `This robot is set up as: ${state.setup.title}. Measure ${words}.`),
    h("p.small", {}, key === "room" ? "Behind, ahead, right and left are seen from the left arm's foot, with your back to the robot." : "Measure from the left arm's foot, with your back to the robot. Is something behind the foot, left of it or lower? Then write a minus before the number.", " A guess is only a guess: measure all of it. A wrong number here can send an arm into something."),
    choices([["in", "Inches"], ["cm", "Centimetres"]], unit, picked => { unit = picked; boxes.forEach(one => one.show()); }, "Measured in"),      // it empties the boxes: no number counts in another unit
    ...all, button("I measured it. This is right", async () => {
      if (read().some(Number.isNaN)) throw Object.assign(new Error("Write a number in every box."), { told: true });
      await act("size", { key, value: whole[key]() });
    })];
}

/** Where a camera stands: the same few points of the table, clicked in its picture and in a hand's, or typed in. */
async function stand(view) {
  await call("still", {});
  const other = state.setup.tellers[0], marks = [], list = h("ol.rows"), at = {};
  const say_ = h("p.small", { role: "status" });
  const draw = () => {
    put(list, marks.map((one, i) => h("li", {}, h("span.name", {}, one.place ? `${one.place.map(n => (n * 100).toFixed(1)).join(" and ")} cm` : "Clicked in both"), quiet("Remove", () => { marks.splice(i, 1); draw(); }))));
    say_.textContent = at[view] ? (other ? `Now the same point in “${other}”, or type where it is.` : "Now type where that point is.") : `Click a point on the table in “${view}”. ${marks.length} of at least 5.`;
  };
  const picture = async name => {
    const image = h("img", { src: `still/${name}?${Date.now()}`, alt: `What “${name}” sees` });
    try { await image.decode(); }                // before it is there, every click would be its upper left corner
    catch { throw Object.assign(new Error(`No picture came from “${name}”. Check the camera and try again.`), { told: true }); }
    image.addEventListener("click", event => {
      const box = image.getBoundingClientRect(), spot = [(event.clientX - box.left) / box.width * image.naturalWidth, (event.clientY - box.top) / box.height * image.naturalHeight];
      if (name === view) at[view] = spot; else if (at[view]) { marks.push({ at: at[view], by: name, there: spot }); delete at[view]; }
      draw();
    });
    return h("figure.photo.aim", {}, image, h("figcaption", {}, name));
  };
  const ahead = field("Ahead, in cm", { type: "number", step: "any" }), left = field("To the left, in cm", { type: "number", step: "any" });
  const type = quiet("Use these numbers", () => {
    const place = [ahead.input.valueAsNumber / 100, left.input.valueAsNumber / 100];
    if (!at[view] || place.some(Number.isNaN)) throw Object.assign(new Error(`First click the point in “${view}”, then write both numbers.`), { told: true });
    marks.push({ at: at[view], place }); delete at[view]; draw();
  });
  draw();
  const pictures = await Promise.all([view, other].filter(Boolean).map(picture));
  await ask({ title: `Where does the camera “${view}” stand?`, roomy: true, close: "Later", body: done => h("div.stack", {},
    h("p", {}, "Lay a few small things on the table, such as coins, as far apart as you can. Click each one in both pictures. Then the robot knows where things in this picture are."),
    h("div" + (other ? ".two" : ""), {}, pictures), say_, h("div.line", {}, ahead, left, type), list,
    button("Done", async () => { const answer = await call("learn", { view, marks }); state = answer; redo(); say(`It knows now, to ${answer.worst} mm.`); done(true); })) });
}
const redo = () => { shown.now = shown.more = ""; draw(); };

const door = () => { return quiet(doorShut ? "Open the guard, to see what happens" : "Shut the guard", async () => { doorShut = !doorShut; await act("door", { shut: doorShut }); redo(); }); };
let doorShut = true;
const stop = () => button("Stop", halt, { kind: "stop" });

function talk(label, press) {
  const words = field(label, { maxlength: 500, autocomplete: "off" });
  const send = async () => { if (!words.input.value.trim()) return; await act("tell", { words: words.input.value }); words.input.value = ""; };
  const form = h("form", { onsubmit: event => { event.preventDefault(); go.click(); } }, words);
  const go = button(press, send, { kind: "plain" }); form.append(go);
  return form;
}

const sure = (title, checks, yes) => ask({ title, body: done => {
  const boxes = checks.map(text => { const box = h("input", { type: "checkbox" }); return h("label.guard-check", {}, box, h("span", {}, text)); });
  const go = button(yes, () => done(true), { disabled: true });
  boxes.forEach(row => row.firstChild.addEventListener("change", () => { go.disabled = !boxes.every(one => one.firstChild.checked); }));
  return h("div.stack", {}, boxes, go);
}, close: "Not yet" });

function feed() {
  const words = event => {
    if (event.kind === "says") return h("p", {}, event.text);
    if (event.kind === "trouble") return h("p.person", {}, "Something went wrong: " + event.text);
    if (event.kind === "person") return h("p.person", {}, "You: " + event.text);
    if (event.kind === "call" && event.tool === "ask") return h("p", {}, "It asks: " + (event.given?.question || ""));
    if (event.kind === "call" && event.tool === "move") return h("p.doing", {}, `${event.given?.say || "Moves"} (${count(event.given?.steps?.length || 0, "step")})`);
    if (event.kind === "call" && event.tool === "task") return h("p.doing", {}, "Begins: " + (event.given?.words || ""));
    if (event.kind === "call" && ["look", "where"].includes(event.tool)) return h("p.doing", {}, event.given?.say || "Looks");
    if (event.kind === "watch") return h("p", {}, "The watcher saw: " + event.say);
    if (event.kind === "second") return h("p", {}, "Second look: " + event.say);
    if (event.kind === "answer" && event.wrong) return h("p.doing", {}, "Was refused: " + event.text);
    return null;
  };
  return state.events.map(words).filter(Boolean).slice(-6).reverse();
}

const tries = () => state.tries.length > 0 && h("details", {}, h("summary", {}, `Tries so far (${state.tries.length})`), rows([...state.tries].reverse().map(one => [
  h("span", {}, clock(one.at * 1000), h("span.small", {}, " · " + (one.lesson ? `You said: ${one.lesson}` : [one.note, ...one.but || []].filter(Boolean).join(" "))),
    one.truth && h("span.small", {}, " · In the tray, by the simulation itself: " + (Object.entries(one.truth).filter(([, yes]) => yes).map(([name]) => name).join(", ") || "nothing")),
    state.desk && desk.sums(one), one.film && h("a", { href: `try/${one.id}/film.mp4`, target: "_blank", rel: "noopener" }, "Watch the film")),
  h("span.line", {}, lasting(one.seconds), mark({ true: "yes", false: "no", right: "yes", wrong: "no" }[one.right ?? one.went] || "ask"))])));

const views = { above: "Above", side: "Side", left: "Left side", right: "Right side", wrist: "Left hand", wrist2: "Right hand" };
let picture = null;
const usual = () => [chosen, "side", "above", state.views[0]].find(one => state.views.includes(one));
function drawPicture() {
  const late = state.late || [], rests = state.phase === "ready" && !simple.moving(state);
  view = [state.desk?.view, rests && late[0], usual()].find(one => state.views.includes(one));      // first the camera that the words speak of, or that somebody has to plug in
  const drawn = simple.drawing(state), dark = late.includes(view), seen = JSON.stringify([state.views, drawn, dark && [view, rests], (state.desk?.line || state.desk?.reach) && [state.desk.line, state.desk.reach, view]]);
  if (picture?.seen !== seen) {
    picture = { seen, image: drawn || dark ? null : h("img", { alt: "What the robot sees now", decoding: "sync" }) };      // sync: Safari shows black for a moment while it unpacks the next one
    put($("picture"), drawn ? h("figure.photo.live.drawn", {}, h("img", drawn)) : h("figure.photo.live", {}, picture.image || missing(rests), !dark && line(), h("span.tag", { id: "time", hidden: true })), h("div", { id: "beside" }));
  }
  put($("beside"), simple.beside(state));
}
/** In the place of a picture that is old. Nobody is sent to a cable while the arm is out there. */
const missing = rests => h("div.none", { role: "status" }, h("p", {}, rests ? "Please plug this camera in again." : "There is no picture from this camera."), h("p.small", {}, (state.desk ? desk.names : views)[view]));
/** How far the arm reaches, where its program says so: points from 0 to 1 in the picture of one camera. */
function line() {
  const reach = state.desk?.line || state.desk?.reach && { view: "above", points: state.desk.reach };
  if (!reach || reach.view !== view) return null;
  const el = svg("M" + reach.points.map(([x, y]) => `${x * 100} ${y * 100}`).join("L") + "Z", 100, 0.6);
  el.setAttribute("preserveAspectRatio", "none"); el.classList.add("draw"); return el;
}
let loading = false;
async function fresh() {
  if (loading || document.hidden || !picture?.image) return;
  loading = true;
  try {
    const reply = await fetch(`view/${view}?${Date.now()}`);
    if (reply.ok && picture.image) { const old = picture.image.src; picture.image.src = URL.createObjectURL(await reply.blob()); if (old) setTimeout(() => URL.revokeObjectURL(old), 1000); }
  } finally { loading = false; }
}

function draw(all) {
  if (all) shown = { ...shown, now: "", more: "" };
  $("which").textContent = state.desk ? state.desk.name : state.practice ? "Practice robot" : "Robot";
  red(state);
  drawPicture();
  const works = simple.moving(state), main = $("main").classList;
  main.toggle("moves", works); main.toggle("front", simple.front(state)); main.toggle("alone", !!simple.alone(state));
  part("now", simple.key(state), () => simple.now(state, kit));
  simple.beat(state, kit);
  document.body.classList.toggle("alarm", !!simple.alarm(state));
  document.body.classList.toggle("stays", simple.key(state)[0] === "off");
  part("links", [simple.key(state)[0], state.simple.over?.how, !!state.job.do], () => simple.links(state, kit));
  part("off", [simple.key(state)[0], state.desk?.words?.off?.link], () => simple.offlink(state, kit));
  awake(works);
  if (shown.job !== jobKey() && !$("job").contains(document.activeElement?.closest?.("textarea, input"))) { shown.job = jobKey(); put($("job"), job()); }
  part("more", [state.phase, state.ending, state.simple.reading, state.count, state.health, state.views, view === usual(), doorShut, state.setup, state.desk, state.byhand, state.fallen, state.known], more);
  part("feed", state.phase === "ready" && !state.events.length ? 0 : state.events.length + (state.events[0]?.n || 0), feed);
  part("tries", [state.tries.length, state.count], tries);
  part("places", state.around?.pictures ? state.around : 0, () => state.around?.pictures && known(state.around, act));
  follow(state, { act, call, pick, jpeg });
}

const kit = { act, call, part, halt, stop, talk, sure, fold, setup, redo, take: answer => { state = answer; redo(); } };
$("details").addEventListener("toggle", () => $("main").classList.toggle("open", $("details").open));

/** The screen stays on while the arm moves. */
let lock = null;
async function awake(on) {
  if (!navigator.wakeLock || !!lock === on || document.hidden) return;
  if (!on) { lock.release?.(); lock = null; return; }
  lock = {};
  try { lock = await navigator.wakeLock.request("screen"); lock.addEventListener("release", () => { lock = null; }); } catch { lock = null; }
}

/** Nobody hears a Stop any more. Where an arm may be moving, only cutting its power helps. */
function silent() {
  if ($("main").hidden) return;      // it was closed, and the page says so
  const moves = !!state && (simple.moving(state) || owed), about = state?.desk?.words?.cut;
  document.body.classList.toggle("alarm", moves); $("main").classList.remove("moves"); shown = { ...shown, now: "", links: "", off: "" };
  put($("links")); put($("off"));
  if (!moves) return put($("now"), headline("I do not answer any more."), h("p.lead", {}, "Close Fullshift and open it again."));
  put($("now"), headline(state.desk ? about?.title || "Cut my power now." : "Press the red button on the guard now."), h("p.lead", {}, "I cannot stop my arm any more. Keep your hands away."),
    (state.desk ? about?.words || [] : []).map(text => h("p.lead", {}, text.replace("I cannot stop my arm any more. ", ""))), about?.after && h("p", {}, about.after));
  if (about && state.desk.words.pictures?.cut) { picture = { seen: "", image: null }; put($("picture"), h("figure.photo.live.drawn", {}, h("img", { src: cut || "", alt: about.shows || "" }))); }
}

// The keyboard is one more way to stop.
addEventListener("keydown", event => { if (event.key === "Escape" && state && simple.moving(state)) { event.preventDefault(); halt().catch(error => say(error.message)); } });

// A covered page may be silent for longer than a closed one. So it says when it goes, also when it is only loaded again.
// As JSON, because Safari and Firefox send anything else without saying from which page it comes, and Station then refuses it.
addEventListener("pagehide", () => navigator.sendBeacon("state", new Blob(["{}"], { type: "application/json" })));

let lost = 0, cut = "";
/** The drawing for the worst moment has to be here before it comes: then nobody answers any more. */
async function keep() {
  const name = state.desk?.words?.pictures?.cut;
  if (cut || !name) return;
  cut = "arm/" + name;
  try { cut = URL.createObjectURL(await (await fetch(cut)).blob()); } catch { cut = ""; }
}
async function beat() {
  // A page that is covered by another window goes on asking, only seldom. One that is closed never asks again.
  try { if (owed) { await call("stop", {}); owed = false; } state = await call(document.hidden ? "hidden" : "state"); lost = 0; draw(); fresh(); keep(); }
  catch (error) {
    if (++lost === 2) silent();
    console.error(error);
  }
  setTimeout(beat, document.hidden ? 4000 : 1000);
}
beat();
