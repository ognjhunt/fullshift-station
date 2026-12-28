"""Read-only monitor of site exports, with and without the independent receipts list."""
import inspect
import json
import os
import shutil
from datetime import datetime, timedelta, timezone

from run import MIB, measure, room
from workloads import profile


def populate(root, kind, n, end):
    root.mkdir()
    if kind == "runs":
        (root / "runs").mkdir()
    rows = ["attempt,order,ended\n"]
    orders = ["day,order,status,attempt\n"]
    expected = [0, 0, 0]
    for i in range(n):
        if i % 256 == 0:
            room(root, 32*MIB)
        at = end - timedelta(days=i//480, minutes=i % 480)
        order, key = f"part-{i}", f"test-{i}"
        if kind == "runs":
            folder = root / "runs" / key
            folder.mkdir()
            run = dict(run=key, kind="work", state="finished", order=order, ended=at.isoformat())
            if i % 20 == 0:
                run["ai"] = dict(provider="Synthetic", model="Test", calls=1, cloud_calls=0, errors=0,
                                 elapsed_ms=10, cost_usd="0", human_s=0, offline_s=0)
            (folder / "run.json").write_text(json.dumps(run), encoding="utf-8")
        else:
            rows.append(f"{key},{order},{at.isoformat()}\n")
        bucket = 2 if i % 151 == 1 else 1 if i % 19 == 2 else 0
        expected[bucket] += 1
        status = ("accepted", "rejected", "assigned")[bucket]
        day = at.astimezone().date()
        orders.append(f"{day},{order},{status},{key if bucket != 2 else ''}\n")
    if kind != "runs":
        (root / "attempts.csv").write_text("".join(rows), encoding="utf-8")
    (root / "orders.csv").write_text("".join(orders), encoding="utf-8")
    return expected


def totals(data):
    days = data["history"] + ([data["current"]] if data["current"] else [])
    return [sum(day[key] for day in days) for key in ("delivered", "failed", "pending")]


def exercise(args, src, home, report, save):
    import monitor
    now = datetime.now(timezone.utc)
    end = datetime.fromisoformat(args.through) if args.through else now-timedelta(minutes=1)
    results = report["measurements"]["imports"] = {}
    for kind in ("csv", "runs"):
        sizes = results[kind] = {}
        for n in sorted(set(args.sizes)):
            room(home, (90*MIB + 24000*n))
            root = home / f"site-{kind}-{n}"
            expected = populate(root, kind, n, end)
            row = sizes[str(n)] = dict(expected=list(expected))
            config = dict(root=str(root), format="fullshift-setup-1", mode="site", job="stack", hours="00:00-00:00")

            kwargs = {"exports": {}} if "exports" in inspect.signature(monitor.collect).parameters else {}

            def collect():
                snapshot, _ = monitor.collect(config, now, **kwargs)
                assert totals(snapshot) == expected, (totals(snapshot), expected)
                return snapshot

            for label, samples in (("first", 1), ("unchanged", args.samples)):
                _, row[label] = measure(collect, samples)
            if args.profile:
                row["profile"] = profile(collect)
            if n:
                path = root / "orders.csv"
                times = path.stat()
                replacement = path.with_suffix(".new")
                replacement.write_bytes(path.read_bytes().replace(b",accepted,", b",rejected,", 1))
                os.utime(replacement, ns=(times.st_atime_ns, times.st_mtime_ns))
                replacement.replace(path)
                expected[0] -= 1
                expected[1] += 1
                _, row["correction"] = measure(collect)
                row["corrected"] = expected
            print(kind, n, row["unchanged"]["summary"], flush=True)
            save()
            shutil.rmtree(root)
