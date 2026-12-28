"""Packaged smoke test or full shift, with short-lived builds and retained machine-readable results."""
import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from pair import BENCH, revision
from verify import evaluate


def machine(system, architecture):
    os_name = {"darwin": "macos", "win32": "windows", "linux": "linux"}.get(system, system)
    cpu = architecture.lower()
    arch = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64"}.get(cpu, cpu)
    return os_name+"-"+arch


def archive_build(build, output):
    """Retain diagnostics from a disposable build even when PyInstaller failed."""
    output.mkdir()
    for name in ("build.log", "benchmark-build.json"):
        if (build/name).is_file():
            shutil.copyfile(build/name, output/name)


def jobs(mode, limit_inspector=False):
    inspector = ["--limit-inspector"] if limit_inspector else []
    if mode == "managed":
        yield "managed", "launch", ["--samples", "10"]
        yield "managed", "idle", ["--seconds", "300"]
        yield "managed", "shift", inspector.copy()
        yield "managed", "outage", inspector.copy()
    elif mode == "standalone":
        yield "standalone", "tk-open", ["--sizes", "0", "480", "--attempts", "10"]
        yield "standalone", "tk-idle", ["--seconds", "300"]
        yield "standalone", "tk-shift", []
    else:
        yield "managed", "launch", ["--samples", "3"]
        yield "managed", "setup", []
        yield "managed", "browser", ["--timing", "signal", "--attempts", "4", "--samples", "10"]
        yield "managed", "browser", ["--timing", "camera", "--attempts", "4", "--period", "14", "--samples", "10"]
        yield "standalone", "tk-open", ["--sizes", "0", "480", "--attempts", "2"]
        yield "standalone", "tk-run", ["--attempts", "5", "--period", "8"]
        yield "probe", "tk", ["--sizes", "0", "480", "--samples", "5", "--attempts", "2"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("smoke", "managed", "standalone"))
    parser.add_argument("--revision", type=revision, default="HEAD")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser", choices=("chromium", "chrome", "msedge", "firefox", "webkit"), default="chromium")
    parser.add_argument("--expected-host", help="Reject a mismatched runner OS or process architecture")
    parser.add_argument("--serve", action="store_true", help="Use a test server on an ephemeral port instead of the no-argument launcher")
    parser.add_argument("--limit-inspector", action="store_true",
                        help="Bound Chromium debugger copies of requests during managed shift and outage")
    args = parser.parse_args()
    if args.limit_inspector and (args.mode != "managed" or args.browser not in ("chromium", "chrome", "msedge")):
        parser.error("--limit-inspector requires managed mode with a Chromium browser")
    host = machine(sys.platform, platform.machine())
    if args.expected_host and args.expected_host != host:
        parser.error(f"Expected {args.expected_host}, observed {host}")
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    results, checks = [], {}
    def run(script, words):
        command = [sys.executable, "-B", str(BENCH/script), *words, "--revision", args.revision]
        print(*command, flush=True)
        code = subprocess.call(command)
        results.append(dict(command=command, status=code, host=host))
        (out/"status.json").write_text(json.dumps(results, indent=1)+"\n", encoding="utf-8")
        return code == 0
    with tempfile.TemporaryDirectory(prefix="station-launchers-") as td:
        builds = {}
        for n, (kind, workload, words) in enumerate(jobs(args.mode, args.limit_inspector), 1):
            folder = Path(td)/kind
            if kind not in builds:
                flags = ["standalone", "--tk-probe"] if kind == "probe" else [kind]
                try:
                    builds[kind] = run("build.py", [*flags, "--output", str(folder)])
                finally:
                    archive_build(folder, out/(kind+"-build"))
            if not builds[kind]:
                continue
            if kind == "managed":
                words.extend(["--browser", args.browser])
                if not args.serve and sys.platform in ("darwin", "linux", "win32"):
                    words.append("--via-icon")
            target = out/f"{n}-{workload}.json"
            run("run.py", [workload, "--package", str(folder), *words, "--output", str(target)])
            if target.is_file():
                result = json.loads(target.read_bytes())
                if result.get("commit"):
                    checks[target.name] = evaluate(result)
                    (out/"checks.json").write_text(json.dumps(checks, indent=1, allow_nan=False)+"\n", encoding="utf-8")
    if any(row["status"] for row in results):
        raise SystemExit("Failed stages recorded in status.json")


if __name__ == "__main__":
    main()
