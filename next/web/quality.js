// A result describes the work only. Never infer machine health, change monitoring or dispatch service here.
export function quality(recent) {
  let missed = 0;
  for (const run of recent) {
    if (run.answer !== "not finished" || run.timing === "stopped") break;
    missed++;
  }
  if (missed >= 3) return "Repeated misses. Check the work record with Fullshift. A service visit needs a separate fault.";
  return missed ? "Miss recorded. No credit for this attempt. An isolated miss alone needs no support ticket." : "";
}
