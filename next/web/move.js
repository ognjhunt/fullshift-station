/* The Office of the earlier app goes to the website: one file, then the page there that takes it in. See station/move.py. */
import { h, button, quiet, headline } from "./ui.js";

const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

export function move(state, { act }) {
  const there = state.opened && quiet("It is there now", () => act("move/done"));
  const missing = [state.unsent > 0 && `${many(state.unsent, "finished job")} ${state.unsent === 1 ? "was" : "were"} never sent. Open the earlier Fullshift app once more and wait until Station has sent ${state.unsent === 1 ? "it" : "them"}.`,
    state.unjudged > 0 && `${many(state.unjudged, "try").replace("trys", "tries")} of your own arm ${state.unjudged === 1 ? "is" : "are"} not judged yet. Judge ${state.unjudged === 1 ? "it" : "them"} in the old Office first.`]
    .filter(Boolean).map(words => h("p.bad", {}, words));
  if (state.made) return [headline("Choose this file on the website."), h("p.lead.path", {}, state.made),
    h("p", {}, "It lies in your Downloads. The website shows what is in it before anything comes in."),
    missing, button("Open the website", () => act("move/open")), there, quiet("Make the file again", () => act("move/make"))];
  return [headline("Your Office moves to the website."),
    h("p.lead", {}, state.broken ? "Its records are on this computer, but they could not be read."
      : `On this computer are ${many(state.jobs, "job")} of ${many(state.customers, "customer")} and ${many(state.photos, "photo")}. Nothing here is changed or deleted.`),
    missing, button(missing.length ? "Move the rest" : "Move it", async () => { await act("move/make"); await act("move/open"); }), there];
}
