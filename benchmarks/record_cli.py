"""Exercise the real record CLI using independent stills or a machine reading."""
import contextlib
import hashlib
import io
import json
import os
import runpy
import shutil
import subprocess
import sys
from datetime import datetime, timezone

from run import MIB, measure, room
from stills import evidence, storage
from workloads import profile, records


def exercise(args, src, home, report, save):
    results = report["measurements"]["record"] = {}
    for n in sorted(set(args.sizes)):
        room(home, (300 if args.images else 64)*MIB + n*24000
             + storage(args.samples + int(args.profile), args.views, args.height))
        root = records(home, n, args.images, args.through, args.same_day)
        env = {**os.environ, "FULLSHIFT_HOME": str(root)}
        (root/"jobs").mkdir()
        (root/"jobs"/"stack.json").write_text(json.dumps(dict(
            id="stack", title="Stack all cubes", proof="One tower", reject="Loose cubes",
            description="Stack all cubes.")), encoding="utf-8")
        row = results[str(n)] = dict(initial_count=n)
        latest = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        number = 0
        expected = {}
        def make():
            nonlocal number
            room(root, 16*MIB)
            number += 1
            name = f"sample-{number}"
            verdict = ("delivered", "not delivered", "cannot tell")[number % 3]
            photos, original = evidence(root, number, verdict, args.views, args.height)
            expected[name] = verdict, sorted((*k, h) for k, h in original.items())
            return dict(attempt=name, job="stack", ended=latest, source="synthetic", checked_by="benchmark",
                        **photos, verdict=verdict, facts={"order": name}, because=["Synthetic test outcome"])
        def command(name, payload=None):
            return subprocess.run([sys.executable, str(src/"fullshift"), name], cwd=src, env=env, timeout=120,
                                  input=payload, check=True, capture_output=True, text=True)
        command("page")  # Include the older-day summaries a returning Station already has.
        generation, cost = [], []
        for _ in range(args.samples):
            finding, gen = measure(make)
            payload = json.dumps(finding)
            result, call = measure(lambda: command("record", payload))
            assert "Saved " in result.stdout
            assert "same picture" not in result.stdout
            generation.append(gen)
            cost.append(call)
        if args.profile:
            cli = runpy.run_path(str(src/"fullshift"), init_globals={"STATION_DATA_ROOT": root})
            extra = make()
            with contextlib.redirect_stdout(io.StringIO()):
                row["profile"] = profile(lambda: cli["record"](extra))
        actual = {}
        for folder in (root/"records").glob("*-sample-*"):
            item = json.loads((folder/"record.json").read_bytes())
            pictures = []
            for shot in item["pictures"]:
                seen = hashlib.sha256((folder/shot["file"]).read_bytes()).hexdigest()
                assert seen == shot["sha256"]
                pictures.append((shot["when"], shot["view"], seen))
            if not args.views:
                assert item["settled_by"] == "machine" and item["reading"]
            assert item["attempt"] not in actual
            actual[item["attempt"]] = item["verdict"], sorted(pictures)
        assert actual == expected
        assert sum(day["attempts"] for day in json.loads(command("count").stdout)) == n+number
        path = root/"index.html"
        row.update(saved=number, photos=number*2*args.views, page_bytes=path.stat().st_size)
        row["spurious_warning"] = "Left out because the file is damaged" in path.read_text(encoding="utf-8")
        if row["spurious_warning"]:
            report["failures"].append(f"New record incorrectly shown as unreadable at initial history {n}")
        from run import stats
        for label, batch in (("generator", generation), ("command", cost)):
            timings = {key: [t for sample in batch for t in sample[key]] for key in ("wall_ms", "cpu_ms", "child_cpu_ms")
                       if batch[0][key] is not None}
            row[label] = dict(**timings, summary=stats(timings["wall_ms"]))
        print("record", n, row["command"]["summary"], flush=True)
        save()
        shutil.rmtree(root)
