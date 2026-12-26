import { h, put, headline, button, quiet, say } from "../ui.js";
import { screen, call, go } from "../page.js";
import { live } from "../views.js";

const labels = { above: "Overhead", side: "Side", robot: "Wrist", main: "Station webcam" };
const sources = { nexarm: "NexArm bench", anvil: "Anvil Web", i2rt: "I2RT report", vendor: "Manufacturer report" };
const messages = { offline: "No recent signal", check: "Check the manufacturer's software", fault: "Fault reported", sim: "Simulator", online: "Connected" };

screen("hardware", {
  title: "Hardware",
  show(root, ctx) {
    const feedback = h("p.small", {role:"status"});
    const view = live(), words = h("div.words"), info = h("div.stack.tight");
    put(root, h("div.stage", {}, words, view.el));
    let last, lensOpen = false;
    const lens = h("details", {ontoggle: () => { lensOpen = lens.open; }});
    function update(state) {
      const kit = state.hardware;
      if (!kit) { put(words, headline("No setup assigned"), button("Back to Station", () => go(""))); return; }
      const key = JSON.stringify(kit);
      if (last === key) return;
      last = key;
      const { id, arm, verified, active } = kit;
      const align = async role => {
        const photo = await ctx.eyes.still(role, { wide: 1280 });
        if (!photo.ok) return say("Check the camera and try again.");
        const jpeg = photo.canvas.toDataURL("image/jpeg", 0.93).split(",")[1];
        feedback.textContent = "";
        let result;
        try { result = await call("hardware.align", { id, role, jpeg, save: !kit.saved.includes(role) }); }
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
        return h("div.line", {}, h("strong", {}, labels[role]), h("span.small", {}, status),
          !active && !missing && quiet(!saved ? "Save approved view" : "Check view", () => align(role)));
      }));
      put(words, headline(kit.name),
        h("p.small", {}, id + " · " + sources[kit.driver] + " · " + messages[arm]),
        kit.driver === "nexarm" && h("p.small", {}, "Internal test. Check the shoulder fault in the bench before any movement. Station only reads status."),
        kit.driver === "i2rt" || kit.driver === "vendor" ? h("p.small", {}, "Use the robot software to write robot-status.json in this station’s folder.") : null,
        h("h2", {}, "1. Check the arm"),
        verified ? h("p", {}, "Manufacturer checks confirmed.") :
          h("p", {}, "Use the maker’s software to check calibration, the reference pose and any cameras it controls. Only confirm after these checks pass."),
        !active && !verified && button("I checked the arm and its cameras", () => call("hardware.verify", {id, confirmed: true}), {disabled: arm !== "online"}),
        h("h2", {}, "2. Line up the cameras"),
        !active && h("p.small", {}, "Print ", h("a", {href:"/target.svg", target:"_blank", rel:"noopener"}, "this grid"),
          ". Fix it in the same marked spot for each view. Keep the wrist in its reference pose. Save each approved view once, then check it again. Only grid positions are saved."),
        info, feedback, !active && lens, !active && quiet("Choose cameras", () => go("cameras")),
        h("p.small", {}, active ? "End monitoring to change this setup." : "Remove the grid before taking job examples. Recheck before each shift."),
        button("Back to Station", () => go("")));
    }
    update(ctx.state);
    return { update, leave: view.leave };
  },
});
