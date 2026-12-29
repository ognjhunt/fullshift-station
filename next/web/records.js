/* Local corrections and optional exports. These forms cannot supply an office verdict or a robot command. */
import { ask, button, field, h, rows, say } from "./ui.js";
import { call, downloadRecords } from "./page.js";

const localTime = ms => {
  if (!ms) return "";
  const date = new Date(ms);
  return new Date(ms - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};
const numeric = (label, value, step = "any") => field(label, {
  type: "number", min: 0, step, placeholder: "Unknown", value: value ?? "",
});
const dollars = micro => micro == null ? null : micro / 1e6;

export function pick(label, options, selected) {
  const el = field(label, {}, "select");
  el.input.append(...options.map(([value, name]) => h("option", {value}, name)));
  el.input.value = selected;
  return el;
}

export async function editShift(report, row, saved) {
  const suggested = row?.source === "monitor";
  const start = field("Scheduled start", {type:"datetime-local", value:localTime(row?.start), required:true});
  const end = field("Scheduled end", {type:"datetime-local", value:localTime(row?.end), required:true});
  const kind = pick("Shift type", [["production","Production"],["test","Test"]], row?.kind || "production");
  kind.input.disabled = suggested && row.kind === "test";
  const numbers = {
    interventions: numeric("Times someone helped", row?.reported?.interventions, 1),
    assistanceMinutes: numeric("Minutes of help", row?.reported?.assistanceMinutes),
    downtimeMinutes: numeric("Robot downtime in minutes", row?.reported?.downtimeMinutes),
    rework: numeric("Units reworked", row?.reported?.rework, 1),
  };
  for (const [key, el] of Object.entries(numbers)) {
    if (row?.logged?.[key] != null) el.input.placeholder = Number(row.logged[key].toFixed(2)) + " from log";
  }
  const cost = numeric("Other operating costs in USD", dollars(row?.otherMicroUsd));
  const override = row?.inferenceSource === "operator";
  const inference = numeric("AI costs in USD", override ? dollars(row.inferenceMicroUsd) : null);
  if (row?.meteredMicroUsd != null) inference.input.placeholder = "$" + dollars(row.meteredMicroUsd) + " from meter";
  const sources = [["","Choose if known"], ["actual","Actual"], ["estimated","Estimated"]];
  const basis = pick("Other cost source", sources, row?.otherBasis || "");
  const aiBasis = pick("AI cost source", sources, override ? row.inferenceBasis : "");
  const incident = field("Failures, help or rework", {value: row?.incident || "", maxlength:400});
  const maintenance = field("Maintenance performed", {value: row?.maintenance || "", maxlength:400});
  const form = h("form.record-form.stack", {onsubmit: event => event.preventDefault()},
    h("p.small", {}, suggested ? "These are monitoring times. Adjust them to the site’s scheduled hours, including late starts and stops."
      : "Use the full scheduled time, including stops. This entry only changes the local report."),
    h("div.record-inputs", {}, start, end, kind),
    h("h3", {}, "Help and downtime"),
    h("p.small", {}, "Enter whole-shift totals to replace the activity log. Leave blank to use logged amounts."),
    h("div.record-inputs", {}, Object.values(numbers)),
    h("h3", {}, "Operating costs"),
    h("p.small", {}, "Exclude AI from other costs. An AI total replaces the meter for this shift. Enter 0 only for a known zero."),
    h("div.record-inputs", {}, cost, basis, inference, aiBasis),
    h("h3", {}, "Notes for the customer"),
    h("p.small", {}, "These notes appear in exports. Leave out names, passwords and private details."), incident, maintenance);
  const result = await ask({title: suggested ? "Check scheduled hours" : row ? "Edit shift details" : "Record a shift", body: done => [
    form, h("div.line", {}, button("Save shift", async () => {
      if (!form.reportValidity()) return;
      const amount = el => el.input.value || null;
      const stamp = (el, old) => localTime(old) === el.input.value && old ? old : new Date(el.input.value).getTime();
      done(await call("records.shift", {
        scope:report.scope, id:row?.id, revision:row?.revision, kind:kind.input.value,
        start:stamp(start, row?.start), end:stamp(end, row?.end),
        ...Object.fromEntries(Object.entries(numbers).map(([k, el]) => [k, amount(el) == null ? null : el.input.valueAsNumber])),
        otherUsd:amount(cost), otherBasis:basis.input.value, inferenceUsd:amount(inference), inferenceBasis:aiBasis.input.value,
        incident:incident.input.value, maintenance:maintenance.input.value,
      }));
    }), button("Cancel", () => done(null), {kind:"plain"}),
    row?.id && button("Void shift", async () => {
      const removed = await ask({title:"Void this schedule entry?",
        body:"Use this for a mistaken entry. Keep missed shifts in the record. Attempts, activity and previous entries stay in the export.",
        actions:[["Confirm void", () => call("records.voidShift", {scope:report.scope, id:row.id, revision:row.revision})]]});
      if (removed) done(removed);
    }, {kind:"plain less"}))], close:null});
  if (result?.void) {
    await saved(row.kind);
    say("Shift removed from totals. The correction is in the export.");
  }
  if (result?.id) {
    await saved(result.id);
    say("Shift saved on this station.");
  }
}

export async function selectVersion(report, key, refresh) {
  const {deployments, scope} = report;
  const target = deployments.versions[key], rollback = key === deployments.previous;
  const by = field("Your name", {maxlength:80});
  const result = await ask({title:rollback ? "Return to the previous version?" : "Select this version?",
    body:[h("p", {}, target.provider + " · " + target.model + " · " + target.version),
      h("p", {}, "This sets the version for the next local controller launch. The measured installation and office permission must still match. No robot will start."), by],
    actions:[[rollback ? "Confirm rollback" : "Confirm selection", () => call("records.select", {
      scope, key, generation:deployments.generation, op:rollback ? "rollback" : "select", by:by.input.value})]]});
  if (result) {
    await refresh();
    say("Selection saved. Check the controller and office before the next shift.");
  }
}

export function access(report, refresh, selected) {
  const {rights, scope, deployments} = report;
  const selectedVersion = deployments.versions[deployments.selected];
  const inference = selectedVersion?.approved ? selectedVersion.provider + " · " + selectedVersion.version : "No active approval";
  const allowed = state => state ? "Allowed" : "Off";
  const permissions = [["training","Training use"], ["aggregate","Aggregate analysis"], ["recordings","Photo export"]]
    .filter(([key]) => rights[key]);
  const days = numeric("Days to keep new photos", rights.days, 1);
  days.input.min = 1;
  days.input.max = rights.days;
  return h("div.record-columns", {},
    h("section.stack", {}, h("h2", {}, "Your data"),
      h("p", {}, "Download this job’s equipment, requirements, results, costs, notes and version history. The ZIP contains a readable summary, JSON and CSV files."),
      h("div.line", {}, button("Download records", () => downloadRecords({scope, mode:"records"}))),
      rights.recordings && h("p.small", {}, selected ? "Photo downloads cover the selected shift. The records cover the entire job."
        : "Photo downloads include only eligible, unexpired originals from this job."),
      rights.recordings && h("div.line", {},
        button("Include photos", () => downloadRecords({scope, mode:"recordings", shift:selected}), {kind:"plain less"}),
        rights.training && button("Download labeled examples", () => downloadRecords({scope, mode:"training", shift:selected}), {kind:"plain less"})),
      h("h3", {}, "If service ends"),
      h("p.small", {}, "You can keep downloaded files and read local records while you have Station and its data folder. New managed shifts, model calls and office verification depend on active service. Photo expiry still applies.")),
    h("section.stack", {}, h("h2", {}, "Permissions"),
      rows([["Selected provider for inference", inference], ["Photo export", allowed(rights.recordings)], ["Training use", allowed(rights.training)],
        ["Aggregate analysis", allowed(rights.aggregate)], ["Photo retention", rights.days ? rights.days + " days" : "No managed schedule"]]),
      rights.id && h("p.small", {}, "Optional permissions expire " + new Date(rights.until*1000).toLocaleString() + "."),
      h("p.small", {}, "Model inference needs separate commercial and camera sharing approval. Ask the installer to withdraw it. Changing photo exports, training or aggregate use leaves model permissions unchanged."),
      permissions.length > 0 && h("details", {}, h("summary", {}, "Turn off one permission"),
        h("div.stack", {}, ...permissions.map(([use, label]) => button("Turn off " + label.toLowerCase(), async () => {
          const effect = use === "recordings" ? "This also blocks downloads of labeled examples." : "Your other permissions stay the same.";
          if (await ask({title:"Turn off " + label.toLowerCase() + "?", body:effect + " Prior downloads stay with their recipients. A new agreement is required to turn this back on.",
            actions:[["Turn off", () => call("records.restrict", {scope, id:rights.id, use})]]})) await refresh();
        }, {kind:"plain less"})))),
      rights.id && button("Withdraw optional uses", async () => {
        if (await ask({title:"Withdraw optional uses?", body:"This blocks local photo and training exports and marks aggregate use off. It leaves prior downloads and the office’s work verification unchanged.",
          actions:[["Withdraw", () => call("records.restrict", {scope, id:rights.id})]]})) await refresh();
      }, {kind:"plain less"}),
      rights.days > 1 && h("details", {}, h("summary", {}, "Shorten photo retention"), h("div.stack", {}, days,
        h("p.small", {}, "Applies to new photos on this computer only. Photos that expire before upload cannot count."),
        button("Shorten retention", async () => {
          if (!days.input.reportValidity()) return;
          const value = days.input.valueAsNumber;
          if (await ask({title:"Keep new photos for " + value + " days?", body:"Existing photos keep their current expiry. You cannot extend retention here.",
            actions:[["Confirm", () => call("records.retention", {scope, days:value})]]})) await refresh();
        }, {kind:"plain less"})))));
}
