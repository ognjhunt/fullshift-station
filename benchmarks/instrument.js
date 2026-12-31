/* Test-only probes installed before Station loads. Drain each batch so an eight-hour run stays bounded. */
(() => {
  bench.allowed = "granted";
  bench.attempt = 1;
  const start = () => performance.now();
  const counts = { opened: {}, first: {}, settings: {} };
  const samples = Object.create(null);
  const record = (name, n) => (samples[name] ||= []).push(Math.round(n * 1000) / 1000);
  // The duplicate-frame path runs every two seconds, only on unchanged views.
  // Bracket the existing timer without changing its cadence.
  let allChecked;
  if (window.stationFixture?.identical) {
    const schedule = window.setInterval;
    window.setInterval = function(callback, period, ...args) {
      if (period !== 2000 || callback.name !== "watch")
        return schedule.call(this, callback, period, ...args);
      return schedule.call(this, function(...values) {
        const t = start();
        const result = callback.apply(this, values), elapsed = start() - t;
        if (allChecked?.(t)) record("full_frame_ms", elapsed);
        return result;
      }, period, ...args);
    };
  }
  window.measurements = () => {
    const batch = { ...samples };
    for (const name of Object.keys(samples)) delete samples[name];
    counts.generator = bench.generated;
    return { counts, batch, timeOrigin: performance.timeOrigin };
  };
  const media = navigator.mediaDevices, get = media.getUserMedia;
  media.getUserMedia = async constraints => {
    const asked = start(), stream = await get(constraints);
    const settings = stream.getVideoTracks()[0].getSettings();
    const id = settings.deviceId;
    counts.opened[id] = start();
    counts.settings[id] = settings;
    record("device_ms", start()-asked);
    return stream;
  };
  document.addEventListener("playing", e => {
    const video = e.target, track = video.srcObject?.getVideoTracks?.()[0];
    if (!track || video.getBoundingClientRect().width < 20) return;
    const id = track.getSettings().deviceId;
    const first = () => {
      if (!counts.first[id] && video.isConnected && video.videoWidth) {
        counts.first[id] = start();
        record("preview_ms", start()-counts.opened[id]);
      }
    };
    if (video.requestVideoFrameCallback) video.requestVideoFrameCallback(first);
    else requestAnimationFrame(first);
  }, true);
  const Original = Worker;
  window.Worker = class extends Original {
    constructor(url, ...rest) {
      super(url, ...rest);
      if (!String(url).endsWith("/clock.js")) return;
      let last, wall, gap;
      this.addEventListener("message", () => {
        const t = start(), now = Date.now();
        if (last !== undefined) {
          // Some OS clocks pause during sleep. Match the observer and retain
          // monotonic timing if a wall-clock correction goes backwards.
          const delay = Math.max(now - wall, Math.round((t - last) * 1000) / 1000);
          record("observer_ms", delay);
          if (delay > 500) gap = { delay, count: window.samplingDelays?.().count };
        }
        last = t; wall = now;
      });
      // watch() installs onmessage synchronously after constructing its worker.
      // Inspect the same dispatch after that handler. A later delay, a different
      // clock or an extra report cannot make up for a missing notification.
      queueMicrotask(() => this.addEventListener("message", () => {
        if (!gap) return;
        const after = window.samplingDelays?.();
        const confirmed = after && gap.count !== undefined && after.count === gap.count + 1;
        record(confirmed ? "reported_delay_ms" : "unreported_delay_ms", gap.delay);
        gap = undefined;
      }));
    }
  };
  if (PerformanceObserver.supportedEntryTypes.includes("longtask")) {
    new PerformanceObserver(items => items.getEntries().forEach(one => record("long_task_ms", one.duration))).observe({type: "longtask"});
  }
  if (PerformanceObserver.supportedEntryTypes.includes("event")) {
    new PerformanceObserver(items => items.getEntries().forEach(e => {
      if (e.name === "click") record("slow_click_to_paint_ms", e.duration);
    })).observe({type: "event", durationThreshold: 16});
  }
  const encode = HTMLCanvasElement.prototype.toBlob;
  HTMLCanvasElement.prototype.toBlob = function (callback, ...rest) {
    const t = start();
    return encode.call(this, blob => {
      record("encode_ms", start()-t);
      if (blob) record("encoded_bytes", blob.size);
      callback(blob);
    }, ...rest);
  };
  const original = window.fetch;
  window.fetch = async (...args) => {
    const t = start(), path = String(args[0]).split("?")[0];
    const result = await original(...args);
    if (path.startsWith("/api/")) {
      const name = path.slice(5) + (String(args[0]).includes("after=") ? "_poll" : "");
      record(name+"_response_ms", start()-t);
      record(name+"_bytes", Number(result.headers.get("Content-Length") || 0));
      if (!result.ok) record("http_error", result.status);
      if (path === "/api/run.finish") record(result.ok ? "save_at_ms" : "failed_finish_at_ms", Date.now());
    }
    return result;
  };
  window.observeStation = async (profile = false) => {
    // An init script may have a different module base in WebKit. Resolve against the live page.
    const { eyes } = await import(location.origin + "/eyes.js");
    const { onShift, shift } = await import(location.origin + "/shift.js");
    if (window.stationFixture?.identical) {
      allChecked = t => {
        const keys = eyes.keys();
        return keys.length === window.stationFixture.views && keys.every(key => {
          const { seen } = eyes.get(key);
          return seen.t >= t && Number.isInteger(seen.sum);
        });
      };
    }
    const grey = eyes.grey;
    let sampling = false;
    if (profile) {
      // Restrict the extra wrappers to diagnostic browser runs. Never
      // include drawing by the generator in the motion sampler results.
      for (const name of ["drawImage", "getImageData"]) {
        const proto = CanvasRenderingContext2D.prototype, call = proto[name];
        proto[name] = function (...args) {
          if (!sampling) return call.apply(this, args);
          const t = start();
          try { return call.apply(this, args); }
          finally { record("grey_" + name + "_ms", start()-t); }
        };
      }
    }
    eyes.grey = function (...args) {
      const t = start();
      sampling = true;
      try {
        const sample = grey.apply(this, args);
        if (!sample) record("blind_ms", t);
        return sample;
      } finally {
        sampling = false;
        record("grey_ms", start()-t);
      }
    };
    window.samplingDelays = () => shift.delays || {count: 0, worst: 0};
    const changes = [];
    const change = entry => {
      if (changes.length < 4096) changes.push({at: Date.now(), ...entry});
    };
    window.cameraHistory = () => changes;
    change({page: document.visibilityState});
    document.addEventListener("visibilitychange", () => change({page: document.visibilityState}));
    eyes.on("state", (key, state) => change({key, state}));
    let phase = shift.phase, hidden;
    onShift(() => {
      const next = JSON.stringify(shift.hidden);
      if (next !== hidden) {
        hidden = next;
        change({hidden: shift.hidden});
      }
      if (phase !== shift.phase) {
        phase = shift.phase;
        record(phase+"_at_ms", Date.now());
      }
      if (shift.unsaved || shift.blind) record("watch_problem_ms", Date.now());
    });
    window.cameraRates = () => eyes.keys().map(key => {
      const cam = eyes.get(key);
      return {key, state: cam.state, fps: cam.fps, frames: cam.seen.n, w: cam.video.videoWidth, h: cam.video.videoHeight};
    });
  };
  // A real click must update the selection and paint the new screen. Keep a separate end-to-end sample.
  document.addEventListener("click", e => {
    const link = e.target.closest("nav a");
    if (!link) return;
    const name = link.hash.slice(2), t = e.timeStamp;
    function check() {
      if (document.querySelector(".screen." + name) && document.querySelector('nav a[aria-current="page"]')?.hash === link.hash) {
        requestAnimationFrame(() => record("interaction_ms", start()-t));
      } else if (start()-t < 2000) requestAnimationFrame(check);
      else record("interaction_timeout", start()-t);
    }
    requestAnimationFrame(check);
  }, true);
})();
