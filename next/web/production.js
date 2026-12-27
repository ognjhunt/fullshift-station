import { eyes } from "./eyes.js";
import { call, tab } from "./page.js";
import { shift } from "./shift.js";
import { h, put, button, words } from "./ui.js";

// Only the visible watching tab renews a run. Never save a start token.
export function control(box) {
  let current,
    token,
    busy = false,
    old = "",
    closed = false,
    message = "",
    previous = -1;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 16;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  function sample(e) {
    const cam = eyes.get(e.camera),
      v = cam?.video;
    if (
      !v ||
      cam.state !== "on" ||
      v.paused ||
      !v.videoWidth ||
      v.readyState < 2 ||
      v.currentTime <= previous
    )
      throw Error();
    previous = v.currentTime;
    const [x, y, w, d] = e.crop;
    ctx.drawImage(v, x * v.videoWidth, y * v.videoHeight, w * v.videoWidth, d * v.videoHeight, 0, 0, 16, 16);
    return Array.from(ctx.getImageData(0, 0, 16, 16).data).filter((_, i) => i % 4 !== 3);
  }
  async function release(note) {
    token = null;
    message = note || "Permission removed. Check the machine at the controller.";
    try {
      await call("production.stop");
    } catch {
      message = "Stop unconfirmed. Check the machine at the controller.";
    }
    render();
  }
  async function start() {
    if (busy || token || !current?.allowed || document.hidden) return;
    busy = true;
    try {
      previous = -1;
      const answer = await call("production.start", { tab, confirm: true });
      token = answer.token;
      message = "";
      if (closed || document.hidden) await release();
    } catch (e) {
      message = words(e);
    } finally {
      busy = false;
      render();
    }
  }
  async function pulse() {
    if (busy || !token) return;
    busy = true;
    try {
      if (
        closed ||
        !current?.allowed ||
        document.hidden ||
        shift.blind ||
        shift.unsaved ||
        !["waiting", "working"].includes(shift.phase) ||
        Object.keys(shift.hidden).length
      )
        throw Error();
      const pixels = sample(current);
      await call("production.pulse", {
        tab,
        token,
        pixels,
        ready: shift.phase === "waiting" && !!shift.captured,
      });
    } catch {
      await release("Run interrupted. Check cameras, monitoring and the controller.");
    } finally {
      busy = false;
    }
  }
  function render() {
    const e = current;
    const key = JSON.stringify([e, !!token, message, shift.phase, shift.captured]);
    if (closed || old === key) return;
    old = key;
    if (!e && !message && !token) {
      put(box);
      return;
    }
    put(
      box,
      h("h2", {}, "Robot control"),
      h(
        "p",
        {},
        message ||
          e?.note ||
          (e?.allowed
            ? "Approved routine · " + e.cycles + " controller cycles. Camera checks decide results."
            : "Waiting for the approved installation and a monitored shift."),
      ),
      e?.fingerprint &&
        h(
          "details",
          {},
          h("summary", {}, "Program fingerprint"),
          h("p.small", { style: "overflow-wrap:anywhere" }, e.fingerprint),
        ),
      token || e?.active
        ? button("End robot run", () => release())
        : e?.allowed &&
            button("Start robot run", start, {
              disabled: shift.phase !== "waiting" || !shift.captured || e.phase !== "ready",
            }),
      h("p.small", {}, "Stay at the workcell. Use the physical controls for emergencies."),
    );
  }
  const interval = setInterval(pulse, 400);
  const hidden = () => {
    if (token && document.hidden) void release();
  };
  document.addEventListener("visibilitychange", hidden);
  return {
    update(e) {
      current = e;
      render();
    },
    leave() {
      closed = true;
      clearInterval(interval);
      document.removeEventListener("visibilitychange", hidden);
      if (token) void release();
    },
  };
}
