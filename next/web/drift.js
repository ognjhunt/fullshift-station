/* One drift worker per watching window. Only immutable reference features and fresh pixels
 * cross the boundary. If the browser cannot run module workers, keep the same local check. */
import { hides, pixels } from "./sight.js";

export function drift() {
  let worker, number = 0;
  const pending = new Map(), sent = new Set();
  function close() {
    worker?.terminate();
    worker = null;
    for (const answer of pending.values()) answer();
    pending.clear(); sent.clear();
  }
  try {
    worker = new Worker("/drift-worker.js", { type: "module" });
    worker.onmessage = ({ data: { id, why } }) => {
      const answer = pending.get(id);
      if (answer) { pending.delete(id); answer(why); }
    };
    worker.onerror = error => { error.preventDefault(); close(); };
    worker.onmessageerror = close;
  } catch { close(); }

  async function check(role, pair, canvas) {
    if (worker) {
      const image = pixels(canvas), id = ++number;
      const result = await new Promise(resolve => {
        // A terminated or unresponsive worker must never strand a recording.
        const timer = setTimeout(close, 5000);
        pending.set(id, value => { clearTimeout(timer); resolve(value); });
        try {
          worker.postMessage({ id, role, image, pair: sent.has(role) ? null : pair }, [image.data.buffer]);
          sent.add(role);
        } catch { close(); }
      });
      if (typeof result === "string") return result;
    }
    return hides(pair[0], pair[1], canvas);
  }
  return { check, close };
}
