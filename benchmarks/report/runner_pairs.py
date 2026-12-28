"""Run paired source or packaged workloads together on a disposable desktop."""
import argparse
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from native import archive_build
from pair import BENCH, revision


def workloads(plan, through, browser):
    """Each entry is run in three alternating pairs on this same host."""
    if plan == "history":
        yield None, "metadata", ["state", "--samples", "34", "--profile"]
        yield None, "reports", ["standalone", "--samples", "34", "--through", through, "--profile"]
        yield None, "images", ["state", "--samples", "34", "--profile", "--images"]
    elif plan == "packages":
        ui = ["--via-icon", "--browser", browser]
        bounded = ["--limit-inspector"] if browser in ("chromium", "chrome", "msedge") else []
        yield "managed", "launch", ["launch", "--samples", "4", *ui]
        yield "managed", "active", ["browser", "--timing", "signal", "--views", "2", "--height", "720",
                                    "--attempts", "34", "--period", "6", "--samples", "34", *ui, *bounded]
        yield "standalone", "desktop", ["tk-open", "--attempts", "4", "--sizes", "0", "480", "--through", through]
        yield "standalone", "cli", ["tk-run", "--attempts", "34", "--period", "4", "--views", "2",
                                    "--height", "720", "--samples", "34"]


def measure(plan, before, after, out, browser):
    python = [sys.executable, "-B"]
    through = datetime.now(timezone.utc).isoformat(timespec="seconds")
    failed = []
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="station-pairs-") as tmp:
        packages = {}
        for edition, name, args in workloads(plan, through, browser):
            if edition and edition not in packages:
                packages[edition] = None
                folders = [Path(tmp) / (edition + suffix) for suffix in ("-a", "-b")]
                for rev, folder in zip((before, after), folders):
                    print("Build", edition, rev, flush=True)
                    build = subprocess.run([*python, str(BENCH / "build.py"), edition,
                                            "--revision", rev, "--output", str(folder)])
                    archive_build(folder, out / folder.name)
                    if build.returncode:
                        failed.append(folder.name)
                        break
                else:
                    packages[edition] = ["--packages", *map(str, folders)]
            if edition and not packages[edition]:
                continue
            print("Compare", name, flush=True)
            result = subprocess.run([*python, str(BENCH / "report" / "pair.py"), "--before", before,
                                     "--after", after, "--output", str(out / name), *packages.get(edition, ()), *args])
            if result.returncode:
                failed.append(name)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", choices=("history", "packages"))
    parser.add_argument("--before", required=True, help="Full SHA of a trusted ancestor of this checkout")
    parser.add_argument("--output", required=True, type=Path, help="New folder outside the checkout")
    parser.add_argument("--browser", default="chromium", choices=("chromium", "chrome", "msedge", "firefox", "webkit"))
    args = parser.parse_args()
    after = revision("HEAD")
    if not re.fullmatch("[0-9a-f]{40}", args.before) or args.before == after:
        parser.error("Supply the full SHA of a different, earlier commit")
    subprocess.run(["git", "-C", str(BENCH.parent), "merge-base", "--is-ancestor", args.before, after], check=True)
    failed = measure(args.plan, args.before, after, args.output.resolve(), args.browser)
    if failed:
        raise SystemExit("Failed comparisons: " + ", ".join(failed))


if __name__ == "__main__":
    main()
