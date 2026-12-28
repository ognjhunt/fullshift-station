"""Station journal, active and archived run maintenance, corrections and expiry."""
import hashlib
import json
import os
import time
from datetime import datetime, timedelta

from run import MIB, measure, room
from workloads import profile


def run(args, home, report, save):
    from tests.bench import Bench
    from station import api, checkin, fullshift, retention, runs
    from station.files import read_json, write_json
    bench = Bench()
    bench.setUp()
    try:
        bench.ready()
        station = bench.station
        job = "FS-123456789ABC"
        with station.edit() as facts:
            facts["name"] = job
            facts["v2_retention"] = 30
        os.environ["FULLSHIFT_MANAGED_JOB"] = job
        write_json(fullshift._file(station), dict(key=bench.fullshift.token, shifts=True, job=job))
        there = fullshift.link(station)
        rows = report["measurements"]["maintenance"] = {}
        archive = station.home / "older"
        archive.mkdir()
        base = datetime.now().astimezone() - timedelta(days=30)
        live = min(480, max(args.sizes))
        room(home, (live+max(args.sizes))*16384 + 32*MIB)
        due = int(time.time()) + 30*86400

        def record(top, n, expires):
            stamp = base + timedelta(seconds=60*n)
            name = stamp.strftime("%Y%m%d-%H%M%S")
            path = top / name
            path.mkdir()
            photos = []
            for stage in ("before", "after"):
                for camera in ("above", "side"):
                    photo = f"{stage}-{camera}.jpg"
                    digest = hashlib.sha256(f"record {n} {photo}".encode()).hexdigest()
                    photos.append(dict(when=stage, camera=camera, at=stamp.isoformat(), file=photo, sha256=digest))
            row = dict(run=name, kind="work", state="finished", started=stamp.isoformat(), ended=stamp.isoformat(),
                       finished_at=stamp.isoformat(), setup={"to": there["id"]}, job={"id": "trial"},
                       views={"above": 1, "side": 1}, photos=photos,
                       sent={"to": there["id"], "number": n+1, "setup": 1}, kept=stamp.isoformat(),
                       v2_job=job, v2_until=expires, answer="finished")
            (path / "run.json").write_text(json.dumps(row), encoding="utf-8")
            return path

        last = None
        for n in range(max(args.sizes)):
            last = record(archive, n, due)
        for n in range(live):
            record(station.home / "runs", max(args.sizes)+n, due)
        runs.news(station)
        journal = station.home / "journal.jsonl"
        with journal.open("a", encoding="utf-8") as handle:
            for n in range(max(args.sizes)):
                handle.write(json.dumps({"at": base.isoformat(), "what": "Camera health changed", "n": n})+"\n")
        rows.update(journal_bytes=journal.stat().st_size, active=live, archived=max(args.sizes))
        for name, fn in (("journal", lambda: station.history(40)),
                         ("state", api.running.state),
                         ("expire", lambda: retention.expire(station))):
            _, rows[name+"_first"] = measure(fn)
            result, rows[name] = measure(fn, args.samples)
            if args.profile:
                rows[name]["profile"] = profile(fn)
            if name == "journal" and max(args.sizes) > 40:
                assert [row["n"] for row in result] == list(range(max(args.sizes)-40, max(args.sizes)))
            if name == "state":
                assert len(result["recent"]) == min(live, runs.SHOWN)
            print(name, rows[name]["summary"], flush=True)
            save()
        if last:
            path = last / "run.json"
            row = read_json(path)
            correction = dict(number=row["sent"]["number"], sequence=1, kept=[shot["sha256"] for shot in row["photos"]],
                              answer="not finished", because="One cube remained on the table.")
            _, rows["correction"] = measure(lambda: checkin.apply_answers(station, there, [correction]))
            rows["corrected"] = read_json(path)["answer"] == correction["answer"]
            write_json(path, {**read_json(path), "v2_until": 1})
            _, rows["expire_changed"] = measure(lambda: retention.expire(station))
            assert read_json(path).get("v2_expired")
            assert not bench.fullshift.jobs
            if not rows["corrected"]:
                report["failures"].append("Acknowledged archived record missed a matching correction")
        save()
    finally:
        bench.doCleanups()
