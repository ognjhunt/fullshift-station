"""History, reporting, worker and queue workloads. No live configuration or hardware."""
import cProfile
import hashlib
import io
import json
import os
import pstats
import runpy
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone

from pathlib import Path

from run import MIB, SEED, measure, room, stats


def profile(fn):
    trace = cProfile.Profile()
    trace.runcall(fn)
    table = pstats.Stats(trace)
    rows = sorted(table.stats.items(), key=lambda entry: -entry[1][2])
    return dict(own_time_top=[(Path(path).name, line, name, n, round(own*1000, 4), round(total*1000, 4))
                              for (path, line, name), (_, n, own, total, _) in rows[:25]],
                calls={name: sum(data[1] for key, data in rows if name in key[2])
                       for name in ("scandir", "posix.stat", "nt.stat", "lstat", "builtins.sorted", "listdir",
                                    "everything", "read_json", "_io.open", "_dates",
                                    "posix.open", "nt.open", "posix.fstat", "nt.fstat",
                                    "posix.read", "nt.read", "posix.close", "nt.close",
                                    "when", "moment", "today", "work", "fsync")})


def jpeg(number):
    """A deterministic textured 720p work surface. The shift uses the browser's own JPEGs."""
    import random
    from PIL import Image, ImageDraw
    rng = random.Random(SEED + number)
    tile = Image.frombytes("L", (256, 144), bytes(rng.randrange(112, 190) for _ in range(256*144)))
    image = tile.resize((1280, 720), Image.Resampling.BICUBIC).convert("RGB")
    canvas = ImageDraw.Draw(image)
    for i, color in enumerate(["#ab1818", "#f78701", "#f2ce16", "#19802e", "#14338e", "#921dbe"]):
        x, y = (608, 620-i*73) if number % 2 else (160+i*150, 600)
        canvas.rectangle((x, y, x+72, y+72), fill=color, outline="black")
    canvas.line((1150, 80, 970+number % 250, 120), fill="#dddeda", width=48)
    canvas.text((10, 12), str(number), fill="white")
    raw = io.BytesIO()
    image.save(raw, "JPEG", quality=86)
    return raw.getvalue()


def after_import(index, size):
    """Repeat the first verification after a bulk import. Only the fixture uses this index."""
    if not hasattr(index, "entries") or len(index.entries) != size:
        raise ValueError("--after-import needs an indexed revision and a complete history")
    recent = {name: (info._replace(settled=False), row) for name, (info, row) in index.entries.items()}
    # Let the on-disk files age. On coarse volumes their bytes still need checking every time.
    if recent:
        time.sleep(1.1)

    def reset():
        index.entries = recent.copy()
    return reset


def state(args, home, report, save):
    from station import api, everything, place, runs, server
    assert everything
    if args.coarse:
        from station import run_index
        physical = run_index.stamp
        def identical_times(path, *opened):
            value = physical(path, *opened)
            if value and os.path.basename(path) == "run.json":
                return (*value[:2], 0, 0, value[-1])
            return value
        run_index.stamp = identical_times
    results = report["measurements"][args.workload] = {}
    app = api.running = server.App(place.make("Benchmark"))
    top = app.station.home / "runs"
    top.mkdir(exist_ok=True)
    start = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    prev = 0
    for size in sorted(set(args.sizes)):
        room(home, size*16384+64*MIB)
        for i in range(prev, size):
            if i % 128 == 0:
                room(home, 32*MIB)
            at = start + timedelta(seconds=i*2)
            name = at.strftime("%Y%m%d-%H%M%S")
            end = (at+timedelta(seconds=1)).isoformat()
            item = dict(run=name, started=at.isoformat(), ended=end, finished_at=end, kind="work",
                        state="finished", job={"id": "synthetic"}, views={}, photos=[], setup={"to": None})
            folder = top / name
            folder.mkdir()
            if args.images:
                item.update(views={"above": 1, "side": 1}, v2_until=int(time.time())+86400)
                if i % 25:
                    item.update(kept=end, answer="finished", sent={"number": i+1, "to": "test", "setup": 1})
                if i >= size-runs.SHOWN:
                    for j, moment in enumerate(("before", "after")):
                        for k, camera in enumerate(("above", "side")):
                            path = folder / f"{moment}-{camera}.jpg"
                            data = jpeg(i*4 + k*2 + j)
                            path.write_bytes(data)
                            item["photos"].append(dict(when=moment, camera=camera, file=path.name, at=at.isoformat(),
                                                       sha256=hashlib.sha256(data).hexdigest()))
            if args.workload in ("background", "overlap", "sequence"):
                item.update(kept=end, answer="finished", sent={"number": i+1, "to": "test", "setup": 1})
            (folder / "run.json").write_text(json.dumps(item), encoding="utf-8")
        prev = size
        runs.news(app.station)
        row = results[str(size)] = {}
        if args.workload == "overlap":
            overlap(args, app, row, size)
            save()
            continue
        if args.workload == "sequence":
            from station import fullshift
            app.state()
            def next_number():
                value = fullshift._number(app.station, {"id": "test"})
                assert value == size+1
            prepare = after_import(getattr(app.station, "runs", None), size) if args.after_import else None
            _, row["reserve"] = measure(next_number, args.samples, prepare=prepare)
            if prepare:
                row["settled_after"] = sum(info.settled for info, _ in app.station.runs.entries.values())
            if args.profile:
                if prepare:
                    prepare()
                row["reserve"]["profile"] = profile(next_number)
            if size:
                # A correction made without touching the Station notice file.
                first = top / start.strftime("%Y%m%d-%H%M%S") / "run.json"
                original = first.read_bytes()
                edited = json.loads(original)
                edited["sent"]["number"] = size+1
                first.write_text(json.dumps(edited), encoding="utf-8")
                got = fullshift._number(app.station, {"id": "test"})
                row["after_edit"] = got
                if got != size+2:
                    report["failures"].append(f"At {size} jobs, would reuse {got} after a local correction")
                first.write_bytes(original)
            print("sequence", size, row["reserve"]["summary"], flush=True)
            save()
            continue
        if args.workload == "background":
            background(args, app, row, size, name if size else None)
            save()
            continue
        if args.workload == "open":
            cmd = [sys.executable, "-I", "-B", str(Path(__file__).with_name("cold.py")),
                   str(Path(runs.__file__).resolve().parents[2]), str(app.station.home), str(size)]
            def fresh(extra=()):
                return json.loads(subprocess.check_output([*cmd, *extra], timeout=180))
            row["samples"] = [fresh() for _ in range(args.samples)]
            row["summary"] = {key: stats([one[key] for one in row["samples"]]) for key in row["samples"][0]}
            if args.profile:
                row["profile"] = fresh(["profile"])
            print("first open", size, row["summary"]["usable_ms"], flush=True)
            save()
            continue
        result, row["cold"] = measure(app.state)
        for action, fn in (("warm", app.state), ("mark", app.mark)):
            value, row[action] = measure(fn, args.samples)
            if action == "warm":
                assert value["today"] == result["today"] and value["recent"] == result["recent"]
            if args.profile:
                row[action]["profile"] = profile(fn)
        assert not result.get("trouble") and sum(result["today"].values()) == size
        assert result["today"]["waiting"] == ((size+24)//25 if args.images else size)
        assert len(result["recent"]) == min(size, runs.SHOWN)
        if size:
            def edit():
                runs.edit(app.station, name, lambda one: one.update(because=one.get("because", "")+"x"))
                return app.state()
            updated, row["edit"] = measure(edit, args.samples)
            assert updated["recent"][0]["because"] == "x"*args.samples
            if args.profile:
                row["edit"]["profile"] = profile(edit)
        print("state", size, row["warm"]["summary"], flush=True)
        save()


def overlap(args, app, row, size):
    """Request a fresh page as soon as the verifier takes the history lock.

    Measure each thread's CPU separately. No sleep or disk delay is inserted.
    This is a deliberate collision, not the incidence of collisions in a shift.
    """
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, current_thread
    from unittest.mock import patch
    from station import fullshift, runs

    station = app.station
    if not hasattr(station, "runs") or not hasattr(runs, "reconcile"):
        raise ValueError("overlap needs two builds with the managed history index")
    idx = station.runs
    original, reader, ready = idx.guard, current_thread(), Event()
    reference = app.state()
    assert not reference.get("trouble") and sum(reference["today"].values()) == size

    class Observed:
        def __enter__(self):
            original.acquire()
            if current_thread() is not reader:
                ready.set()

        def __exit__(self, *args):
            original.release()

    def verify():
        page = app.state()
        assert not page.get("trouble") and page["today"] == reference["today"]
        assert page["recent"] == reference["recent"]

    def reserve():
        number = fullshift._number(station, {"id": "test"})
        assert number == size+1

    def timed(action):
        began, cpu = time.perf_counter_ns(), time.thread_time_ns()
        action()
        return (time.perf_counter_ns()-began)/1e6, (time.thread_time_ns()-cpu)/1e6

    _, row["quiet"] = measure(verify, args.samples)
    with patch.object(idx, "guard", Observed()), ThreadPoolExecutor(1) as pool:
        for label, action in (("sweep", lambda: runs.reconcile(station)), ("reserve", reserve)):
            readings = []
            for _ in range(args.samples):
                ready.clear()
                future = pool.submit(timed, action)
                if not ready.wait(10):
                    future.result(timeout=10)
                    raise RuntimeError("The verifier did not take the history lock")
                wall, cpu = timed(verify)
                background_ms, background_cpu = future.result()
                readings.append(dict(poll_ms=wall, poll_cpu_ms=cpu, worker_ms=background_ms, worker_cpu_ms=background_cpu))
            summary = {key: stats([x[key] for x in readings]) for key in readings[0]}
            row[label] = dict(samples=readings, summary=summary)
            print(label, size, summary["poll_ms"], flush=True)
    if args.profile:
        row["sweep"]["profile"] = profile(lambda: runs.reconcile(station))
        row["reserve"]["profile"] = profile(reserve)


def background(args, app, row, size, latest):
    """Profile each bounded turn, independent of real sleeps and network response times."""
    from station import fullshift, runs
    from unittest.mock import patch
    station = app.station
    _, row["cold"] = measure(app.state)
    requests = []
    def answer(method, url, key, *, batch=None):
        assert method == "GET" and key == "isolated" and batch is None
        requests.append(url)
        return 200, {"answer": "waiting", "because": "Review"}
    def check():
        station.memory.pop("ask_at", None)  # exercise one real scheduled turn per sample
        fullshift._ask_again(station, {"id": "test", "key": "isolated"})
    def trial(name, fn):
        _, row[name] = measure(fn, args.samples)
        if args.profile:
            row[name]["profile"] = profile(fn)
    assert sum(app.state()["today"].values()) == size
    with patch.object(fullshift, "ask", answer):
        trial("empty", check)
        assert not requests
        if size:
            runs.edit(station, latest, lambda item: item.update(answer="waiting", because="Review"))
            trial("one", check)
            assert requests == [f"/jobs/{size}"] * (args.samples + int(args.profile))
            runs.edit(station, latest, lambda item: item.update(answer="finished", because="Done"))
            check()
            assert len(requests) == args.samples + int(args.profile)
        if hasattr(runs, "reconcile"):
            trial("sweep", lambda: runs.reconcile(station))
    print("background", size, row["empty"]["summary"], flush=True)


def records(home, n, images, through=None, same_day=False, *, per_day=480):
    root = home / str(n)
    top = root / "records"
    top.mkdir(parents=True)
    # Pin the number of records on the active day when a pairing spans minutes or midnight.
    end = datetime.fromisoformat(through) if through else datetime.now(timezone.utc).replace(microsecond=0)-timedelta(seconds=10)
    if same_day and (end-timedelta(seconds=max(0, n-1))).astimezone().date() != end.astimezone().date():
        raise ValueError("Use --through ending at least three hours after local midnight for a one-day report")
    for i in range(n):
        if i % 128 == 0:
            room(home, 32*MIB)
        delta = n-1-i
        offset = timedelta(seconds=delta) if same_day else timedelta(days=delta//per_day, seconds=(delta % per_day)*60)
        at = (end - offset).isoformat()
        name = datetime.fromisoformat(at).strftime("%Y%m%dT%H%M%S")+f"-a{i}"
        folder = top / name
        folder.mkdir()
        pictures = []
        if images and delta < 480:
            data = jpeg(i*2+1)
            (folder / "end.jpg").write_bytes(data)
            pictures.append(dict(file="end.jpg", when="end", view="side", file_time_utc=at,
                                 sha256=hashlib.sha256(data).hexdigest()))
        result = "cannot tell" if i % 151 == 1 else "not delivered" if i % 19 == 1 else "delivered"
        row = dict(id=name, kind="work", recorded_utc=at, ended=at, attempt=f"a{i}", pictures=pictures,
                   job=dict(id="stack", title="Stack all cubes", proof="One tower", reject="A loose cube"),
                   source="synthetic", checked_by="Test fixture", verdict=result,
                   because=["The fixture encodes a known test outcome."], facts=dict(order=f"a{i}"))
        (folder / "record.json").write_text(json.dumps(row), encoding="utf-8")
    return root


def exports(args, src, home, report, save):
    """Time independent CLI processes. Check each saved handoff outside the timed interval."""
    results = report["measurements"]["exports"] = {}
    for n in sorted(set(args.sizes)):
        reserve = n * 24000 + (400 if args.images else 80) * MIB
        room(home, reserve)
        root = records(home, n, args.images, args.through, args.same_day)
        pictures = {}
        for path in (root / "records").glob("*/end.jpg"):
            pictures[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        assert len(pictures) == (min(n, 480) if args.images else 0)
        expected = None
        result = results[str(n)] = {"samples": [], "pictures": len(pictures)}
        for _ in range(args.samples):
            room(home, reserve)
            sample = {}
            for command in ("summary", "pack"):
                argv = [sys.executable, str(src / "fullshift"), command]
                env = {**os.environ, "FULLSHIFT_HOME": str(root)}
                _, timing = measure(lambda: subprocess.run(argv, env=env, cwd=src, check=True,
                                                            capture_output=True, timeout=600))
                sample[command+"_ms"] = timing["wall_ms"][0]
                if timing["child_cpu_ms"]:
                    sample[command+"_cpu_ms"] = timing["child_cpu_ms"][0]
                raw = (root / "summary.json").read_bytes()
                summary = json.loads(raw)
                assert summary.pop("made_utc") and not summary["could_not_be_read"]
                assert sum(row["attempts"] for row in summary["count"]) == n
                rows = summary["attempts"]
                assert len(rows) == n and {row["attempt"] for row in rows} == {f"a{i}" for i in range(n)}
                assert sorted(h for row in rows for h in row["picture_sha256"]) == sorted(pictures.values())
                fingerprint = hashlib.sha256(json.dumps(summary, sort_keys=True).encode()).hexdigest()
                if expected is None:
                    expected = result["summary_sha256"] = fingerprint
                assert fingerprint == expected
            with zipfile.ZipFile(root / "pack.zip") as archive:
                names = archive.namelist()
                assert len(names) == len(set(names)) and "index.html" in names
                assert archive.read("summary.json") == raw
                assert sum(name.endswith("/record.json") for name in names) == n
                assert archive.testzip() is None
                assert {name for name in names if name.endswith(".jpg")} == set(pictures)
                for name, digest in pictures.items():
                    assert hashlib.sha256(archive.read(name)).hexdigest() == digest
            sample.update(summary_bytes=len(raw), pack_bytes=(root / "pack.zip").stat().st_size)
            result["samples"].append(sample)
            save()
        print("exports", n, "jobs", len(pictures), "photos", args.samples, "pairs of files", flush=True)


def standalone(args, src, home, report, save):
    import monitor
    results = report["measurements"]["standalone"] = {}
    for n in sorted(set(args.sizes)):
        room(home, n*24000 + (260 if args.images else 80)*MIB)
        row = results[str(n)] = {}
        root = records(home, n, args.images, args.through, args.same_day)
        config = dict(root=str(root), format="fullshift-setup-1", job="stack", mode="site", hours="00:00-00:00")
        cli = runpy.run_path(str(src / "fullshift"), init_globals={"STATION_DATA_ROOT": root})
        def run(cmd):
            return subprocess.run([sys.executable, str(src / "fullshift"), cmd], cwd=src, check=True,
                                  env={**os.environ, "FULLSHIFT_HOME": str(root)}, capture_output=True, timeout=600)
        _, row["first_page"] = measure(lambda: run("page"))
        assert (root / "index.html").is_file()
        row["page_bytes"] = (root / "index.html").stat().st_size
        counts = json.loads(run("count").stdout)
        assert sum(one["attempts"] for one in counts) == n
        if args.same_day:
            assert len(counts) == int(n > 0)
        for name, fn in (("page", cli["page"]), ("count", cli["tally"]),
                         ("monitor", lambda: monitor.collect(config, datetime.now(timezone.utc)))):
            value, row[name] = measure(fn, args.samples)
            if name == "count":
                assert sum(one["attempts"] for one in value) == n
            if args.profile:
                row[name]["profile"] = profile(fn)
        _, row["summary"] = measure(lambda: run("summary"))
        summary = json.loads((root / "summary.json").read_bytes())
        assert len(summary["attempts"]) == n and not summary["could_not_be_read"]
        row["outcomes"] = {word: sum(one["outcome"] == word for one in summary["attempts"])
                           for word in ("delivered", "not delivered", "cannot tell")}
        if n <= 480:
            _, row["pack"] = measure(lambda: run("pack"))
            with zipfile.ZipFile(root / "pack.zip") as archive:
                assert archive.testzip() is None
                row["pack_files"] = len(archive.namelist())
                assert sum(name.endswith("record.json") for name in archive.namelist()) == n
            row["pack_bytes"] = (root / "pack.zip").stat().st_size
        if args.images and n:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as driver:
                browser = getattr(driver, args.browser if args.browser not in ("chrome", "msedge") else "chromium").launch(
                    **({"channel": args.browser} if args.browser in ("chrome", "msedge") else {}))
                try:
                    page = browser.new_page()
                    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith("file:") else route.abort())
                    def show():
                        page.goto((root / "index.html").as_uri())
                        page.locator("article").first.wait_for()
                        page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
                    _, row["report_open"] = measure(show, args.samples)
                    row["browser"] = browser.version
                finally:
                    browser.close()
        print("standalone", n, row["page"]["summary"], flush=True)
        save()
        shutil.rmtree(root)


def uploads(args, home, report, save):
    from tests.bench import Bench
    from station import fullshift, runs
    bench = Bench()
    bench.setUp()
    try:
        bench.ready()
        report["measurements"]["uploads"] = row = {}
        from tests import bench as fixture
        if args.images:
            fixture.JPEG = jpeg(SEED)
        def job():
            name = bench.run_once("work", when=("before", "during", "after"))
            bench.send()
            row = runs.read(bench.station, name)
            assert row.get("kept") and row["answer"] == "finished"
            bench.fullshift.jobs[row["sent"]["number"]] = {}
            return row
        _, row["attempt"] = measure(job, args.samples)
        assert len(bench.fullshift.jobs) == args.samples
        if args.profile:
            row["profile"] = profile(job)
        names = [bench.run_once("work") for _ in range(10)]
        bench.fullshift.cut = True
        bench.send()
        assert len(fullshift.unsent(bench.station)) == 10
        _, row["retry_drain"] = measure(bench.send)
        values = [runs.read(bench.station, name) for name in names]
        assert all(one["kept"] for one in values) and not fullshift.unsent(bench.station)
        assert len(set(one["sent"]["number"] for one in values)) == 10
        assert len(bench.fullshift.jobs) == len(runs.work(bench.station))
        row["calls"] = len(bench.fullshift.calls)
        save()
    finally:
        bench.doCleanups()


def exercise(args, src, home, report, save):
    if args.workload == "maintenance":
        from maintenance import run
        run(args, home, report, save)
    if args.workload in ("state", "open", "background", "overlap", "sequence", "quick"):
        state(args, home, report, save)
    if args.workload == "exports":
        exports(args, src, home, report, save)
    if args.workload in ("standalone", "quick"):
        standalone(args, src, home, report, save)
    if args.workload in ("uploads", "quick"):
        uploads(args, home, report, save)
    if args.workload == "worker":
        from worker import run
        run(args, report, save)
