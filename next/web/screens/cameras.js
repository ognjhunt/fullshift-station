import { h, put, headline, button, quiet, choices, photo } from "../ui.js";
import { screen, call, go } from "../page.js";
import { assignment } from "../assignments.js";
import { nameOf } from "../views.js";

const PLACES = [["above", "From above"], ["side", "From the side"], ["robot", "On the robot"], ["out", "Leave out"]];

/** Which camera sees what. The first thing a new station asks, and all it asks about cameras. */
screen("cameras", {
  title: "Cameras",
  show(root, ctx) {
    const { eyes } = ctx, chosen = {}, problems = {}; let list = [], gone = false, was = false;
    const required = ctx.state.hardware?.views;
    const managed = !!ctx.state.fullshift?.managed;
    const editing = !!location.hash.replace(/^#\/?/, "");
    let discovering = false, waiting = false;
    const places = required ? [...required.map(k => [k, k === "main" ? "Station webcam" : nameOf(k)]), ["out", "Leave out"]] : PLACES;
    const expected = role => ctx.state.hardware?.models?.[role];
    const description = required?.map(k => (k === "main" ? "Station webcam" : nameOf(k)) + (expected(k) ? " · " + expected(k) : "")).join(" / ");
    const saved = Object.fromEntries((ctx.state.cameras || []).map(({ role }) => [role, ctx.state.station.parts["camera:" + role]]));

    /** A camera that opens when the person has gone on already goes off again. Not when they are back on this screen. */
    const mine = async work => { try { return await work; } finally { if (gone && !document.querySelector(".screen.cameras")) drop(); } };
    const drop = () => { for (const key of eyes.keys()) if (!eyes.get(key).role) eyes.close(key); };

    /** The first page of an empty station: three pictures say what a station is better than a paragraph would. */
    const first = () => put(root, h("div.stage.words-first", {}, h("div.words", {}, headline("Set up your work cell."), h("p.lead", {}, "Station watches each job through your cameras. Fullshift looks at the photos and says which jobs are finished."), button("Choose the cameras", () => managed ? discover() : start())),
      h("div.pictures", {}, h("div.views", {}, photo("/pictures/example-side.jpg", "From the side", { alt: "An example: a small robot arm putting a blue cube on a tower, seen from the side" }),
        photo("/pictures/example-above.jpg", "From above", { alt: "The same table seen from above" }), photo("/pictures/example-robot.jpg", "On the robot", { alt: "The same moment seen by a camera on the robot" })),
        h("p.small", {}, required ? "Example images. Your assigned views: " + description : "An example, drawn by a computer. One camera is enough to start."))));

    const discover = async () => {
      if (gone || discovering) return;
      discovering = true;
      waiting = false;
      try {
        const available = await eyes.list();
        if (gone) return;
        const result = required ? assignment(available, ctx.state.hardware, saved) : { devices: [] };
        if (result.devices.length) {
          Object.assign(chosen, result.chosen);
          return await start(result.devices, result.devices.every(d => chosen[d.id]), result.twins);
        }
        const work = available.filter(one => !one.nameless && !one.personal);
        const visible = work.length > 0;
        const known = available.some(one => !one.nameless) || await eyes.allowed() === "granted";
        if (gone) return;
        if (work.length === 1 && required?.length === 1 && !expected(required[0]) && !saved[required[0]]) {
          const [one] = work;
          waiting = true;
          put(root, h("div.words", {}, headline("Use this work camera?"),
            h("p.lead", {}, one.label + " · " + description),
            h("p.small", {}, "Job photos go to Fullshift."),
            button("Use " + one.label, () => { chosen[one.id] = required[0]; return start(work, true); })));
          return;
        }
        // Let the installer select one named work camera without opening
        // every other stream. Identical names still need a visual choice.
        if (required?.length === 1 && work.length > 1 && !saved[required[0]] &&
            !expected(required[0]) && work.every(one => one.id && one.label) &&
            new Set(work.map(one => one.label.trim().toLowerCase())).size === work.length) {
          waiting = true;
          const select = async one => {
            if (!waiting || gone) return;
            waiting = false;
            try {
              const current = (await eyes.list()).find(d => d.id === one.id && d.label === one.label && !d.personal && !d.nameless);
              if (gone) return;
              if (!current) { waiting = true; return discover(); }
              chosen[one.id] = required[0];
              return start([current], true);
            } catch (error) { if (!gone) failed(error); }
          };
          put(root, h("div.words", {}, headline("Choose the work camera."),
            h("p.lead", {}, description + ". Job photos go to Fullshift."),
            work.map(one => button("Use " + one.label, () => select(one))),
            quiet("Choose the cameras", () => start()),
            h("p.small", {}, "Compare live views if the camera names are unfamiliar.")));
          return;
        }
        if (visible && !required) return await start();
        const permissionStep = /Firefox/i.test(navigator.userAgent)
          ? "In Firefox, allow camera access for this page in site permissions."
          : /Safari/i.test(navigator.userAgent) && !/Chrome|Chromium/i.test(navigator.userAgent)
            ? "In Safari, open Settings for This Website and allow Camera."
            : "Open the site controls beside the address and allow Camera.";
        waiting = true;
        put(root, h("div.words", {},
          headline(visible ? "Choose your work cameras." : known ? "Connect the work cameras." : "Allow the work cameras."),
          h("p.lead", {}, visible ? "Check the pictures to match the connected cameras to this setup." :
            known ? "Station will look again when a dedicated camera is connected." : permissionStep + " Station will look again when you return."),
          h("p.small", {}, description), h("p.small", {}, "Only dedicated work cameras can be used. Job photos go to Fullshift."),
          button(visible ? "Choose the cameras" : "Check again", () => visible ? start() : discover())));
      } catch (error) { if (!gone) failed(error); }
      finally { discovering = false; }
    };

    async function availableCameras() {
      if (managed) return eyes.list();
      // When the browser already shows work camera names, open just the
      // selected devices. Its default choice can be a personal camera.
      const visible = await eyes.list().catch(() => []);
      if (gone || (visible.some(one => !one.personal) && visible.every(one => !one.nameless))) return visible;
      return eyes.ask();
    }

    const start = async (known, automatic = false, twins = null) => {
      waiting = false;
      for (const id of Object.keys(problems)) delete problems[id];
      put(root, h("div.words", {}, headline(managed ? "Opening work cameras." : "Choose Allow."),
        h("p.lead", {}, managed ? "Keep the work area in view. Job photos go to Fullshift." :
          "Allow camera access when asked. Station sends job photos to Fullshift.")));
      try { list = known || await mine(availableCameras());
        if (gone) return;
        if (managed) {
          list = list.filter(one => !one.personal && !one.nameless);
          if (!list.length) return failed({code: "none", message: "Connect the dedicated work cameras and allow camera access for this page in your browser’s site settings. Personal cameras stay off."});
        } } catch (error) { return gone || failed(error); }
      for (const one of list) for (const [role, part] of Object.entries(saved)) if (part.source.device === one.id && (!required || required.includes(role))) chosen[one.id] = role;
      const work = list.filter(one => !one.personal || chosen[one.id] || list.every(other => other.personal));
      if (!automatic && !twins) draw();
      for (const one of work) {
        if (gone) return;
        try { if (!shown(one)) await mine(eyes.open(one.id)); } catch (error) { problems[one.id] = error; }
        if (!automatic && !twins) draw();
      }
      if (twins && !gone && work.every(one => shown(one) && !problems[one.id])) {
        const pair = work.filter(one => !chosen[one.id]);
        const [first, second] = twins;
        let assigning = false;
        const assign = async one => {
          if (assigning || gone) return;
          if (!work.every(d => shown(d) && eyes.ready(shown(d))))
            return failed({message:"Check that the work cameras are connected and lit, then try again."});
          assigning = true;
          chosen[one.id] = first;
          chosen[pair.find(other => other !== one).id] = second;
          try { await use(work); } catch (error) { if (!gone) failed(error); }
        };
        put(root, h("div.stack.loose", {},
          h("div.words.wide", {}, headline("Which view is " + nameOf(first).toLowerCase() + "?"),
            h("p.lead", {}, "Both cameras have the same name. The other view will be " + nameOf(second).toLowerCase() + ".")),
          h("div.tiles.twin-cameras", {}, pair.map((one, index) =>
            button([eyes.video(shown(one)), h("span", {}, "Use camera " + (index + 1))],
              () => assign(one), {kind:"tile"}))),
          quiet("Choose all views manually", draw)));
        return;
      }
      if (automatic && !gone && work.every(one => shown(one) && !problems[one.id])) {
        try { return await use(work); } catch (error) { return failed(error); }
      }
      for (const one of list) if (one.personal && !work.includes(one)) chosen[one.id] = "out";
      draw();
    };

    const failed = error => {
      put(root, h("div.words", {}, headline(error.code === "none" ? "No camera yet." : "The camera did not open."), h("p.lead", {}, error.message), button("Try again", () => managed && !editing ? discover() : start())));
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
      // Spare cameras never need a separate exclusion click.
      if (managed && required && role !== "out" && required.every(k => Object.values(chosen).includes(k))) {
        for (const spare of list) if (!chosen[spare.id]) chosen[spare.id] = "out";
      }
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

    async function use(devices) {
      const cameras = devices.map(one => ({ role: chosen[one.id] || (required?.length === 1 ? required[0] : "main"),
        label: one.label, device: one.id, from: shown(one) }));
      if (required && cameras.map(c => c.role).sort().join() !== [...required].sort().join())
        return failed({ message: "Choose the assigned views: " + description + "." });
      eyes.name(cameras.map(one => [one.from, one.role]), managed);
      try {
        if (!ctx.state.station) await call("station.make");
        await call("camera.use", { cameras: cameras.map(({ from, ...rest }) => rest) });
      } catch (error) { eyes.name(cameras.map(one => [one.role, one.from])); throw error; }
      for (const one of list) if (shown(one) && !cameras.some(camera => camera.device === one.id)) eyes.close(shown(one));
      for (const { role, device } of cameras) if (eyes.has(role)) await call("camera.state", { role, device, state: eyes.get(role).state });
      await ctx.refresh();
      if (!gone) go("");
    }

    const draw = () => {
      if (gone) return;
      const on = list.filter(shown), named = on.filter(one => chosen[one.id] && chosen[one.id] !== "out"), left = on.filter(one => !chosen[one.id]), single = on.length === 1;
      const busy = list.some(one => !one.personal && chosen[one.id] !== "out" && !shown(one) && !problems[one.id]);
      const done = () => use(single ? on.filter(one => chosen[one.id] !== "out") : named);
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

    const retry = () => { if (waiting && !document.hidden) discover(); };
    const off = eyes.on("change", () => { if (waiting) retry(); else if (list.length && !discovering) draw(); });
    let permission;
    if (managed && navigator.permissions) {
      navigator.permissions.query({ name: "camera" }).then(status => {
        if (gone) return;
        permission = status;
        status.addEventListener?.("change", retry);
        if (status.state === "granted") retry();
      }).catch(() => {}); // Some browsers report access only through devicechange.
    }
    window.addEventListener("focus", retry);
    document.addEventListener("visibilitychange", retry);
    if (managed && required && !editing) discover();
    else if (Object.keys(saved).length || (required && editing)) start();
    else first();
    return { leave() {
      gone = true; off(); eyes.releasePreviews(root); drop();
      permission?.removeEventListener?.("change", retry);
      window.removeEventListener("focus", retry);
      document.removeEventListener("visibilitychange", retry);
    } };
  },
});
