import { h, put, headline, button, quiet, lasting, say, words as wordsOf } from "../ui.js";
import { screen, call, go } from "../page.js";
import { live, fixedRoles, rolesOf, nameOf, stayAwake } from "../views.js";
import { eyes } from "../eyes.js";
import { take, watch } from "../watch.js";
import { Recording } from "../runs.js";

/** A photo from every camera, or the reason why not. An example has to show what all of them see. One that is on and gives none may only need a moment. */
async function everyCamera(state) {
  for (let turn = 1; ; turn += 1) {
    const pictures = await take(), missing = rolesOf(state).filter(role => !pictures.some(one => one.camera === role));
    if (!missing.length) return pictures;
    if (turn === 3 || !missing.every(role => eyes.has(role))) throw Object.assign(new Error(`There is no picture from this camera: ${nameOf(missing[0]).toLowerCase()}. Check that it is on, then press again.`), { told: true });
  }
}

/** One whole job, watched from start to end. A person says that it is finished, and that is what Fullshift learns the job from. */
screen("practice", {
  title: "Practice run",
  show(root, ctx) {
    const view = live(), words = h("div.words"), awake = stayAwake(); let run = null, kept = false;
    put(root, h("div.stage", {}, words, view.el));
    const watching = watch({ roles: () => fixedRoles(ctx.state), timing: () => ctx.state.timing, still: 4,
      onstart: before => { run = new Recording("practice"); run.start(before).catch(error => say(wordsOf(error))); follow(); },
      onstill: () => question(), onagain: () => follow(),                    // it had only paused: the question goes away again
      onlost: reason => { const one = run; wait(reason || "The computer was asleep for a while, so that one does not count."); if (one) one.drop().catch(() => {}); },
      ontick: ({ seconds }) => { const el = words.querySelector(".clock"); if (el) el.textContent = lasting(seconds); } });
    const show = (...children) => { put(words, ...children); words.querySelector("h1").focus({ preventScroll: true }); };

    const wait = why => {
      run = null; watching.again();
      show(headline("Do the job once."), h("p.lead", {}, why || kept && "That one is kept as the example of a mistake. Now do one that ends well." || "Start the robot the way you always do. Station sees it begin, so there is nothing to press here."));
    };
    const follow = () => {
      const hint = h("p");
      show(headline("Watching."), h("p.lead", {}, h("span.clock", {}, "0 s"), " so far. Station asks you when everything stands still."), hint,
        quiet("It has stopped already", () => {
          if (Date.now() - watching.quiet > 1500) return;                     // it is still, and the question comes in a moment
          put(hint, "Something in the picture still moves. Station sees that a job is over when everything stands still, so turn the cameras away from what keeps moving. ", quiet("Change the cameras", () => go("cameras")));
        }));
    };
    const question = () => show(headline("Is this one finished?"), h("p.lead", {}, "Finished means: " + ctx.state.job.proof),
      h("div.line", {}, button("Yes, it is finished", () => end("practice")), button("No", () => end("mistake"), { kind: "plain" })),
      h("div.line", {}, quiet("It is still going", follow), quiet("That was not a run", async () => { const one = run; wait(); await one.drop(); })));
    const end = async kind => {
      const one = run, pictures = await everyCamera(ctx.state);
      one.add("after", pictures); await one.finish({ kind, pauses: watching.pauses, ended: new Date(watching.quiet).toISOString() });
      run = null; kept = kind === "mistake";
      if (kept) return wait();
      await ctx.refresh(); go("");
    };
    wait();
    return { leave() { watching.stop(); view.leave(); awake(); if (run) run.drop().catch(() => {}); } };
  },
});

/** The other half of the test: one that must not be counted. */
screen("mistake", {
  title: "One with a mistake",
  show(root, ctx) {
    const view = live();
    put(root, h("div.stage", {}, h("div.words", {}, headline("Now make a mistake."), h("p.lead", {}, "Leave the work the way it looks when it goes wrong. " + ctx.state.job.reject + " One is enough."),
      button("Take the photo", async () => {
        const pictures = await everyCamera(ctx.state), run = new Recording("mistake");
        run.start(); run.add("after", pictures); await run.finish(); await ctx.refresh(); go("");
      }),
      h("p.small", {}, "Fullshift has to tell this one from the finished one, or nothing is counted."),
      quiet("Do the finished one again", () => call("setup.again"))), view.el));
    return { leave: view.leave };
  },
});
