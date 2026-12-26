import { h, put, headline, button, quiet, choices, photo } from "../ui.js";
import { screen, call, go } from "../page.js";
import { nameOf } from "../views.js";

const PLACES = [["above", "From above"], ["side", "From the side"], ["robot", "On the robot"], ["out", "Leave out"]];

/** Which camera sees what. The first thing a new station asks, and all it asks about cameras. */
screen("cameras", {
  title: "Cameras",
  show(root, ctx) {
    const { eyes } = ctx, chosen = {}, problems = {}; let list = [], gone = false, was = false;
    const required = ctx.state.hardware?.views;
    const places = required ? [...required.map(k => [k, k === "main" ? "Station webcam" : nameOf(k)]), ["out", "Leave out"]] : PLACES;
    const expected = role => ctx.state.hardware?.models?.[role];
    const description = required?.map(k => (k === "main" ? "Station webcam" : nameOf(k)) + (expected(k) ? " · " + expected(k) : "")).join(" / ");
    const saved = Object.fromEntries((ctx.state.cameras || []).map(({ role }) => [role, ctx.state.station.parts["camera:" + role]]));

    /** A camera that opens when the person has gone on already goes off again. Not when they are back on this screen. */
    const mine = async work => { try { return await work; } finally { if (gone && !document.querySelector(".screen.cameras")) drop(); } };
    const drop = () => { for (const key of eyes.keys()) if (!eyes.get(key).role) eyes.close(key); };

    /** The first page of an empty station: three pictures say what a station is better than a paragraph would. */
    const first = () => put(root, h("div.stage.words-first", {}, h("div.words", {}, headline("Set up your work cell."), h("p.lead", {}, "Station watches each job through your cameras. Fullshift looks at the photos and says which jobs are finished."), button("Choose the cameras", start)),
      h("div.pictures", {}, h("div.views", {}, photo("/pictures/example-side.jpg", "From the side", { alt: "An example: a small robot arm putting a blue cube on a tower, seen from the side" }),
        photo("/pictures/example-above.jpg", "From above", { alt: "The same table seen from above" }), photo("/pictures/example-robot.jpg", "On the robot", { alt: "The same moment seen by a camera on the robot" })),
        h("p.small", {}, required ? "Example images. Your assigned views: " + description : "An example, drawn by a computer. One camera is enough to start."))));

    const start = async () => {
      put(root, h("div.words", {}, headline("Choose Allow."), h("p.lead", {}, "Your browser asks whether this page may use the cameras. Station takes photos whenever something moves in the picture, also when somebody walks by, and sends them to Fullshift.")));
      try { list = await mine(required ? eyes.list() : eyes.ask());
        if (required) {
          list = list.filter(one => !one.personal && !one.nameless);
          if (!list.length) return failed({code: "none", message: "Connect the dedicated work cameras and allow camera access for this page in your browser’s site settings. Personal cameras stay off."});
        } } catch (error) { return gone || failed(error); }
      for (const one of list) for (const [role, part] of Object.entries(saved)) if (part.source.device === one.id && (!required || required.includes(role))) chosen[one.id] = role;
      const work = list.filter(one => !one.personal || chosen[one.id] || list.every(other => other.personal));
      draw();
      for (const one of work) {
        if (gone) return;
        try { if (!shown(one)) await mine(eyes.open(one.id)); } catch (error) { problems[one.id] = error; }
        draw();
      }
      for (const one of list) if (one.personal && !work.includes(one)) chosen[one.id] = "out";
      draw();
    };

    const failed = error => {
      put(root, h("div.words", {}, headline(error.code === "none" ? "No camera yet." : "The camera did not open."), h("p.lead", {}, error.message), button("Try again", start)));
      root.querySelector("h1").focus({ preventScroll: true });
    };

    /** The name this camera is open under: its role, or its device id while it has none. */
    const shown = one => eyes.keys().find(key => eyes.get(key).device === one.id) || null;
    const pick = (one, role) => {
      for (const other of list) if (other !== one && role !== "out" && chosen[other.id] === role) delete chosen[other.id];
      chosen[one.id] = role;
      // One camera and one place left: that is where it is.
      const open = list.filter(other => shown(other) && !chosen[other.id]), left = places.slice(0, -1).map(([key]) => key).filter(key => !Object.values(chosen).includes(key));
      if (open.length === 1 && left.length === 1) chosen[open[0].id] = left[0];
      draw();
    };

    const tiles = new Map();
    const tile = one => {
      const key = JSON.stringify([shown(one), problems[one.id] && problems[one.id].message, chosen[one.id]]), old = tiles.get(one.id);
      if (old && old.key === key) return old.el;
      const video = old && old.video && old.from === shown(one) ? old.video : shown(one) ? eyes.video(shown(one)) : null;
      const working = list.filter(other => !other.personal || shown(other)).length;
      const el = h("div.tile", {},
        video ? h("figure.photo", {}, video) : h("div.photo", {}, h("div.waits", {}, problems[one.id] ? h("strong", {}, one.label) : "Opening", problems[one.id] && h("span", {}, problems[one.id].message))),
        required && video && h("p.small", {}, one.label + (expected(chosen[one.id]) ? " · Expected " + expected(chosen[one.id]) : "")),
        problems[one.id] ? h("div.line", {}, quiet("Try this one again", async () => { delete problems[one.id]; try { await mine(eyes.open(one.id)); } catch (error) { problems[one.id] = error; } draw(); }), quiet("Leave it out", () => { delete problems[one.id]; pick(one, "out"); }))
          : video && working > 1 ? choices(places, chosen[one.id], role => pick(one, role), "What does this camera see?") : null);
      tiles.set(one.id, { key, el, video, from: shown(one) });
      return el;
    };

    const draw = () => {
      if (gone) return;
      const on = list.filter(shown), named = on.filter(one => chosen[one.id] && chosen[one.id] !== "out"), left = on.filter(one => !chosen[one.id]), single = on.length === 1;
      const busy = list.some(one => !one.personal && chosen[one.id] !== "out" && !shown(one) && !problems[one.id]);
      const done = async () => {
        const cameras = (single ? on.filter(one => chosen[one.id] !== "out") : named).map(one => ({ role: chosen[one.id] || (required?.length === 1 ? required[0] : "main"), label: one.label, device: one.id, from: shown(one) }));
        if (required && cameras.map(c => c.role).sort().join() !== [...required].sort().join())
          return failed({ message: "Choose the assigned views: " + description + "." });
        eyes.name(cameras.map(one => [one.from, one.role]));                  // first, because the page goes on as soon as the program knows them
        try { if (!ctx.state.station) await call("station.make"); await call("camera.use", { cameras: cameras.map(({ from, ...rest }) => rest) }); }
        catch (error) { eyes.name(cameras.map(one => [one.role, one.from])); throw error; }
        for (const one of on) if (!cameras.some(camera => camera.device === one.id)) eyes.close(shown(one));
        for (const { role } of cameras) if (eyes.has(role)) await call("camera.state", { role, state: eyes.get(role).state });
        await ctx.refresh(); go(required ? "hardware" : "");                                          // the next screen turns on what the page's state names. The one of before still has the camera that was just left out
      };
      const text = single ? ["Is this your work cell?", "Move the camera until the whole job is in the picture."]
        : ["Which camera is which?", busy ? "Opening them one by one." : left.length ? "Choose under each picture." : `${named.length === 1 ? "One camera" : named.length + " cameras"} will watch the work.`];
      const ready = (single ? !busy : named.length > 0 && !left.length && !busy) &&
        (!required || (single ? required.length === 1 && chosen[on[0].id] !== "out" : required.every(k => named.some(one => chosen[one.id] === k))));
      let head = root.querySelector(".ask-head"), grid = root.querySelector(".tiles");
      if (!head) { put(root, h("div.stack.loose", {}, h("div.words.ask-head.wide"), h("div.tiles"), h("div.stack.tight.resting"))); head = root.querySelector(".ask-head"); grid = root.querySelector(".tiles"); }
      const rest = root.querySelector(".resting");
      const focus = document.activeElement && document.activeElement.textContent, inside = grid.contains(document.activeElement);
      put(head, headline(text[0]), h("p.lead", {}, text[1]), required && h("p.small", {}, "Assigned views: " + description), button(single ? "Yes, this is it" : "Use these", done, { disabled: !ready }));
      // The computer's own camera, a phone or a camera program is never opened by itself, and takes one line, not a picture.
      const resting = list.filter(one => !shown(one) && !problems[one.id] && (one.personal || chosen[one.id] === "out"));
      const order = list.filter(one => !resting.includes(one)).sort((a, b) => !!shown(b) - !!shown(a));
      const fresh = order.map(tile); if (fresh.length !== grid.children.length || fresh.some((el, i) => grid.children[i] !== el)) put(grid, fresh);
      const note = JSON.stringify(resting.map(one => one.id));
      if (rest.dataset.key !== note) { rest.dataset.key = note; put(rest, resting.map(one => h("div.line", {}, h("span.muted", {}, one.personal ? `${one.label} stays off.` : `${one.label} is left out.`),
        quiet("Use it", async () => { delete chosen[one.id]; try { await mine(eyes.open(one.id)); } catch (error) { problems[one.id] = error; } draw(); })))); }
      if (inside && ready && !was) head.querySelector(".button").focus({ preventScroll: true });          // the last one is named: Enter goes on
      else if (inside) { const again = [...grid.querySelectorAll("button")].find(el => el.textContent === focus); if (again && document.activeElement !== again) again.focus({ preventScroll: true }); }
      was = ready;
    };

    const off = eyes.on("change", () => { if (list.length) draw(); });
    if (Object.keys(saved).length) start(); else first();
    return { leave() { gone = true; off(); drop(); } };
  },
});
