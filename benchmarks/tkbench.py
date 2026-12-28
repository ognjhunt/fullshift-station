"""Real desktop windows, offline. Hooked button timings and stock report-ready timings are separate."""
import gzip
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, TimeoutError as Deadline
from datetime import datetime, timezone
from pathlib import Path

from run import HERE, MIB, exited, native_home, room, stats
from stills import evidence, storage
from workloads import records

clock = time.perf_counter


def run_probe(command, env, folder, timeout):
    """Time process exit without the polling delay of a timed POSIX wait."""
    with ThreadPoolExecutor(max_workers=1) as executor, subprocess.Popen(command, env=env, cwd=folder) as child:
        try:
            status = executor.submit(child.wait).result(timeout=timeout)
            stopped = time.perf_counter_ns()
        except Deadline as error:
            child.kill()
            raise subprocess.TimeoutExpired(command, timeout) from error
        except BaseException:
            child.kill()
            raise
    return subprocess.CompletedProcess(command, status), stopped


def exercise(args, src, home, report, save):
    measured = report["measurements"][args.workload] = {}
    hooked = args.workload == "tk"
    stream = args.workload in ("tk-idle", "tk-run", "tk-shift")
    for n in ([0] if stream else sorted(set(args.sizes))):
        shots = storage(args.attempts, args.views, args.height) if args.workload in ("tk-run", "tk-shift") else 0
        room(home, (500 if stream or args.images else 80)*MIB + n*24000 + shots)
        folder = home / f"desktop-{n}"
        root = records(folder/"input", n, args.images, args.through)
        profile = folder / "profile"
        profile.mkdir()
        for place in (profile, root):
            (place/".synthetic").touch()
        env = {**os.environ, "HOME": str(profile), "USERPROFILE": str(profile), "FULLSHIFT_HOME": str(root)}
        command = [sys.executable]
        if hooked:
            env["STATION_PERF_TK"] = "1"
            command.append(str(HERE/"tk_source.py"))
        command.append(str(src/"desktop.py"))
        if args.package:
            command = [str(args.package)]
        if not hooked:
            settings = profile / ".fullshift-monitor"
            settings.mkdir()
            (settings/"settings.json").write_text(json.dumps(dict(
                format="fullshift-setup-1", root=str(root), job="stack", mode="site",
                hours="00:00-00:00", login=False, sources=["records"])), encoding="utf-8")
        row = measured[str(n)] = dict(instrumented=hooked, launches=[])
        for i in range(1 if stream else args.attempts):
            if hooked and i:
                shutil.rmtree(profile/".fullshift-monitor")
            for returning in ([False, True] if hooked else [True]):
                event = {}
                if sys.platform == "darwin":
                    # Each injected exit must be local to one test. Share the synthetic
                    # station and settings but never restore windows from an earlier run.
                    native = folder / f"native-{len(row['launches'])}"
                    native.mkdir()
                    env["CFFIXED_USER_HOME"] = native_home(native)
                    event["isolated_native_home"] = True
                row["launches"].append(event)
                if hooked:
                    path = profile / "timings.json"
                    (profile / "probe.json").write_text(json.dumps(dict(
                        root=str(root), home=str(profile), samples=args.samples, began=clock(), pair_delay=args.pair_delay)), encoding="utf-8")
                    # Preserve the last completed UI step even if the process exits late.
                    outcome, stopped = run_probe(command, env, folder, timeout=100+args.samples*2)
                    event["exit_status"] = outcome.returncode
                    if path.exists():
                        event.update(json.loads(path.read_text(encoding="utf-8")))
                        path.unlink()
                    if event.get("error"):
                        raise AssertionError(event["error"])
                    outcome.check_returncode()
                    if "quit_ms" not in event:
                        raise RuntimeError("No completed button probe. Use the separate test-only build for tk.")
                    if "quit_clock_ns" in event:
                        event["quit_to_exit_ms"] = (stopped - event.pop("quit_clock_ns")) / 1e6
                        if event["quit_to_exit_ms"] < event["quit_ms"]:
                            raise RuntimeError("Inconsistent shutdown clocks")
                    assert event["mapped"] and event["watch_running"] and event["existing"] == returning
                    assert returning or event["auto_start_stub"]
                    if args.pair_delay:
                        assert len(event["pair_completion_ms"]) == len(event["receiver_ms"]) == args.samples
                else:
                    observe(command, env, folder, root, settings, src, event, args, stream, save, report["failures"])
                print(n, i, "return" if returning else "setup", event.get("ready_ms", event.get("report_ms")), flush=True)
                save()
        row["summary"] = {}
        for returning in (False, True):
            group = [r for r in row["launches"] if r["existing"] == returning]
            for k in sorted(set().union(*(r.keys() for r in group))):
                if k.endswith("_ms") and all(k in r for r in group):
                    row["summary"][("return_" if returning else "setup_") + k] = stats(
                        [v for r in group for v in (r[k] if isinstance(r[k], list) else [r[k]])])
        save()
        shutil.rmtree(folder)


def temporary_bytes(folder):
    """Logical size of regular files in this launch's private temporary directory."""
    total = 0
    with os.scandir(folder) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
            elif stat.S_ISDIR(info.st_mode):
                total += temporary_bytes(entry.path)
    return total


def observe(command, env, folder, root, settings, src, event, args, stream, save, failures):
    """Leave the application untouched. Observe an actual report and watch, then simulate a process exit."""
    from telemetry import Meter
    import psutil
    output = settings/"Reports"/"shift.json"
    watch = root/"watch"/"now.json"
    for path in (output, watch):
        if path.exists():
            path.unlink()
    temporary = None
    if args.workload == "tk-open" and args.package:
        # One-file builds may expand their runtime into scratch. Measure it
        # outside both timers. Never walk a shared system temporary directory.
        temporary = folder / "tmp"
        temporary.mkdir()
        env = dict(env, TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
    start = clock()
    process = subprocess.Popen(command, env=env, cwd=folder)
    event["existing"] = True
    try:
        meter = Meter(regions=bool(stream), station=process.pid)
        while not (output.exists() and watch.exists()):
            if process.poll() is not None or clock()-start > 90:
                raise RuntimeError("No local desktop report or watch from the test process")
            time.sleep(.01)
        event["report_ms"] = (clock()-start)*1000
        assert json.loads(output.read_bytes())["job"] == "stack"
        assert not json.loads(watch.read_bytes())["problems"]
        if args.workload == "tk-idle":
            # Exclude launch from the five quiet minutes. Start with a fresh sample.
            event["startup_resources"] = meter.finish()
            meter = Meter(regions=True, station=process.pid)
            while time.monotonic()-meter.t0 < args.seconds:
                time.sleep(max(0, min(5, meter.t0+args.seconds-time.monotonic())))
                room(root, 16*MIB)
                if process.poll() is not None:
                    raise RuntimeError("Desktop closed during the idle run")
                meter.sample()
            assert not json.loads(watch.read_bytes())["problems"]
        elif stream:
            event["startup_resources"] = meter.finish()
            meter = Meter(regions=True, station=process.pid)
            standalone_shift(process, meter, output, root, env, src, event, args, save)
        event["resources"] = meter.finish()
        if temporary:
            event["running_tmp_bytes"] = temporary_bytes(temporary)
    finally:
        closing = clock()
        if process.poll() is None:
            # Stop only this test's process tree. Let a one-file bootloader clean up its own files.
            family = psutil.Process(process.pid).children(recursive=True)
            for child in reversed(family):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            if not family:
                process.terminate()
            if not exited(process, 8, failures, "desktop after injected exit"):
                event["forced_cleanup"] = True
                for child in family:
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                process.kill()
                process.wait(timeout=10)
        event["exit_injected"] = True
        event["terminate_ms"] = (clock()-closing)*1000
        if temporary:
            event["left_tmp_bytes"] = temporary_bytes(temporary)
            shutil.rmtree(temporary)


def windows_cpu_ms(child):
    """User and kernel time of this completed CLI process. No polling or PID reuse."""
    import ctypes
    handle = getattr(child, "_handle", None)  # CPython Popen keeps its process handle until destruction.
    if handle is None:
        return None
    creation, exit_time, kernel, user = (ctypes.c_uint64() for _ in range(4))
    if ctypes.windll.kernel32.GetProcessTimes(
            ctypes.c_void_p(int(handle)), ctypes.byref(creation), ctypes.byref(exit_time),
            ctypes.byref(kernel), ctypes.byref(user)):
        return (kernel.value+user.value)/10000
    return None


def record_job(src, env, finding):
    before = os.times()
    with subprocess.Popen([sys.executable, str(src/"fullshift"), "record"], cwd=src, env=env,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as child:
        try:
            _, error = child.communicate(json.dumps(finding), timeout=60)
        except BaseException:
            child.kill()
            child.communicate()
            raise
        assert child.returncode == 0, error[-500:]
        if os.name == "nt":
            return windows_cpu_ms(child)
    after = os.times()
    return (after.children_user+after.children_system-before.children_user-before.children_system)*1000


def standalone_shift(process, meter, output, root, env, src, event, args, save):
    (root/"jobs").mkdir()
    (root/"jobs"/"stack.json").write_text(json.dumps({
        "id": "stack", "title": "Stack all cubes", "proof": "One tower", "reject": "Loose cubes",
        "description": "Stack all cubes."}), encoding="utf-8")
    expected = {}
    events = event["observations"] = []
    begin, wall = clock(), time.time()
    event["started"] = wall
    log = args.output.with_suffix(".samples.jsonl.gz")
    reported = 0
    last_report = None
    ages = []
    issues = Counter()

    def inspect():
        nonlocal reported, last_report
        seen = (root/"watch"/"now.json")
        ages.append((time.time()-seen.stat().st_mtime)*1000)
        for key in json.loads(seen.read_bytes())["problems"]:
            issues[str(key)] += 1
        stamp = output.stat().st_mtime_ns
        if stamp != last_report:
            last_report = stamp
            page = json.loads(output.read_bytes())
            total = sum(r[k] for r in [page["current"], *page["history"]] if r
                        for k in ("delivered", "failed", "pending"))
            if total < reported or total > len(events):
                raise AssertionError(f"Unexpected reported count {total}, previously {reported}, saved {len(events)}")
            for job in events[reported:total]:
                # File timestamps keep the 5 s health sampling interval out of this measurement.
                job["record_to_report_ms"] = (stamp-job["command_ns"])/1e6
            reported = total

    def wait(until):
        while clock() < until:
            if process.poll() is not None:
                raise RuntimeError("Monitor closed during shift")
            if time.monotonic()-meter.t0-meter.rows[-1]["at_s"] >= 5:
                room(root, 16*MIB)
                if meter.request():
                    inspect()
            time.sleep(min(.5, max(0, until-clock())))
    for i in range(1, args.attempts+1):
        due = begin+(i-1)*args.period
        wait(due)
        room(root, 8*MIB)
        verdict = "cannot tell" if i % 23 == 0 else "not delivered" if i % 11 == 0 else "delivered"
        generating, cpu = clock(), time.process_time()
        photos, hashes = evidence(root, i, verdict, args.views, args.height)
        fixture_ms, fixture_cpu_ms = (clock()-generating)*1000, (time.process_time()-cpu)*1000
        name = f"synthetic-{i}"
        finding = dict(attempt=name, job="stack", ended=datetime.now(timezone.utc).isoformat(),
                       source="synthetic", checked_by="benchmark", **photos, verdict=verdict,
                       facts={"order": name}, because=["Synthetic fixture answer"])
        expected[name] = (verdict, hashes)
        start = clock()
        command_ns = time.time_ns()
        child_ms = record_job(src, env, finding)
        elapsed = clock()-start
        command = dict(n=i, input_ms=(start-due)*1000, record_ms=elapsed*1000, command_ns=command_ns, verdict=verdict,
                       fixture_ms=fixture_ms, fixture_cpu_ms=fixture_cpu_ms, scheduled_to_saved_ms=(clock()-due)*1000)
        if child_ms is not None:
            command["cli_cpu_ms"] = child_ms
        events.append(command)
        now = time.time()
        difference = (now-wall) - (clock()-begin)
        event["max_clock_difference_s"] = max(event.get("max_clock_difference_s", 0), abs(difference))
        with gzip.open(log, "at", encoding="utf-8") as out:
            out.write(json.dumps(dict(attempt=i, time=now, clock_difference_s=difference,
                                      batch={}, command=command, reported=reported,
                                      resources=meter.rows[-1]), separators=(",", ":"))+"\n")
        if i % 5 == 0:
            save()
        print(f"{i}/{args.attempts} saved, elapsed={clock()-begin:.2f}s", flush=True)
    wait(begin+args.period*args.attempts)
    event["timer_seconds"] = clock()-begin
    event["wall_seconds"] = time.time()-wall
    event["fixture_cpu_s"] = sum(e["fixture_cpu_ms"] for e in events)/1000
    if all("cli_cpu_ms" in e for e in events):
        event["cli_cpu_s"] = sum(e["cli_cpu_ms"] for e in events)/1000
    event["record_time"] = stats([v["record_ms"] for v in events])
    actual = {}
    for record in (root/"records").glob("*/record.json"):
        saved = json.loads(record.read_bytes())
        hashes = {}
        for p in saved["pictures"]:
            digest = hashlib.sha256((record.parent/p["file"]).read_bytes()).hexdigest()
            assert p["sha256"] == digest
            hashes[(p["when"], p["view"])] = digest
        assert len(saved["pictures"]) == 2*args.views and saved["attempt"] not in actual and not saved.get("decision")
        if not args.views:
            assert saved["settled_by"] == "machine" and saved["reading"]
        actual[saved["attempt"]] = (saved["verdict"], hashes)
    assert actual == expected
    event["correct"] = len(actual)
    event["photos"] = 2*args.views*len(actual)
    event["bytes"] = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    event["expected"] = Counter(v[0] for v in expected.values())
    until = clock()+45
    while True:
        report = json.loads(output.read_bytes())
        totals = event["totals"] = {k: sum(r[k] for r in [report["current"], *report["history"]] if r)
                                    for k in ("delivered", "failed", "pending")}
        if sum(totals.values()) == len(actual) or clock() >= until:
            break
        wait(clock()+.5)
    inspect()
    event["watch_age_ms"] = ages
    event["watch_problems"] = dict(issues)
    event["record_to_report"] = stats([e["record_to_report_ms"] for e in events])
    # A suspended run is invalid, but first retain its record and photo
    # reconciliation, including the on-screen totals after the interruption.
    save()
    assert max(event["max_clock_difference_s"], abs(event["wall_seconds"]-event["timer_seconds"])) <= 2, "Wall clock and monotonic time diverged"
    assert reported == len(events) and not issues
    assert [totals[k] for k in ("delivered", "failed", "pending")] == [
        event["expected"][k] for k in ("delivered", "not delivered", "cannot tell")]
