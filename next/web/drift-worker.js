import { hides } from "./sight.js";

// All references belong to the one active monitoring session. Termination clears them.
const trusted = new Map();
self.onmessage = ({ data: { id, role, image, pair } }) => {
  if (pair) trusted.set(role, pair);
  const [before, after] = trusted.get(role);
  self.postMessage({ id, why: hides(before, after, image) });
};
