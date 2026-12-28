import { h, put, headline, button, quiet, say } from "../ui.js";
import { screen, call, go } from "../page.js";
import { trial, setupGuide, names } from "./trial.js";
import { live } from "../views.js";

const labels = { above: "Overhead", side: "Side", robot: "Wrist", opposite: "Second side", front: "Front", wrist2: "Second wrist", main: "Station webcam" };
const sources = { ...names, nexarm: "NexArm bench", anvil: "Anvil Web", i2rt: "I2RT report", vendor: "Manufacturer report" };
const messages = { offline: "No recent signal", check: "Check the manufacturer's software", fault: "Fault reported", sim: "Simulator", online: "Connected" };
const isWrist = role => role === "robot" || role === "wrist2";

function makerReadings(health) {
  if (health?.anvil) {
    const {tools, axes, home, plans} = health.anvil;
    return h("div.stack.tight", {},
      tools !== undefined && h("p.small", {}, "Anvil Web · " + tools + (tools === 1 ? " tool position" : " tool positions") +
        " · " + axes + " actuator readings · " + (home ? "Home reported" : "Home pending")),
      plans && h("p.small", {}, "Automatic zeroing plan · " + plans.map((steps, i) =>
        "Arm " + (i+1) + (steps ? " has " + steps + " steps" : " unavailable")).join(" / ") + ". No zeroing started."));
  }
  const words = {responding:"responding", simulation:"simulated", unknown:"unsupported controller",
    stale:"old feedback", incomplete:"missing readings", limits:"outside joint limits", fault:"motor or controller fault"};
  return health?.yam && h("p.small", {}, "I2RT · " + health.yam.map(([code, axes], i) =>
    "Arm " + (i+1) + " · " + (axes ? axes + " joints · " : "") + words[code]).join(" / "));
}

function robotCheck(kit) {
  if (kit.movement === "diagnostic") return null;
  const info = kit.robotCheck, count = kit.armCount || 1;
  const offline = {
    ...Object.fromEntries(Object.keys(names).map(key => [key, "No live report. Open the assigned job software with its Station reader and check the controller model."])),
    nexarm: "No live NexArm reading. Check the bench connection and power.",
    anvil: "Open Anvil Web on this computer and check the robot connection.",
    i2rt: "No live YAM report. Check that the approved I2RT controller is running and reporting to this Station.",
    vendor: "No live report. Check that the manufacturer's software is connected to this Station."
  };
  const next = {
    passed: count > 1 ? "Both arms passed." : "Robot check passed.",
    expired: "The controller report is too old. Restore live reporting and check again.",
    wrong: "The report belongs to a different setup. Check the assigned controller.",
    pending: "Waiting for the controller to answer this check.",
    sdk: "The Hiwonder reading is incomplete or disagrees with the bench. Check the connection.",
    offline: offline[kit.driver], missing: offline[kit.driver],
    changed: "The controller changed. Check again.",
    fault: "Stop. Resolve the controller fault with the manufacturer before checking again.",
    sim: "Simulator detected. A simulation cannot verify the installed robot.",
    count: "Waiting for a separate result from each of the " + count + " assigned arms.",
    readiness: "Anvil started with missing equipment. Review the startup report.",
    layout: "Anvil’s saved setup does not match the assigned OpenYAM arms.",
    telemetry: "Anvil has not reported all the tool and joint readings.",
    zeroing: "Check the zeroing screen in Anvil Web. Station needs an idle controller with no unresolved error.",
    home: "Anvil has not confirmed its home position. Follow the approved Anvil procedure.",
    measurement: "Waiting for the required independent movement measurements.",
    again: "No current result. Complete the maker’s check, then check again.",
    manual: "Anvil reports home. Use its installation check to verify calibration.",
    manufacturer: "Calibration unconfirmed. Follow the manufacturer’s check for this setup."
  };
  const reason = info?.reason;
  return h("div.stack.tight", {},
    !kit.active && !kit.unattended && quiet("Check robot", () => call("hardware.check", {id:kit.id})),
    !kit.active && !kit.unattended && !info && h("p.small", { role:"status" }, "Checking " + sources[kit.driver] + "…"),
    info && !kit.verified && (!kit.unattended || ["fault", "sim"].includes(reason)) && !(kit.driver === "nexarm" && reason === "manufacturer") &&
      h("strong", {role:"status"}, next[reason] || "Waiting for the controller."),
    setupGuide(kit),
    makerReadings(kit.makerHealth),
    info?.results?.length > 1 && h("p.small", {}, info.results.map((value,i) =>
      "Arm " + (i+1) + (value ? " · reported calibrated" : " · check needed")).join(" / ")),
    info && !kit.verified && kit.serviceStep && !["sim","fault"].includes(reason) &&
      h("p.small", {}, "Setup instructions · " + kit.serviceStep),
    info && kit.driver === "i2rt" && !kit.verified &&
      h("a", {href:"https://doc.i2rt.com/products/yam", target:"_blank", rel:"noopener noreferrer"}, "I2RT YAM guide"),
    info && kit.driver === "anvil" && !kit.verified &&
      h("p.small", {}, h("a", {href:"http://127.0.0.1:8026/", target:"_blank", rel:"noopener noreferrer"}, "Open Anvil Web"),
        " · ", h("a", {href:"http://127.0.0.1:8026/settings?tab=zeroing", target:"_blank", rel:"noopener noreferrer"}, "View zeroing options"),
        " · ", h("a", {href:"https://docs.anvil.bot/", target:"_blank", rel:"noopener noreferrer"}, "Anvil guide")),
    reason === "manual" && !kit.unattended && !kit.active && !kit.verified && kit.arm === "online" &&
      button("I verified the Anvil check", () => call("hardware.verify", {id:kit.id, confirmed:true})));
}

function calibration(kit) {
  const run = kit.autoCalibration;
  if (!run) return null;
  const problems = {
    camera: "Check each work camera, its position and lighting.",
    protection: "Station cannot confirm the local safeguards are working. Check the safety monitor and its hold function.",
    blocked: "The local safeguards report an unresolved fault. Check the controller for the cause.",
    busy: "The equipment is not idle. Wait for the current operation to end.",
    tests: "Review the missing or failed fault tests with the installer.",
    controller: "Check the controller connection and the result for each arm.",
    measurement: "Check the independent instrument and its readings.",
    program: "Check the tool, job settings and reviewed trial.",
    changed: "The installation changed. Review this hardware in Jobs.",
    interrupted: "The check was interrupted. Check the connection to Jobs.",
    timeout: "The controller or cameras did not answer in time."
  };
  const held = run.state === "held";
  const status = {
    available: "Unattended calibration is available for this setup in Jobs.",
    unqualified: "Supervised checks only. " + problems[run.reason],
    checking: "Checking the controller and approved views automatically…",
    waiting: "Waiting for Jobs to end monitoring and for the equipment to be idle.",
    passed: run.background ? "Background checks passed. Waiting for live camera views." :
      "Unattended calibration checks passed.",
    held: problems[run.reason]
  };
  return h("div.stack.tight", {},
    h("p", {role:held ? "alert" : "status"}, status[run.state]),
    held && h("p.small", {}, "Station has withheld the result. It cannot stop or reset the robot."),
    held && !kit.active && button("Recheck after resolving", () => call("hardware.check", {id:kit.id})));
}

function evidence(kit) {
  if (!kit.movement) return null;
  const proof = kit.motion;
  const notes = {
    waiting: "Waiting for the first measured movement.",
    checking: "The controller and independent observations agree so far.",
    held: "Movement evidence incomplete. No pass recorded.",
    reviewed: "The bench review and camera directions agree. This checks the raised arm only.",
    measured: "The independent instrument and the controller agree."
  };
  const reasons = {
    views: "This bench check needs overhead, side and wrist cameras.",
    view: "A camera view is missing, repeated or unclear.",
    direction: "The gripper moved differently in the pictures.",
    feedback: "The arm readings did not match the request.",
    expired: "The controller session changed or expired.",
    record: "The controller record is incomplete.",
    lift: "The lift is outside the bench’s correction range. No correction applied.",
    stopped: "The check ended without a pass."
  };
  return h("div.stack.tight", {},
    h("strong", {}, proof ? proof.checked + " of " + proof.total + " movements checked" : "Waiting for movement evidence"),
    h("p.small", {}, proof ? (reasons[proof.reason] || notes[proof.state]) :
      kit.movement === "diagnostic" ? "Waiting for a current bench connection." :
      "Waiting for the controller and independent instrument for this setup."),
    kit.probe && h("p.small", {}, kit.probe === "steady" ?
      "Two fresh readings and both fixed views show a steady gripper. No movement counted." :
      "The two pictures could not confirm a steady gripper."));
}

function hiwonderGuide(kit, form) {
  const {stage, stopped, height, prompt, adapter, sdk} = kit.bench || {};
  const difference = height && Math.round((height.target - height.actual) * 10) / 10;
  const link = (label, href) => h("a", {href, rel:"noopener noreferrer", target:"_blank"}, label);
  const status = kit.source === "installer" ? "Hiwonder check recorded by installer." :
    kit.source === "controller" ? "Hiwonder check reported by controller." :
    kit.arm === "fault" ? "Controller fault. Pause and follow Hiwonder’s service instructions." :
    kit.arm === "sim" ? "Simulator connected. No physical check recorded." :
    kit.arm === "offline" ? "Waiting for a live NexArm connection." :
    stage === "feedback" ? "Hiwonder position could not be confirmed." :
    stage === "busy" ? "The bench is in use. Waiting for it to be free." :
    adapter ? "Waiting for the current Hiwonder result from the installed adapter." :
    "Controller connected. Hiwonder check pending.";
  if (prompt && form.dataset.prompt !== prompt) {
    form.dataset.prompt = prompt;
    form.open = false;
    const result = h("input", {maxlength:240, autocomplete:"off", placeholder:"What did the manufacturer check show?"});
    const submit = () => call("hardware.hiwonder", {
      id:kit.id, prompt, result:result.value.trim(), passed:true, resolved:!!stopped
    });
    put(form, h("summary", {}, "Record a Hiwonder check"),
      h("p.small", {}, "Use this only after completing Hiwonder’s procedure and verifying movement. The note stays on this computer."),
      h("label", {}, "Hiwonder result or service record", result),
      button(stopped ? "I verified movement and resolved the stop" : "I verified the Hiwonder check", submit));
  }
  return h("div.stack.tight", {},
    // A current controller error already explains what to do.
    (!kit.robotCheck || !["offline","missing","sim","fault"].includes(kit.robotCheck.reason) || kit.verified) &&
      h("strong", {role:"status"}, status),
    sdk?.firmware && h("p.small", {}, "Hiwonder software · Firmware " + sdk.firmware +
      " · " + sdk.servos + " servo readings. Both programs read the same controller reply."),
    stopped && !kit.verified && h("p.small", {}, "Earlier lift experiment stopped. ",
      height && "Controller height " + height.actual + " mm · Target " + height.target + " mm. ",
      difference ? Math.abs(difference) + " mm " + (difference > 0 ? "short. " : "above target. ") : "",
      "Verify the lift before running a job. No correction applied."),
    !kit.verified && h("p.small", {}, "A position reading cannot confirm physical calibration. Use one controller at a time."),
    h("p.small", {}, link("Hiwonder setup guide", "https://wiki.hiwonder.com/projects/NexArm/en/esp32-version/docs/1_Getting_Started_NexArm.html"),
      " · ", link("NexArm PC software", "https://drive.google.com/drive/folders/1P7NKTjMPhBCG6COqJYFpmO8moWevGSiS?usp=sharing"),
      " · ", link("View NexArm bench", "http://127.0.0.1:8737/")),
    prompt && !kit.unattended && !kit.active && !kit.verified && form);
}

// Only the separate diagnostic profile displays the experimental controls.
function armProgress(kit) {
  const {stage, outside, step, approach, lift} = kit.bench || {};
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
    stopped: "Arm check stopped" + progress + ". No return or retry.",
    incomplete: "The calibration result is incomplete or expired.",
    unknown: "Waiting for a complete position and calibration reading.",
    verified: kit.movement && kit.motion?.state !== "reviewed" ?
      "The bench finished its check. Station still needs the movement evidence." :
      "Raised lift verified. The correction is inactive.",
    enabled: kit.movement && !kit.verified ?
      "The bench enabled a correction. Station has not verified this check." :
      "Raised lift verified for one run. This does not measure tabletop accuracy.",
    trial: "A bench run is in progress."
  };
  return h("div.stack.tight", {},
    h("p", {role:"status"}, stage === "review" && lift ? "Stop the check. The lift cannot pass calibration." :
      notes[stage] || "Waiting for fresh NexArm readings."),
    lift && h("p", {}, "Lift target " + lift.target + " mm · Reported " + lift.actual + " mm · " +
      Math.abs(lift.target - lift.actual) + " mm " + (lift.actual < lift.target ? "short" : "high") +
      ". The bench can correct at most " + lift.limit + " mm."),
    stage === "position" && approach && h("div.stack.tight", {},
      h("strong", {}, "Automatic positioning · On hold"),
      planned ? h("p", {}, "Planned change · " + [
        delta.x && (Math.abs(delta.x) + " mm " + (delta.x > 0 ? "forward" : "back")),
        delta.z && (delta.z + " mm up"),
        delta.pitch && ("level wrist by " + Math.abs(delta.pitch) + "°")
      ].filter(Boolean).join(" · ")) : h("p", {}, "Outside the range for a short, raised approach."),
      missing.length > 0 && h("p.small", {}, "Views still unconfirmed · " + missing.map(k => labels[k]).join(", ")),
      h("p.small", {}, kit.bench.measurement === "missing" ?
        "The cameras can check framing. There’s no matching calibration to measure gripper travel in millimeters and degrees." :
        kit.bench.measurement === "configured" ?
          "A distance calibration is on file. The bench still needs fresh measurements and a clear workspace." :
          "The bench needs an independent distance and angle measurement before automatic positioning.")),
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
    let last, lensOpen = false, busy = false, autoKey, starting = true;
    const makerForm = h("details", {}), details = h("details.details");
    const back = () => go("");
    let wasIncomplete = false, reviewingFault = false;
    const editing = !!location.hash.replace(/^#\/?/, "");
    const inspector = h("input", {maxlength:80, autocomplete:"name", placeholder:"Reviewer name"});
    async function picture(role) {
      const photo = await ctx.eyes.still(role, { wide: 1280 });
      if (!photo.ok) throw Object.assign(new Error("Check the live camera and try again."), { told: true });
      return photo.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
    }
    async function probe(kit) {
      const id = kit.id;
      const {token} = await call("hardware.probe", {id});
      async function sample() {
        if (!root.isConnected || ctx.state.hardware?.id !== id) throw new Error();
        const batch = await ctx.eyes.stills(kit.views, {wide:1280, quality:.93});
        if (!batch.every(p => p.ok) || batch.spread > 500) throw new Error();
        return Object.fromEntries(batch.map(p => [p.camera, {
          at:p.at, jpeg:p.canvas.toDataURL("image/jpeg", .93).split(",")[1]
        }]));
      }
      const first = await sample();
      // The bench reads idle feedback every two seconds.
      await new Promise(resolve => setTimeout(resolve, 2100));
      return call("hardware.probe", {id, token, sets:[first, await sample()]});
    }
    async function checkViews(kit) {
      if (busy) return;
      busy = true;
      last = null;
      update(ctx.state);
      const issues = [];
      try {
        // Fixed views anchor the wrist comparison, regardless of assignment order.
        const order = kit.wristRecovery ? [...kit.views.filter(k => !isWrist(k)), ...kit.views.filter(isWrist)] : kit.views;
        for (const role of order) {
          if (!root.isConnected || kit.id !== ctx.state.hardware?.id) return;
          feedback.textContent = "Checking " + labels[role].toLowerCase() + "…";
          try {
            const save = !kit.saved.includes(role);
            const first = save || (kit.wristRecovery && isWrist(role)) ? await picture(role) : undefined;
            const jpeg = await picture(role);
            const result = await call("hardware.align", { id: kit.id, method: kit.alignment, role, save, first, jpeg });
            if (!result.matched) issues.push(labels[role] + " does not match its approved view.");
          } catch (error) {
            if (isWrist(role)
                && error.told && error.message.startsWith("Cannot match enough detail")) {
              issues.push(labels[role] + " · Too little matching detail. Lighting, background and wrist angle can all affect this view.");
            } else {
              issues.push(labels[role] + " · " + (error.told ? error.message : "Could not check this view."));
            }
          }
        }
        if (!issues.length && kit.movement === "diagnostic" &&
            ["start","position","verified","enabled"].includes(kit.bench?.stage)) {
          feedback.textContent = "Comparing two live readings with the cameras…";
          try { await probe(kit); }
          catch (error) { issues.push(error.told ? error.message : "Could not sample the three views together."); }
        }
      } finally {
        busy = false;
        last = null;
        const latest = (await ctx.refresh()).hardware;
        feedback.textContent = issues.join(" ") || (latest && kit.views.every(k => latest.aligned.includes(k))
          ? (Object.keys(latest.corrections || {}).length ? "Wrist framing recalibrated for this position. Approved views are unchanged."
            : (kit.views.length === 1 ? "Camera view matched." : "All " + kit.views.length + " camera views matched.")) : "Check the cameras and try again.");
      }
    }
    const lens = h("details", {ontoggle: () => { lensOpen = lens.open; }});
    const list = h("details", {});
    function update(state) {
      const kit = state.hardware;
      if (!kit) { put(words, headline("No setup assigned"), button("Back to Station", () => go(""))); return; }
      // A previous tab's latest status may still be current while this
      // window waits for permission or a first frame. Check both.
      const robotTiming = !!state.timing;
      const absent = kit.views.filter(k => kit.missing.includes(k) || !ctx.eyes.ready(k));
      const missing = absent.length > 0, opening = starting && missing;
      const complete = kit.verified && !kit.missing.length && kit.views.every(k => kit.aligned.includes(k)) &&
        (!kit.workcell || ["matched","commissioning"].includes(kit.cell?.state));
      if (kit.autoCalibration?.state === "held") reviewingFault = true;
      if (!complete) wasIncomplete = true;
      // A technician rechecking a fault needs the result here.
      if (editing && !reviewingFault && wasIncomplete && complete && !missing && !opening && state.fullshift.managed &&
          !kit.active && !state.fullshift.monitoring && !words.querySelector("input:focus,textarea:focus")) {
        wasIncomplete = false;
        // Return only after a correction. Viewing a healthy setup stays put.
        return back();
      }
      const key = JSON.stringify([kit, absent, opening, robotTiming]);
      if (last === key) return;
      last = key;
      const { id, arm, verified, active } = kit;
      const grid = kit.alignment === "grid";
      const saving = kit.views.some(k => !kit.saved.includes(k));
      const wrist = kit.views.some(isWrist);
      // One comparison per change, on every approved setup. A failed
      // comparison cannot rewrite a reference or turn into an endless retry.
      if (kit.unattended || active || saving || missing) autoKey = undefined;
      else if (!busy && !kit.moved.length && kit.views.some(k => !kit.aligned.includes(k))) {
        const stage = kit.bench?.stage;
        const ready = !kit.wristRecovery || (kit.driver === "nexarm"
          ? ["manufacturer","start","position","verified","enabled"].includes(stage) : arm === "online");
        const token = JSON.stringify([id, kit.cycle, kit.views, kit.viewRevision, stage]);
        if (ready && autoKey !== token) {
          autoKey = token;
          queueMicrotask(() => {
            if (root.isConnected && ctx.state.hardware?.id === id && autoKey === token && !busy)
              checkViews(kit).catch(() => { feedback.textContent = "Check the connection and retry."; });
          });
        }
      }
      const align = async role => {
        if (busy) return;
        busy = true;
        try {
          feedback.textContent = "Checking " + labels[role].toLowerCase() + "…";
          const read = async save => call("hardware.align", { id, role, jpeg: await picture(role), method: "grid", save });
          if (!kit.saved.includes(role)) await read(true);
          const result = await read(false);
          feedback.textContent = labels[role] + (result.matched ? " matches." : " moved. Check its position and the grid.");
        } catch (error) { feedback.textContent = error.told ? error.message : "Could not check this image."; }
        finally { busy = false; last = null; await ctx.refresh(); }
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
          !absent.includes(role) && quiet("Capture", () => calibrate(role, "capture")),
          kit.samples[role] >= 10 && quiet("Calculate", () => calibrate(role, "finish")),
          !!kit.samples[role] && quiet("Restart", () => calibrate(role, "reset")))));
      lens.open = lensOpen;
      put(info, kit.views.map(role => {
        const missing = absent.includes(role), matched = kit.aligned.includes(role), saved = kit.saved.includes(role);
        const adjusted = matched && kit.corrections?.[role];
        const status = missing ? "No picture" : adjusted ? "Recalibrated" : matched ? "Aligned" : !saved ? "No reference" :
          kit.moved.includes(role) ? "Check position" : "Ready to compare";
        const actual = state.cameras.find(c => c.role === role)?.label;
        const expected = kit.models?.[role];
        return h("div.line", {}, h("div", {}, h("strong", {}, labels[role]),
          expected && h("div.small", {}, "Expected " + expected),
          actual && !missing && h("div.small", {}, "Connected " + actual),
          adjusted && h("div.small", {}, "Image correction · " + [
            adjusted.x && (Math.abs(adjusted.x) + " px " + (adjusted.x > 0 ? "right" : "left")),
            adjusted.y && (Math.abs(adjusted.y) + " px " + (adjusted.y > 0 ? "down" : "up")),
            adjusted.overlap + "% overlap"
          ].filter(Boolean).join(" · "))), h("span.small", {}, status),
          grid && !kit.unattended && !active && !missing && quiet(!saved ? "Save approved view" : "Check view", () => align(role)));
      }));
      if (kit.packing?.length) {
        const supply = {bring: "Bring", site: "On site", confirm: "Confirm before visit"};
        put(list, h("summary", {}, "Computer, software and accessories"),
          ...kit.packing.map(row => h("p.small", {}, h("strong", {}, supply[row.supply] + " · " + row.group),
            " · " + row.qty + " × " + row.name)));
      }
      const aligned = kit.views.every(role => kit.aligned.includes(role));
      const blocked = ["fault", "sim"].includes(arm) || kit.bench?.stopped && !verified;
      if (kit.managedSetup) {
        const mismatch = ["fault","mismatch","simulation"].includes(kit.cell?.state) ||
          blocked || (kit.moved.length && !busy);
        const progress = missing ? "Connecting cameras" : saving ? "Waiting for the approved camera references"
          : !aligned ? "Matching the work area" : !verified ? "Reading the robot"
          : "Checking the installed program";
        put(words, h("p.setup-name", {}, kit.name), headline(mismatch ? "Setup on hold" : progress),
          h("p", {}, mismatch
            ? "Robot control is blocked. Station reports the mismatch to Fullshift on check-in. Check the local controller."
            : "Keep Station open. The unpaid test becomes available when the equipment matches."),
          h("p.small", {}, (verified ? "Robot verified" : "Waiting for controller") + " · " +
            kit.aligned.length + " of " + kit.views.length + " camera views match"),
          feedback, missing && !opening && quiet("Choose cameras", () => go("cameras")),
          !active && !missing && !saving && kit.moved.length && !busy && button("Check again", () => checkViews(kit)),
          editing && button("Back to Station", back), kit.packing?.length ? list : null);
        return;
      }
      const heading = kit.autoCalibration?.state === "held" ? "Calibration on hold." :
        kit.autoCalibration?.state === "checking" ? "Checking calibration." :
        blocked ? "Check the robot." : opening ? "Opening cameras." : missing ? "Check the cameras." :
        saving ? (grid ? "Line up the grid." : "Confirm the views.") :
        !aligned ? (kit.moved.length && !busy ? "Check camera position." : "Checking views.") :
        !verified ? "Check the robot." :
        kit.workcell && kit.cell?.state !== "matched" ? (kit.cell?.state === "trial" ? "Check the trial." : "Check the job settings.") :
        "Checks complete.";
      const matched = kit.views.length === 1 ? "Camera view matched." : kit.aligned.length + " of " + kit.views.length + " views matched";
      const simple = saving && !grid && !missing && kit.views.every(role => {
        const expected = kit.models?.[role]?.replace(/\s*\([0-9a-f]{4}:[0-9a-f]{4}\)$/i, "");
        return expected && expected.trim().toLowerCase() === state.cameras.find(c => c.role === role)?.label?.trim().toLowerCase();
      });
      const armInfo = [robotCheck(kit),
        kit.calibration === "manufacturer" ? hiwonderGuide(kit, makerForm) :
          kit.driver === "nexarm" ? armProgress(kit) : null,
        evidence(kit)];
      const robot = h("section.check-group", {},
        h("h2", {}, verified ? (kit.armCount === 2 ? "Both arms passed." : "Robot check passed.") :
          kit.unattended ? "Controller" : "Check the arm"),
        !verified && kit.unattended && h("p.small", {}, sources[kit.driver] + " · " + messages[arm]),
        !verified && armInfo);
      const choose = !active && quiet("Choose cameras", () => go("cameras"));
      const cameras = h("section.check-group", {},
        h("h2", {}, aligned && !missing ? matched : "Work cameras"),
        !kit.unattended && !active && grid && !aligned && h("p.small", {}, "Print ", h("a", {href:"/target.svg", target:"_blank", rel:"noopener"}, "this grid"),
          ". Fix it in the marked position for each view. Save each approved view once. Station checks a second picture automatically."),
        !kit.unattended && !active && !grid && saving && !missing && h("p.small", {}, "Compare the pictures with the installation plan. Station will check them again before each shift.",
          wrist && " Keep the wrist in its reference pose."),
        !kit.unattended && !active && !grid && !saving && !aligned && !missing && !busy && h("p.small", {}, kit.moved.length ?
          "Restore the original position and lighting, then check again." :
          kit.wristRecovery && arm !== "online" ? "Waiting for the controller to check wrist framing." : "Comparing with the saved views…"),
        !opening && (!aligned || missing) && !simple && info,
        !kit.unattended && !active && !grid && !missing && !aligned && button(saving ? "Save and check views" : "Check all views", () => checkViews(kit), { disabled: busy }),
        feedback, missing && !opening && choose);
      put(details, h("summary", {}, "Setup details"),
        h("div.stack.tight", {},
          h("p.small", {}, id + " · " + sources[kit.driver] + " · " + messages[arm]),
          verified && armInfo,
          h("p.small", {}, robotTiming ? "Job timing · Robot signals. Cameras take over if the signal stops." :
            "Job timing · Camera movement. Station switches automatically when a job signal arrives."),
          ((aligned && !missing) || simple) && info, !kit.unattended && !active && aligned && !missing && !grid && quiet("Check all views", () => checkViews(kit)),
          !missing && choose, !kit.unattended && !active && grid && lens,
          kit.wristRecovery && h("p.small", {}, "Wrist corrections affect image comparison only. The approved views stay unchanged.")));
      const review = kit.workcell && !active && verified && aligned && !missing && kit.cell?.state !== "matched";
      const work = trial(kit, inspector, !missing);
      const input = document.activeElement;
      const typing = words.contains(input) && input.matches("input, textarea");
      put(words, h("p.setup-name", {}, kit.name), headline(heading),
        calibration(kit),
        kit.localOS && kit.localOS !== kit.computerOS ? h("p.trouble", { role:"alert" }, "This setup calls for " + kit.computerOS + ". Station is running on " + kit.localOS + ".") : null,
        review && work,
        blocked || (!verified && aligned) ? [robot, cameras] : [cameras, robot],
        !review && work,
        active && h("p.small", {}, "End monitoring to change this setup."),
        editing && button("Back to Station", back),
        details, kit.packing?.length ? list : null);
      if (typing && input.isConnected) input.focus({preventScroll:true});
    }
    const changed = () => { if (root.isConnected) update(ctx.state); };
    const off = ctx.eyes.on("change", changed);
    view.started.then(() => { starting = false; changed(); });
    update(ctx.state);
    return { update, leave() { off(); view.leave(); } };
  },
});
