import { control } from "../production.js";
import { logEntry } from "../activity.js";
import { quality } from "../quality.js";
import { h, put, button, clock, count, fact, facts } from "../ui.js";
import { screen, go, call } from "../page.js";
import { live } from "../views.js";
import { examples, strip } from "../runs.js";
import { shift, onShift } from "../shift.js";

const STOPPED = { lost: "is gone", frozen: "is stuck on one picture", dark: "sees only black" };
const HIDES = { dark: "sees only black", blurred: "is blurred", covered: "is covered", other: "shows something else", outside: "does not show the whole job any more" };

/** What is wrong, in one sentence, and what to press. */
function trouble(state) {
  const off = state.cameras.filter(one => STOPPED[one.state]), hidden = state.cameras.filter(one => !off.includes(one) && shift.hidden[one.role]);
  if (!off.length && !hidden.length) return !state.full || shift.unsaved ? null : { say: "The disk is almost full.", because: "Make some room on this computer, or the next jobs cannot be saved." };
  const say = [...off.map(one => `${one.name} ${STOPPED[one.state]}.`), ...hidden.map(one => `${one.name} ${HIDES[shift.hidden[one.role]]}.`)].join(" ");
  const until = shift.blind || shift.phase === "off" ? "nobody sees the jobs." : "Fullshift marks each job “can't tell”.";
  if (!off.length && !state.fullshift.setup.practice)
    return {say, because:"Check the assigned view and alignment. Contact Fullshift if the view does not match."};
  return { say, do: off.length ? ["Get it back", async () => { const { eyes } = await import("../eyes.js"); for (const one of off) await eyes.reopen(one.role); }] : ["Take the photos again", () => examples(state.fullshift.setup)],
    because: (off.length ? "Until it is back, " : "Put it back the way it was, or take new example photos. Until then ") + until };
}

/** The page a shift is spent on: one number, made of photos. There is nothing to press. */
screen("shift", {
  title: "Shift",
  show(root, ctx) {
    const view = live(), number = h("dd"), now = h("div.words.now"), wrong = h("div"), testBox = h("div.stack.test", {role:"status"}), rest = h("div.stack"), film = h("div.film"); let drawn = {}, lastJobs, lastHome;
    const controlBox=h("div.stack"), controls=control(controlBox);
    const log = h("div"); let scope;
    put(root, h("div.stage.words-first", {}, h("div.words", {}, h("dl.fact.huge", {}, h("dt", {}, "Finished today"), number), wrong, testBox, controlBox, now, film, rest, log), view.el));
    const once = (el, key, make) => { key = JSON.stringify(key); if (drawn[el.className] !== key) { drawn[el.className] = key; put(el, make()); } };

    const draw = () => {
      const state = ctx.state; if (!state.station) return;
      const { today, recent, fullshift: { away, unsent, page, setup }, step } = state, bad = step === "watch" ? trouble(state) : null;
      const long = shift.phase === "working" && Date.now() - shift.since > Math.max(300, setup.took_s * 5) * 1000;
      if (number.textContent !== String(today.finished)) number.textContent = String(today.finished);
      wrong.className = "wrong stack"; now.className = "words now";
      once(wrong, [bad && bad.say, bad && bad.because, shift.unsaved], () => [bad && h("div.words", { role: "alert" }, h("h2", {}, bad.say), h("p.muted", {}, bad.because), bad.do && button(...bad.do, { kind: "plain" })),
        shift.unsaved && h("div.words", { role: "alert" }, h("h2", {}, "The last job could not be saved."), h("p.muted", {}, shift.unsaved))]);
      controls.update(state.execution);
      if (scope !== state.recordScope) {
        scope = state.recordScope;
        put(log, typeof scope === "string" && logEntry(scope));
      }
      const test = state.fullshift.setupTest;
      const offline = state.fullshift.offline;
      once(testBox, [test, offline, step, !!state.execution?.local, state.fullshift.monitoring], () => test ? [
        test.state === "failed"
          ? h("div.words.test-alert", {role:"alert"}, h("h2", {}, "Setup needs another test"), h("p", {}, test.text))
          : h("p", {}, test.text),
        test.key && !state.hardware?.managedSetup && !state.execution?.local && !offline && !state.fullshift.monitoring && step === "watch" &&
          button("Start unpaid test", () => call("setup.startTest", {key:test.key}))
      ] : []);
      once(now, [step, test?.state, !!state.execution?.local, state.fullshift.monitoring, !!state.timing, shift.phase, shift.since, shift.why, shift.blind, shift.captured, long], () => step !== "watch" ? [h("h2", {}, "Nobody is watching"), h("p.muted", {}, "The setup is not complete."), button("Go on with the setup", () => go(""))]
        : test?.state === "failed" ? [h("p.muted", {}, "Billing is on hold. No test time is charged.")]
        : test && test.state !== "passed" && !state.fullshift.monitoring ?
          [h("h2", {}, test.state === "checking" ? "Checking the test" : "Setup · billing on hold"),
           h("p.muted", {}, state.execution?.local?.ready && test.key ? "Check the guard and show the team how to stop the robot. Start the test here." : "Leave Station open while Fullshift checks setup.")]
        : state.fullshift.scheduled && !state.fullshift.monitoring ? [h("h2", {}, "Off shift"), h("p.muted", {}, state.execution?.local ? "Start here when the work area is ready." : "Start monitoring from the job in Fullshift. No work is being recorded.")]
        : shift.blind ? [h("h2", {}, "Nobody is watching"), h("p.muted", {}, "No camera shows the work.")]
        : shift.phase === "working" ? [h("h2", {}, "A job is going on"), h("p.muted", {}, `Since ${clock(new Date(shift.since))}.${long ? " Check the job program and work area." : ""}`)]
        : shift.phase === "waiting" ? [h("h2", {}, "Waiting for the next job"), h("p.muted", {}, shift.captured ? "Starting views captured. Keep this page open." : "Waiting for starting pictures from every camera. Keep the work area still.")]
        : shift.phase === "elsewhere" ? [h("h2", {}, "Another window is watching"), h("p.muted", {}, "This one only shows the numbers.")]
        : [h("h2", {}, "Nobody is watching"), h("p.muted", {}, shift.why || "The cameras are not on.")]);
      if (recent !== lastJobs || state.home !== lastHome) {
        const current = state.home === lastHome && film.firstElementChild;
        if (!current || !recent.length) {
          film.firstElementChild?.nearby?.disconnect();
          put(film, recent.length > 0 && strip(recent));
        } else strip(recent, current);
        lastJobs = recent; lastHome = state.home;
      }
      const note = step === "watch" && state.fullshift.monitoring && !bad && !shift.blind && !shift.unsaved && !state.fullshift.offline && !away ? quality(recent) : "";
      once(rest, [today, away, unsent, page, state.fullshift.offline, !!state.timing, note, shift.delays, !!shift.delays && shift.phase], () => [
        shift.delays && ["working", "waiting"].includes(shift.phase) && h("p.muted", {role: "status"}, `Camera sampling was delayed ${count(shift.delays.count, "time")}. Longest interval: ${(shift.delays.worst / 1000).toFixed(2)} s.`),
        note && h("p.muted", {role: "status"}, note),
        state.fullshift.scheduled && !state.execution && h("p.small", {}, "Station watches and counts. Use the machine controls for motion and the site procedure for hazards."),
        h("p.small", {}, state.timing ? "Job timing · Robot signals" : "Job timing · Camera movement"),
        facts([["Not finished", "not finished"], ["Can't tell", "can't tell"], ["Not a job", "not a job"], ["Waiting for an answer", "waiting"], ["Not taken by Fullshift", "refused"]].filter(([, key]) => today[key]).map(([label, key]) => fact(label, String(today[key])))),
        state.fullshift.offline && !away && h("p.muted", {}, "Fullshift is offline. Photos wait here until it reconnects."),
        away && h("p.muted", {}, `Fullshift has not answered since ${clock(away)}. ${unsent ? count(unsent, "job") + (unsent === 1 ? " waits" : " wait") + " here and will be sent later." : "Jobs are kept here and sent later."}`),
        !state.fullshift.onsite && h("a", { href: page, target: "_blank", rel: "noopener" }, "See the whole shift at Fullshift")]);
    };
    draw();
    const off = onShift(draw);
    return { update: draw, leave() { film.firstElementChild?.nearby?.disconnect(); controls.leave(); off(); view.leave(); } };
  },
});
