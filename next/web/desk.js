/* What is different on the page of an arm on a desk: no guard, one arm, a person beside it, and cameras that learn the desk
   from the tip of the hand. `robot.js` draws everything else and gives what is needed here as `kit`. */
import { h, headline, button, quiet, choices, say, clock, count } from "./ui.js";

export const names = { above: "From above", side: "From the side", wrist: "On the arm" };
let roles = null, clicked = {}, later = false, choosing = false;

/** Whether a person still has to say something about the cameras. */
export const busy = ({ phase, desk }) => phase === "ready" && (!desk.confirmed || choosing || marking(desk));
const marking = desk => desk.shots > 0 && desk.blind.length > 0 && !later;
/** Whether a person has asked to say it themselves. */
export const picking = () => choosing;
export const pick = kit => { roles = null; choosing = true; kit.redo(); };
export const setup = (state, kit) => !state.desk.confirmed || choosing ? which(state, kit) : clicks(state, kit);

/** Under Details, between two tries. */
export function more({ desk, simple }, kit) {
  const told = Object.keys(desk.learned);
  return [h("div.stack.tight", {}, h("h3", {}, "Which AI"), choices(desk.ais.map(name => [name, name]), desk.ai, name => kit.act("choose", { given: name }).then(() => say(`${name} thinks from the next try on.`)), "Which AI")),
    desk.needs && quiet("Say yourself which camera is which", () => pick(kit)),
    desk.confirmed && h("div.stack.tight", {}, h("h3", {}, "Where things are"),
      h("p.small", {}, told.length ? told.map(view => `“${names[view]}” knows the desk to ${desk.learned[view].worst} mm, learned ${clock(desk.learned[view].at * 1000)}.`).join(" ") + " Show it again when a camera was moved."
        : "The cameras do not know the desk yet, so the AI goes by sight in small steps. Show them once, it takes about two minutes."),
      quiet(told.length ? "Show the desk again" : "Show the cameras the desk", async () => {
        if (await kit.sure("Clear the desk", ["The desk is empty. The things for the job are away too.", "My hands are off the desk, and I can reach the power switch."], "Start")) { clicked = {}; later = false; await kit.act("show", { given: true }); }
      }),
      quiet("Say again which camera is which", () => pick(kit))),
    simple.usd > 0 && h("p.small", {}, `To fill in this job from its sentence cost $${simple.usd.toFixed(4)}.`),
    !desk.film && h("p.small", {}, "There is no film of the tries: ffmpeg is missing. The pictures are kept.")];
}

/** Which picture comes from where. Asked only where the AI could not tell it (`station/whichcam.py`). */
function which(state, { act, redo }) {
  const { desk, views } = state;
  const guess = desk.guess || {}, seen = view => Object.keys(guess).find(role => guess[role] === view);
  // The name is what a person said on an earlier day. After a look around that did not help, what was seen in it counts more: the plug may be another one today.
  if (!roles) roles = Object.fromEntries(views.map(view => [view, desk.skip && seen(view) || (view in names && !(desk.skip && guess[view]) ? view : seen(view) || "")]));
  const words = { ...names, "": "Not used" };
  return [headline("Which camera is which?"),
    h("p.lead", {}, desk.guess && Object.keys(desk.guess).length ? "I am not sure. Look at each picture and put right what is wrong."
      : "Look at each picture and say where that camera is. Choose “Not used” for the camera of the computer itself. Only what you choose here goes to the AI."),
    h("div.kinds", {}, views.map(view => {
      const pick = h("select", { "aria-label": "Where this camera is", onchange: event => { roles[view] = event.target.value; } },
        ["above", "side", "wrist", ""].map(role => h("option", { value: role, selected: roles[view] === role }, words[role])));
      return h("figure.photo.live", {}, h("img", { src: `view/${view}?${Date.now()}`, alt: "What this camera sees" }), h("figcaption", {}, pick));
    })),
    button("This is right", async () => {
      const used = Object.entries(roles).filter(([, role]) => role);
      if (new Set(used.map(([, role]) => role)).size < used.length) throw Object.assign(new Error("Two pictures have the same place."), { told: true });
      await act("cameras", { given: Object.fromEntries(used.map(([view, role]) => [role, view])) });
      roles = null; choosing = false; redo();
    }),
    choosing && desk.first === "empty" && quiet("Back", () => { choosing = false; redo(); })];
}

/** The tip of the hand in one picture after the other. */
function clicks(state, kit) {
  const view = state.desk.blind[0], mine = clicked[view] ||= [], total = state.desk.shots, n = mine.length;
  const next = at => { mine.push(at); kit.redo(); };
  if (n >= total) return [headline("That was all."), h("p.lead", {}, `${count(mine.filter(Boolean).length, "click")} for “${names[view]}”.`),
    button("Learn it", async () => {
      const marks = mine.map((at, i) => at && { n: i, at }).filter(Boolean);
      const answer = await kit.call("learn", { view, marks });
      say(`“${names[view]}” knows the desk now, to ${answer.worst} mm.`); kit.take(answer);
    }),
    quiet("Click them again", () => { clicked[view] = []; kit.redo(); }), quiet("Later", () => { later = true; kit.redo(); })];
  const image = h("img", { src: `shot/${n}/${view}`, alt: `The hand at place ${n + 1}, ${names[view].toLowerCase()}` });
  image.addEventListener("click", event => {
    if (!image.naturalWidth) return;
    const box = image.getBoundingClientRect();
    next([(event.clientX - box.left) / box.width * image.naturalWidth, (event.clientY - box.top) / box.height * image.naturalHeight]);
  });
  return [headline("Click the tip."), h("p.lead", {}, `${names[view]}, picture ${n + 1} of ${total}. Click the very end of the closed fingers.`),
    h("figure.photo.aim", {}, image),
    h("div.line", {}, quiet("I cannot see it here", () => next(null)), n > 0 && quiet("One back", () => { mine.pop(); kit.redo(); }), quiet("Later", () => { later = true; kit.redo(); }))];
}

/** "Gemini Robotics-ER 2 · 74 s · $0.021 · $1.03 an hour · a second look agrees" */
export function sums(one) {
  const usd = typeof one.usd === "number" && [`$${one.usd.toFixed(3)}`, one.seconds > 0 && `$${(one.usd / one.seconds * 3600).toFixed(2)} an hour`];
  return h("p.small", {}, [one.ai, one.seconds + " s", ...(usd || []), one.said ? (one.checked ? "a second look agrees" : one.checked === false ? "a second look does not agree" : "nobody could look a second time") : one.checked && "by the pictures it is done"].filter(Boolean).join(" · "));
}
