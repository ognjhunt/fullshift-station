import { eyes } from "./eyes.js";
import { call, tab, refresh } from "./page.js";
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
  let pending = null;
  async function endBoth(started) {
    pending = null;
    await release();
    if (!started) return;
    try {
      await call("shift.local", { op:"end",start:started });
      await refresh();
    } catch (error) {
      message = "Check the machine locally. Monitoring end unconfirmed. Retry End.";
      render();
    }
  }
  async function begin() {
    const local = current?.local;
    if (!local?.ready || busy || pending || closed || document.hidden) return;
    const attempt = pending = { until:performance.now()+18000, fingerprint:current.fingerprint };
    message = "Checking the cameras and controller…";
    render();
    try {
      const ans = await call("shift.local", { op:"start",cycle:local.cycle,confirm:true });
      if (attempt !== pending || closed || document.hidden || performance.now() >= attempt.until) {
        if (ans.start) await endBoth(ans.start);
        return;
      }
      attempt.started = ans.start;
      await refresh();
    } catch (error) {
      pending = null;
      message = words(error);
      render();
    }
  }
  async function continueStart() {
    if (!pending || busy) return;
    if (closed || document.hidden || performance.now() >= pending.until ||
        current?.fingerprint !== pending.fingerprint || shift.unsaved || shift.blind) {
      const id = pending.started;
      pending=null;
      if(id) await endBoth(id);
      message = "Start interrupted. Check the robot and cameras. Start again locally.";
      render();
      return;
    }
    if (pending.started && pending.started===current?.local?.start && current.allowed &&
        current.phase==="ready" && shift.phase==="waiting" && shift.captured && !Object.keys(shift.hidden).length) {
      const id=pending.started;
      pending=null;
      await start();
      if(!token) await endBoth(id);
    }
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
    const key = JSON.stringify([e, !!pending, !!token, message, shift.phase, shift.captured]);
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
          h("p.small.fingerprint", {}, e.fingerprint),
        ),
      e?.local && !e.local.start ? button("Start",begin,{disabled:!e.local.ready || !!pending || e.phase!=="ready"})
        : pending || token || e?.active
        ? button(e?.local?"End":"End robot run", () => endBoth(e?.local?.start))
        : e?.allowed &&
            button(e.local?"Resume robot":"Start robot run", start, {
              disabled: shift.phase !== "waiting" || !shift.captured || e.phase !== "ready",
            }),
      e?.local?.start && !token && !pending && !e.active && button("End",()=>endBoth(e.local.start)),
      h("p.small", {}, "Stay at the workcell. Use the physical controls for emergencies."),
    );
  }
  const interval = setInterval(()=> pending ? continueStart() : pulse(), 400);
  const hidden = () => {
    if (document.hidden && pending) void continueStart();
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
      if(pending) void continueStart();
      clearInterval(interval);
      document.removeEventListener("visibilitychange", hidden);
      if (token) void release();
    },
  };
}
