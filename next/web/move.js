/* The Office of the earlier app goes to the website: one file, then the page there that takes it in. See station/move.py. */
import { h, button, quiet, headline } from "./ui.js";

const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

export function move(state, { act }) {
  if (state.made) return [headline("Choose this file on the website."), h("p.lead.path", {}, state.made),
    h("p", {}, "It lies in your Downloads. The website shows what is in it before anything comes in."),
    button("Open the website", () => act("move/open")), quiet("Make the file again", () => act("move/make"))];
  return [headline("Your Office moves to the website."),
    h("p.lead", {}, state.broken ? "Its records are on this computer, but they could not be read."
      : `On this computer are ${many(state.jobs, "job")} of ${many(state.customers, "customer")} and ${many(state.photos, "photo")}. Nothing here is changed or deleted.`),
    button("Move it", async () => { await act("move/make"); await act("move/open"); })];
}
