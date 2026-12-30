/* What is different on the page of an arm on a desk: no guard, one arm, a person beside it, and cameras that learn the desk
   from the tip of the hand. `robot.js` draws everything else and gives what is needed here as `kit`. */
import { h, headline, button, quiet, choices, say, clock, listed, count } from "./ui.js";

export const names = { above: "From above", side: "From the side", wrist: "On the arm" };
let roles = null, clicked = {}, later = false, choosing = false, inApp = false;

/** Whether the picture of now would only be in the way. */
export const busy = ({ phase, desk }) => phase === "ready" && (!desk.confirmed || choosing || marking(desk));
const marking = desk => desk.shots > 0 && desk.blind.length > 0 && !later;

/** The right side of the page for each moment. */
export function now(state, kit) {
  const { phase, why, desk } = state, { act, stop, talk, sure } = kit;
  inApp = !!state.app;      // the app has no window of its own beside this page
  if (state.ending) return [headline("Stopping."), h("p.lead", {}, "The arm holds where it is."), stop()];
  if (phase === "running") return [headline("Working."), stop(),
    h("div.asks", { id: "asks", role: "status", hidden: true }, h("strong", {}, "It asks: "), h("span")),
    talk("Tell it something, or answer", "Say it"), switches()];
  if (phase === "back") return [headline("Going back."), h("p.lead", {}, "The arm goes up and then to its rest pose. Keep your hands away."), stop(), switches()];
  if (phase === "showing") return [headline("Showing the desk."), h("p.lead", {}, `The hand goes to ${desk.places} places, one after the other. Keep your hands away.`), stop(), switches()];
  if (phase === "opening") return [headline("One moment."), h("p.lead", {}, "The cameras are being opened.")];
  if (phase === "held" && desk.fault) return [headline("The arm is blocked."), h("p.lead", {}, desk.fault),
    h("p", {}, `Nothing is sent to it any more. ${state.app ? "Press “Close Fullshift” below" : "Close the program's window"}. Hold the arm, switch it off and pull out its USB cable. Look at it. Then start again: power first, wait for its screen, USB last.`)];
  if (phase === "held") return [headline("On hold."), h("p.lead", {}, why || "The arm stays where it is."),
    button("Bring the arm back", async () => { if (await sure("Look first", ["Nothing is in the way when the arm goes up and back.", "My hands are off the desk."], "Bring it back")) await act("back", { confirmed: true }); }), switches()];
  if (!desk.confirmed || choosing) return which(state, kit);
  if (marking(desk)) return clicks(state, kit);
  const { same, right } = state.count, told = Object.keys(desk.learned);
  return [headline("Ready."),
    same > 0 && h("p.lead", {}, `${right} of ${same} right with the job as it is now.`),
    why && h("p.bad", {}, why),
    button("Start one try", () => act("start"), { disabled: !state.ready }),
    h("p.small", {}, "Press this only when the things lie ready, nothing else is on the desk, your hands are away and you can reach the arm's power switch. Each press is one try."),
    h("div.stack.tight", {}, h("h2", {}, "Which AI"), choices(desk.ais.map(name => [name, name]), desk.ai, name => act("choose", { given: name }).then(() => say(`${name} thinks from the next try on.`)), "Which AI")),
    h("div.stack.tight", {}, h("h2", {}, "Where things are"),
      h("p.small", {}, told.length ? told.map(view => `“${names[view]}” knows the desk to ${desk.learned[view].worst} mm, learned ${clock(desk.learned[view].at * 1000)}.`).join(" ") + " Show it again when a camera was moved."
        : "The cameras do not know the desk yet, so the AI goes by sight in small steps. Show them once, it takes about two minutes."),
      quiet(told.length ? "Show the desk again" : "Show the cameras the desk", async () => {
        if (await sure("Clear the desk", ["The desk is empty. The things for the job are away too.", "My hands are off the desk, and I can reach the power switch."], "Start")) { clicked = {}; later = false; await act("show", { given: true }); }
      }),
      quiet("Say again which camera is which", () => { roles = null; choosing = true; kit.redo(); })),
    !desk.film && h("p.small", {}, "There will be no film: ffmpeg is missing. The pictures are kept.")];
}

const switches = () => h("p.small", {}, (inApp ? "Stop, or the Esc key here: the arm" : "Stop, the Esc key here, or ENTER in the program's window: the arm") + " stays where it is. Its own power switch always works, and the arm then sinks down.");

/** Which picture comes from where. Asked at every start, because a computer may count its cameras in another order. */
function which(state, { act, redo }) {
  const { desk, views } = state;
  if (!roles) roles = Object.fromEntries(views.map(view => [view, view in names ? view : ""]));
  const words = { ...names, "": "Not used" };
  return [headline("Which camera is which?"),
    h("p.lead", {}, "Look at each picture and say where that camera is. Choose “Not used” for the camera of the computer itself. Only what you choose here goes to the AI."),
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
    })];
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

/** What is known of one try, before a person says whether it was right. */
export function told(one) {
  const words = one.done ? "The AI says it is done, and a second look at the pictures agrees." : one.said && one.checked === false ? "The AI says it is done, but a second look does not agree."
    : one.said ? "The AI says it is done. Nobody could look a second time." : one.checked ? "It gave up, but by the pictures it is done. Look yourself." : "It did not finish.";
  return [h("p.lead", {}, h("strong", {}, words + " "), one.note), sums(one),
    one.film && h("video", { src: `try/${one.id}/film.mp4`, controls: true, playsinline: true, preload: "metadata" })];
}

/** "Gemini Robotics-ER 2 · 74 s · $0.021 · $1.03 an hour" */
export function sums(one) {
  const usd = typeof one.usd === "number" && [`$${one.usd.toFixed(3)}`, one.seconds > 0 && `$${(one.usd / one.seconds * 3600).toFixed(2)} an hour`];
  return h("p.small", {}, [one.ai, one.seconds + " s", ...(usd || [])].filter(Boolean).join(" · "));
}
