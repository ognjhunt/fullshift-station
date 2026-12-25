import { h, put, headline, button, quiet, sentence } from "../ui.js";
import { screen, call, go } from "../page.js";
import { live } from "../views.js";

/** Say it, read it back, correct it. These words are what every photo is held against. */
screen("job", {
  title: "The job",
  show(root, ctx) {
    const view = live(), words = h("div.words");
    put(root, h("div.stage", {}, words, view.el));

    const tell = async (said = "") => {
      const { jobs } = await call("job.list");
      const box = h("textarea.big", { rows: "3", placeholder: "Stack all the cubes into one tower", "aria-label": "What should the robot do?", maxlength: "400" });
      box.value = said;
      const next = button("Continue", async () => read((await call("job.propose", { words: box.value })).job, box.value));
      box.addEventListener("keydown", event => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); next.click(); } });
      put(words, headline("What should it do?"), h("p.lead", {}, "Say it the way you would say it to a new colleague."), box, next,
        jobs.length > 0 && h("div.stack.tight", {}, h("p.small", {}, "Or go back to a job this station knows"), jobs.map(job => quiet(job.title, async () => { await call("job.choose", { id: job.id }); go(""); }))));
      box.focus();
    };

    /** Station's own reading of the sentence. Each line is changed by clicking on it. */
    const read = (job, said, known) => {
      const draft = { title: job.title, proof: job.proof, reject: job.reject };
      const line = (label, key) => h("div.stack.tight", {}, h("span.label", {}, label), sentence(draft[key], text => { draft[key] = text; }, label));
      put(words, headline(known ? "The job." : "Is this right?"), h("p.lead", {}, h("strong", {}, draft.title + "."), " Click a sentence to change it. Fullshift holds every photo against these words."),
        h("div.receipt.stack", {}, line("It is finished when", "proof"), line("It does not count when", "reject")),
        button(known ? "Save" : "That is right", async () => { await call("job.save", { ...(known ? { id: job.id } : { words: said }), ...draft }); go(""); }),
        quiet(known ? "Another job" : "Say it differently", () => tell(known ? "" : said)));
      words.querySelector("h1").focus({ preventScroll: true });
    };

    if (ctx.rest === "edit" && ctx.state.job) read(ctx.state.job, "", true); else tell();
    return { leave: view.leave };
  },
});
