"""Time the managed save path using distinct, pre-encoded pictures in an isolated Station."""
import hashlib

from run import MIB, measure, room, stats
from stills import VIEWS, frame, storage
from workloads import profile

ROLES = ("above", "side", "robot", "opposite")


def pictures(job, views, height):
    roles = ROLES[:views]
    moments = [("before", role) for role in roles] + [("during", "above")]*3 + [("after", role) for role in roles]
    for i, (moment, role) in enumerate(moments):
        view = VIEWS[roles.index(role)]
        yield moment, role, frame(16*job+i, "start" if moment == "before" else "end", view,
                                  360 if moment == "during" else height, "delivered")


def verify(path, stored, originals, seen):
    assert stored["state"] == "finished" and len(stored["photos"]) == len(originals)
    for (moment, role, raw), shot in zip(originals, stored["photos"]):
        assert (moment, role) == (shot["when"], shot["camera"])
        assert raw == (path/shot["file"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        assert shot["sha256"] == digest and digest not in seen
        seen.add(digest)


def exercise(args, src, home, report, save):
    from tests.bench import Bench
    from station import runs
    count = args.samples + int(args.profile)
    room(home, storage(count, args.views, args.height) + (64+count)*MIB)
    bench = Bench()
    row = report["measurements"]["photos"] = dict(samples=[], verified=0)
    seen = set()

    def shoot(name, frames, trial=None):
        for moment, role, raw in frames:
            def send():
                return bench.do("run.photo", run=name, when=moment, camera=role, data=raw)
            if trial is None:
                send()
            else:
                _, measured = measure(send)
                for key in ("wall_ms", "cpu_ms"):
                    trial["photo"][key].extend(measured[key])
                trial["input_bytes"] += len(raw)

    try:
        bench.setUp()
        bench.cameras(*ROLES[:args.views])
        bench.job()
        for i in range(1, count+1):
            room(home, 32*MIB)
            frames = list(pictures(i, args.views, args.height))
            trial = dict(photo=dict(wall_ms=[], cpu_ms=[]), input_bytes=0)
            result, trial["start"] = measure(lambda: bench.do("run.start", kind="practice", tab="one"))
            name = result["run"]
            if i > args.samples:
                row["profile"] = profile(lambda: shoot(name, frames))
            else:
                shoot(name, frames, trial)
            _, trial["finish"] = measure(lambda: bench.do("run.finish", run=name))
            verify(runs.folder(bench.station, name), runs.read(bench.station, name), frames, seen)
            if i <= args.samples:
                row["samples"].append(trial)
                row["verified"] = len(seen)
            if i % 5 == 0:
                save()
        row["summary"] = {op: stats([v for trial in row["samples"] for v in trial[op]["wall_ms"]])
                          for op in ("start", "photo", "finish")}
        print("photos", row["verified"], row["summary"]["photo"], flush=True)
        save()
    finally:
        bench.doCleanups()
