"""Run the same offline driver in AB, BA, AB order and retain failed trials."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from compare import compare

BENCH = Path(__file__).resolve().parents[1]


def revision(value):
    return subprocess.check_output(["git", "-C", str(BENCH.parent), "rev-parse",
                                    "--verify", "--end-of-options", value+"^{commit}"], text=True).strip()


def plan(rounds):
    for n in range(1, rounds+1):
        for side in ("ab" if n % 2 else "ba"):
            yield side, n


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--before", required=True, type=revision)
    cli.add_argument("--after", default="HEAD", type=revision)
    cli.add_argument("--packages", nargs=2, type=Path, metavar=("BEFORE", "AFTER"),
                     help="Build folders created by build.py")
    cli.add_argument("--rounds", type=int, default=3, choices=range(3, 11))
    cli.add_argument("--output", type=Path, required=True, help="New folder outside Station")
    cli.add_argument("workload")
    cli.add_argument("arguments", nargs=argparse.REMAINDER, help="Options for benchmarks/run.py")
    args = cli.parse_args()
    if any(arg.split("=")[0] in ("--revision", "--output", "--package") for arg in args.arguments):
        cli.error("Specify the revisions, package folders and output before the workload")
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    records = {"a": [], "b": []}
    packages = dict(zip("ab", args.packages or []))
    revisions = {"a": args.before, "b": args.after}
    failures = []
    for side, n in plan(args.rounds):
        if min(shutil.disk_usage(place).free for place in (root, tempfile.gettempdir())) < 1664*1024**2:
            raise RuntimeError("Stopping before the 1.5 GiB scratch reserve. Prior results retained.")
        path = root/f"{side}{n}.json"
        command = [sys.executable, "-B", str(BENCH/"run.py"), args.workload, *args.arguments,
                   "--revision", revisions[side], "--output", str(path)]
        if side in packages:
            command += ["--package", str(packages[side].resolve(strict=True))]
        print(path.name, revisions[side], flush=True)
        with path.with_suffix(".log").open("x", encoding="utf-8") as stream:
            print(json.dumps(command), file=stream, flush=True)
            outcome = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
        if not path.is_file():
            raise RuntimeError(f"No result for {path.name}. Check its log.")
        if outcome.returncode:
            failures.append(f"{path.name} exited {outcome.returncode}")
        records[side].append(path)
    result = compare(records["a"], records["b"])
    result["issues"].extend(failures)
    report = root/"comparison.json"
    report.write_text(json.dumps(result, indent=1, allow_nan=False)+"\n", encoding="utf-8")
    print(report)
    if result["issues"]:
        raise SystemExit("Inconclusive comparison. See issues and individual logs.")


if __name__ == "__main__":
    main()
