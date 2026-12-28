"""Compare tested burst rates within a single edition, environment and build. No extrapolation to a full shift."""
import argparse
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from compare import describe
from pair import BENCH, revision
from verify import evaluate


def trial(data):
    s, methods = data["settings"], data["measurements"]
    kind, n = s["workload"], s["attempts"]
    if kind not in ("browser", "tk-run"):
        raise ValueError("Use a browser or tk-run burst")
    checked = evaluate(data)
    measured = checked["measurements"]
    missed = [k for k, v in checked["checks"].items() if v["status"] == "miss"]
    missing = [k for k, v in checked["checks"].items() if v["status"] not in ("within", "miss")]
    if kind == "browser":
        stats = methods[kind]
        events = stats["events"]
        real = sum(event["expected"] != "not a job" for event in events)
        count = stats.get("saved", 0)
        if stats.get("saved_in_window", count) != n:
            missed.append("save_outside_period")
        fps = {key: describe(point["fps"] for batch in stats["rates"] for point in batch
                             if point["key"] == key and point.get("fps") is not None)
               for key in sorted({point["key"] for batch in stats["rates"] for point in batch})}
        if len(fps) != s["views"] or any(not v["n"] for v in fps.values()):
            missing.append("camera_rates")
        latency = measured["end_to_saved_ms"]
        lag = measured["lag_ms"]
    else:
        stats = methods[kind]["0"]["launches"][0]
        events, real, fps = stats["observations"], n, {}
        count = stats.get("correct", 0)
        if stats.get("photos") != 2*n*s["views"] or stats.get("watch_problems"):
            missed.append("evidence_or_watch")
        latency = stats["record_time"]
        lag = describe(e["input_ms"] for e in events)
    seconds = stats["timer_seconds"]
    # A burst that took longer than scheduled did not establish the requested rate.
    # Allow at most 1% for the timer and the last sample. Report the actual rate too.
    if count != n or len(events) != n or seconds > 1.01*n*s["period"] or seconds < n*s["period"]-.05:
        missed.append("count_or_period")
    if latency.get("n", 0) < 100:
        missing.append("event_samples")
    if not data.get("packaged"):
        missing.append("release_package")
    return dict(status="miss" if missed or data["failures"] else "short_or_unknown" if missing else "within",
                missed=missed, missing=missing, errors=data["failures"], views=s["views"], height=s["height"],
                timing=s["timing"] if kind == "browser" else "stills" if s["views"] else "machine",
                period=s["period"], requested=n, real_attempts=real, saved=count, seconds=seconds,
                actual_events_per_hour=n*3600/seconds, actual_jobs_per_hour=real*3600/seconds,
                fps=fps, event_to_saved_ms=latency, generator_lag_ms=lag, measurements=measured)


def bounds(rows):
    """Require all repeats at a rate to agree. Do not bridge a failure with a faster successful trial."""
    groups = {}
    for row in rows:
        if "timing" not in row:
            continue
        key = f"{row['timing']}/{row['height']}p/{row['views']}"
        groups.setdefault(key, {}).setdefault(row["period"], []).append(row["status"])
    limits = {}
    for key, rates in groups.items():
        best = boundary = None
        for period in sorted(rates, reverse=True):
            if any(status != "within" for status in rates[period]):
                boundary = period
                break
            best = period
        limits[key] = dict(shortest_verified_period_s=best, first_unverified_period_s=boundary,
                           tested_events_per_hour=3600/best if best else None)
    return limits


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("workload", choices=("browser", "tk-run"))
    cli.add_argument("--revision", type=revision, default="HEAD")
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--package", type=Path, required=True)
    cli.add_argument("--browser", choices=("chromium", "chrome", "msedge", "firefox", "webkit"), default="chromium")
    cli.add_argument("--timing", choices=("signal", "camera", "loss", "reconnect"), default="signal")
    cli.add_argument("--via-icon", action="store_true", help="Exercise the managed browser handoff on local port 8757")
    cli.add_argument("--limit-inspector", action="store_true", help="Limit debugger copies of requests on Chromium")
    cli.add_argument("--attempts", type=int, default=4)
    cli.add_argument("--samples", type=int, default=6)
    cli.add_argument("--heights", type=int, choices=(720, 1080), nargs="+", default=[720, 1080])
    cli.add_argument("--views", type=int, nargs="+", default=[1, 2, 3, 4])
    cli.add_argument("--periods", type=float, nargs="+", required=True)
    args = cli.parse_args()
    if (not all(1 <= t <= 120 for t in args.periods) or not 1 <= args.attempts <= 480
            or not 1 <= args.samples <= 10000 or any(v not in range(int(args.workload == "browser"), 5) for v in args.views)):
        cli.error("Check periods (1..120 s), attempts (1..480), samples and view counts. Zero views are for tk-run only.")
    if args.workload != "browser" and (args.via_icon or args.limit_inspector):
        cli.error("--via-icon and --limit-inspector require a browser workload")
    if args.limit_inspector and args.browser not in ("chromium", "chrome", "msedge"):
        cli.error("--limit-inspector requires a Chromium browser")
    if not (args.package/"benchmark-build.json").is_file():
        cli.error("Pass the folder made by benchmarks/build.py")
    dest = args.output.resolve()
    dest.mkdir(parents=True)
    rows = []
    for i, (height, views, seconds) in enumerate(itertools.product(
            args.heights, args.views, sorted(args.periods, reverse=True)), 1):
        if shutil.disk_usage(tempfile.gettempdir()).free < 2*1024**3:
            raise RuntimeError("Not enough scratch space to start a trial")
        label = f"{i:03d}-{height}-{views}-{seconds:g}"
        path = dest/(label+".json")
        command = [sys.executable, "-B", str(BENCH/"run.py"), args.workload, "--revision", args.revision,
                   "--output", str(path), "--package", str(args.package.resolve()), "--height", str(height),
                   "--views", str(views), "--period", str(seconds), "--attempts", str(args.attempts),
                   "--samples", str(args.samples), "--browser", args.browser, "--timing", args.timing]
        if args.via_icon:
            command.append("--via-icon")
        if args.limit_inspector:
            command.append("--limit-inspector")
        with (dest/(label+".log")).open("x", encoding="utf-8") as log:
            status = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT).returncode
        raw = json.loads(path.read_bytes()) if path.exists() else None
        if raw is None or not raw.get("ended") or status and not raw.get("failures"):
            raise RuntimeError("Incomplete burst, see "+label+".log")
        try:
            result = trial(raw)
        except (KeyError, IndexError, TypeError, ZeroDivisionError):
            if not status:
                raise
            result = dict(status="miss", errors=raw["failures"], timing=args.timing if args.workload == "browser"
                          else "stills" if views else "machine", height=height, views=views, period=seconds)
        rows.append(dict(record=path.name, exit_code=status, **result))
        summary = dict(revision=args.revision, workload=args.workload, browser=args.browser,
                       via_icon=args.via_icon, limit_inspector=args.limit_inspector, trials=rows, limits=bounds(rows))
        scratch = dest/"results.part"
        scratch.write_text(json.dumps(summary, indent=1, allow_nan=False)+"\n", encoding="utf-8")
        scratch.replace(dest/"results.json")
        print(label, result["status"], flush=True)
    return int(any(row["status"] == "miss" for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
