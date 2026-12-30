/* The red button, and what stands under "On hold." about who was called. The words of the red button are in this file and stand
   there before anything is sent: they need no internet, no AI and no answer of the robot's program. */
import { h, put, button, quiet, field, clock } from "./ui.js";

const $ = id => document.getElementById(id);
const WORDS = {
  hurt: "Press the red button on the guard. Keep your hands out of the box: the arms can drop.",
  smoke: "Press the red button on the guard only if you can do it from a safe place. Leave the room and follow the site's fire plan." };
let state = {}, asking = false, kind = "", since = 0, seen = false, drawn = "", mute = false;

function words() {
  const { emergency = "911", site, fullshift } = state.help || {};
  const { told, called } = state.alarm || {}, late = Date.now() - since > 10000;
  const us = state.practice ? "This is a practice robot, so nobody is called." : called ? "Our phones are ringing."
    : mute || late && !told || state.linked === false ? "This robot could not tell Fullshift. Please call us."
    : late ? "Fullshift knows of it, but none of our phones has rung. Please call us." : "We are being called now.";
  return [h("h2", {}, `Call ${emergency} now.`), h("p.lead", {}, h("strong", {}, WORDS[kind])),
    site && h("p", {}, `Then call: ${site}`), h("p", {}, fullshift ? `Fullshift: ${fullshift}. ${us}` : us)];
}

function over() {
  const name = field("Your name", { maxlength: 80, autocomplete: "off" }), tick = h("input", { type: "checkbox" });
  return h("div.stack.tight", {}, name, h("label.guard-check", {}, tick, h("span", {}, "The emergency is over.")),
    button("End the emergency", async () => { const answer = await post("calm", { name: name.input.value, over: tick.checked }); red(answer); }, { kind: "plain" }));
}

async function post(path, body) {
  const reply = await fetch(path, { method: "POST", signal: AbortSignal.timeout(5000), headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const answer = await reply.json();
  if (!reply.ok) throw Object.assign(new Error(answer.trouble), { told: true });
  return answer;
}

async function press(what) {
  asking = false; kind = what; since = Date.now(); draw();
  while (kind === what) {                    // a program that hangs is asked again until it answers
    try { const answer = await post("alarm", { kind: what }); mute = false; red(answer); return; }
    catch (error) { console.error(error); mute = true; draw(); }
    await new Promise(done => setTimeout(done, 2000));
  }
}

function draw() {
  const box = $("alarm"), look = kind ? JSON.stringify(words().map(one => one?.textContent)) : asking ? "asking" : "";
  $("red").hidden = asking || !!kind || !state.help;      // an arm on somebody's own desk has nobody to call
  box.hidden = !look;
  if (look === drawn) return;
  const form = kind && box.querySelector(".over");
  drawn = look;
  if (asking) put(box, h("h2", {}, "What is it?"), h("div.line", {}, button("Somebody is hurt", () => press("hurt"), { kind: "stop" }), button("Smoke or fire", () => press("smoke"), { kind: "stop" })),
    quiet("Nothing. Go back", () => { asking = false; draw(); }));
  else if (kind && form) box.firstChild.replaceChildren(...words().filter(Boolean));      // nobody loses the name they are typing
  else if (kind) put(box, h("div.stack.tight", {}, words()), h("div.over", {}, over()));
  else put(box);
}

/** What the robot's program says. An alarm that it knows stands on every screen, also after a new start. */
export function red(now) {
  state = now;
  if (state.alarm) { seen = true; kind = state.alarm.kind; since = state.alarm.at * 1000; }
  else if (seen) { seen = false; kind = ""; }      // only once the program has known of it. Until then the words stay
  draw();
}

/** Under "On hold.": what to do first, how hot it gets, who knows and whom to call. */
export function held({ bell = {}, help = {}, fallen }) {
  const { called, taken, heat, minutes } = bell;
  return [h("p", {}, h("strong", {}, fallen ? "The arms have no power and drop. Stay clear until they lie still." : "Leave the door shut. If you open it, the arms can drop.")),
    heat && h("p.bad", {}, `The hottest motor is at ${heat} degrees. `, minutes && `At this pace it is 75 in about ${minutes} ${minutes === 1 ? "minute" : "minutes"}. `,
      heat >= 75 ? "Keep everybody away from the box. The arms can drop."
        : "The motors get warm. Look from outside, then bring the arms back. Until then keep everybody away: the arms can drop."),
    called && h("p.small", {}, `${clock(called * 1000)} Fullshift has been called.`, taken && ` ${clock(taken * 1000)} Somebody from Fullshift has it.`),
    help.fullshift && h("p.small", {}, `Fullshift: ${help.fullshift}`)];
}

$("red").addEventListener("click", () => { asking = true; draw(); $("alarm").querySelector("button")?.focus(); });
