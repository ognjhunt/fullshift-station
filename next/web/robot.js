/* The robot's own page. It asks `state` once a second and says what a person presses. Nothing here decides anything. */
import { h, put, headline, button, quiet, field, rows, choices, mark, ask, say, clock, lasting, trouble } from "./ui.js";

const $ = id => document.getElementById(id);
let state = null, view = "above", shown = {};

async function call(path, body, kind = "application/json") {
  const reply = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": kind }, body: kind === "application/json" ? JSON.stringify(body) : body });
  const answer = await reply.json().catch(() => ({ trouble: "The robot's program does not answer. Look at its window." }));
  if (!reply.ok) throw Object.assign(new Error(answer.trouble || "That did not work."), { told: true });
  return answer;
}
const act = async (path, body = {}, kind) => { state = await call(path, body, kind); draw(true); };

/** Draw a part again only when what it shows has changed, so that nobody loses the place where they type. */
function part(id, key, make) {
  key = JSON.stringify(key);
  if (shown[id] === key) return;
  shown[id] = key; put($(id), make());
}

// ---------------------------------------------------------------- the job

function job() {
  const { job } = state, busy = ["running", "back"].includes(state.phase);
  const edit = (key, label, hint, tag = "textarea") => {
    const el = field(label, { placeholder: hint, disabled: busy, maxlength: { title: 90, do: 4000 }[key] || 600 }, tag);
    el.input.value = job[key];
    el.input.addEventListener("change", async () => {
      try { state = await call("job", { [key]: el.input.value }); shown.job = jobKey(); trouble(el, ""); say("Saved."); draw(); } catch (error) { trouble(el, error.message); }
    });
    return el;
  };
  const prints = kind => h("div.stack.tight", {}, h("p.small", {}, kind === "right" ? "Photos of it done right" : "Photos of it done wrong"),
    h("div.prints", {}, job.photos.filter(name => name.startsWith(kind)).map(name => h("div.print", {}, h("img", { src: `photo/${name}?${job.photos.length}`, alt: `The job done ${kind}` }),
      !busy && quiet("Remove", () => act("photo/remove", { name }))))),
    !busy && h("div.line", {}, quiet("Take one now", () => act("snap/" + kind)), pick("Add a photo", "image/*", async file => act("photo/" + kind, await jpeg(file), "image/jpeg"))));
  return [headline(job.title || "The job."),
    edit("title", "Name of the job", "Pack jars", "input"),
    edit("do", "What should it do?", "Say it as you would to somebody new. Put each jar in the box, label facing out."),
    edit("right", "It is right when", "Every jar stands in the box and the lid is shut."),
    edit("wrong", "It is wrong when", "A jar is left over, or a label faces the wrong way."),
    h("div.kinds", {}, prints("right"), prints("wrong")),
    job.lessons.length > 0 && h("div.stack.tight", {}, h("h2", {}, "What it has learned"), h("ul.lessons", {}, job.lessons.map((lesson, i) =>
      h("li", {}, h("span", {}, lesson), !busy && quiet("Forget", () => act("job", { lessons: job.lessons.filter((_, k) => k !== i) })))))),
    h("div.line", {}, h("a", { href: "job.zip", download: "job.zip" }, "Save this job as a file"),
      !busy && pick("Open a job file", ".zip", async file => { await act("job.zip", file, "application/zip"); say("This robot has the job now. Its cameras and limits stay its own."); })),
    h("p.small", {}, "The file holds the words, photos and lessons. Give it to the next robot, and it starts with what this one learned.")];
}
const jobKey = () => JSON.stringify([state.job, ["running", "back"].includes(state.phase)]);

function pick(label, accept, use) {
  const input = h("input", { type: "file", accept, hidden: true }), press = quiet(label, () => input.click());
  input.addEventListener("change", async () => { const file = input.files[0]; input.value = ""; if (file) try { await use(file); } catch (error) { trouble(press, error.told ? error.message : "This file cannot be read."); } });
  return h("span", {}, press, input);
}

/** Any photo as a JPEG that is small enough, without where it was taken. */
async function jpeg(file) {
  const image = await createImageBitmap(file), size = Math.min(1, 1280 / Math.max(image.width, image.height));
  const canvas = h("canvas", { width: Math.round(image.width * size), height: Math.round(image.height * size) });
  canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  return new Promise(done => canvas.toBlob(done, "image/jpeg", .85));
}

// ---------------------------------------------------------------- the robot

function now() {
  const { phase, why } = state, last = state.tries[state.tries.length - 1];
  const open = last && !("right" in last) && phase === "ready" ? last : null;
  if (phase === "running") return [headline("Working."),
    h("div.line", {}, button("Stop", () => act("stop"), { kind: "stop" }), quiet("End this try and go back", () => act("end"))),
    state.question && h("div.asks", {}, h("strong", {}, "It asks: "), state.question),
    talk(state.question ? "Your answer" : "Tell it something", state.question ? "Answer" : "Say it"),
    h("p.small", {}, "Stop holds both arms where they are. In danger use the red button on the guard, never this one.")];
  if (phase === "back") return [headline("Going back."), h("p.lead", {}, "The arms go slowly back to their start pose. Keep the guard shut."), button("Stop", () => act("stop"), { kind: "stop" })];
  if (phase === "held") return [headline("On hold."), h("p.lead", {}, why || "The arms stay where they are."),
    button("Bring the arms back", async () => { if (await sure("Look from outside first", ["The guard is shut and nobody is near.", "Nothing is caught in the arms or pressed by them."], "Bring them back")) await act("back", { confirmed: true }); }),
    quiet("Fold them by hand instead", async () => { if (await sure("The arms go loose", ["I stand at the arms and hold both of them.", "I have taken out what the hands hold."], "Let them go loose")) await act("free", { confirmed: true }); }),
    state.practice && door()];
  if (phase === "hands") return [headline("Fold the arms."), h("p.lead", {}, why || "Fold both arms back until they rest on their stops, open the hands and step away."), button("They are folded", () => act("ready"))];
  if (open) return judge(open);
  const { same, right, all, allright } = state.count;
  return [headline(state.ready ? "Ready." : "Nearly ready."),
    !state.ready && h("p.lead", {}, "Fullshift still has to connect this robot to its AI. That happens by itself, usually within a minute."),
    h("p.lead", {}, same ? `${right} of ${same} right with the job as it is now.` : all ? "Not tried yet since you changed the job." : "Watch the first ten. After each one, say whether it was right."),
    all > same && h("p.small", {}, `${allright} of ${all} right in all.`),
    same >= 10 && right === same && h("p.good", {}, "Ten in a row and more. That is a good start, not yet a proof."),
    button("Start one try", () => act("start"), { disabled: !state.ready || !state.job.do }),
    h("p.small", {}, state.practice ? "This is a practice robot. Its table, arms and weights are simulated." : "Start only when the guard is shut, the things lie ready and nobody is near."),
    state.practice && door()];
}
const door = () => { return quiet(doorShut ? "Open the guard, to see what happens" : "Shut the guard", async () => { doorShut = !doorShut; await act("door", { shut: doorShut }); shown.now = ""; draw(); }); };
let doorShut = true;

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

function judge(one) {
  const lesson = field("What should it do differently? It remembers this.", { maxlength: 300, placeholder: "Gentler with the glass ones" }, "textarea");
  const say = right => act("judge", { id: one.id, right, lesson: lesson.input.value });
  return [headline("Was it right?"),
    h("p.lead", {}, h("strong", {}, one.done ? "The robot says it is done. " : one.done === null ? "" : "It did not finish. "), one.note),
    one.truth && h("p.small", {}, "In the tray, by the simulation itself: " + (Object.entries(one.truth).filter(([, yes]) => yes).map(([name]) => name).join(", ") || "nothing") + "."),
    lesson, h("div.line", {}, button("Right", () => say(true)), button("Not right", () => say(false), { kind: "plain" }))];
}

function feed() {
  const words = event => {
    if (event.kind === "says") return h("p", {}, event.text);
    if (event.kind === "person") return h("p.person", {}, "You: " + event.text);
    if (event.kind === "call" && event.tool === "ask") return h("p", {}, "It asks: " + (event.given.question || ""));
    if (event.kind === "call" && event.tool === "move") return h("p.doing", {}, `Moves in ${event.given.steps?.length || 0} steps`);
    if (event.kind === "call" && event.tool === "look") return h("p.doing", {}, "Looks");
    if (event.kind === "answer" && event.wrong) return h("p.doing", {}, "Was refused: " + event.text);
    return null;
  };
  return state.events.map(words).filter(Boolean).slice(-6).reverse();
}

const tries = () => state.tries.length > 0 && h("details", {}, h("summary", {}, `Tries so far (${state.count.all})`), rows([...state.tries].reverse().map(one => [
  h("span", {}, clock(one.at * 1000), h("span.small", {}, " · " + (one.lesson ? `You said: ${one.lesson}` : one.note || ""))),
  h("span.line", {}, lasting(one.seconds), "right" in one ? mark(one.right ? "yes" : "no") : mark("ask"))])));

const views = { above: "Above", side: "Side", wrist: "Left hand", wrist2: "Right hand" };
let picture = null;
function drawPicture() {
  if (!picture) {
    const image = h("img", { alt: "What the robot sees now" });
    picture = { image, at: h("figcaption", {}, "Above") };
    put($("picture"), h("div.stack.tight", {}, h("figure.photo.live", {}, image, picture.at), choices(Object.entries(views).filter(([key]) => state.views.includes(key)), view, key => { view = key; picture.at.textContent = views[key]; fresh(); }, "Camera")));
  }
}
let loading = false;
async function fresh() {
  if (loading || document.hidden) return;
  loading = true;
  try {
    const reply = await fetch(`view/${view}?${Date.now()}`);
    if (reply.ok) { const old = picture.image.src; picture.image.src = URL.createObjectURL(await reply.blob()); if (old) setTimeout(() => URL.revokeObjectURL(old), 1000); }
  } finally { loading = false; }
}

function draw(all) {
  if (all) shown = { ...shown, now: "" };
  $("which").textContent = state.practice ? "Practice robot" : "Robot";
  drawPicture();
  if (shown.job !== jobKey() && !$("job").contains(document.activeElement?.closest?.("textarea, input"))) { shown.job = jobKey(); put($("job"), job()); }
  part("now", [state.phase, state.why, state.question, state.count, state.tries.length, state.job.do, doorShut, state.ready], now);
  part("feed", state.phase === "ready" && !state.events.length ? 0 : state.events.length + (state.events[0]?.n || 0), feed);
  part("tries", [state.tries.length, state.count], tries);
}

let lost = 0;
async function beat() {
  try { state = await call("state"); lost = 0; draw(); fresh(); }
  catch (error) { if (++lost === 3) put($("now"), headline("No answer."), h("p.lead", {}, "The robot's program has ended or does not answer. Look at its window. Real arms may have fallen.")), shown.now = ""; console.error(error); }
  setTimeout(beat, document.hidden ? 4000 : 1000);
}
beat();
