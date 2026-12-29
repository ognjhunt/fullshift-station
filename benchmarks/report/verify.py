"""Evaluate numeric targets for each trial. Never turn a demo, incomplete sample or proxy into certification."""
import argparse
import json
from pathlib import Path

from compare import describe, missing_helpers

MIB = 1 << 20


def half_hours(data, managed):
    """Show sustained growth or recovery in the raw process surveys, without assigning a pass."""
    groups = ("station", "browser") if managed else ("station",)
    rows = data.get("samples", [])
    end = data.get("seconds") or 0
    intervals = []
    # Align with the last 30 minutes used by the steady-memory check.
    for i in reversed(range(int(end // 1800))):
        stop = end - 1800*i
        start = stop - 1800
        samples = [r for r in rows if start <= r.get("at_s", -1) < stop]

        def total(name):
            return describe(sum(r[k][name] for k in groups) for r in samples
                            if all(name in r.get(k, {}) for k in groups))

        window = dict(start_s=start, stop_s=stop, surveys=len(samples), threads=total("threads"),
                      handles=total("handles"), processes=total("processes"))
        if "macos" in data:
            private = [r for r in data["macos"].get("samples", []) if start <= r.get("at_s", -1) < stop]
            window["private_surveys"] = len(private)
            window["private_bytes"] = describe(r["app"]["private_plus_swap"] for r in private
                                               if "private_plus_swap" in r.get("app", {}))
        else:
            window["private_surveys"] = len(samples)
            window["private_bytes"] = total("private")
        intervals.append(window)
    return intervals


def evaluate(result):
    settings = result["settings"]
    kind = settings["workload"]
    rows = result["measurements"]
    verdict = {"commit": result["commit"], "workload": kind, "packaged": result.get("packaged", False),
               "failures": result["failures"], "checks": {}, "measurements": {}}
    checks, measured = verdict["checks"], verdict["measurements"]

    def check(name, value, threshold, n=None, minimum=0, *, lower=False):
        if value is None:
            status = "unknown"
        elif (value < threshold if lower else value > threshold):
            status = "miss"
        elif minimum and (n or 0) < minimum:
            status = "short sample"
        else:
            status = "within"
        checks[name] = dict(status=status, value=value, target=threshold, rule=">=" if lower else "<=", n=n, minimum=minimum)

    def timing(name, summary, limits, n=100):
        measured[name] = summary
        for stat, limit in limits.items():
            check(name+"."+stat, summary.get(stat), limit, summary.get("n"), n)

    def clocks(data):
        # Some monotonic clocks pause across sleep. Longer elapsed time
        # alone cannot distinguish that interruption from a healthy run.
        wall, timer = data.get("wall_seconds"), data.get("timer_seconds")
        worst = data.get("max_clock_difference_s", 0)
        if wall is not None and timer is not None:
            worst = max(worst, abs(wall-timer))
        elif worst <= 2:
            worst = None  # A partial trace can reveal a miss, never a pass.
        check("clock_difference_s", worst, 2)

    def resources(data, idle=False, cli=0):
        app = data.get("totals", {}).get("app", {})
        if missing_helpers(result):
            measured["browser_survey"] = "Incomplete WebKit service coverage"
            app = {}
        measured["process_tree"] = app
        if idle or kind in ("shift", "tk-shift"):
            value = app.get("cores")
            if cli is None or data.get("errors"):
                value = None
            elif value is not None and cli:
                value += cli/data["seconds"]
            check("cpu_logical_cores", value, .05 if idle else 1, data.get("seconds"), 300 if idle else 28800)
        if "cpu_s" in app and cli is not None and not idle and kind not in ("control", "watch", "look"):
            measured["cpu_seconds_per_attempt"] = (app["cpu_s"]+cli)/settings["attempts"]
        if "macos" in data:
            mem = data["macos"].get("private_plus_swap", {})
            measured["memory_basis"] = "private resident plus private swap"
            partial = bool(data["macos"]["errors"])
            measured["memory_errors"] = data["macos"]["errors"]
        else:
            mem = app.get("private", {})
            measured["memory_basis"] = "process USS"
            partial = bool(data.get("errors")) or mem.get("n", 0) < len(data.get("samples", ()))
        if missing_helpers(result):
            partial = True
        measured["private_bytes"] = mem
        measured["missed_process_samples"] = data.get("missed", {})
        # Keep short-lived startup peaks visible. Physical footprint and RSS are never substitutes for private bytes.
        check("private_bytes.worst", mem.get("worst"), 1024*MIB, mem.get("n"), 1)
        if kind in ("shift", "tk-shift"):
            measured["half_hours"] = half_hours(data, managed=kind == "shift")
            check("private_bytes.steady_delta", abs(mem["steady_delta"]) if "steady_delta" in mem else None, 50*MIB,
                  data.get("seconds"), 28800)
            for name in ("threads", "handles", "processes"):
                measured[name+"_steady_delta"] = app.get(name, {}).get("steady_delta")
        # Keep an observed breach. A partial process tree cannot establish compliance.
        measured["incomplete_private_samples"] = partial
        if partial:
            for name in ("private_bytes.worst", "private_bytes.steady_delta"):
                if name in checks and checks[name]["status"] == "within":
                    checks[name]["status"] = "unknown"

    check("finished_without_failures", int(bool(result.get("ended")) and not result["failures"]), 1, lower=True)
    check("clean_revision", int(result.get("dirty") is False), 1, lower=True)
    m = rows.get(kind, {})
    if kind in ("shift", "tk-shift"):
        check("packaged", int(verdict["packaged"]), 1, lower=True)
        check("planned_attempts", int(settings["attempts"] == 480 and settings["period"] == 60), 1, lower=True)
        if kind == "shift":
            check("standard_video", int(settings["height"] == 720 and settings["views"] == 2), 1, lower=True)
    if kind == "launch":
        measured["conditions"] = m.get("conditions")
        for name, limit in (("screen_ms", 5000), ("reopen_ms", 2000)):
            timing(name, describe(m.get(name, [])), {"median": limit}, n=10)
    if kind in ("state", "quick"):
        timing("warm_state_ms", describe(m.get("10000", {}).get("warm", {}).get("wall_ms", [])), {"p95": 100})
    if kind == "standalone":
        for size, group in m.items():
            if size != "0":
                timing(size+".report_open_ms", describe(group.get("report_open", {}).get("wall_ms", [])), {"p95": 1000})
    if kind in ("idle", "control", "watch", "look", "browser", "shift", "outage"):
        resources(m.get("resources", {}), idle=kind == "idle")
    if kind in ("browser", "shift", "outage"):
        clocks(m)
        n = settings["attempts"]
        summary = m.get("summary", {})
        timing("preview_ms", summary.get("preview_ms", {}), {"worst": 2000}, n=settings["views"])
        timing("input_to_paint_ms", summary.get("interaction_ms", {}), {"p95": 100, "p99": 250, "worst": 1000})
        timing("observer_ms", summary.get("observer_ms", {}), {"p95": 350, "p99": 500})
        measured["end_to_end_ms"] = describe(m.get("interaction_end_to_end_ms", []))
        measured["long_task_ms"] = summary.get("long_task_ms")
        measured["saved"] = m.get("saved")
        measured["received"] = m.get("received")
        measured["operator"] = m.get("operator")
        measured["saved_in_window"] = m.get("saved_in_window")
        measured["failed_finishes_in_window"] = m.get("failed_finishes_in_window")
        for name in ("end_to_saved_ms", "end_to_receiver_ms", "lag_ms", "start_to_watching_ms", "end_to_photo_ms", "end_to_ready_ms"):
            measured[name] = describe(row[name] for row in m.get("events", []) if name in row)
        for name in ("network_body_bytes", "storage_bytes"):
            if name in m:
                measured[name+"_per_attempt"] = m[name]/n
        streams = m.get("streams", {}).get("settings", {})
        measured["streams"] = streams
        actual = (len(streams) == settings["views"] and all(
            s.get("width") == settings["height"]*16//9 and s.get("height") == settings["height"]
            and s.get("frameRate") == 30 for s in streams.values()))
        check("configured_views", int(actual), 1, lower=True)
        # Older reports did not distinguish evidence from timing failures.
        measured["record_failures"] = m.get("record_failures")
        check("attempts_reconciled", int(m.get("saved") == m.get("received") == n
                                         and m.get("record_failures", result["failures"]) == []
                                         and bool(result.get("ended"))), 1, lower=True)
        if "intervals_over_500ms" in m:
            observed = m["intervals_over_500ms"]
            total = m["reported_delays"]["count"]
            witness = m.get("delay_witness")
            recorded = sum(e["intervals"] for e in m.get("delay_log", ()))
            measured["journal_intervals"] = recorded
            measured["delay_witness"] = witness
            # Older traces can disprove coverage by their totals alone. A
            # matching total does not establish which intervals were reported.
            missing = max(0, observed-total)
            if witness is not None:
                missing = max(missing, abs(observed-witness["confirmed"]), witness["missed"], observed-recorded)
            elif observed and not missing:
                missing = None
            check("unreported_intervals", missing, 0)
        measured["reported_delays"] = m.get("reported_delays")
        if kind == "outage":
            check("outage_s", m.get("outage_s"), 600, lower=True)
            check("drain_s", m.get("drain_s"), 300)
            measured["backlog"] = m.get("backlog")
        if kind == "shift":
            for name in ("wall_seconds", "timer_seconds"):
                check(name, m.get(name), 28800, lower=True)
    if kind.startswith("tk"):
        for size, group in m.items():
            summary = group.get("summary", {})
            if kind == "tk":
                for mode in ("setup", "return"):
                    key = mode + "_ready_ms"
                    timing(size+"."+key, summary.get(key, {}), {"median": 5000 if mode == "setup" else 2000}, n=10)
                    key = mode+("_pair_feedback_ms" if settings.get("pair_delay") else "_watch_ms")
                    timing(size+"."+key, summary.get(key, {}), {"p95": 100, "p99": 250, "worst": 1000})
                timing(size+".start_feedback_ms", summary.get("setup_start_feedback_ms", {}), {"p95": 100, "p99": 250})
            elif kind == "tk-open":
                measured[size+".existing_report_ready_ms"] = summary.get("return_report_ms", {})
            elif group.get("launches"):
                event = group["launches"][0]
                resources(event.get("resources", {}), idle=kind == "tk-idle",
                          cli=0 if kind == "tk-idle" else event.get("cli_cpu_s"))
                if kind in ("tk-run", "tk-shift"):
                    clocks(event)
                if kind == "tk-shift":
                    for name in ("timer_seconds", "wall_seconds"):
                        check(name, event.get(name), 28800, lower=True)
                    check("correct", int(event.get("correct") == 480 and event.get("photos") == 1920
                                         and not result["failures"] and bool(result.get("ended"))), 1, lower=True)
                measured["watch_age_ms"] = describe(event.get("watch_age_ms", []))
                measured["fixture_cpu_s"] = event.get("fixture_cpu_s")
                for name in ("fixture_ms", "fixture_cpu_ms", "input_ms", "scheduled_to_saved_ms"):
                    measured[name] = describe(one[name] for one in event.get("observations", []) if name in one)
                for name in ("correct", "totals", "photos", "record_time", "record_to_report", "watch_problems"):
                    measured[name] = event.get(name)
    return verdict


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    table = {}
    for file in args.records:
        row = evaluate(json.loads(file.read_bytes()))
        table[str(file)] = row
        print(file.name, {name: v["status"] for name, v in row["checks"].items() if v["status"] != "within"})
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(table, out, indent=1, allow_nan=False)
        out.write("\n")
