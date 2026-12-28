"""Run the same offline driver in AB, BA, AB order and retain failed trials."""
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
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


def build_trial(path, stream, revision, edition):
    """Keep each build's manifest and compiler log, without retaining six copies of the app."""
    suite = hashlib.sha256()
    for source in (Path(__file__), BENCH/"run.py", BENCH/"build.py"):
        suite.update(source.read_bytes())
    start = datetime.now(timezone.utc).isoformat()
    with tempfile.TemporaryDirectory(prefix="station-package-") as folder:
        output = Path(folder)/"package"
        command = [sys.executable, "-B", str(BENCH/"build.py"), edition,
                   "--revision", revision, "--output", str(output)]
        print(json.dumps(command), file=stream, flush=True)
        outcome = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
        log = output/"build.log"
        if log.is_file():
            shutil.copyfile(log, path.with_suffix(".build.log"))
        data, metrics = {}, {}
        if not outcome.returncode:
            data = json.loads((output/"benchmark-build.json").read_bytes())
            if data["commit"] != revision or data["edition"] != edition or data["instrumented"]:
                raise ValueError("Unexpected package identity")
            metrics = {k: v for k, v in data.items() if k.endswith("_bytes")}
            metrics.update({k[:-8]+"_ms": 1000*v for k, v in data.items() if k.endswith("_seconds")})
        report = dict(started=start, ended=datetime.now(timezone.utc).isoformat(), host=data.get("host", {}),
                      settings=dict(workload="build", edition=edition), commit=revision, dirty=False,
                      suite=suite.hexdigest(), seed=None, packaged=True, build=data, measurements=dict(build=metrics),
                      failures=[f"Build failed ({outcome.returncode})"] if outcome.returncode else [])
        path.write_text(json.dumps(report, indent=1, allow_nan=False)+"\n", encoding="utf-8")
        return outcome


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
    if args.workload == "build" and (args.packages or args.arguments not in (["managed"], ["standalone"])):
        cli.error("Use build managed or build standalone without prebuilt packages")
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
            if args.workload == "build":
                outcome = build_trial(path, stream, revisions[side], args.arguments[0])
            else:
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
