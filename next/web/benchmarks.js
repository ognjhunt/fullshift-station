/* Recorded comparisons are advisory. This module has no path to an approval or controller action. */
import { ask, button, field, h, put, quiet } from "./ui.js";
import { call } from "./page.js";
import { pick } from "./records.js";

const measures = [
  ["acceptedPerHour","Accepted per hour","Minimum"],
  ["interventionsPerHour","Interventions per hour","Maximum"],
  ["inferencePerHourUsd","AI cost per hour","Maximum","inferenceBasis"],
  ["costPerAcceptedUsd","Cost per accepted unit","Maximum","costBasis"],
];

async function edit(report, refresh) {
  const {targets} = report;
  const inputs = Object.fromEntries(measures.map(([key, title, direction, basis]) => [key,
    field(direction + " " + title.toLowerCase() + (basis ? " in USD" : ""),
      {type:"number", min:0, step:"any", value:targets[key] ?? "", placeholder:"No target"})]));
  const form = h("form.stack.record-form", {onsubmit:event => event.preventDefault()},
    h("p.small", {}, "Use the site’s agreed targets for this job revision. Leave a field blank to remove its target."),
    h("div.record-inputs", {}, Object.values(inputs)),
    h("p.small", {}, "These targets are local. They cannot authorize motion, change billing or approve a new version."));
  const result = await ask({title:"Job targets", close:null, body:done => [form,
    h("div.line", {}, button("Save targets", async () => {
      if (!form.reportValidity()) return;
      const values = Object.fromEntries(Object.entries(inputs).map(([key, el]) =>
        [key, el.input.value ? el.input.valueAsNumber : null]));
      done(await call("records.targets", {scope:report.scope, job:targets.id, revision:targets.revision, ...values}));
    }), quiet("Cancel", () => done(null)))]});
  if (result) await refresh();
}

export function compare(report, refresh, {number, money, table, label}) {
  const {targets, configurations} = report;
  const groups = report.comparison.filter(g => g.requirements === targets.id);
  const name = g => {
    const version = configurations[g.configuration];
    return [version.intelligence?.model, version.intelligence?.version, g.kind === "test" ? "Test" : "Production",
      g.configuration.slice(0,8)].filter(Boolean).join(" · ");
  };
  const shell = h("div.stack.tight");
  const selected = h("div.record-inputs");
  const current = h("div.stack.tight");
  const display = (v, basis) => basis ? money(v, basis) : number(v, 4);
  function draw(candidate, baseline) {
    const choices = groups.filter(g => g !== candidate && g.kind === candidate.kind &&
      g.conditions && g.conditions === candidate.conditions);
    if (!choices.includes(baseline)) baseline = choices[0];
    const picker = (title, list, value, change) => {
      const el = pick(title, list.map((g,i) => [String(i), name(g)]), String(list.indexOf(value)));
      el.input.addEventListener("change", () => change(list[Number(el.input.value)]));
      return el;
    };
    put(selected, candidate && picker("Version to review", groups, candidate, g => draw(g)),
      baseline && picker("Compare with", choices, baseline, g => draw(candidate, g)));
    const values = measures.map(([key, title, direction, basis]) => {
      const value = g => basis ? money(g[key], g[basis]) : number(g[key],4);
      const goal = targets[key];
      const reason = candidate?.targets[key];
      const target = goal == null ? "—" : (direction === "Minimum" ? "≥ " : "≤ ") + display(goal, basis && "actual");
      const delta = candidate?.[key] == null || baseline?.[key] == null ? null :
        Number((candidate[key]-baseline[key]).toFixed(6));
      const estimated = basis && baseline && (candidate[basis] === "estimated" || baseline[basis] === "estimated");
      const change = delta == null ? "—" : (delta > 0 ? "+" : "")+display(delta, basis && (estimated ? "estimated" : "actual"));
      return [title, ...(baseline ? [value(baseline)] : []), candidate ? value(candidate) : "—",
        ...(baseline ? [change] : []), target,
        h("span", {class:reason === "met" ? "good" : reason === "missed" ? "bad" : ""},
          ({met:"Met",missed:"Missed",unknown:"Unknown",estimated:"Estimate",pending:"Pending"})[reason] || "—")];
    });
    put(current, candidate && h("p.small", {}, baseline
      ? "Same measured equipment and job. Comparing " + number(candidate.scheduledHours) + " scheduled hours with " + number(baseline.scheduledHours) + "."
      : "Another version needs the same measured equipment, requirements and shift type for a direct comparison."),
      table(["Metric", ...(baseline ? ["Baseline"] : []), "Review", ...(baseline ? ["Change"] : []), "Target", "Result"], values),
      candidate && h("p.small", {}, label(configurations[candidate.configuration]) + " · " + number(candidate.accepted) +
        " accepted · " + number(candidate.assisted) + " assisted · " + number(candidate.failed) + " failed · " +
        number(candidate.unresolved) + " unresolved. Estimates are marked separately."));
  }
  const available = groups.filter(g => g.kind === "production");
  draw(available.at(-1) || groups.at(-1));
  put(shell, h("div.line", {}, h("h2", {}, "Compare versions"), quiet(targets.revision ? "Edit targets" : "Set job targets",
      () => edit(report, refresh))), groups.length > 0 && selected, current);
  return shell;
}
