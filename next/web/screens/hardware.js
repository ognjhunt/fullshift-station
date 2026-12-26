import { h, put, headline, button, quiet, say } from "../ui.js";
import { screen, call, go } from "../page.js";
import { live } from "../views.js";

const labels = { above: "Overhead", side: "Side", robot: "Wrist", opposite: "Second side", front: "Front", wrist2: "Second wrist", main: "Station webcam" };
const sources = { nexarm: "NexArm bench", anvil: "Anvil Web", i2rt: "I2RT report", vendor: "Manufacturer report" };
const messages = { offline: "No recent signal", check: "Check the manufacturer's software", fault: "Fault reported", sim: "Simulator", online: "Connected" };

// Fixed local bench only. No key, controller instructions or arbitrary text from the job.
function armProgress(kit) {
  const {stage, outside, step, approach} = kit.bench || {};
  const missing = kit.views.filter(k => !kit.aligned.includes(k));
  const planned = approach?.state === "planned";
  const delta = approach?.change || {};
  const progress = step ? " · Step " + step + " of 20" : "";
  const notes = {
    position: "Outside the starting range. No move queued.",
    start: "In the starting range. Waiting for the bench to verify the arm.",
    ready: "Calibration in progress" + progress + ". Waiting for the next measured move.",
    review: "Calibration in progress" + progress + ". Waiting for camera evidence.",
    busy: "The bench is busy. Waiting for a settled reading.",
    fault: "The controller reported a motion fault. Leave the arm stopped.",
    failed: "The bench stopped its check. No motion will be repeated.",
    incomplete: "The calibration result is incomplete or expired.",
    unknown: "Waiting for a complete position and calibration reading.",
    verified: "Raised lift verified. The correction is inactive.",
    enabled: "Raised lift verified for one run. This does not measure tabletop accuracy.",
    trial: "A bench run is in progress."
  };
  return h("div.stack.tight", {},
    h("p", {role:"status"}, notes[stage] || "Waiting for fresh NexArm readings."),
    stage === "position" && approach && h("div.stack.tight", {},
      h("strong", {}, "Automatic positioning · On hold"),
      planned ? h("p", {}, "Planned change · " + [
        delta.x && (Math.abs(delta.x) + " mm " + (delta.x > 0 ? "forward" : "back")),
        delta.z && (delta.z + " mm up"),
        delta.pitch && ("level wrist by " + Math.abs(delta.pitch) + "°")
      ].filter(Boolean).join(" · ")) : h("p", {}, "Outside the range for a short, raised approach."),
      missing.length > 0 && h("p.small", {}, "Views still unconfirmed · " + missing.map(k => labels[k]).join(", ")),
      h("p.small", {}, "This connection can read the arm. The controller cannot run an automatic approach through it.")),
    (outside || []).map(({axis, actual, target, tolerance}) => {
      const unit = "xyz".includes(axis) ? " mm" : "°";
      const name = {pitch:"Pitch", roll:"Roll", claw:"Gripper"}[axis] || axis.toUpperCase();
      return h("div.line", {}, h("strong", {}, name + " " + actual + unit),
        h("span.small", {}, "Required " + (target - tolerance) + " to " + (target + tolerance) + unit));
    }),
    kit.jaws && h("p.small", {}, "Overhead · Estimated gap between gripper tips " + kit.jaws.gap +
      " px in a " + kit.jaws.width + " px wide picture."),
    h("p.small", {}, "Station follows the bench automatically. ",
      h("a", {href:"http://127.0.0.1:8737/#station", rel:"noopener noreferrer", target:"_blank"}, "View NexArm bench")));
}

screen("hardware", {
  title: "Hardware",
  show(root, ctx) {
    const feedback = h("p.small", {role:"status"});
    const view = live(), words = h("div.words"), info = h("div.stack.tight");
    put(root, h("div.stage", {}, words, view.el));
    let last, lensOpen = false, busy = false, autoKey;
    const reviewer = h("input", { "aria-label": "Approved by", maxlength: 80, placeholder: "Your name", autocomplete: "off" });
    async function picture(role) {
      const photo = await ctx.eyes.still(role, { wide: 1280 });
      if (!photo.ok) throw Object.assign(new Error("Check the live camera and try again."), { told: true });
      return photo.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
    }
    async function checkViews(kit) {
      if (busy) return;
      const by = reviewer.value.trim();
      if (!by && kit.views.some(k => !kit.saved.includes(k))) {
        feedback.textContent = "Enter the name of the person who approved the views.";
        reviewer.focus();
        return;
      }
      busy = true;
      const issues = [];
      try {
        for (const role of kit.views) {
          if (!root.isConnected || kit.id !== ctx.state.hardware?.id) return;
          feedback.textContent = "Checking " + labels[role].toLowerCase() + "…";
          try {
            const save = !kit.saved.includes(role);
            const first = save ? await picture(role) : undefined;
            const jpeg = await picture(role);
            const result = await call("hardware.align", { id: kit.id, method: "scene", role, save, first, jpeg, by: save ? by : undefined });
            if (!result.matched) issues.push(labels[role] + " does not match its approved view.");
          } catch (error) {
            if (kit.driver === "nexarm" && ["robot","wrist2"].includes(role)
                && error.told && error.message.startsWith("Cannot match enough detail")) {
              issues.push(labels[role] + " · Too little matching detail. Lighting, background and wrist angle can all affect this view.");
            } else {
              issues.push(labels[role] + " · " + (error.told ? error.message : "Could not check this view."));
            }
          }
        }
      } finally {
        busy = false;
        last = null;
        const latest = (await ctx.refresh()).hardware;
        feedback.textContent = issues.join(" ") || (latest && kit.views.every(k => latest.aligned.includes(k))
          ? "All " + kit.views.length + " camera views matched." : "Check the cameras and try again.");
      }
    }
    const lens = h("details", {ontoggle: () => { lensOpen = lens.open; }});
    function update(state) {
      const kit = state.hardware;
      if (!kit) { put(words, headline("No setup assigned"), button("Back to Station", () => go(""))); return; }
      const key = JSON.stringify(kit);
      if (last === key) return;
      last = key;
      const { id, arm, verified, active } = kit;
      const grid = kit.alignment === "grid";
      const saving = kit.views.some(k => !kit.saved.includes(k));
      const wrist = kit.views.some(k => k === "robot" || k === "wrist2");
      // Check only saved references. Never save new ones, overwrite a mismatch, or retry on a timer.
      if (kit.driver === "nexarm" && !grid && !active && !busy && !saving) {
        const key = JSON.stringify([id, kit.views, verified, kit.bench?.stage === "start"]);
        if (kit.missing.length || ["ready","review"].includes(kit.bench?.stage)) autoKey = undefined;
        else if (key !== autoKey && !["ready","review","busy","trial"].includes(kit.bench?.stage)) {
          autoKey = key;
          if (!kit.moved.length && kit.views.some(k => !kit.aligned.includes(k))) {
            queueMicrotask(() => {
              if (root.isConnected && ctx.state.hardware?.id === id && !busy) checkViews(kit);
            });
          }
        }
      }
      const align = async role => {
        const photo = await ctx.eyes.still(role, { wide: 1280 });
        if (!photo.ok) return say("Check the camera and try again.");
        const jpeg = photo.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
        feedback.textContent = "";
        let result;
        try { result = await call("hardware.align", { id, role, jpeg, method: "grid", save: !kit.saved.includes(role) }); }
        catch (error) { feedback.textContent = error.told ? error.message : "Could not check this image."; return; }
        say(result.saved ? "Reference saved. Check again with a fresh picture." :
          (result.matched ? "View matches" : "View changed") + " · " + result.change + "% maximum corner shift.");
      };
      async function calibrate(role, op) {
        feedback.textContent = "";
        try {
          const body = { id, role };
          if (op === "capture") {
            const shot = await ctx.eyes.still(role, { wide: 1280 });
            if (!shot.ok) return say("Check the camera and try again.");
            body.jpeg = shot.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
          } else body[op] = true;
          const answer = await call("hardware.lens", body);
          if (answer.rms !== undefined) say("Lens estimate saved locally.");
        } catch (error) { feedback.textContent = error.told ? error.message : "Could not check the lens."; }
      }
      put(lens, h("summary", {}, "Optional lens calibration"),
        h("p.small", {}, "For a new lens, show the grid at different angles, distances and edges. Capture at least ten views. Return it to the marked spot before checking alignment. Results stay local and do not change robot settings."),
        kit.views.map(role => h("div.line", {}, h("strong", {}, labels[role]),
          h("span.small", {}, (kit.samples[role] || 0) + " views" + (kit.lens[role] === undefined ? "" : " · " + kit.lens[role] + " px error")),
          !kit.missing.includes(role) && quiet("Capture", () => calibrate(role, "capture")),
          kit.samples[role] >= 10 && quiet("Calculate", () => calibrate(role, "finish")),
          !!kit.samples[role] && quiet("Restart", () => calibrate(role, "reset")))));
      lens.open = lensOpen;
      put(info, kit.views.map(role => {
        const missing = kit.missing.includes(role), matched = kit.aligned.includes(role), saved = kit.saved.includes(role);
        const status = missing ? "No picture" : matched ? "Aligned" : !saved ? "No reference" :
          kit.moved.includes(role) ? "Check position" : "Ready to compare";
        const actual = state.cameras.find(c => c.role === role)?.label;
        const expected = kit.models?.[role];
        return h("div.line", {}, h("div", {}, h("strong", {}, labels[role]),
          expected && h("div.small", {}, "Expected " + expected),
          actual && !missing && h("div.small", {}, "Connected " + actual)), h("span.small", {}, status),
          grid && !active && !missing && quiet(!saved ? "Save approved view" : "Check view", () => align(role)));
      }));
      put(words, headline(kit.name),
        h("p.small", {}, id + " · " + sources[kit.driver] + " · " + (kit.driver === "nexarm" && arm === "check" ? "Check pending" : messages[arm])),
        kit.driver === "i2rt" || kit.driver === "vendor" ? h("p.small", {}, "Use the robot software to write robot-status.json in this station’s folder.") : null,
        h("h2", {}, "1. Check the arm"),
        kit.driver === "nexarm" ? armProgress(kit) : verified ? h("p", {}, "Manufacturer checks confirmed.") :
          h("p", {}, "Use the maker’s software to check calibration, the reference pose and any cameras it controls. Only confirm after these checks pass."),
        kit.driver !== "nexarm" && !active && !verified && button("I checked the arm and its cameras", () => call("hardware.verify", {id, confirmed: true}), {disabled: arm !== "online"}),
        h("h2", {}, "2. Line up the cameras"),
        !active && grid && h("p.small", {}, "Print ", h("a", {href:"/target.svg", target:"_blank", rel:"noopener"}, "this grid"),
          ". Fix it in the same marked spot for each view. Keep the wrist in its reference pose. Save each approved view once, then check it again. Only grid positions are saved."),
        !active && !grid && h("p.small", {}, saving
          ? "Check each live picture against the installation plan. Save only the views you approve. Station compares two pictures and keeps the reference details on this computer."
          : kit.driver === "nexarm" ? (kit.bench?.stage === "position"
              ? "Station will check the saved views again automatically when the arm is back in its starting range."
              : "Station automatically compares the live cameras with their saved views.")
          : "Station compares each live picture with its approved view. If a camera moved, put it back and check again.",
          wrist && (saving || kit.driver !== "nexarm") && " Keep the wrist in its reference pose."),
        info,
        !active && !grid && saving && h("label", {}, "Approved by", reviewer),
        !active && !grid && button(saving ? "Save and check views" : "Check all views", () => checkViews(kit),
          { disabled: busy || kit.missing.length > 0 }),
        feedback, !active && grid && lens, !active && quiet("Choose cameras", () => go("cameras")),
        h("p.small", {}, active ? "End monitoring to change this setup." :
          kit.driver === "nexarm" && !grid ? "Camera matches alone cannot verify arm movement." :
          (grid ? "Remove the grid before taking job examples. " : "") + "Recheck before each shift."),
        button("Back to Station", () => go("")));
    }
    update(ctx.state);
    return { update, leave: view.leave };
  },
});
