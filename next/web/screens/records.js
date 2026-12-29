/* Read on demand. Browsing the history must never cause the live camera poll to scan it. */
import { h, put, headline, button, quiet, choices, fact, facts, rows, more, words } from "../ui.js";
import { call, screen, downloadRecords } from "../page.js";
import { access, editShift, pick, selectVersion } from "../records.js";
import { activity } from "../activity.js";
import { compare } from "../benchmarks.js";

const number = (v, digits=2) => v == null ? "—" : v.toLocaleString("en-US", {maximumFractionDigits:digits});
const money = (v, basis) => v == null ? "—" : v.toLocaleString("en-US", {
  style:"currency", currency:"USD", maximumFractionDigits:Math.abs(v) < 0.01 ? 6 : 4,
}) + (basis === "estimated" ? " est." : "");
const cost = (row, key) => money(row[key + "MicroUsd"] == null ? null : row[key + "MicroUsd"]/1e6, key === "total" ? row.costBasis : row[key + "Basis"]);
const date = (ms, full=false) => new Date(ms).toLocaleString("en-US", {
  month:"short", day:"numeric", year:"numeric", hour:"numeric", minute:"2-digit", ...(full ? {second:"2-digit"} : {}),
});
const period = row => date(row.start) + " – " + (new Date(row.start).toDateString() === new Date(row.end).toDateString()
  ? new Date(row.end).toLocaleTimeString("en-US", {hour:"numeric", minute:"2-digit"}) : date(row.end))
  + (row.kind === "test" ? " · Test" : "") + (row.upcoming ? " · Scheduled" : !row.complete ? " · Open" : "");
const label = config => {
  if (!config) return "Unknown version";
  const {intelligence:p, inventory:kit} = config;
  return [kit.name, kit.plan.program, p ? p.model + (p.model !== p.version ? " · " + p.version : "") : null]
    .filter(Boolean).join(" · ") || "Camera monitoring";
};
const section = (title, ...items) => h("section.stack.tight", {}, h("h2", {}, title), items);
const small = text => h("p.small", {}, text);
const format = value => value == null ? "—" : String(value);

function table(headings, entries) {
  const action = !headings.at(-1);
  return h("div.scroll", {tabindex:0}, h("table.record-table", {role:"table"},
    h("thead", {role:"rowgroup"}, h("tr", {role:"row"}, headings.map(name =>
      h("th", {scope:"col", role:"columnheader", "aria-label":name || "Action"}, name)))),
    h("tbody", {role:"rowgroup"}, entries.map(items => h("tr", {role:"row", class:action ? "has-action" : ""},
      items.map((value,i) => h("td", {role:"cell"},
        i > 0 && headings[i] !== "" && h("span.record-cell-title", {"aria-hidden":"true"}, headings[i]),
        h("span", {}, value))))))));
}

async function downloadShift(scope, shift) {
  const {receipt} = await call("records.shiftReceipt", {scope, shift});
  const url = URL.createObjectURL(new Blob([JSON.stringify(receipt)], {type:"application/json"}));
  const link = document.createElement("a");
  link.download = "Fullshift-shift-" + shift + ".json";
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

function performance(report, row, chosen, select, edit, filter) {
  const history = chosen ? [] : report.shifts.filter(s => s.kind === filter);
  const empty = !chosen && !row.shifts;
  const sessions = report.monitoring.filter(s => !s.shift && s.kind === filter);
  return [
    !empty && h("div.record-stats", {},
      fact("Accepted units", number(row.accepted)), fact("Per scheduled hour", number(row.acceptedPerHour)),
      fact("Cost per accepted unit", money(row.costPerAcceptedUsd, row.costBasis)),
      fact("Scheduled hours", number(row.scheduledHours))),
    !empty && h("div.record-columns", {},
      section("Work", rows([["Failed attempts", row.failed], ["Awaiting verification", row.unresolved],
        ["Interrupted", row.interrupted], ["Not a job", row.excluded], ["Units reworked", number(row.rework)],
        ["Assisted finishes", row.assisted]])),
      section("Time and costs", rows([["Human help", row.assistanceMinutes == null ? "—" : number(row.assistanceMinutes) + " min"],
        ["Interventions", number(row.interventions)],
        ["Active station time", row.activeMs == null ? "—" : number(row.activeMs/3600000, 4) + " h"],
        ["Robot downtime", row.downtimeMinutes == null ? "—" : number(row.downtimeMinutes) + " min"],
        ["Robot inference", cost(row, "inference")], ["Other operating costs", cost(row, "other")]]))),
    !empty && small("Only independently verified work counts. The rate includes scheduled downtime. A dash means a value is missing or a rate cannot be calculated."),
    row.assisted > 0 && small("The office flagged help on these finishes. They stay separate from accepted units. Log the actual time people spent helping."),
    !empty && more("How costs were calculated", rows([
      ["Metered requests", number(row.calls)], ["Request errors", number(row.errors)], ["Pending requests", number(row.pendingCalls)],
      ["AI cost per hour", money(row.inferencePerHourUsd, row.inferenceBasis)], ["Total operating costs", cost(row, "total")]]),
      small("Cost per accepted unit includes robot inference and all other reported operating costs, including the cost of failed work. A shift total entered by a person replaces the inference meter.")),
    chosen && h("div.stack.tight", {}, h("h3", {}, chosen.mixed ? "Several configurations" : label(report.configurations[chosen.configuration])),
      small("Scheduled hours supplied by an operator"),
      chosen.kind === "production" && chosen.complete && !report.example && [
        small("Station job · " + report.stationJob),
        chosen.configuration && small("Configuration · " + chosen.configuration),
        chosen.meterIssue ? small(chosen.meterIssue) :
          button("Download shift receipt", () => downloadShift(report.scope, chosen.id), {kind:"plain less"}),
        small("Both arms count once. Waiting, downtime, interrupted attempts and excluded work are removed. Fullshift checks this record with the site before billing."),
      ],
      chosen.incident && h("p", {}, "Failures and help · " + chosen.incident),
      chosen.maintenance && h("p", {}, "Maintenance · " + chosen.maintenance)),
    empty && h("div.receipt.words", {}, h("h2", {}, report.shifts.length ? "No completed shifts in this group" : "No hours recorded yet"),
      h("p", {}, report.shifts.length ? "Choose another shift above to see its results." :
        "Record the site’s scheduled hours, including missed shifts. Monitoring times are shown separately.")),
    !chosen && sessions.length > 0 && section("Monitoring without scheduled hours",
      small("The office records a start and a time limit. Check these against the actual schedule before counting hours."),
      table(["Monitoring began", "Time limit", "Type", ""],
        sessions.map(s => [date(s.start), date(s.until), s.kind,
          quiet("Check hours", () => edit({source:"monitor", start:s.start, end:s.until, kind:s.kind}))]))),
    !chosen && history.length > 0 && section("Shift history",
      table(["Scheduled time", "Accepted", "Per hour", "Cost per unit", "Help (min)", ""],
        history.map(s => [quiet(period(s), () => select(s.id)), number(s.accepted), number(s.acceptedPerHour),
          money(s.costPerAcceptedUsd, s.costBasis), number(s.assistanceMinutes), quiet("Edit", () => edit(s))]))),
    !chosen && (report.unassigned || report.unassignedCalls) ? small(
      number(report.unassigned) + " attempts and " + number(report.unassignedCalls) + " AI requests fall outside recorded hours. They are excluded from the shift totals.") : null,
  ];
}

function attempts(report, page) {
  const answers = {accepted:"Accepted", assisted:"Assisted finish", failed:"Failed", unresolved:"Unresolved", interrupted:"Interrupted", excluded:"Not a job"};
  return [section("Attempt history",
    small("The latest office decision applies, including later corrections. Controller messages only supply timing."),
    report.attempts.length ? table(["Started", "Outcome", "Shift type", "Evidence", "AI calls", "AI cost", "Configuration"],
      report.attempts.map(row => [date(row.started, true),
        h("strong", {class:row.outcome === "accepted" ? "good" : row.outcome === "failed" ? "bad" : ""}, answers[row.outcome]),
        row.kind === "test" ? "Test" : row.shift ? "Production" : "Unscheduled",
        row.observationGap ? "Observation gap" : row.expires && row.expires*1000 <= report.generated ? "Photos expired" : number(row.photos) + " photos",
        row.calls || "—", cost(row, "metered"), label(report.configurations[row.configuration])])) : h("p", {}, "No recorded attempts in this period.")),
    report.attemptCount > 40 && h("div.line", {},
      button("Previous", () => page(report.offset-40), {kind:"plain less", disabled:!report.offset}),
      small((report.offset+1) + "–" + (report.offset+report.attempts.length) + " of " + report.attemptCount),
      button("Next", () => page(report.offset+40), {kind:"plain less", disabled:report.offset+40 >= report.attemptCount}))];
}

function equipment(report, refresh) {
  const {current:c, deployments:d} = report, {configuration:config, controller} = c;
  const {inventory:kit, job, intelligence:model} = config;
  const excluded = report.shifts.filter(s => s.complete && !s.configuration).length;
  return [
    report.comparison.length > 0 && compare(report, refresh, {number, money, table, label}),
    h("div.record-columns", {},
      section("Equipment", rows([
        ["Station job", report.stationJob || "—"], ["Configuration ID", config.id || "—"],
        ["Assigned setup", kit.name || "Unassigned"], ["Hardware ID", kit.hardware || "—"],
        ["Robot", kit.driver || "—"], ["Tool", kit.plan.tool || "—"], ["Fixture", kit.plan.fixture || "—"],
        ["Program", kit.plan.program || "—"], ["Controller", controller.state],
        ["Faults", c.faults.join(", ") || "None reported"]]),
        more("Controller readings", rows([["Program phase", controller.phase || "—"], ["Controller cycles", format(controller.cycles)],
        ["Recent completions", controller.observedAt ? number(c.completedActions.length) : "—"],
        ["Cycle limit", controller.cycleLimitSeconds ? controller.cycleLimitSeconds + " s" : "—"],
        ["Gripper", c.gripper ? number(c.gripper.value, 4) + " " + c.gripper.unit : "—"],
        ["Position", c.position ? c.position.map(v => number(v, 4)).join(", ") + " " + c.positionUnit : "—"],
        ...(c.toolPose ? [["Tool pose", ["x","y","z","pitch","roll"].map(k => k + " " + number(c.toolPose[k])).join(", ") + " (native)"]] : []),
        ["Joint limits", c.limits ? c.limits.map(pair => pair.join(" to ")).join(", ") : "—"],
        ["Last observation", controller.observedAt ? date(controller.observedAt, true) : "—"]]))),
      h("div.stack", {}, section("Job", h("p", {}, job.title), small(job.proof || job.finished),
          (job.reject || job.not_counted) && small(job.reject || job.not_counted)),
        section("Cameras", c.cameras.length ? rows(c.cameras.map(v => [v.role + (v.model ? " · " + v.model : ""), v.hidden ? "Hidden" : v.state]))
          : small("No cameras assigned.")),
        section("Robot intelligence", model ? rows([["Provider", model.provider], ["Model", model.model], ["Version", model.version],
          ["Controller revision", model.controller], ["SDK", model.sdk],
          ["Calls per session", number(model.callLimit)], ["Observation age limit", number(model.maxAgeSeconds,3) + " s"]]) : small("No connected model reported.")))),
    !report.comparison.length && compare(report, refresh, {number, money, table, label}),
    section("Configuration history",
      small("Compare completed shifts on one configuration at a time. Tests and production stay separate. A comparison does not qualify a model."),
      excluded > 0 && small(number(excluded) + " finished shifts with mixed or unknown configurations appear only in overall totals."),
      report.comparison.length ? table(["Configuration", "Type", "Hours", "Accepted", "Per hour", "Interventions / h", "AI / h", "Cost / unit"],
        report.comparison.map(g => [label(report.configurations[g.configuration]) + " · " + g.configuration.slice(0,8), g.kind,
          number(g.scheduledHours), number(g.accepted), number(g.acceptedPerHour), number(g.interventionsPerHour),
          money(g.inferencePerHourUsd, g.inferenceBasis), money(g.costPerAcceptedUsd, g.costBasis)]))
        : small("No completed shifts with a single recorded configuration yet.")),
    Object.keys(d.versions).length > 0 && section("Managed versions",
      small("Selection is for the next controller launch. The office must authorize the same version."),
      rows(Object.entries(d.versions).map(([key, v]) =>
        h("li", {}, h("span.name", {}, [v.provider, v.model, v.version, v.controller].join(" · ")),
          !v.eligible ? (v.revoked ? "Revoked" : v.until*1000 <= report.generated ? "Expired" : "Unavailable")
            : key === d.selected ? "Selected until " + date(v.until*1000) :
            button(key === d.previous ? "Roll back" : "Select version", () => selectVersion(report, key, refresh), {kind:"plain less"})))),
      more("Change log", rows(d.history.slice().reverse().map(event => [date(event.at), d.versions[event.key].version + " · " + event.action])))),
  ];
}

screen("records", {
  title:"Records",
  show(root) {
    let report, tab="Performance", filter="production", sequence=0, closed=false;
    const heading = h("div.stack.tight"), body = h("div.record-body.stack"), menu = h("div");
    const busy = h("p.small", {role:"status"}, "Reading shift records…");
    const refresh = async (offset=0) => {
      const id = ++sequence;
      const shift = ["production","test","unassigned"].includes(filter) ? null : filter;
      try {
        const value = await call("records.read", {offset, shift, kind:shift ? null : filter, scope:report?.scope});
        if (closed || id !== sequence) return;
        if (value.schema !== "fullshift.production.v1" || !Array.isArray(value.monitoring) || !value.targets) {
          throw new Error("The Station page and server are different versions. Close and reopen Station.");
        }
        report = value;
        busy.hidden = true;
        render();
      } catch (error) {
        if (closed || id !== sequence) return;
        busy.hidden = false;
        put(busy, words(error));
      }
    };
    const select = async id => { filter=id; await refresh(); };
    const edit = row => editShift(report, row, async id => {tab="Performance"; await select(id);});
    function render() {
      const chosen = report.shifts.find(s => s.id === filter);
      const data = chosen || report.totals[filter];
      const periodInput = pick("Show", [["production","All production shifts"],["test","All test shifts"],
        ...(tab === "Attempts" ? [["unassigned","Outside recorded shifts"]] : []),
        ...report.shifts.map(s => [s.id, period(s)])], filter);
      periodInput.input.addEventListener("change", () => select(periodInput.input.value));
      put(heading, h("div.record-heading", {}, headline("Production record."), h("div.line", {},
        quiet("Refresh", () => refresh()), button("Download ZIP", () => downloadRecords({scope:report.scope, mode:"records"}), {kind:"plain less"}))),
        small(report.current.configuration.job.title + " · Updated " + date(report.generated)),
        report.example && h("p.small.example-note", {role:"status"}, "All shifts and costs are fictional. Changes reset when you close this offline example."),
        report.warning && h("p.warn", {role:"alert"}, report.warning),
        report.warnings.approvals && h("p.warn", {}, "The approval file is unreadable. Model selection is unavailable. Ask the installer to check it."),
        report.warnings.unreadable && h("p.warn", {}, "Some run files could not be read. Totals may be incomplete."),
        report.warnings.noReceipt && h("p.warn", {}, "Some uploads lack a verified photo list. They remain unresolved."),
        report.warnings.incomplete && h("p.warn", {}, "Some attempts lack complete setup or agreement details."),
        report.warnings.duplicates && h("p.warn", {}, "Repeated attempts were excluded. Check conflicting copies."));
      put(menu, choices(["Performance","Attempts","Activity","Equipment & versions","Data access"].map(t => [t,t]), tab,
        next => {tab=next; if (filter === "unassigned" && tab !== "Attempts") select("production"); else render();}, "Record section"));
      put(body, ["Performance","Attempts"].includes(tab) && h("div.record-filter.line", {},
        periodInput, tab === "Performance" && h("div.line", {}, chosen && button("Edit shift details", () => edit(chosen), {kind:"plain less"}),
        button("Record a shift", () => edit(null), {kind:"less"}))),
        tab === "Performance" && chosen && !chosen.complete && small(chosen.upcoming
          ? "This shift has not started. Only finished shifts contribute to totals."
          : "Shift in progress. Rates use the full scheduled window. Only finished shifts contribute to totals."),
        tab === "Performance" ? performance(report, data, chosen, select, edit, filter)
        : tab === "Attempts" ? attempts(report, refresh)
        : tab === "Activity" ? activity(report, refresh, chosen, select)
        : tab === "Equipment & versions" ? equipment(report, refresh) : access(report, refresh, chosen?.id));
    }
    put(root, heading, menu, busy, body);
    refresh();
    return {leave() {closed=true;}};
  },
});
