"""Offline performance driver. Run from any checkout, including against an earlier Git revision."""
import argparse
import contextlib
import hashlib
import io
import json
import math
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SEED = 7255362
MIB = 1024 ** 2


def server_diagnostics(path):
    """Classify the test server's errors without copying its log, messages or paths into results."""
    kinds = {"page", "PermissionError", "FileNotFoundError", "FileExistsError", "OSError", "TimeoutError",
             "ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError", "ValueError", "KeyError",
             "RuntimeError", "TypeError", "AttributeError", "JSONDecodeError", "AssertionError", "Trouble"}
    try:
        with path.open("rb") as log:
            lines = log.read(2 * MIB).decode("utf-8", errors="replace").splitlines()
    except FileNotFoundError:
        return []
    except OSError:
        return ["unreadable"]
    return sorted(kinds.intersection(line.partition(":")[0] for line in lines)) or ["unknown"]


@contextlib.contextmanager
def defer_interrupt():
    """Let the synchronous browser driver return from its event loop before unwinding."""
    requested = False

    def request(signum, frame):
        nonlocal requested
        requested = True

    def check():
        if requested:
            raise KeyboardInterrupt

    previous = signal.signal(signal.SIGINT, request)
    try:
        yield check
    finally:
        signal.signal(signal.SIGINT, previous)
    check()


def exited(process, seconds, failures, role, timeout_error=subprocess.TimeoutExpired):
    """Count teardown timeouts even if the driver subsequently reaps the child."""
    try:
        process.wait(timeout=seconds)
    except timeout_error:
        failures.append(f"Timed out after {seconds} s waiting for {role} to exit")
        return False
    return True


def command(*args):
    try:
        return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=8, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def git(*args):
    return command("git", "-C", str(ROOT), *args)


def describe():
    cpu, memory, power, disk = platform.processor(), None, None, None
    if sys.platform == "darwin":
        cpu = command("sysctl", "-n", "machdep.cpu.brand_string")
        memory = int(command("sysctl", "-n", "hw.memsize") or 0) or None
        power = [(command("pmset", "-g", "batt") or "").split("\n")[0]]
        power += [s.strip() for s in (command("pmset", "-g") or "").splitlines() if "lowpowermode" in s]
        disk = [s.strip() for s in (command("diskutil", "info", str(Path(tempfile.gettempdir()).anchor)) or "").splitlines()
                if "Solid State" in s or "File System Personality" in s]
    elif sys.platform.startswith("linux"):
        cpu = next((s.split(":")[-1].strip() for s in Path("/proc/cpuinfo").read_text().splitlines()
                    if "model name" in s), cpu)
        memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        disk = command("lsblk", "-ndo", "TYPE,ROTA")
        governor = Path("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor")
        if governor.is_file():
            power = governor.read_text().strip()
    elif sys.platform == "win32":
        power = command("powercfg", "/getactivescheme")
        memory = command("powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory")
        disk = command("powershell", "-NoProfile", "-Command", "(Get-PhysicalDisk).MediaType")
    return dict(os=platform.platform(), arch=platform.machine(), cpu=cpu, logical=os.cpu_count(),
                ram_bytes=memory, power=power, disk=disk, python=platform.python_version(),
                free_bytes=shutil.disk_usage(tempfile.gettempdir()).free,
                load=os.getloadavg() if hasattr(os, "getloadavg") else None)


def stats(values):
    if not values:
        return {"n": 0}
    ordered = sorted(values)
    median = statistics.median(ordered)
    return dict(n=len(values), median=median, mad=statistics.median(abs(v-median) for v in ordered),
                p95=ordered[math.ceil(.95*len(values))-1], p99=ordered[math.ceil(.99*len(values))-1],
                worst=max(values), first=values[0], mean=statistics.fmean(values))


def measure(function, count=1, *, prepare=None):
    wall, cpu, children = [], [], []
    def child_time():
        clocks = os.times()
        return clocks.children_user + clocks.children_system
    for _ in range(count):
        if prepare:
            prepare()
        child = child_time()
        start, before = time.perf_counter_ns(), time.process_time_ns()
        result = function()
        cpu.append((time.process_time_ns()-before)/1e6)
        wall.append((time.perf_counter_ns()-start)/1e6)
        if os.name == "posix":
            children.append((child_time()-child)*1000)
    return result, dict(wall_ms=wall, cpu_ms=cpu, child_cpu_ms=children or None, summary=stats(wall))


def room(path, extra=0):
    if shutil.disk_usage(path).free < 1536*MIB + extra:
        raise RuntimeError("Insufficient space for isolated scratch and 1.5 GiB reserve")


def native_home(folder):
    # Create regular private scratch directories first. Otherwise macOS can
    # assign its special home-folder ACLs when a browser first asks for them.
    for name in ("Library/Application Support", "Downloads", "Documents"):
        (folder/name).mkdir(mode=0o700, parents=True, exist_ok=True)
    return str(folder)


def isolate(home):
    for key in list(os.environ):
        if key.upper().startswith(("FULLSHIFT_", "FLEET_", "STATION_", "AWS_", "GOOGLE_", "OPENAI_", "GEMINI_")):
            del os.environ[key]
    if sys.platform == "darwin":
        cache = Path.home() / "Library" / "Caches"
        # AppKit can resolve the account home independently of HOME.
        os.environ["CFFIXED_USER_HOME"] = native_home(home)
    elif sys.platform == "win32":
        cache = Path(os.environ["LOCALAPPDATA"])
    else:
        cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(cache / "ms-playwright"))
    os.environ.update(HOME=str(home), USERPROFILE=str(home), FULLSHIFT_HOME=str(home / "cli"),
                      FULLSHIFT_STATIONS=str(home / "stations"), FULLSHIFT_APP_HOME=str(home / "app"),
                      FULLSHIFT_ADDRESS="http://127.0.0.1:9/api/fleet", NO_PROXY="*", PYTHONDONTWRITEBYTECODE="1")
    (home / "cli").mkdir()
    sys.dont_write_bytecode = True

    def local(event, args):
        if event in ("socket.connect", "socket.bind", "socket.sendto", "socket.getaddrinfo"):
            address = args[0] if event == "socket.getaddrinfo" else args[-1]
            host = address if event == "socket.getaddrinfo" else address[0] if isinstance(address, tuple) else None
            if host and host not in ("127.0.0.1", "::1", "localhost", b"127.0.0.1", b"localhost"):
                raise PermissionError("Only loopback test services are allowed")
        if event == "open" and isinstance(args[0], str) and args[0].startswith(("/dev/tty.", "/dev/cu.", "/dev/video")):
            raise PermissionError("No device access in benchmarks")
    sys.addaudithook(local)


@contextlib.contextmanager
def revision(ref, home):
    if not ref:
        yield ROOT, git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
        return
    sha = git("rev-parse", "--verify", "--end-of-options", ref+"^{commit}")
    if not sha:
        raise ValueError("Expected a trusted local Station revision")
    src = home / "source"
    data = subprocess.check_output(["git", "-C", str(ROOT), "archive", "--format=zip", sha])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(src)
    yield src, sha, False


def parse():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("workload", choices=("quick", "state", "open", "background", "overlap", "sequence", "maintenance", "standalone", "exports", "incidents", "tk-incidents", "record", "imports", "receipts", "interfaces", "rtsp", "photos", "local-http", "uploads", "drain", "retry", "edges", "setup", "gallery", "browser", "shift", "idle", "look",
                                             "control", "watch", "launch", "outage", "vision", "drift", "worker", "tk", "tk-open", "tk-idle", "tk-shift", "tk-run"))
    parser.add_argument("--revision", help="Trusted local commit to test with this version of the harness")
    parser.add_argument("--output", type=Path, required=True, help="New JSON file outside the application")
    parser.add_argument("--samples", type=int, default=10)
    parser.add_argument("--sizes", type=int, nargs="+", default=[0, 480, 2000, 10000])
    parser.add_argument("--images", action="store_true")
    parser.add_argument("--after-import", action="store_true",
                        help="Recheck a just-imported history before each sequence number reservation")
    parser.add_argument("--coarse", action="store_true",
                        help="Simulate identical timestamps on managed run files in state, overlap or sequence")
    parser.add_argument("--incident-age", choices=("natural", "recent", "settled"), default="natural",
                        help="Watch history fixture age. Force the incident reader to recheck bytes or wait before first read.")
    parser.add_argument("--same-day", action="store_true", help="Put the entire standalone report on one local day")
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--browser", choices=("chromium", "firefox", "webkit", "chrome", "msedge"), default="chromium")
    parser.add_argument("--texture", choices=("fixed", "scheduled"), default="fixed",
                        help="Keep the work surface per camera, or replay the original draw-order stress test")
    parser.add_argument("--views", type=int, choices=(0, 1, 2, 3, 4), default=2)
    parser.add_argument("--height", type=int, choices=(720, 1080), default=720)
    parser.add_argument("--attempts", type=int, default=3)
    parser.add_argument("--period", type=float, default=12)
    parser.add_argument("--seconds", type=int, default=300)
    parser.add_argument("--identical", action="store_true",
                        help="On watch or control, send identical pictures at 30 fps to exercise the full freeze check")
    parser.add_argument("--close-each", action="store_true", help="Use an HTTP/1.0 receiver in drain")
    parser.add_argument("--pair-delay", type=float, default=0, help="Time a simulated failed connection instead of Watch in tk (seconds)")
    parser.add_argument("--through", help="Fix the last standalone or imported record (ISO 8601 with UTC offset)")
    parser.add_argument("--limit-inspector", action="store_true", help="Cap the Chromium debugger's stored HTTP bodies during job trials")
    parser.add_argument("--via-icon", action="store_true", help="Test the packaged entry point and intercept its browser handoff")
    parser.add_argument("--package", type=Path, help="Launcher built from the measured source. See README for the test-only tk hook.")
    parser.add_argument("--timing", choices=("camera", "signal", "loss", "reconnect", "loss-reset"), default="camera")
    parser.add_argument("--side-lag-ms", type=int, default=0,
                        help="Hold the previous tray on one synthetic camera after ready, up to 500 ms")
    parser.add_argument("--signal-tail", choices=("ready", "cut"),
                        help="Observe 14 s after a browser trial while idle or disconnected")
    parser.add_argument("--with-housekeeping", action="store_true",
                        help="Run the server's background wait alongside the edges measurement")
    parser.add_argument("--b-frames", type=int, choices=(0, 1, 2, 3), default=0, help="Maximum B-frames between references in the RTSP fixture")
    parser.add_argument("--renderer-slowdown", type=int, choices=(1, 2, 4, 6, 8), default=1,
                        help="Synthetic slowdown of the disposable Chromium renderer during a short browser trial")
    args = parser.parse_args()
    if args.renderer_slowdown != 1 and (args.workload != "browser" or not args.limit_inspector):
        parser.error("--renderer-slowdown needs browser with --limit-inspector")
    if args.side_lag_ms or args.signal_tail:
        if args.workload != "browser" or args.timing != "signal":
            parser.error("Tray diagnostics need browser --timing signal")
        if not 0 <= args.side_lag_ms <= 500 or (args.side_lag_ms and args.views < 2):
            parser.error("Use 1–500 ms of side lag with two or more cameras")
    if args.with_housekeeping and args.workload != "edges":
        parser.error("--with-housekeeping applies to edges only")
    if args.b_frames and args.workload != "rtsp":
        parser.error("--b-frames applies to rtsp only")
    if not (1 <= args.samples <= 10000 and 1 <= args.attempts <= 480 and args.period >= 1
            and 1 <= args.seconds <= 28800 and all(0 <= n <= 10000 for n in args.sizes)):
        parser.error("Out of range for the bounded fixtures")
    if args.workload in ("incidents", "tk-incidents", "receipts") and args.package:
        parser.error("These reader measurements use a source revision")
    if args.close_each and args.workload != "drain":
        parser.error("--close-each applies to drain")
    if args.workload in ("photos", "local-http") and (args.samples > 120 or args.package):
        parser.error("Use a source build and up to 120 practice runs per batch for photos or local-http")
    if args.workload == "rtsp":
        if args.package or args.samples > 120:
            parser.error("Use a source build and up to 120 snapshots per RTSP batch")
        args.views = 1
    if args.workload == "retry" and args.samples > 48:
        parser.error("Use up to 48 ten-job outages per batch")
    if args.workload == "drain" and args.samples*args.attempts > 480:
        parser.error("Use up to 480 queued jobs total per trial")
    if args.pair_delay and (args.workload != "tk" or not .01 <= args.pair_delay <= 1.5):
        parser.error("Use a 0.01–1.5 s synthetic link with tk only")
    if not args.views and args.workload not in ("tk-run", "record"):
        parser.error("Use zero views with tk-run or record for independently settled work")
    if args.workload == "exports" and (args.package or args.samples > 120):
        parser.error("Use a source build and at most 120 summary and archive exports per batch")
    if args.same_day and args.workload not in ("standalone", "exports", "record"):
        parser.error("--same-day is for standalone reports")
    if args.workload == "record" and args.samples > 480:
        parser.error("At most 480 CLI attempts in one batch")
    if args.through is not None:
        if args.workload not in ("standalone", "exports", "record", "imports", "receipts", "tk", "tk-open"):
            parser.error("--through applies to standalone, exports, record, imports, receipts, tk and tk-open")
        try:
            through = datetime.fromisoformat(args.through)
        except ValueError:
            parser.error("Invalid --through timestamp")
        if through.tzinfo is None or through > datetime.now(timezone.utc) or through.year < 2000:
            parser.error("Pass an observed time since 2000 with an explicit UTC offset")
        args.through = through.astimezone(timezone.utc).replace(microsecond=0).isoformat()
    if args.workload == "setup":
        args.views, args.timing = 3, "camera"
    if args.workload == "tk-shift":
        args.attempts, args.period, args.views, args.height = 480, 60, 2, 720
    if args.workload in ("shift", "outage"):
        args.views, args.height, args.period, args.timing = 2, 720, 60, "signal"
        args.attempts = 480 if args.workload == "shift" else 16
    if args.workload == "quick":
        args.sizes = [0, 480]
    if args.incident_age != "natural" and args.workload not in ("incidents", "tk-incidents"):
        parser.error("--incident-age supports incidents and tk-incidents only")
    if args.after_import and args.workload != "sequence":
        parser.error("--after-import supports sequence only")
    if args.identical and (args.workload not in ("control", "watch") or args.texture != "fixed" or args.seconds < 8):
        parser.error("--identical needs watch or control, a fixed texture and at least 8 seconds")
    if args.coarse and args.workload not in ("state", "overlap", "sequence"):
        parser.error("--coarse supports state, overlap and sequence only")
    if args.limit_inspector and (args.workload not in ("browser", "shift", "outage") or args.profile
                                 or args.browser not in ("chromium", "chrome", "msedge")):
        parser.error("--limit-inspector needs Chromium job trials without --profile")
    if args.via_icon and (not args.package or args.workload not in ("launch", "idle", "watch", "look", "setup", "gallery", "browser", "shift", "outage")):
        parser.error("--via-icon needs --package and a managed UI test")
    if args.package:
        args.package = args.package.resolve(strict=True)
        if args.package.is_dir():
            manifest = json.loads((args.package/"benchmark-build.json").read_bytes())
            expected = "standalone" if args.workload.startswith("tk") else "managed"
            if manifest["edition"] != expected or manifest["instrumented"] != (args.workload == "tk"):
                parser.error("Use the matching edition and only use instrumented builds for tk")
            if args.revision and git("rev-parse", "--verify", "--end-of-options", args.revision+"^{commit}") != manifest["commit"]:
                parser.error("Build and source revisions differ")
            args.revision = manifest["commit"]
            launcher = (args.package/manifest["executable"]).resolve(strict=True)
            if args.package not in launcher.parents:
                parser.error("Launcher outside the benchmark build")
            args.package = launcher
    args.output = args.output.resolve()
    if args.output.exists() or args.output.with_suffix(".samples.jsonl.gz").exists():
        parser.error("Use a fresh output file")
    return args


def main():
    if not __debug__:
        raise RuntimeError("Keep assertions enabled for benchmark correctness checks")
    args = parse()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    room(tempfile.gettempdir(), 128*MIB)
    suite = hashlib.sha256()
    for path in [*sorted(HERE.iterdir()), ROOT / "next/tests/browser/cameras.js"]:
        if path.suffix in (".py", ".js"):
            suite.update(path.read_bytes())
    report = dict(seed=SEED, suite=suite.hexdigest(), host=describe(), started=datetime.now(timezone.utc).isoformat(),
                  settings={k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items() if k != "output"},
                  failures=[], measurements={}, packaged=bool(args.package))

    def save():
        part = args.output.with_suffix(".part")
        part.write_text(json.dumps(report, indent=1, allow_nan=False)+"\n", encoding="utf-8")
        part.replace(args.output)
    try:
        with tempfile.TemporaryDirectory(prefix="station-perf-") as folder:
            home = Path(folder).resolve()
            with revision(args.revision, home) as (src, sha, dirty):
                report.update(commit=sha, dirty=dirty)
                save()
                isolate(home)
                sys.path[:0] = [str(src / "next"), str(src)]
                if args.workload in ("quick", "state", "open", "background", "overlap", "sequence", "maintenance", "standalone", "exports", "uploads", "worker"):
                    from workloads import exercise
                elif args.workload in ("incidents", "tk-incidents"):
                    from incident_history import exercise
                elif args.workload == "photos":
                    from photos import exercise
                elif args.workload == "local-http":
                    from transport import exercise
                elif args.workload == "edges":
                    from edges import exercise
                elif args.workload == "retry":
                    from drain import retry as exercise
                elif args.workload == "drain":
                    from drain import exercise
                elif args.workload == "record":
                    from record_cli import exercise
                elif args.workload == "rtsp":
                    from rtsp import exercise
                elif args.workload == "interfaces":
                    from interfaces import exercise
                elif args.workload == "receipts":
                    from imports import receipts as exercise
                elif args.workload == "imports":
                    from imports import exercise
                elif args.workload.startswith("tk"):
                    from tkbench import exercise
                else:
                    from browser import exercise
                exercise(args, src, home, report, save)
                if not report["measurements"]:
                    raise RuntimeError("No measurements for " + args.workload)
                if args.package:
                    from build import contents, digest
                    report["launcher_sha256"] = digest(args.package)
                    for parent in list(args.package.parents)[:4]:
                        metadata = parent / "benchmark-build.json"
                        if metadata.is_file():
                            built = json.loads(metadata.read_bytes())
                            if "content_sha256" in built:
                                observed = contents(args.package, built["layout"])
                                if any(v != built[k] for k, v in observed.items()):
                                    report["failures"].append("Packaged files changed")
                            if (built["sha256"] != report["launcher_sha256"] or built["commit"] != sha
                                    or built["instrumented"] != (args.workload == "tk")):
                                report["failures"].append("Build does not match manifest or source")
                            report["build"] = built
                            break
    except BaseException:
        report["failures"].append(traceback.format_exc()[-4000:])
        raise
    finally:
        report["ended"] = datetime.now(timezone.utc).isoformat()
        save()
    print(args.output, flush=True)
    if report["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
