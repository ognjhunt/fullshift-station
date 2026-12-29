/* The robot's own page. It asks `state` once a second and says what a person presses. Nothing here decides anything. */
import { h, put, headline, button, quiet, field, rows, choices, mark, ask, say, clock, lasting, trouble } from "./ui.js";

const $ = id => document.getElementById(id);
let state = null, view = "above", shown = {}, drawn = 0;

async function call(path, body, kind = "application/json") {
  const signal = ["state", "stop"].includes(path) ? AbortSignal.timeout(3000) : undefined;      // a program that hangs must not look like one that works
  const reply = await fetch(path, body === undefined ? { signal } : { signal, method: "POST", headers: { "Content-Type": kind }, body: kind === "application/json" ? JSON.stringify(body) : body });
  const answer = await reply.json().catch(() => ({ trouble: "The robot's program does not answer. Look at its window." }));
  if (!reply.ok) throw Object.assign(new Error(answer.trouble || "That did not work."), { told: true });
  return answer;
}
const act = async (path, body = {}, kind) => { state = await call(path, body, kind); draw(!/^(job|photo|snap|tell)/.test(path)); };
const halt = () => act("stop").catch(error => { throw error.told ? error : Object.assign(new Error("The robot's program does not answer. Press the red button on the guard."), { told: true }); });

/** Draw a part again only when what it shows has changed, so that nobody loses the place where they type. */
function part(id, key, make) {
  key = JSON.stringify(key);
  if (shown[id] === key || $(id).querySelector("button:active")) return;      // never under a finger that is pressing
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
    h("div.prints", {}, job.photos.filter(name => name.startsWith(kind)).map(name => h("div.print", {}, h("img", { src: `photo/${name}?${++drawn}`, alt: `The job done ${kind}` }),
      !busy && quiet("Remove", () => act("photo/remove", { name }))))),
    !busy && h("div.line", {}, quiet("Take one now", () => act("snap/" + kind)), pick("Add a photo", "image/*", async file => act("photo/" + kind, await jpeg(file), "image/jpeg"))));
  return [approved(busy), headline(job.title || "The job."),
    edit("title", "Name of the job", "Pack jars", "input"),
    edit("do", "What should it do?", "Say it as you would to somebody new. Put each jar in the box, label facing out."),
    edit("round", "One round", "What it does from one start to its finish. Put one jar in the box."),
    edit("over", "It is over when", "No jar is left on the table."),
    edit("right", "It is right when", "Every jar stands in the box and the lid is shut."),
    edit("wrong", "It is wrong when", "A jar is left over, or a label faces the wrong way."),
    h("div.kinds", {}, prints("right"), prints("wrong")),
    job.lessons.length > 0 && h("div.stack.tight", {}, h("h2", {}, "What it has learned"), h("ul.lessons", {}, job.lessons.map((lesson, i) =>
      h("li", {}, h("span", {}, lesson), !busy && quiet("Forget", () => act("job", { lessons: job.lessons.filter((_, k) => k !== i) })))))),
    h("div.line", {}, h("a", { href: "job.zip", download: "job.zip" }, "Save this job as a file"),
      !busy && pick("Open a job file", ".zip", async file => {
        if (job.do && !await ask({ title: "Replace the job on this robot?", body: "Its words, photos and lessons are replaced. Save it as a file first if you want to keep it.", actions: [["Replace it", () => true]], close: "Not yet" })) return;
        await act("job.zip", file, "application/zip"); say("This robot has the job now. Its cameras and limits stay its own."); })),
    h("p.small", {}, "The file holds the words, photos and lessons. Give it to the next robot, and it starts with what this one learned.")];
}
const jobKey = () => JSON.stringify([state.job, state.approved, state.count.same === 0, ["running", "back"].includes(state.phase)]);

/** Who said yes to this job. If somebody changed it here, or wrote another one, both are shown and a person chooses. */
function approved(busy) {
  const one = state.approved, day = at => new Date(at).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" });
  if (!one) return null;
  const parts = { do: "What it should do", round: "One round", over: "It is over when", right: "It is right when", wrong: "It is wrong when" };
  const take = use => async () => { await act("job/approved", { use }); say(use ? "The robot has the approved job now." : "The robot keeps the job that is here."); };
  const { new: next } = one;
  if (next && one.changed && !next.kept) return h("div.choice.stack", {}, h("h2", {}, `New job, approved by ${next.by} on ${day(next.at)}`),
    h("p", {}, "The job on this robot was written or changed here. Which one should it do?"),
    h("details", { open: true }, h("summary", {}, `The approved job: ${next.words.title}`),
      Object.entries(parts).map(([key, name]) => next.words[key] && h("div", {}, h("h3", {}, name), h("p.words-of", {}, next.words[key]))),
      h("p.small", {}, `${next.photos === 1 ? "One photo comes" : `${next.photos || "No"} photos come`} with it. The job that is here now is kept in this robot's folder "jobs".`)),
    !busy && h("div.line", {}, button("Use the approved job", take(true)), button("Keep the job that is here", take(false), { kind: "plain" })));
  if (next) return h("p.small", {}, one.changed ? `${next.by} approved another job on ${day(next.at)}. This robot does the one that is written here. ` : `New job, approved by ${next.by} on ${day(next.at)}. The robot takes it after this one. `,
    one.changed && !busy && quiet("Use the approved job", take(true)));
  if (one.changed) return h("p.small", {}, `Changed here since ${one.by} approved it on ${day(one.at)}.`);
  return h("p.good", {}, `${state.count.same ? "Job" : "New job,"} approved by ${one.by} on ${day(one.at)}.`);
}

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
  if (phase === "running" && state.ending) return [headline("Going back."), h("p.lead", {}, "This try is over. The arms go back to their start pose."), stop()];
  if (phase === "running") return [headline("Working."),
    h("div.line", {}, stop(), quiet("End this try and go back", () => act("end"))),
    h("div.asks", { id: "asks", role: "status", hidden: true }, h("strong", {}, "It asks: "), h("span")),
    talk("Tell it something, or answer", "Say it"),
    h("p.small", {}, "Stop holds both arms where they are. In danger use the red button on the guard, never this one.")];
  if (phase === "back") return [headline("Going back."), h("p.lead", {}, "The arms go slowly back to their start pose. Keep the guard shut."), stop()];
  if (phase === "held") return [headline("On hold."), h("p.lead", {}, why || "The arms stay where they are."),
    button("Bring the arms back", async () => { if (await sure("Look from outside first", ["The guard is shut and nobody is near.", "Nothing is caught in the arms or pressed by them."], "Bring them back")) await act("back", { confirmed: true }); }),
    quiet("Fold them by hand instead", async () => { if (await sure("The arms go loose", ["I stand at the arms and hold both of them.", "I have taken out what the hands hold."], "Let them go loose")) await act("free", { confirmed: true }); }),
    state.practice && door()];
  if (phase === "hands") return [headline("Fold the arms."), h("p.lead", {}, "Fold both arms back until they rest on their stops, open the hands and step away."),
    refused && h("p.bad", {}, refused), button("They are folded", async () => { refused = ""; await act("ready"); if (state.phase === "hands") { refused = state.why; draw(true); } })];
  if (open) return judge(open);
  const todo = state.setup && Object.entries(state.setup.measure);
  if (todo?.length) return sizes(...todo[0]);
  const { same, right, all, allright } = state.count;
  return [headline(state.ready ? "Ready." : "Nearly ready."),
    !state.ready && h("p.lead", {}, state.linked ? "Fullshift still has to connect this robot to its AI. That happens by itself." : "This robot is not connected to Fullshift yet. Please call Fullshift."),
    h("p.lead", {}, same ? `${right} of ${same} right with the job as it is now.` : all ? "Not tried yet since you changed the job." : "Watch the first ten. After each one, say whether it was right."),
    all > same && h("p.small", {}, `${allright} of ${all} right in all.`),
    same >= 10 && right === same && h("p.good", {}, "Ten in a row and more. That is a good start, not yet a proof."),
    why && h("p.bad", {}, why),
    button("Start one try", () => act("start"), { disabled: !state.ready }),
    h("p.small", {}, state.practice ? "This is a practice robot. Its table, arms and weights are simulated." : "Start only when the guard is shut, the things lie ready and nobody is near."),
    ...(state.setup?.cameras || []).map(name => quiet(`Show it where the camera “${name}” stands`, () => stand(name))),
    state.practice && door()];
}

/** Sizes that differ from site to site. They come filled in, and count only once somebody has held a ruler to them. */
function sizes(key, { words, value }) {
  const boxes = [];
  const box = (label, number, way = 1) => {      // `way` turns a size to the right or behind into the minus that the robot counts with
    const one = field(label + ", in cm", { type: "number", step: "any", required: true });
    one.input.value = +(number * way * 100).toFixed(1); boxes.push(() => one.input.valueAsNumber * way / 100); return one;
  };
  const six = (names, three, ways) => [0, 1, 2].map(i => h("div.two", {}, [0, 1].map(k => box(names[2 * i + k], three[i][k], ways[2 * i + k]))));
  const read = () => boxes.map(one => one() + 0), pairs = list => [0, 2, 4].map(i => [list[i], list[i + 1]]);
  const parts = {
    right_foot: () => [h("div.three", {}, box("Ahead", value[0]), box("To the right", value[1], -1), box("Higher", value[2]))],
    room: () => six(["Room behind", "Room ahead", "Room to the right", "Room to the left", "Height of the table", "Height of the ceiling"], value, [-1, 1, -1, 1, 1, 1]),
    blocks: () => value.map(([name, ...three]) => h("div.stack.tight", {}, h("h3", {}, name),
      six(["Back edge, ahead", "Front edge, ahead", "Left edge, to the right", "Right edge, to the right", "Bottom", "Top"], [three[0], [three[1][1], three[1][0]], three[2]], [1, 1, -1, -1, 1, 1]))) };
  const whole = { right_foot: read, room: () => pairs(read()),
    blocks: () => value.map(([name], i) => { const [ahead, [left, right], up] = pairs(read().slice(6 * i, 6 * i + 6)); return [name, ahead, [right, left], up]; }) };
  return [headline("Check the sizes."), h("p.lead", {}, `This robot is set up as: ${state.setup.title}. Measure ${words}.`),
    h("p.small", {}, key === "room" ? "Behind, ahead, right and left are seen from the left arm's foot, with your back to the robot." : "Seen from the left arm's foot. What lies on the other side counts as less than zero.", " A wrong number here can send an arm into something."),
    ...parts[key](), button("I measured it. This is right", async () => {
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
    button("Done", async () => { const answer = await call("learn", { view, marks }); state = answer; draw_(); say(`It knows now, to ${answer.worst} mm.`); done(true); })) });
}
const draw_ = () => { shown.now = ""; draw(); };

const door = () => { return quiet(doorShut ? "Open the guard, to see what happens" : "Shut the guard", async () => { doorShut = !doorShut; await act("door", { shut: doorShut }); shown.now = ""; draw(); }); };
let doorShut = true, refused = "";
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
    if (event.kind === "call" && event.tool === "ask") return h("p", {}, "It asks: " + (event.given?.question || ""));
    if (event.kind === "call" && event.tool === "move") return h("p.doing", {}, `Moves in ${event.given?.steps?.length || 0} steps`);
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
  const last = state.tries[state.tries.length - 1], open = state.phase === "ready" && last && !("right" in last) && last.id;
  part("now", open || [state.phase, state.why, state.ending, state.count, state.tries.length, doorShut, state.ready, state.linked, state.setup], now);
  const asks = $("asks");      // only this line changes, so that nobody loses the words they are typing
  if (asks) { asks.hidden = !state.question; asks.lastChild.textContent = state.question || ""; }
  part("feed", state.phase === "ready" && !state.events.length ? 0 : state.events.length + (state.events[0]?.n || 0), feed);
  part("tries", [state.tries.length, state.count], tries);
}

let lost = 0;
async function beat() {
  try { state = await call("state"); lost = 0; draw(); fresh(); }
  catch (error) {
    if (++lost === 2) { put($("now"), headline("No answer."), h("p.lead", {}, "The robot's program has ended or does not answer. In danger press the red button on the guard. Then look at the program's window. Real arms may have fallen."), stop()); shown.now = ""; }
    console.error(error);
  }
  setTimeout(beat, document.hidden ? 4000 : 1000);
}
beat();
