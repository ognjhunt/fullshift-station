"""Pair comparable runs, preserve timeouts and raw distributions. No gate on noisy shared-runner timings."""
import argparse
import gzip
import json
import math
import statistics
import zlib
from collections import defaultdict
from itertools import chain
from pathlib import Path


def describe(values):
    values = list(values)
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    mid = statistics.median(values)
    return dict(n=len(values), first=values[0], median=mid, mad=statistics.median(abs(n-mid) for n in values),
                p95=ordered[math.ceil(.95*len(ordered))-1], p99=ordered[math.ceil(.99*len(ordered))-1],
                worst=ordered[-1], mean=statistics.fmean(values))


def effect(before, after, stat, *, valid=True):
    pairs = [(describe(old).get(stat), describe(new).get(stat)) for old, new in zip(before, after)]
    changes = [100*(b/a-1) if a and b is not None else None for a, b in pairs]
    comparable = [v for v in changes if v is not None]
    label = "inconclusive"
    if valid and len(comparable) == len(pairs) >= 3:
        dist = describe(comparable)
        if abs(dist["median"]) > max(5, 2*dist["mad"]):
            if max(changes) < -5:
                label = "lower"
            if min(changes) > 5:
                label = "higher"
    return dict(pairs=pairs, paired_percent=changes, direction=label)


def missing_helpers(result):
    """Older Mac WebKit runs lacked the out-of-process browser services."""
    settings = result.get("settings", {})
    return (settings.get("browser") == "webkit" and not settings.get("workload", "").startswith("tk")
            and result.get("host", {}).get("os", "").startswith("macOS-")
            and result.get("browser_survey") != "private WebKit XPC services")


def samples(result, path, issues):
    out = defaultdict(list)
    def add(label, seq):
        out[label].extend(v for v in seq if isinstance(v, (int, float)) and math.isfinite(v))
    def visit(node, prefix):
        for name, value in node.items():
            key = prefix+"."+name
            if name in ("profile", "settings", "calls", "diagnostic", "last_screen", "evidence", "streams", "performance"):
                continue
            if isinstance(value, dict):
                if "wall_ms" in value:
                    for unit in ("wall_ms", "cpu_ms", "child_cpu_ms"):
                        add(key+"."+unit, value.get(unit) or [])
                elif name == "resources":
                    if missing_helpers(result):
                        continue
                    for group, metrics in value["totals"].items():
                        for counter, number in metrics.items():
                            if isinstance(number, dict):
                                add(key+"."+group+"."+counter, [number["median"]])
                                if "steady_delta" in number:
                                    add(key+"."+group+"."+counter+".delta", [number["steady_delta"]])
                            else:
                                add(key+"."+group+"."+counter, [number])
                    for counter in ("private_resident", "private_plus_swap"):
                        sample = value.get("macos", {}).get(counter)
                        if sample and "median" in sample:
                            add(key+".macos."+counter, [sample["median"]])
                            if "steady_delta" in sample:
                                add(key+".macos."+counter+".delta", [sample["steady_delta"]])
                    add(key+".errors", [value["errors"]])
                elif name != "summary":
                    visit(value, key)
            elif name in ("samples", "trials", "events", "launches", "observations") and isinstance(value, list):
                for row in value:
                    if isinstance(row, dict):
                        sub = ("return" if row.get("existing") else "setup") if name == "launches" else name
                        visit(row, prefix+"."+sub)
            elif name.endswith(("_ms", "_bytes", "_s")) and not name.endswith("_at_ms"):
                add(key, value if isinstance(value, list) else [value])
    for workload, row in result["measurements"].items():
        if isinstance(row, dict):
            visit(row, workload)
    log = path.with_suffix(".samples.jsonl.gz")
    settings = result.get("settings", {})
    stream_expected = settings.get("workload") in ("browser", "shift", "outage", "tk-run", "tk-shift")
    expected = settings.get("attempts") if stream_expected else None
    observed = 0
    if log.exists():
        try:
            with gzip.open(log, "rt", encoding="utf-8") as stream:
                for entry in stream:
                    row = json.loads(entry)
                    if not isinstance(row, dict) or not isinstance(row.get("batch"), dict):
                        raise ValueError("Malformed checkpoint")
                    observed += 1
                    if stream_expected and row.get("attempt") != observed:
                        raise ValueError("Missing or repeated checkpoint")
                    batch = row["batch"]
                    for name, values in batch.items():
                        if name.endswith("_at_ms") or name == "watch_problem_ms":
                            continue
                        add("camera."+name, values)
        except (OSError, EOFError, ValueError, TypeError, zlib.error) as error:
            # Keep the complete earlier checkpoints after a truncated write.
            issues.append(f"{log.name} could not be read completely ({type(error).__name__})")
    if expected is not None and observed != expected:
        issues.append(f"{log.name} has {observed} checkpoints, expected {expected}")
    return out


def key(row):
    host = row["host"]
    common = {k: host.get(k) for k in ("os", "arch", "cpu", "ram_bytes", "disk", "power", "python", "logical")}
    settings = {k: v for k, v in row["settings"].items() if k not in ("revision", "package")}
    worker = row["measurements"].get("worker", {})
    build = row.get("build", {})
    layout = {k: build[k] for k in ("edition", "layout", "instrumented", "pyinstaller", "interpreter") if k in build}
    return dict(host=common, settings=settings, suite=row["suite"], seed=row["seed"], packaged=row["packaged"],
                engine=row.get("engine"), opencv=worker.get("opencv"), numpy=worker.get("numpy"), build=layout)


def compare(before, after, *, failures=()):
    if not before or len(before) != len(after):
        raise ValueError("Supply both files for each pair in matching order")
    rows, raw, issues = [], [], list(failures)
    for path in [*before, *after]:
        report = json.loads(path.read_bytes())
        if report.get("dirty") or not report.get("commit"):
            issues.append(f"{path.name} lacks a clean source revision")
        if not report.get("ended"):
            issues.append(f"{path.name} is incomplete")
        for failure in report.get("failures", []):
            issues.append(f"{path.name} {failure}")
        rows.append(report)
        raw.append(samples(report, path, issues))
    profile = key(rows[0])
    diffs = sorted(set(k for report in rows[1:] for k, v in key(report).items() if profile.get(k) != v))
    if diffs:
        issues.append("Mismatched " + ", ".join(diffs))
    revision = [sorted(set(row.get("commit") or "-" for row in side))
                for side in (rows[:len(before)], rows[len(before):])]
    if any(len(side) > 1 for side in revision):
        issues.append("More than one commit on a side")
    order = ["AB" if a["started"] < b["started"] else "BA" for a, b in zip(rows, rows[len(before):])]
    if len(order) < 3 or any(a == b for a, b in zip(order, order[1:])):
        issues.append("Need at least three alternating pairs")
    metrics = {}
    for name in sorted(set().union(*raw)):
        values = [r.get(name, []) for r in raw]
        left, right = values[:len(before)], values[len(before):]
        if not any(values):
            continue
        metrics[name] = dict(before=describe(chain.from_iterable(left)), after=describe(chain.from_iterable(right)),
                             median=effect(left, right, "median", valid=not issues),
                             p95=effect(left, right, "p95", valid=not issues))
    return dict(profile=profile, revision=revision, order=order, issues=issues, metrics=metrics,
                raw=[str(p.name) for p in before+after],
                loads=[row["host"].get("load") for row in rows])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", nargs="+", type=Path, required=True)
    parser.add_argument("--after", nargs="+", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.before, args.after)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=1, allow_nan=False)
        out.write("\n")
    for message in result["issues"]:
        print(message)
    if result["issues"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
