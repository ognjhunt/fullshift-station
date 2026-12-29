/* Inline during a shift so the existing local stop controls stay visible and usable. */
import { ask, button, field, h, put, quiet, say } from "./ui.js";
import { call } from "./page.js";
import { pick } from "./records.js";

const types = {help:"Human help", downtime:"Robot downtime", rework:"Rework", incident:"Incident", maintenance:"Maintenance"};
const local = ms => new Date(ms - new Date(ms).getTimezoneOffset()*60000).toISOString().slice(0,19);
const date = ms => new Date(ms).toLocaleString("en-US", {month:"short",day:"numeric",year:"numeric",hour:"numeric",minute:"2-digit"});

export function logEntry(scope, saved, shift) {
  const box = h("details.record-log", {}, h("summary", {}, "Log help, downtime or maintenance"));
  const inner = h("div.stack.tight");
  box.append(inner);
  box.addEventListener("toggle", () => {
    if (!box.open) return;
    const identity = crypto.randomUUID().replaceAll("-", "");
    const kind = pick("Activity type", Object.entries(types), "help");
    const at = field("When it ended", {type:"datetime-local", step:"1", required:true,
      value:local(Math.min(Date.now(), (shift?.end || Infinity)-1000))});
    const note = field("Customer note", {maxlength:400, placeholder:"What happened or what changed"});
    const unit = field("Minutes", {type:"number", min:"0.001", step:"any", required:true});
    const draw = () => {
      const key = kind.input.value;
      const timed = ["help","downtime"].includes(key);
      unit.hidden = !timed && key !== "rework";
      unit.input.disabled = unit.hidden;
      unit.input.step = timed ? "any" : "1";
      unit.input.min = timed ? "0.001" : "1";
      unit.querySelector("span").textContent = timed ? "Minutes" : "Units reworked";
      at.querySelector("span").textContent = timed ? "When it ended" : "When it happened";
      note.input.required = unit.hidden;
    };
    kind.input.addEventListener("change", draw);
    draw();
    const form = h("form.stack.tight.record-form", {onsubmit:e => e.preventDefault()},
      h("div.record-inputs", {}, kind, at, unit, note),
      h("p.small", {}, "One help entry counts as one intervention. Notes go into the customer export. Leave out private details."),
      h("div.line", {}, button("Save activity", async () => {
        if (!form.reportValidity()) return;
        await call("records.event", {scope, id:identity, type:kind.input.value, at:new Date(at.input.value).getTime(),
          amount:unit.hidden ? null : unit.input.valueAsNumber, note:note.input.value});
        box.open = false;
        if (saved) await saved();
        say("Saved in Records under Activity.");
      }, {kind:"less"}), quiet("Cancel", () => {box.open=false;})));
    put(inner, form);
  });
  return box;
}

export function activity(report, refresh, chosen, select) {
  const events = report.activity.filter(e => !e.void && (!chosen || e.shifts.includes(chosen.id)));
  const entries = h("ol.record-events");
  let offset = 0;
  const next = button("Show more", () => add(), {kind:"plain less"});
  function add() {
    for (const item of events.slice(offset, offset+40)) {
      const amount = item.type === "rework" ? item.amount + " units" : item.amount != null ? item.amount + " min" : "";
      const when = date(item.end) + (item.shifts.length ? "" : " · Outside recorded shifts");
      entries.append(h("li", {}, h("div.stack.tight", {}, h("strong", {}, [types[item.type], amount].filter(Boolean).join(" · ")),
        h("span.small", {}, when), item.note && h("p", {}, item.note)),
        quiet("Void", async () => {
          if (await ask({title:"Void this entry?", body:"This removes the activity from totals and keeps a correction in the export. You can log a replacement.",
            actions:[["Void entry", () => call("records.void", {scope:report.scope, id:item.id, revision:item.revision})]]})) await refresh();
        })));
    }
    offset += 40;
    next.hidden = offset >= events.length;
  }
  add();
  return [h("div.line", {}, h("h2", {}, chosen ? "Shift activity" : "Activity for this job"),
      chosen && quiet("Show entire job", () => select("production"))),
    logEntry(report.scope, refresh, chosen),
    h("p.small", {}, "Overlapping robot stops count once. Help is measured in person-minutes. Whole-shift totals entered in Performance take precedence."),
    events.length ? entries : h("p", {}, "No activity recorded yet."), next];
}
