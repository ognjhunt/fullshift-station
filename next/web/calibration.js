/* Respond once to the local Station's request, on any screen. Only previously
 * approved work cameras with existing browser permission are eligible. */
import { call, onState, page, tab } from "./page.js";
import { eyes } from "./eyes.js";
import { turnOnQuietly } from "./views.js";

let started, opening;

async function pictures(kit) {
  const request = { id: kit.id, round: kit.cameraCheck, tab };
  const current = () => page.state?.hardware?.cameraCheck === request.round;
  if (!(await call("hardware.calibrationViews", request)).mine) return;
  try {
    const wrist = role => role === "robot" || role === "wrist2";
    for (const role of [...kit.views].sort((a, b) => Number(wrist(a)) - Number(wrist(b)))) {
      if (!current()) return;
      const camera = eyes.get(role);
      const assigned = page.state.station.parts["camera:" + role]?.source?.device;
      if (!assigned || camera?.device !== assigned) throw new Error();
      const frame = () => eyes.still(role, { wide: 1280 });
      const first = await frame(), second = await frame();
      if (!current()) return;
      if (!first.ok || !second.ok || !eyes.ready(role) || eyes.get(role) !== camera ||
          camera.track.getSettings().deviceId !== assigned) throw new Error();
      const image = photo => photo.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
      const result = await call("hardware.align", { ...request, role, device: assigned, method: kit.alignment,
        first: image(first), jpeg: image(second), times: [...first.at, ...second.at], save: false });
      if (!result.matched) return;
    }
  } catch {
    // An abandoned tab or failed connection also times out in Station.
    if (current()) await call("hardware.calibrationViews", { ...request, failed: true }).catch(() => {});
  }
}

function check() {
  const kit = page.state?.hardware;
  if (!kit?.cameraCheck || kit.active || started === kit.cameraCheck) return;
  if (opening !== kit.cameraCheck) {
    opening = kit.cameraCheck;
    turnOnQuietly().catch(() => {});
  }
  if (kit.missing.length || kit.views.some(role => !eyes.ready(role))) return;
  started = kit.cameraCheck;
  pictures(kit).catch(() => {}); // Never reissue the same check on a connection error.
}

onState(check);
eyes.on("change", check);
