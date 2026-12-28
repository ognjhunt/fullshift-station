/* Test only: a browser with three work cameras and the computer's own, all drawn here. `bench` moves things.
   Two of them have the same name, as two cameras of one model do. */
(() => {
  const COLOURS = ["#c42622", "#ee7418", "#f6c826", "#2a8e48", "#2054bc", "#763ea0"], SIZE = 74;
  const profile = window.stationFixture;
  const height = profile?.height || 720, scale = height / 720, width = 1280 * scale, rate = profile?.rate || 15;
  let seed = profile?.seed;
  const random = () => profile ? ((seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) / 4294967296) : Math.random();
  const devices = [
    { id: "dev-a", label: "Work Camera (1234:5678)", view: "above" }, { id: "dev-b", label: "Work Camera (1234:5678)", view: "side" },
    { id: "dev-c", label: "Small USB Camera (1908:2310)", view: "robot" }, { id: "dev-f", label: "FaceTime HD Camera (05ac:8514)", view: "me" }];
  if (profile?.views === 4) devices.push({ id: "dev-d", label: "Fixture reverse camera", view: "opposite" });
  const bench = window.bench = { scene: "start", moving: false, wait: 80, hangs: {}, plugged: new Set(devices.map(d => d.id)), allowed: "prompt", asked: 0, opened: [], frozen: new Set(), dark: new Set(), covered: new Set(), away: new Set(), shift: {}, fan: false };
  const live = {};
  if (profile) bench.generated = {};
  const texture = new Map();
  function grain(g, id, attempt) {
    if (!texture.has(id)) {
      const c = document.createElement("canvas"); c.width = 640; c.height = 360;
      const ctx = c.getContext("2d"), data = ctx.createImageData(640, 360);
      // Camera open order and the first camera's frame count cannot move the work surface.
      // Keep the original draw-order variant for deliberate scene changes.
      let surface = (profile.seed ^ Math.imul(devices.findIndex(d => d.id === id)+1, 0x9e3779b9)) >>> 0;
      const sample = profile.texture === "scheduled" ? random :
        () => ((surface = (Math.imul(1664525, surface) + 1013904223) >>> 0) / 4294967296);
      for (let i = 0; i < data.data.length; i += 4) {
        data.data[i] = data.data[i+1] = data.data[i+2] = sample() * 255;
        data.data[i+3] = 26;
      }
      ctx.putImageData(data, 0, 0); texture.set(id, c);
    }
    g.drawImage(texture.get(id), 0, 0, 1280, 720);
    // Read this small counter back out of every saved photo, including resized during shots.
    for (let bit = 0; bit < 10; bit++) {
      g.fillStyle = attempt & (1 << bit) ? "white" : "black";
      g.fillRect(241 + 12 * bit, 31, 10, 10);
    }
  }

  /** Where each cube is, from above and from the side: spread out, in one tower, or with one left over or fallen off. */
  const spots = (scene, side) => COLOURS.map((colour, i) => {
    const tower = scene === "done" || (scene === "one left" && i < 5) || (scene === "fallen" && i < 3);
    if (tower) return side ? [620, 590 - i * SIZE, colour] : [610 + i * 3, 330 - i * 3, colour];
    const x = 230 + i * 150 + (scene === "fallen" ? 60 : 0);
    return side ? [x, 590, colour] : [x, i % 2 ? 210 : 470, colour];
  });

  function draw(g, view, id, scene = bench.scene, attempt = bench.attempt) {
    const t = performance.now() / 1000, [dx, dy] = bench.away.has(id) ? [0, -580] : bench.shift[id] || [0, 0], side = view !== "above";          // turned right away: no cube is left in its picture
    g.setTransform(scale, 0, 0, scale, dx * scale, dy * scale);
    g.fillStyle = "#8d8a82"; g.fillRect(-1280, -720, 3840, 2160);
    if (view === "me") { g.fillStyle = "#d9b99b"; g.beginPath(); g.arc(640, 330, 150, 0, 7); g.fill(); }
    else {
      g.fillStyle = "#cfc9ba"; if (side) g.fillRect(-300, 660, 1900, 400); else g.fillRect(120, 80, 1040, 560);
      g.strokeStyle = "#a49d8c"; g.lineWidth = 3; for (let i = 0; i < 9; i++) { g.beginPath(); g.moveTo(140 + i * 125, side ? 660 : 80); g.lineTo(140 + i * 125, side ? 720 : 640); g.stroke(); }
      for (const [x, y, colour] of spots(scene, side)) { g.fillStyle = colour; g.fillRect(x, y, SIZE, SIZE); g.strokeStyle = "rgba(0,0,0,.35)"; g.strokeRect(x, y, SIZE, SIZE); }
      const reach = bench.moving ? [560 + 230 * Math.sin(t * 2.2), 260 + 110 * Math.cos(t * 1.7)] : [1120, 110];
      g.strokeStyle = "#ecebe6"; g.lineWidth = 46; g.lineCap = "round"; g.beginPath(); g.moveTo(1240, 60); g.lineTo(...reach); g.stroke();
      if (bench.fan) { g.fillStyle = (t * 5 | 0) % 2 ? "#ecebe6" : "#3a3936"; g.fillRect(20, 20, 190, 190); }          // something that never stands still
      g.fillStyle = "#3a3936"; g.fillRect(reach[0] - 34, reach[1], 20, 90); g.fillRect(reach[0] + 14, reach[1], 20, 90);
    }
    g.setTransform(scale, 0, 0, scale, 0, 0);
    if (bench.dark.has(id)) { g.fillStyle = "#020202"; g.fillRect(0, 0, 1280, 720); return; }
    if (bench.covered.has(id)) { g.fillStyle = "#7d6a58"; g.fillRect(0, 0, 1280, 720); }          // a box right in front of it
    if (profile) grain(g, id, attempt);
    if (profile?.identical) return;  // Repeated pictures, but a new frame at every tick.
    for (let i = 0; i < 260; i++) { g.fillStyle = `rgba(${random() > .5 ? "255,255,255" : "0,0,0"},.035)`; g.fillRect(random() * 1280, random() * 720, 3, 3); }
    g.fillStyle = `rgb(${random() * 40 | 0},20,20)`; g.fillRect(638, 358, 2, 2); g.fillRect(255, 143, 2, 2);          // a real sensor is never quite still
  }

  function open(d) {
    const canvas = document.createElement("canvas"); canvas.width = width; canvas.height = height;
    const counters = profile && (bench.generated[d.id] = {frames: 0, start: performance.now(), draw_ms: 0});
    let lastAttempt, lastScene, buffer;
    const g = canvas.getContext("2d"), tick = () => {
      if (bench.frozen.has(d.id)) return;
      const start = counters && performance.now();
      // Optional diagnostic. One camera keeps delivering the previous
      // tray, including its job tag. All other feeds change normally.
      if (profile?.sideLagMs && d.view === "side") {
        if (lastAttempt && lastAttempt !== bench.attempt && bench.scene === "start" && !bench.moving) {
          buffer = { attempt: lastAttempt, scene: lastScene, start, frames: 0 };
          (bench.sideBuffer ||= []).push(buffer);
        }
        lastAttempt = bench.attempt;
        lastScene = bench.scene;
        if (buffer && (start - buffer.start >= profile.sideLagMs || bench.moving)) {
          buffer.elapsed_ms = start - buffer.start;
          buffer = null;
        }
      }
      if (buffer) {
        buffer.frames++;
        draw(g, d.view, d.id, buffer.scene, buffer.attempt);
      } else draw(g, d.view, d.id);
      if (counters) {
        counters.frames++;
        counters.current = performance.now();
        counters.draw_ms += counters.current - start;
      }
    };
    tick();
    const timer = setInterval(tick, profile ? 1000/rate : 66), stream = canvas.captureStream(rate), track = stream.getVideoTracks()[0];
    Object.defineProperty(track, "label", { value: d.label }); track.getSettings = () => ({ deviceId: d.id, width, height, frameRate: rate });
    const stop = track.stop.bind(track); track.stop = () => { clearInterval(timer); stop(); live[d.id].delete(track); };
    (live[d.id] = live[d.id] || new Set()).add(track); bench.opened.push(d.id);
    return stream;
  }

  /** The picture one camera would give of a scene, for a station that is set up already. */
  bench.photo = (id, scene) => { const canvas = document.createElement("canvas"), was = bench.scene; canvas.width = width; canvas.height = height; bench.scene = scene; draw(canvas.getContext("2d"), devices.find(d => d.id === id).view, id); bench.scene = was; return canvas.toDataURL("image/jpeg", 0.86).split(",")[1]; };

  const media = new EventTarget();
  media.getUserMedia = async want => {
    bench.asked++; await new Promise(done => setTimeout(done, bench.wait));
    if (bench.allowed === "denied") throw new DOMException("Permission denied", "NotAllowedError");
    bench.allowed = "granted";
    const id = want.video && want.video.deviceId && want.video.deviceId.exact, here = devices.filter(d => bench.plugged.has(d.id));
    const d = id ? here.find(one => one.id === id) : here.find(one => one.id === "dev-f") || here[0];          // a browser offers the computer's own camera first
    if (!d) throw new DOMException(id ? "" : "Requested device not found", id ? "OverconstrainedError" : "NotFoundError");
    if (bench.hangs[d.id]) { bench.hangs[d.id]--; return new Promise(() => {}); }          // it never says anything
    return open(d);
  };
  media.enumerateDevices = async () => devices.filter(d => bench.plugged.has(d.id)).map(d => ({ kind: "videoinput", groupId: "", deviceId: bench.allowed === "granted" ? d.id : "", label: bench.allowed === "granted" ? d.label : "" }));
  Object.defineProperty(navigator, "mediaDevices", { value: media, configurable: true });
  const real = navigator.permissions && navigator.permissions.query.bind(navigator.permissions);
  if (real) navigator.permissions.query = async want => want.name === "camera" ? { state: bench.allowed, addEventListener() {} } : real(want);
  bench.unplug = id => { bench.plugged.delete(id); for (const track of [...live[id] || []]) { track.stop(); track.dispatchEvent(new Event("ended")); } media.dispatchEvent(new Event("devicechange")); };
  bench.live = id => (live[id] || new Set()).size;
  bench.plug = (id, now = id) => { devices.find(d => d.id === id).id = now; bench.plugged.add(now); media.dispatchEvent(new Event("devicechange")); };
})();
