/* The line below every page of the app: what belongs to the program and not to the robot. It also keeps `on` in step: when a robot
   was opened or let go, the other page is loaded. `home.js` gets every answer through `heard`. */
import { h, put, button, quiet, headline, ask } from "./ui.js";

export const heard = [];
const here = document.getElementById("job") ? "robot" : "home", foot = h("footer.foot.line.small");
document.body.append(foot);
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
  if (state.on !== here) return location.reload();
  const offline = !navigator.onLine, key = JSON.stringify([state.chosen, state.site, state.starts, state.office, offline]);
  if (key !== drawn) {
    drawn = key;
    put(foot, offline && h("strong.warn", {}, "This computer is not on the internet. This page and Stop work, the AI does not."),
      state.chosen && !(state.site && state.on === "robot") && quiet("Another robot", () => act("app/other")),
      state.on === "robot" && quiet(state.starts ? "Opens by itself when this computer starts: on" : "Opens by itself when this computer starts: off", () => starts(state)),
      (state.site || !state.chosen) && quiet(state.site ? "Cameras, shift and records" : "Watch work with cameras only", async () => { open((await act("app/watch")).open, "_blank", "noopener"); }),
      state.office && h("a.quiet", { href: state.office, target: "_blank", rel: "noopener" }, "Open the Office"),
      quiet("Close Fullshift", () => act("app/quit")));
  }
  heard.forEach(use => use(state));
}

const starts = state => ask({ title: "After a power cut", body: done => [
  h("p", {}, "Fullshift can open by itself when somebody signs in to this computer. The robot does not move then. Somebody has to press Start."),
  h("p.small", {}, "So that nobody has to come for it, set the computer itself to switch on when the power returns, and to sign in by itself."),
  button(state.starts ? "Do not open it by itself" : "Open it by itself", async () => { await act("app/starts", { on: !state.starts }); done(true); })], close: "Leave it" });

function over(title, words) {
  closed = true; foot.remove(); document.querySelectorAll("dialog").forEach(box => box.close());
  put(document.getElementById("main"), h("section.words", {}, headline(title), h("p.lead", {}, words)));
}

let lost = 0;
async function beat() {
  if (closed) return;
  try { const reply = await fetch("app", { signal: AbortSignal.timeout(5000) }); if (!reply.ok) throw new Error(reply.status); const state = await reply.json(); lost = 0; take(state); }
  catch (error) { if (++lost > 3 && here === "home") return over("Fullshift has ended.", "Open Fullshift Station again from its icon. Everything saved is still there."); }
  setTimeout(beat, here === "home" ? 700 : 2500);
}
beat();
