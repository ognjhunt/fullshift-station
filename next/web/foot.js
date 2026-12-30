/* What belongs to the program and not to the robot, under "Details" on every page of the app. It also keeps `on` in step: when a robot
   was opened or let go, the other page is loaded. `home.js` gets every answer through `heard`. */
import { h, put, quiet, headline, ask } from "./ui.js";

export const heard = [];
const here = document.getElementById("job") ? "robot" : document.getElementById("steps") ? "setup" : "home", under = document.getElementById("details"), foot = h("footer.foot.small"), note = h("p.warn.foot", { role: "status", hidden: true });
(under || document.body).append(foot); document.body.append(note);
let drawn = "", closed = false;

export async function act(path, body = {}) {
  const reply = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  const answer = await reply?.json().catch(() => ({}));
  if (!reply?.ok) throw Object.assign(new Error(answer?.trouble || "Fullshift does not answer. Open it again from its icon."), { told: true });
  if (answer.on) take(answer);
  return answer;
}

function take(state) {
  if (state.leaving) return over("Fullshift is closed.", "You can close this window. To go on, open Fullshift Station again from its icon.");
  if (state.on !== here) {
    if (document.body.classList.contains("stays")) return;      // `leave` in robot.js
    closed = true; return location.reload();      // once: a slow computer would begin anew with each answer that comes meanwhile
  }
  const own = state.site && state.on === "robot", key = JSON.stringify([state.chosen, state.site, state.place, state.number, state.office, state.move]);
  note.hidden = navigator.onLine && !state.silent;
  put(note, navigator.onLine ? "Fullshift does not answer. Look at this computer's internet. " : "This computer is not on the internet. ", "This page and Stop work, the AI does not. It goes on by itself.");
  if (key !== drawn) {
    drawn = key;
    const all = h("div.line", {},
        state.chosen && !own && quiet("Another robot", () => act("app/other")),
        state.site && quiet("Cameras, shift and records", async () => { open((await act("app/watch")).open, "_blank", "noopener"); }),
        state.site && state.place && quiet(`This is not the robot of ${state.place}`, async () => {
          if (await ask({ title: "Really let go of this robot?", close: "Keep it", actions: [["Let it go"]],
            body: `It stops working until Fullshift connects it again. For that somebody needs the phone with the private link, or calls Fullshift${state.number ? ` (${state.number})` : ""}.` })) await act("app/leave");
        }),
        state.move && quiet("The old Office on this computer", () => old(state)),
        state.office && h("a.quiet", { href: state.office, target: "_blank", rel: "noopener" }, "Open the Office"),
        !window.fullshiftWindow && quiet("Close Fullshift", () => act("app/quit")));      // a window of its own closes like any other
    put(foot, under ? all : h("details", { open: foot.querySelector("details")?.open }, h("summary", {}, "Details"), all));
  }
  heard.forEach(use => use(state));
}

/** The way back to the old Office, until its owner says that everything is on the website. On a page without a robot it also comes first. */
async function old(state) {
  const { move } = await import("./move.js"), box = h("div.stack"), draw = at => put(box, move(at, { act: async (path, body) => { const { move } = await act(path, body); if (move) draw(move); else box.closest("dialog").close(); } }));
  draw(state.move);
  await ask({ title: "The old Office", body: box, close: "Close" });
}

function over(title, words) {
  closed = true; foot.remove(); note.remove(); document.querySelectorAll("dialog").forEach(box => box.close());
  const main = document.getElementById("main");
  main.hidden = true;      // the page of the robot goes on drawing itself in there
  main.before(h("main.stage.even", {}, h("section.words", {}, headline(title), h("p.lead", {}, words))));
}

let lost = 0;
async function beat() {
  if (closed) return;
  // Every question counts as somebody who looks, and keeps the program open. A page that is covered does not, once the arm has come to rest.
  if (!document.hidden || document.getElementById("main").classList.contains("moves")) try { const reply = await fetch("app", { signal: AbortSignal.timeout(5000) }); if (!reply.ok) throw new Error(reply.status); const state = await reply.json(); lost = 0; take(state); }
  catch (error) { if (++lost > 3 && here !== "robot") return over("Fullshift has ended.", "Open Fullshift Station again from its icon. Everything saved is still there."); }
  setTimeout(beat, here === "robot" ? 2500 : 700);
}
beat();
