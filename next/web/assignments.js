/** Models identify candidates, never a camera's physical calibration.
 * Don't resolve identical devices by enumeration order. A matching device id
 * takes precedence, and an explicit USB suffix must match the full label. */
const normal = text => (text || "").trim().replace(/\s+/g, " ").toLowerCase();
export function assignment(devices, kit, saved) {
  const work = devices.filter(d => d.id && !d.personal && !d.nameless);
  const chosen = Object.create(null);
  const matches = new Map();
  for (const role of kit.views) {
    const model = normal(kit.models?.[role]);
    const prior = saved[role]?.source?.device;
    const options = work.filter(d => prior ? d.id === prior :
      model && (normal(d.label) === model || normal(d.model) === model));
    matches.set(role, options);
  }
  // Only open a group automatically if every candidate belongs to this setup.
  // If there are extra cameras of the same model, wait for the installer.
  const candidates = work.filter(d => [...matches.values()].some(group => group.includes(d)));
  const solutions = [];
  function solve(i, roles) {
    if (i === kit.views.length) { solutions.push([...roles]); return; }
    for (const d of matches.get(kit.views[i])) if (!roles.includes(d)) solve(i + 1, [...roles, d]);
  }
  if (candidates.length === kit.views.length) solve(0, []);
  if (!solutions.length) return { chosen, devices: [] };
  kit.views.forEach((role, i) => {
    const device = solutions[0][i];
    if (solutions.every(option => option[i] === device)) chosen[device.id] = role;
  });
  const open = kit.views.filter(role => !Object.values(chosen).includes(role));
  const twins = open.length === 2 && solutions.length === 2 && !Object.keys(saved).length ? open : null;
  return { chosen, devices: candidates, twins };
}
