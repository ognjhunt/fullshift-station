"""Optional two-worker run of the root unittest suite with separate temporary homes."""
import argparse
import contextlib
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
# Keep whole modules together so class and module fixtures still run once.
SLOW = {"test_actions", "test_cameras", "test_oneday", "test_watch"}


def cases(suite):
    for item in suite:
        if type(item) is unittest.TestSuite:
            yield from cases(item)
        elif isinstance(item, unittest.TestCase):
            yield item
        else:
            raise TypeError("Use serial unittest discovery for custom test suites")


def partition(found, worker, count):
    if count == 1:
        return found
    return [test for test in found if int(test.id().partition(".")[0] in SLOW) == worker]


def check(reports):
    """Compare complete discovery in both homes with the tests actually run."""
    first = sorted(reports[0]["discovered"])
    if not first or len(set(first)) != len(first):
        raise ValueError("Empty discovery or duplicate test names")
    if any(sorted(r["discovered"]) != first for r in reports):
        raise ValueError("Test discovery differed between workers")
    if sorted(name for r in reports for name in r["ran"]) != first:
        raise ValueError("A test was missed or run more than once")
    return len(first)


def run_part(worker, count, output):
    sys.path.insert(0, str(ROOT / "benchmarks"))
    from run import isolate
    sys.path[0] = str(ROOT)

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="station-tests-") as tmp, \
            (output / f"part-{worker}.log").open("x", encoding="utf-8") as log, \
            contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        os.chdir(ROOT)
        isolate(Path(tmp))
        os.environ.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)
        tempfile.tempdir = tmp
        loader = unittest.TestLoader()
        found = list(cases(loader.discover(str(ROOT))))
        if loader.errors:
            raise ValueError("Test discovery failed. " + "\n".join(loader.errors))
        assigned = partition(found, worker, count)
        ran = []

        class Result(unittest.TextTestResult):
            def startTest(self, test):
                ran.append(test.id())
                super().startTest(test)

        result = unittest.TextTestRunner(stream=log, resultclass=Result, verbosity=2).run(unittest.TestSuite(assigned))
        report = dict(discovered=[t.id() for t in found], ran=ran, skipped=len(result.skipped),
                      skipped_ids=[item.id() for item, reason in result.skipped],
                      success=result.wasSuccessful(), seconds=time.monotonic() - started)
        with (output / f"part-{worker}.json").open("x", encoding="utf-8") as dest:
            json.dump(report, dest, indent=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, choices=(1, 2), default=2)
    parser.add_argument("--output", type=Path, required=True, help="New folder outside this checkout")
    args = parser.parse_args()
    out = args.output.resolve()
    if out == ROOT or ROOT in out.parents or out.exists():
        parser.error("Choose a new output folder outside the checkout")
    out.mkdir(parents=True)
    started = time.monotonic()
    context = multiprocessing.get_context("spawn")
    processes = [context.Process(target=run_part, args=(i, args.workers, out)) for i in range(args.workers)]
    for process in processes:
        process.start()
    for process in processes:
        process.join()
    if any(p.exitcode != 0 for p in processes):
        raise SystemExit(f"Test worker stopped early. See {out}")
    reports = [json.loads((out / f"part-{i}.json").read_bytes()) for i in range(args.workers)]
    total = check(reports)
    seconds = time.monotonic() - started
    skipped = sum(r["skipped"] for r in reports)
    print(f"Ran {total} tests in {seconds:.2f}s ({skipped} skipped). Logs in {out}")
    if not all(r["success"] for r in reports):
        raise SystemExit("Tests failed")


if __name__ == "__main__":
    main()
