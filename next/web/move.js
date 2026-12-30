/* The Office of the earlier app goes to the website: one file, then the page there that takes it in. See station/move.py. */
import { h, button, quiet } from "./ui.js";

const many = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
const size = bytes => bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;

export function move(state, { act }) {
  const go = quiet("Make the file again", () => act("move/make"));
  return [h("div.asks.stack", {},
    h("strong", {}, state.made ? "The file is in your Downloads." : "Take the old Office to the website."),
    state.made
      ? [h("p.small.path", {}, `${state.made} · ${size(state.size)}`),
        h("p", {}, "Now open the website and choose this file there. It shows what is in it before anything comes in."),
        button("Open the website", () => act("move/open")), go]
      : [h("p", {}, state.broken ? "Its records are there, but they could not be read."
        : `It holds ${many(state.jobs, "job")} of ${many(state.customers, "customer")} and ${many(state.photos, "photo")}. This makes one file of them. Keys do not go into it: you type them in once on the website.`),
        button("Move it to the website", () => act("move/make"))],
    h("p.small", {}, "Nothing on this computer is changed or deleted."))];
}
