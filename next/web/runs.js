/* Runs: keeping a new one, and showing one with its pictures. */
import { h, ask, photo, file, markFor, clock, capital } from "./ui.js";
import { call, go, page, sendFile, tab } from "./page.js";
import { nameOf, inOrder, revisions } from "./views.js";

/** A run while it happens. Its pictures go to the program one after the other, and `finish` waits for all of them. */
export class Recording {
  constructor(kind) { this.kind = kind; this.views = revisions(page.state); this.queue = Promise.resolve(); this.began = new Date().toISOString(); }
  start(before = [], movement) {
    this.queue = this.queue.then(async () => { this.id = (await call("run.start", { kind: this.kind, views: this.views, tab, movement })).run; });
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

const WHEN = { before: "Before", after: "After" };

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
export const examples = ({ practice }) => ask({ title: "The example photos", roomy: true,
  body: [h("p.lead", {}, "The start and finish of one run. If you retake these photos, monitoring pauses. Nothing is watched until the new ones are done."), beside(practice || [])],
  actions: [["Take them again", async () => { await call("setup.again"); go(""); return true; }]] });

export const saidOf = run => ({ waiting: "Waiting for Fullshift", refused: "Fullshift did not take this one" })[run.answer] || capital(run.answer);

/** One job opened up. What it was marked is said, not asked: the people who run the robot do not mark it. */
export function openRun(run) {
  const formats = {}, during = run.photos.filter(one => one.when === "during");
  return ask({ title: saidOf(run), roomy: true, body: [
    h("p.lead", {}, [run.because, `${clock(run.started, formats)}.`].filter(Boolean).join(" ")), beside(run.photos),
    during.length > 0 && h("div.film", {}, h("div.strip", {}, during.map(one => h("div", {}, h("img", { src: file(one.path), alt: `On the way, ${clock(one.at, formats)}` })))))] });
}

// A browser can fetch almost the entire strip even with loading="lazy".
// Keep all buttons in the tab order. Fetch nearby images and any focused one.
function newStrip() {
  const el = h("div.strip", { role: "list", "aria-label": "The last jobs" });
  if (window.IntersectionObserver) {
    function show(img) {
      if (!img?.dataset.path || !el.isConnected || !el.contains(img)) return;
      el.nearby.unobserve(img);
      img.src = file(img.dataset.path);
      delete img.dataset.path;
    }
    el.nearby = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) show(entry.target);
    }, { root: el, rootMargin: "0px 160px" });
    el.addEventListener("focusin", event => show(event.target.firstElementChild));
  }
  return el;
}

/** One small picture for each job, newest first. Tap one to see it. */
export function strip(list, el = newStrip()) {
  // Keep unchanged thumbnails in the document. Photos are private and are served with no-store.
  const saved = new Map(Array.from(el.children, button => [button.dataset.run, button]));
  const formats = {}, focused = el.contains(document.activeElement);
  list.forEach((run, index) => {
    const button = saved.get(run.run) || h("button", { type: "button", role: "listitem", data: { run: run.run } });
    saved.delete(run.run);
    let last;
    for (const photo of run.photos) if (photo.when === "after" && (!last || photo.camera === "side")) last = photo;
    const key = last ? JSON.stringify([last.path, last.at]) : "";
    if (button.dataset.photo !== key) {
      button.dataset.photo = key;
      if (button.firstElementChild) el.nearby?.unobserve(button.firstElementChild);
      const preview = last ? h("img", { alt: "", loading: "lazy" }) : h("div.no-picture");
      button.replaceChildren(preview, h("span"));
      if (last && el.nearby && index >= 3) {
        preview.dataset.path = last.path;
        el.nearby.observe(preview);
      } else if (last) preview.src = file(last.path);
      delete button.dataset.answer;
    }
    if (button.dataset.answer !== run.answer || button.dataset.started !== run.started) {
      button.dataset.answer = run.answer; button.dataset.started = run.started;
      button.setAttribute("aria-label", `${saidOf(run)}, ${clock(run.started, formats)}`);
      button.lastChild.replaceChildren(markFor(run.answer));
    }
    // Keep just this run. A nested handler could keep the map of removed
    // buttons and their handlers from every earlier refresh.
    button.onclick = openRun.bind(null, run);   // A correction may change only the explanation.
    if (el.children[index] !== button) el.insertBefore(button, el.children[index] || null);
  });
  for (const button of saved.values()) {
    el.nearby?.unobserve(button.firstElementChild);
    button.onclick = null;
    button.remove();
  }
  if (focused && !el.contains(document.activeElement)) el.firstElementChild?.focus({ preventScroll: true });
  return el;
}
