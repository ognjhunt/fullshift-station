"""Alternate single warm report operations in separate interpreters, with matching but independent data."""
import argparse
import contextlib
import ctypes
import gc
import io
import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from compare import describe, effect
from pair import BENCH, plan, revision
sys.path.insert(0, str(BENCH))
import run


def counters():
    if sys.platform != "darwin":
        return {}
    # rusage_info_v4. Use work counters to help explain timing noise on heterogeneous cores.
    raw = (ctypes.c_uint64 * 37)()
    if ctypes.CDLL(None).proc_pid_rusage(os.getpid(), 4, ctypes.byref(raw)) != 0:
        return {}
    return dict(instructions=raw[31], cycles=raw[32], energy_units=raw[33],
                disk_written=raw[19], logical_writes=raw[29], interrupt_wakeups=raw[5])


def refresh(monitor, config, when):
    """One open desktop view, with only the state supported on that revision."""
    allowed = inspect.signature(monitor.collect).parameters
    saved = {key: {} for key in ("exports", "briefs", "recent") if key in allowed}
    return lambda: monitor.collect(config, when, **saved)


def shift_counts(value, expected):
    data, issues = value
    reports = ([data["current"]] if data["current"] else []) + data["history"]
    counts = [sum(report[k] for report in reports) for k in ("delivered", "failed", "pending")]
    if sum(counts) != expected:
        raise AssertionError("Incomplete shift report")
    return [*counts, sum(map(len, issues.values()))]


def corrections(root, size):
    """Toggle one independent human decision per refresh. Replace whole files outside the timer."""
    candidates = []
    pending = failed = 0
    for i in range(size):
        if i % 151 == 1:
            pending += 1
        elif i % 19 == 1:
            failed += 1
        else:
            candidates.append(i)
    originals = {int(p.name.rsplit("-a", 1)[1]): p/"record.json" for p in (root/"records").iterdir()}
    # Distribute the edits across old and current days. Each decision is
    # followed by its reversal so the expected population never drifts.
    step = 0
    while True:
        path = originals[candidates[(len(candidates)-1-step*379) % len(candidates)]]
        record = json.loads(path.read_bytes())
        if record["verdict"] != "delivered":
            raise AssertionError("The correction requires a delivered fixture")
        for change in (1, 0):
            record["decision"] = dict(decision="not delivered" if change else "delivered",
                                      utc=record["recorded_utc"], by="fixture")
            part = path.with_suffix(".part")
            part.write_text(json.dumps(record), encoding="utf-8")
            part.replace(path)
            yield [size-pending-failed-change, failed+change, pending]
        step += 1


def serve(home, src, root, size, views, refresh_at=None):
    run.isolate(home)
    sys.path.insert(0, str(src))
    import monitor
    import runpy
    config = dict(root=str(root), format="fullshift-setup-1", job="stack", mode="site", hours="00:00-00:00")
    cli = runpy.run_path(str(src/"fullshift"), init_globals={"STATION_DATA_ROOT": root})
    tasks = dict(page=cli["page"], count=cli["tally"],
                 monitor=lambda: monitor.collect(config, datetime.now(timezone.utc)))
    if refresh_at is not None:
        tasks["refresh"] = refresh(monitor, config, datetime.fromisoformat(refresh_at))
    for task in tasks.values():
        task()
    assert sum(one["attempts"] for one in tasks["count"]()) == size
    gc.collect()
    edits = corrections(root, size)
    written = 0
    def save_one():
        with contextlib.redirect_stdout(io.StringIO()) as log:
            cli["record"](finding)
        assert "Saved " in log.getvalue() and "same picture" not in log.getvalue()
    print("ready", flush=True)
    for line in sys.stdin:
        name = line.strip()
        if name == "revise":
            expected = next(edits)
            fn = tasks["refresh"]
        elif name == "record":
            from stills import evidence
            written += 1
            if written == 1:
                (root/"jobs").mkdir()
                (root/"jobs"/"stack.json").write_text(json.dumps(dict(
                    id="stack", title="Stack all cubes", proof="One tower", reject="Loose cubes",
                    description="Stack all cubes.")), encoding="utf-8")
            verdict = ("delivered", "not delivered", "cannot tell")[written % 3]
            photos, _ = evidence(root, written, verdict, views, 720)
            finding = dict(attempt=f"sample-{written}", job="stack", source="synthetic", checked_by="bench",
                           **photos, verdict=verdict, ended=datetime.now(timezone.utc).isoformat(),
                           facts={"order": str(written)}, because=["Synthetic test outcome"])
            fn = save_one
        else:
            fn = tasks[name]
        collections = [s["collections"] for s in gc.get_stats()]
        raw = counters()
        start, cpu = time.perf_counter_ns(), time.process_time_ns()
        value = fn()
        duration = dict(cpu_ms=(time.process_time_ns()-cpu)/1e6, wall_ms=(time.perf_counter_ns()-start)/1e6)
        after = counters()
        duration.update({key: after[key]-old for key, old in raw.items() if key in after})
        duration["collections"] = [s["collections"]-c for s, c in zip(gc.get_stats(), collections)]
        if name == "count":
            assert sum(one["attempts"] for one in value) == size
            duration["outcomes"] = [sum(one[key] for one in value)
                                    for key in ("delivered", "not delivered", "waiting for a person")]
        if name in ("refresh", "revise"):
            duration["outcomes"] = shift_counts(value, size)
            if name == "revise" and duration["outcomes"][:3] != expected:
                raise AssertionError(f"Lost a correction, expected {expected}, saw {duration['outcomes']}")
        if name in ("page", "record"):
            duration["page_bytes"] = (root/"index.html").stat().st_size
        print(json.dumps(duration), flush=True)
        del value
    if written:
        assert sum(one["attempts"] for one in tasks["count"]()) == size+written


@contextlib.contextmanager
def worker(parent, side, commit, args):
    from workloads import records
    home = parent/side
    home.mkdir()
    with run.revision(commit, home) as (src, _, _):
        root = records(home, args.size, args.images, args.through, args.same_day, per_day=args.per_day)
        cmd = [sys.executable, "-B", str(Path(__file__).resolve()), "worker", str(home), str(src), str(root), str(args.size), "2" if args.images else "0"]
        if "refresh" in args.tasks or "revise" in args.tasks:
            # Match a dashboard recheck. Existing files are settled before the
            # first scan, as on the normal 15-second refresh schedule.
            time.sleep(1.05)
            cmd.append(args.refresh_at)
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=src) as proc:
            try:
                if proc.stdout.readline().strip() != "ready":
                    raise RuntimeError("History worker did not warm up")
                def sample(task):
                    print(task, file=proc.stdin, flush=True)
                    return json.loads(proc.stdout.readline())
                yield sample
            finally:
                proc.stdin.close()
                try:
                    proc.wait(8)
                except subprocess.TimeoutExpired:
                    proc.kill()
            if proc.returncode:
                raise RuntimeError("History worker exited unsuccessfully")


def summaries(trials):
    output = {}
    for name, rows in trials.items():
        if not rows:
            continue
        keys = set.intersection(*(set(row[side]) for row in rows for side in "ab"))
        for key in sorted(keys - {"outcomes", "collections"}):
            a, b = [[row[side][key] for row in rows] for side in "ab"]
            # Also report the ordinary three-block test, independently of the paired time ratios.
            paired_changes = [100*(y/x-1) for x, y in zip(a, b) if x]
            chunks = lambda numbers: [numbers[i:i+len(numbers)//3] for i in range(0, len(numbers), len(numbers)//3)]
            output[name+"."+key] = dict(before=describe(a), after=describe(b), paired_percent=describe(paired_changes),
                                        blocks=effect(chunks(a), chunks(b), "median"))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", required=True, type=revision)
    parser.add_argument("--after", default="HEAD", type=revision)
    parser.add_argument("--size", type=int, default=10000)
    parser.add_argument("--samples", type=int, default=102)
    parser.add_argument("--through", type=datetime.fromisoformat,
                        default=(datetime.now(timezone.utc)-timedelta(days=1)).replace(hour=21, minute=0, second=0, microsecond=0))
    parser.add_argument("--images", action="store_true")
    parser.add_argument("--same-day", action="store_true")
    parser.add_argument("--per-day", type=int, default=480, help="Records per day for a multi-day history (1 to 480)")
    parser.add_argument("--tasks", nargs="+", choices=("page", "count", "monitor", "refresh", "revise", "record"), default=["page", "count", "monitor"])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if (args.output.exists() or not 0 <= args.size <= 10000 or args.through.tzinfo is None
            or not 3 <= args.samples <= 1000 or args.samples % 3 or len(set(args.tasks)) != len(args.tasks)):
        parser.error("Choose a new output, 0..10000 records, a timestamp with offset, unique tasks and a multiple of three samples")
    if not 1 <= args.per_day <= 480 or args.same_day and args.per_day != 480:
        parser.error("Use 1..480 records per day on a multi-day history")
    if "revise" in args.tasks and (not args.size or "record" in args.tasks):
        parser.error("Give corrections a populated history of fixed size")
    if "record" in args.tasks and (args.tasks[-1] != "record" or args.samples > 480):
        parser.error("Run record last. At most 480 new attempts per build.")
    if args.through > datetime.now(timezone.utc) or args.through.year < 2000:
        parser.error("Use a past ending date since 2000 with an explicit UTC offset")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.through = args.through.astimezone(timezone.utc).isoformat()
    if "refresh" in args.tasks or "revise" in args.tasks:
        args.refresh_at = datetime.now(timezone.utc).isoformat()
    report = dict(settings={k: v for k, v in vars(args).items() if k != "output"}, host=run.describe(), seed=run.SEED,
                  driver=revision("HEAD"), started=datetime.now(timezone.utc).isoformat(), complete=False,
                  trials={task: [] for task in args.tasks})
    def save():
        part = args.output.with_suffix(".part")
        part.write_text(json.dumps(report, allow_nan=False, indent=1)+"\n", encoding="utf-8")
        part.replace(args.output)
    from stills import storage
    shots = 2*storage(args.samples, 2 if args.images else 0, 720) if "record" in args.tasks else 0
    run.room(tempfile.gettempdir(), args.size*48000+(520 if args.images else 180)*run.MIB+shots)
    save()
    try:
        with tempfile.TemporaryDirectory(prefix="station-history-") as temp, contextlib.ExitStack() as stack:
            tests = {side: stack.enter_context(worker(Path(temp), side, commit, args))
                     for side, commit in zip("ab", (args.before, args.after))}
            for task in args.tasks:
                rows = report["trials"][task]
                for side, n in plan(args.samples):
                    if len(rows) < n:
                        run.room(temp, 16*run.MIB)
                        rows.append(dict(first=side, n=n))
                    rows[-1][side] = tests[side](task)
                    if "a" in rows[-1] and "b" in rows[-1]:
                        if rows[-1]["a"].get("outcomes") != rows[-1]["b"].get("outcomes"):
                            raise AssertionError("Counts differ")
                        if n % 10 == 0:
                            save()
                print(task, len(rows), flush=True)
                save()
        report.update(results=summaries(report["trials"]), complete=True)
    finally:
        report["ended"] = datetime.now(timezone.utc).isoformat()
        save()


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    if sys.argv[1:2] == ["worker"]:
        serve(*(Path(v) for v in sys.argv[2:5]), int(sys.argv[5]), int(sys.argv[6]), *sys.argv[7:])
    else:
        main()
