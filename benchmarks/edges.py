"""Measure a waiting local page's response to the test job program, without a browser or camera."""
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from run import SEED, stats


def exercise(args, src, home, report, save):
    from tests.test_timing import JobTiming, api
    from station import server
    trial = JobTiming()
    trial.setUp()
    worker = None
    try:
        app = api.running
        trial.station.memory["shift_end"] = time.time()+3600
        trial.do("watch.look", tab="one")
        # Include full mark/state work. Ignore the date or minute turning over
        # while the application is waiting for the specified transition.
        def listen(entered, phase, new):
            if args.with_housekeeping:
                app.pages["one"] = time.monotonic()
            cpu = time.thread_time()
            deadline, other = time.monotonic()+5, 0
            mark = app.mark()
            entered.set()
            while time.monotonic() < deadline:
                result = app.wait(mark, max(.001, deadline-time.monotonic()))
                woke = time.monotonic()
                if result and result != mark:
                    mark = result
                    sample = app.state(mark).get("timing")
                    if observed(phase, new, sample):
                        return woke, time.monotonic(), (time.thread_time()-cpu)*1000, other
                    other += 1
            raise TimeoutError("No refresh for the test program's "+phase)

        def observed(phase, new, sample):
            if not sample or not sample.get("spans"):
                return False
            edge = sample["spans"][-1]
            if phase == "running":
                return edge["id"] != new and "end" not in edge
            if edge["id"] != new:
                return False
            return "closing" in edge if phase == "ending" else "end" in edge

        rng = random.Random(SEED)
        row = report["measurements"]["edges"] = {"trials": []}
        # Keep the original direct wait diagnostic by default. A newer
        # server can also listen for folder changes in its housekeeping
        # loop. Older versions sleep in that interval and have no close.
        if args.with_housekeeping:
            row["wait_worker"] = hasattr(server, "_watch_pause")
            if row["wait_worker"]:
                worker = threading.Thread(target=server._housekeeping, args=(app,), daemon=True)
                worker.start()
        last = None
        with ThreadPoolExecutor(max_workers=1) as listener:
            for index in range(args.samples):
                phase = ("running", "ending", "completed")[index % 3]
                attempt = str(1+index//3)
                entered = threading.Event()
                work = listener.submit(listen, entered, phase, last)
                assert entered.wait(2)
                delay = rng.uniform(.01, .39)
                time.sleep(delay)
                before = time.monotonic()
                trial.program.tick(phase, attempt, at=time.time(), simulated=False)
                published = time.monotonic()
                wake, view, cpu, other = work.result(timeout=8)
                current = trial.look("timing")
                assert observed(phase, last, current)
                last = current["spans"][-1]["id"]
                row["trials"].append(dict(phase=phase, offset_ms=delay*1000, publish_ms=(published-before)*1000,
                                          wake_ms=(wake-before)*1000, state_ready_ms=(view-before)*1000,
                                          server_cpu_ms=cpu, unrelated_wakes=other))
                if index % 20 == 0:
                    save()
        row["summary"] = {key: stats([r[key] for r in row["trials"]])
                          for key in row["trials"][0] if key.endswith("_ms")}
    finally:
        if worker is not None:
            app.close()
            worker.join(timeout=5)
            if worker.is_alive():
                report["failures"].append("The background listener did not exit")
        trial.doCleanups()
