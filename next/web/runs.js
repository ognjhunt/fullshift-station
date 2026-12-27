/* Runs: keeping a new one, and showing one with its pictures. */
import { h, ask, photo, file, markFor, clock, capital } from "./ui.js";
import { call, go, sendFile, tab } from "./page.js";
import { nameOf, inOrder } from "./views.js";

/** A run while it happens. Its pictures go to the program one after the other, and `finish` waits for all of them. */
export class Recording {
  constructor(kind) { this.kind = kind; this.queue = Promise.resolve(); this.began = new Date().toISOString(); }
  start(before = [], movement) {
    this.queue = this.queue.then(async () => { this.id = (await call("run.start", { kind: this.kind, tab, movement })).run; });
    return this.add("before", before);
  }
  add(when, pictures) {
    for (const one of pictures) this.queue = this.queue.then(() => sendFile("run.photo", one.blob, { run: this.id, when, camera: one.camera, at: new Date(one.at[1]).toISOString() }));
    return this.queue;
  }
  finish(more = {}) { return this.queue = this.queue.then(() => call("run.finish", { run: this.id, ...more })); }
  /** Its photos go away again. For work the program remembers since when nobody watched, also when this one never got as far as a number.
   *  Answers {kept: true} when it was saved after all. */
  drop() { const work = this.kind === "work"; return this.queue = this.queue.catch(() => {}).then(() => this.id || work ? call("run.drop", { run: this.id, began: work ? this.began : null }) : {}); }
}

const WHEN = { before: "Before", after: "After", finished: "Finished", mistake: "With a mistake" };

/** Two moments side by side, each from every camera. */
export function beside(pictures, moments = ["before", "after"]) {
  return h("div.two.fold", {}, moments.map(when => {
    const list = pictures.filter(one => one.when === when), roles = inOrder([...new Set(list.map(one => one.camera))]);
    return h("div.stack.tight", {}, roles.length ? roles.map(role => list.filter(one => one.camera === role).pop()).map(one =>
      photo(h("img", { src: file(one.path), alt: `${WHEN[when]}, ${nameOf(one.camera).toLowerCase()}`, loading: "lazy" }), `${WHEN[when]}, ${nameOf(one.camera).toLowerCase()}`))
      : h("div.photo", {}, h("div.waits", {}, `${WHEN[when]}: no picture`)));
  }));
}

/** The example photos, and the one thing to do with them. */
export const examples = ({ practice, mistake }) => ask({ title: "The example photos", roomy: true,
  body: [h("p.lead", {}, "Every job is compared with these. Nothing is watched until the new ones are done."),
    beside([...(practice || []).filter(one => one.when === "after").map(one => ({ ...one, when: "finished" })), ...(mistake || []).filter(one => one.when === "after").map(one => ({ ...one, when: "mistake" }))], ["finished", "mistake"])],
  actions: [["Take them again", async () => { await call("setup.again"); go(""); return true; }]] });

export const saidOf = run => ({ waiting: "Waiting for Fullshift", refused: "Fullshift did not take this one" })[run.answer] || capital(run.answer);

/** One job opened up. What it was marked is said, not asked: the people who run the robot do not mark it. */
export function openRun(run) {
  const during = run.photos.filter(one => one.when === "during");
  return ask({ title: saidOf(run), roomy: true, body: [
    h("p.lead", {}, [run.because, `${clock(run.started)}.`].filter(Boolean).join(" ")), beside(run.photos),
    during.length > 0 && h("div.film", {}, h("div.strip", {}, during.map(one => h("div", {}, h("img", { src: file(one.path), alt: `On the way, ${clock(one.at)}` })))))] });
}

/** One small picture for each job, newest first. Tap one to see it. */
export function strip(list) {
  return h("div.strip", { role: "list", "aria-label": "The last jobs" }, list.map(run => {
    const last = run.photos.filter(one => one.when === "after").sort((a, b) => a.camera === "side" ? -1 : b.camera === "side" ? 1 : 0)[0];
    return h("button", { type: "button", role: "listitem", "aria-label": `${saidOf(run)}, ${clock(run.started)}`, onclick: () => openRun(run) },
      last ? h("img", { src: file(last.path), alt: "", loading: "lazy" }) : h("div.no-picture"), h("span", {}, markFor(run.answer)));
  }));
}
