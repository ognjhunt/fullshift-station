"""Exercise the operator page, local server and real JPEG pipeline with no device or account."""
import base64
import contextlib
import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import psutil
from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

from bounded import http_failure
from receiver import JOB, KIT, roles
from run import HERE, MIB, ROOT, SEED, defer_interrupt, exited, room, server_diagnostics, stats
from telemetry import MacWebKit, Meter

clock = time.monotonic


def scripts(args):
    config = dict(height=args.height, rate=30, seed=SEED, views=args.views, texture=getattr(args, "texture", "fixed"))
    if getattr(args, "identical", False):
        config["identical"] = True
    if getattr(args, "side_lag_ms", 0):
        config["sideLagMs"] = args.side_lag_ms
    setup = (ROOT / "next/tests/browser/cameras.js").read_text(encoding="utf-8")
    probe = (HERE / "instrument.js").read_text(encoding="utf-8")
    return "window.stationFixture = "+json.dumps(config)+";\n"+setup+"\n"+probe


@contextlib.contextmanager
def service(src, home, args, failures):
    from station import fullshift
    with subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "receiver.py"), str(src), str(home),
                           str(args.views), args.timing], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            welcome = json.loads(proc.stdout.readline())
            if not welcome["address"].startswith("http://127.0.0.1:"):
                raise ValueError("Expected the local test receiver")
            os.environ["FULLSHIFT_ADDRESS"] = fullshift.ADDRESS = welcome["address"]
            yield proc, welcome["code"]
        finally:
            proc.stdin.close()
            if not exited(proc, 8, failures, "local receiver"):
                proc.kill()


def prepare(bench, browser, args, code):
    """Pair a temporary job, with no robot controls and no installation approval."""
    cameras = roles(args.views)
    bench.job()
    with bench.station.edit() as facts:
        facts.update(name=JOB)
    os.environ.update(FULLSHIFT_MANAGED_JOB=JOB, FULLSHIFT_LOCAL_STATUS_DISABLED="1")
    bench.do("fullshift.connect", code=code)
    bench.do("camera.use", cameras=[dict(role=role, device=dev, label="Work Camera") for role, dev in cameras])
    page = browser.new_page()
    try:
        page.evaluate("() => {"+scripts(args)+"}")
        name = bench.do("run.start", kind="practice")["run"]
        for when, scene in (("before", "start"), ("after", "done")):
            for role, device in cameras:
                data = page.evaluate("([id, scene]) => bench.photo(id, scene)", [device, scene])
                bench.do("run.photo", run=name, when=when, camera=role, data=base64.b64decode(data))
        bench.do("run.finish", run=name)
        bench.send()
        assert bench.look("step") == "watch"
    finally:
        page.close()


@contextlib.contextmanager
def server_process(src, args, bench, row, failures):
    from station import files, place
    config = place.app_home() / "app.json"
    config.unlink(missing_ok=True)
    cmd = [str(args.package)] if args.package else [sys.executable, str(src / "next/desktop.py")]
    env = dict(os.environ, FULLSHIFT_HOME=str(bench.station.home), FULLSHIFT_LOCAL_STATUS_DISABLED="1")
    if args.workload == "setup":
        env.pop("FULLSHIFT_HOME")
    if args.via_icon:
        from icon import entry
        with entry(args.package, src, env, config, row, failures) as opened:
            yield opened
        return
    start = clock()
    with subprocess.Popen([*cmd, "--serve", "--port", "0"], env=env, cwd=src, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL) as proc:
        try:
            while clock()-start < 45:
                info = files.read_json(config)
                if info and proc.poll() is None:
                    row.setdefault("server_ms", []).append((clock()-start)*1000)
                    yield proc, "http://127.0.0.1:"+str(info["port"]), start, None
                    return
                if proc.poll() is not None:
                    raise RuntimeError("Station exited during startup")
                time.sleep(.015)
            raise TimeoutError("No server ready in 45 seconds")
        finally:
            if proc.poll() is None:
                before = clock()
                children = psutil.Process(proc.pid).children(recursive=True)
                proc.terminate()
                if not exited(proc, 6, failures, "managed test server"):
                    proc.kill()
                for child in children:
                    with contextlib.suppress(psutil.NoSuchProcess):
                        child.terminate()
                row.setdefault("terminate_ms", []).append((clock()-before)*1000)


def open_page(browser, base, args, row, failures, start, ticket=None, metric="screen_ms"):
    from station import server
    if args.limit_inspector:
        from bounded import Target, LIMITS
        page = Target(browser, base, failures)
        try:
            page.open(ticket() if ticket else server.address(base), scripts(args), slowdown=args.renderer_slowdown)
            row["inspector"] = dict(LIMITS, foreground="Station", extra_blank_tab=True)
            row.setdefault(metric, []).append((clock()-start)*1000)
            return page
        except BaseException:
            page.close()
            raise
    entering = clock()
    context = browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
    try:
        def restrict(route):
            if route.request.url.startswith((base+"/", "data:", "blob:")):
                route.continue_()
            else:
                failures.append("Unexpected external request")
                route.abort()
        context.route("**/*", restrict)
        context.add_init_script(script=scripts(args) + ("\nbench.allowed='denied'; bench.plugged.clear();" if args.workload == "idle" else ""))
        page = context.new_page()
        page.on("pageerror", lambda exc: failures.append(str(exc)[:250]))
        page.on("response", lambda r: failures.append(http_failure(base, r.status, r.url)) if r.status >= 400 else None)
        created = clock()
        address = ticket() if ticket else server.address(base)
        navigating = clock()
        page.goto(address)
        loaded = clock()
        page.locator("main h1, main h2").first.wait_for()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        ready = clock()
        row.setdefault(metric, []).append((ready-start)*1000)
        if args.workload == "launch":
            # Retain the full end-to-end result. Measure the isolated test
            # context and browser navigation separately, without recording URLs.
            timeline = page.evaluate("""() => {
                const entries = performance.getEntriesByType('resource');
                const scripts = entries.filter(r => new URL(r.name).pathname.endsWith('.js'));
                const state = entries.find(r => new URL(r.name).pathname === '/api/state');
                return { scripts: scripts.length,
                         scriptBytes: scripts.reduce((sum, r) => sum + r.transferSize, 0),
                         scriptEnd: Math.max(0, ...scripts.map(r => r.responseEnd)),
                         firstState: state?.startTime, stateReceived: state?.responseEnd };
            }""")
            row.setdefault("documents", []).append(dict(
                stage=metric, launch_ms=((entering-start)+(navigating-created))*1000,
                context_ms=(created-entering)*1000, navigation_ms=(loaded-navigating)*1000,
                feedback_ms=(ready-loaded)*1000, page=timeline))
        return page
    except BaseException:
        context.close()
        raise


def launch(args, src, bench, browser, report, row, save, check):
    kind = "Packaged no-argument launches, test browser handoff" if args.via_icon else "Independent --serve processes"
    row["conditions"] = kind+", already-running browser, new isolated contexts, OS caches left intact"
    for _ in range(args.samples):
        check()
        with server_process(src, args, bench, row, report["failures"]) as (_, base, start, ticket):
            page = open_page(browser, base, args, row, report["failures"], start, ticket)
            try:
                other = open_page(browser, base, args, row, report["failures"], clock(), ticket, "reopen_ms")
                other.context.close()
            finally:
                page.context.close()
        save()
    row["summary"] = {k: stats(v) for k, v in row.items() if k.endswith("_ms")}


def receiver_log(home):
    path = home / "receiver.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.endswith("}")]


def exercise(args, src, home, report, save):
    from tests.bench import Bench
    room(home, args.attempts*2*MIB)
    bench = Bench()
    bench.setUp()
    try:
        with service(src, home, args, report["failures"]) as (office, code):
            before = set(psutil.Process().children())
            with defer_interrupt() as check, sync_playwright() as driver:
                driver_pid, = {p.pid for p in psutil.Process().children() if p not in before}
                channel = args.browser in ("chrome", "msedge")
                engine = driver.chromium if channel else getattr(driver, args.browser)
                options = {"channel": args.browser} if channel else {}
                if args.limit_inspector:
                    options["args"] = ["--use-fake-device-for-media-stream",
                                       "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]
                if sys.platform == "darwin" and args.browser == "webkit" and args.workload not in ("launch", "setup"):
                    # A private copy identifies the app's detached XPC services even
                    # when another desktop application uses WebKit at the same time.
                    launcher = Path(engine.executable_path).resolve(strict=True)
                    if launcher.name != "pw_run.sh" or not (launcher.parent/"Playwright.app").is_dir():
                        raise ValueError("Expected the Playwright macOS WebKit distribution")
                    folder = home/"benchmark-webkit"
                    room(home, (args.attempts*2 + 512)*MIB)
                    subprocess.run(["/bin/cp", "-cR", str(launcher.parent), str(folder)], check=True, timeout=120)
                    options["executable_path"] = str(folder/launcher.name)
                    driver_pid = MacWebKit(driver_pid, folder)
                    report["browser_survey"] = "private WebKit XPC services"
                browser = engine.launch(**options)
                report["engine"] = browser.version
                row = report["measurements"][args.workload] = {}
                try:
                    check()
                    if args.workload == "launch":
                        return launch(args, src, bench, browser, report, row, save, check)
                    if args.workload == "control":
                        page = browser.new_page()
                        page.evaluate("() => {"+scripts(args)+"}")
                        page.evaluate("""async devices => {
                          for (const device of devices) {
                            const stream = await navigator.mediaDevices.getUserMedia({video:{deviceId:{exact:device}}});
                            const el = document.createElement("video"); el.muted = true; el.srcObject = stream;
                            el.width = 400; document.body.append(el); await el.play();
                          }
                        }""", [dev for _, dev in roles(args.views)])
                        return quiet(args, page, row, Meter(regions=True, browser=driver_pid), save, check)
                    if args.workload == "setup":
                        os.environ.update(FULLSHIFT_APP_HOME=str(bench.temp/"first-app"),
                                          FULLSHIFT_STATIONS=str(bench.temp/"first-stations"))
                    elif args.workload not in ("idle", "vision", "drift"):
                        prepare(bench, browser, args, code)
                        if args.workload == "gallery":
                            import gallery
                            expected = gallery.populate(bench, browser, args, scripts(args))
                    with server_process(src, args, bench, row, report["failures"]) as (proc, base, start, ticket):
                        page = open_page(browser, base, args, row, report["failures"], start, ticket)
                        try:
                            check()
                            if args.workload == "setup":
                                from onboard import setup
                                setup(args, page, home, row, code, save)
                            elif args.workload == "gallery":
                                gallery.review(args, page, row, expected, proc.pid, driver_pid)
                            elif args.workload in ("vision", "drift"):
                                with renderer_profile(page, args, row):
                                    script = (HERE / "vision.js").read_text(encoding="utf-8")
                                    threaded = args.workload == "drift" and (src / "next/web/drift.js").is_file()
                                    row.update(page.evaluate(script, {"samples": args.samples, "camera": "dev-b",
                                                                      "threaded": threaded}))
                                    if any(x["hidden"] != ("dark" if x["scene"] == "dark" else "")
                                           for x in row["trials"] if not x["offset"]):
                                        report["failures"].append("Unexpected visible or dark test scene result")
                                    row["summary"] = {k: stats([x[k] for x in row["trials"]])
                                                      for k in ("check_ms", "prepare_ms", "total_ms", "main_ms")}
                            elif args.workload == "look":
                                page.evaluate("observeStation()")
                                page.get_by_text("Starting views captured.", exact=False).first.wait_for(timeout=60000)
                                meter = Meter(station=proc.pid, browser=driver_pid)
                                with renderer_profile(page, args, row):
                                    row["trials"] = page.evaluate("""async n => {
                                      const watch = await import("/watch.js");
                                      const result = [];
                                      for(let i=0; i<n; i++) {
                                        // Stagger requests across a frame period. Continuous back-to-back
                                        // captures otherwise measure the refresh rate even for cheap reads.
                                        await new Promise(r => setTimeout(r, (13*i)%34));
                                        const t = performance.now();
                                        const shots = await (watch.inspectViews || watch.take)();
                                        const capture_ms = performance.now()-t;
                                        const after_frame_ms = Date.now()-Math.max(...shots.map(p => p.at[1]));
                                        result.push({capture_ms, after_frame_ms, jpeg_bytes:shots.reduce((s,p) => s+(p.blob?.size||0), 0),
                                          views:shots.map(p => [p.camera,p.canvas.width,p.canvas.height])});
                                      }
                                      return result;
                                    }""", args.samples)
                                row["resources"] = meter.finish()
                                row["rates"] = page.evaluate("cameraRates()")
                                row["page"] = page.evaluate("measurements()")
                                for trial in row["trials"]:
                                    assert sorted(map(tuple, trial["views"])) == sorted(
                                        (role, args.height*16//9, args.height) for role, _ in roles(args.views))
                                assert not any(r.get("number") for r in receiver_log(home))
                                assert not row["page"]["batch"].get("working_at_ms")
                                row["summary"] = {name: stats([r[name] for r in row["trials"]])
                                                  for name in ("capture_ms", "after_frame_ms", "jpeg_bytes")}
                            elif args.workload in ("idle", "watch"):
                                if args.workload == "watch":
                                    page.evaluate("observeStation()")
                                    page.get_by_text("Starting views captured.", exact=False).first.wait_for(timeout=60000)
                                if args.identical:
                                    row["before_watch"] = page.evaluate("measurements()")
                                quiet(args, page, row, Meter(regions=True, station=proc.pid, browser=driver_pid), save, check)
                                if args.workload == "watch":
                                    row["rates"] = page.evaluate("cameraRates()")
                                    row["visibility"] = page.evaluate("cameraHistory()")
                                    row["summary"] = {k: stats(v) for k, v in row["page"]["batch"].items()}
                                    assert len(row["rates"]) == args.views
                                    if args.identical:
                                        checks = row["page"]["batch"].get("full_frame_ms", [])
                                        if len(checks) < args.seconds // 2 - 3:
                                            report["failures"].append("Too few complete full-frame camera checks")
                                        if any(cam["state"] != "on" for cam in row["rates"]):
                                            report["failures"].append("A steady camera did not remain available")
                                    assert not any(r.get("number") for r in receiver_log(home))
                                    assert not row["page"]["batch"].get("working_at_ms")
                                else:
                                    assert not page.evaluate("bench.opened")
                            else:
                                with renderer_profile(page, args, row):
                                    monitor(args, home, page, bench, report, row, save,
                                            dict(station=proc.pid, browser=driver_pid, receiver=office.pid), check)
                        except BaseException:
                            if not args.limit_inspector and not page.is_closed():
                                with contextlib.suppress(Exception):
                                    row["last_screen"] = page.locator("main").inner_text(timeout=3000)[:600]
                            raise
                        finally:
                            if args.limit_inspector:
                                page.close()
                            else:
                                page.context.close()
                finally:
                    browser.close()
    finally:
        bench.doCleanups()


def quiet(args, page, row, meter, save, check):
    while clock()-meter.t0 < args.seconds:
        page.wait_for_timeout(max(1, min(5000, (meter.t0+args.seconds-clock())*1000)))
        check()
        room(os.environ["HOME"], 16*MIB)
        meter.sample()
    row["resources"] = meter.finish()
    row["page"] = page.evaluate("measurements()")
    save()


@contextlib.contextmanager
def renderer_profile(page, args, row):
    """Sample only the new benchmark page. Never retain a URL, launch pass or a local path."""
    if not (args.profile and args.workload in ("browser", "vision", "drift", "look") and args.browser in ("chrome", "chromium", "msedge")):
        yield
        return
    connection = page.context.new_cdp_session(page)
    connection.send("Profiler.enable")
    connection.send("Profiler.setSamplingInterval", {"interval": 2000})
    connection.send("Profiler.start")
    connection.send("Performance.enable")
    try:
        yield
    finally:
        data = connection.send("Profiler.stop")["profile"]
        costs = Counter()
        for node in data["nodes"]:
            frame = node["callFrame"]
            path = urlsplit(frame["url"]).path.split("/")[-1] if frame["url"].startswith("http://127.0.0.1:") else "browser or fixture"
            costs[(path, frame["lineNumber"]+1, frame["functionName"][:80])] += node.get("hitCount", 0)
        row["js_samples"] = [dict(script=k[0], line=k[1], function=k[2], hits=n) for k, n in costs.most_common(60)]
        row["performance"] = {m["name"]: m["value"] for m in connection.send("Performance.getMetrics")["metrics"]}
        connection.detach()


def monitor(args, home, page, bench, report, row, save, roots, check):
    from station import timing
    page.evaluate("profile => observeStation(profile)", args.profile and args.workload == "browser")
    if args.limit_inspector:
        page.wait("document.body.innerText.includes('Waiting for the next job')", 60)
        page.wait("document.body.innerText.includes('Starting views captured.')", 30)
    else:
        page.get_by_text("Waiting for the next job").first.wait_for(timeout=60000)
        page.get_by_text("Starting views captured.", exact=False).first.wait_for(timeout=30000)
    row["monitor_ready_s"] = time.time()
    source = timing.Program(JOB, KIT, folder=bench.station.home) if args.timing != "camera" else None
    # As in the browser timing tests, send the parser's live-shaped messages inside this
    # disposable fixture only. No actual status, calibration or controller is involved.
    beat, phase, key = 0, "ready", None
    samples = defaultdict(list)
    actions = []
    rate_log = []
    meter = Meter(regions=True, **roots)
    log = args.output.with_suffix(".samples.jsonl.gz")
    def tick():
        nonlocal beat
        if source and phase:
            at = time.time()
            source.tick(phase, key, at=at, simulated=False)
            beat = clock()
            return int(at*1000)

    def wait(until):
        while clock() < until:
            check()
            if source and phase and clock()-beat >= .95:
                tick()
            if clock()-meter.t0-meter.rows[-1]["at_s"] >= 5:
                room(home, 16*MIB)
                meter.request()
            if outage_end and clock() >= outage_end and (home / "away").exists():
                (home / "away").unlink()
                row["reconnected"] = time.time()
            page.wait_for_timeout(max(1, min(500, (until-clock())*1000)))

    diagnostic = None
    if args.profile and args.workload == "browser" and args.browser in ("chrome", "chromium", "msedge"):
        diagnostic = page.context.new_cdp_session(page)

    def batch(n):
        data = page.evaluate("measurements()")
        for metric, values in data["batch"].items():
            samples[metric].extend(values)
        row["streams"] = data["counts"]
        rates = page.evaluate("cameraRates()")
        if diagnostic:
            from telemetry import read
            processes = []
            for proc in meter.roots["browser"].children(recursive=True):
                with contextlib.suppress(psutil.Error, OSError):
                    values = read(proc)
                    role = next((s[7:] for s in proc.cmdline() if s.startswith("--type=")), "browser")
                    processes.append(dict(role=role, **values))
            row.setdefault("diagnostic", []).append(dict(
                n=n, processes=processes, heap=diagnostic.send("Runtime.getHeapUsage"),
                dom=diagnostic.send("Memory.getDOMCounters"),
                live=page.evaluate("""() => ({nodes: document.querySelectorAll("*").length,
                  previews: document.querySelectorAll("video").length})""")))
        rate_log.append(rates)
        now = time.time()
        difference = (now-wall) - (clock()-started)
        row["max_clock_difference_s"] = max(row.get("max_clock_difference_s", 0), abs(difference))
        with gzip.open(log, "at", encoding="utf-8") as out:
            out.write(json.dumps(dict(attempt=n, time=now, clock_difference_s=difference, batch=data["batch"], rates=rates,
                                      resources=meter.rows[-1]), separators=(",", ":"))+"\n")

    def interact():
        for name in ("setup", "shift"):
            check()
            start = clock()
            try:
                if args.limit_inspector:
                    page.interact(name)
                else:
                    page.locator('nav a[href="#/'+name+'"]').click(timeout=5000)
                    page.locator(".screen."+name).wait_for(timeout=5000)
                page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                actions.append((clock()-start)*1000)
            except (BrowserTimeout, TimeoutError):
                # The actual shift keeps going. Count the timeout instead of hiding later evidence or recovery.
                samples["interaction_timeout"].append((clock()-start)*1000)
                report["failures"].append("Navigation timed out: " + name)
    if args.workload == "browser":
        for _ in range((args.samples+1)//2):
            interact()
        meter.sample()
    started = clock()
    wall = time.time()
    row.update(began=wall, planned_seconds=args.period*args.attempts)
    outage_end = None
    if args.workload == "outage":
        (home / "away").touch()
        row["disconnected"] = time.time()
        outage_end = clock()+600
    plan = row["events"] = []
    for i in range(1, args.attempts+1):
        room(home)
        due = started+args.period*(i-1)
        wait(due)
        key, phase = str(i), "running"
        missed = i % 11 == 0
        # After a disconnect a ready-only heartbeat cannot suppress camera work.
        # Treat the moving tray as a real reset with its own evidence, just as in camera mode.
        # loss-reset retains the adversarial overlap with the next start.
        reset = args.timing in ("camera", "loss", "reconnect") and i % 2 == 0
        end = "start" if reset else "one left" if missed else "done"
        expected = {"start": "not a job", "done": "finished", "one left": "not finished"}[end]
        event = dict(n=i, expected=expected, lag_ms=(clock()-due)*1000, start=tick() or int(time.time()*1000))
        plan.append(event)
        page.evaluate("bench.moving=true")
        if args.timing in ("loss", "loss-reset") or args.timing == "reconnect" and i % 2:
            wait(due+1.1)
            source.disconnect()
            phase = None
        if args.workload in ("shift", "outage"):
            wait(due+6)
            interact()
        wait(due+min(18, max(1, args.period*.24)))
        page.evaluate("scene => { bench.scene=scene; bench.moving=false; }", end)
        event["visible_end"] = int(time.time()*1000)
        wait(clock()+.35)
        if source and phase:
            phase = "completed"
            event["signal_end"] = tick()
        wait(due + min(26, args.period*.75))
        if source:
            if phase is None and args.timing != "loss-reset":
                source = timing.Program(JOB, KIT, folder=bench.station.home)
            phase, key = "ready", None
            event["ready_at"] = tick()
            if "signal_end" in event:
                event["end_to_ready_ms"] = event["ready_at"] - event["signal_end"]
        page.evaluate("([i, reset]) => {bench.attempt=i; if (reset) bench.scene='start'}",
                      [i+1, args.timing in ("signal", "loss-reset")])
        event["next_scene_at"] = int(time.time()*1000)
        if i % 5 == 0 or args.workload == "browser":
            save()
        wait(due+args.period)
        batch(i)
        print(f"{i}/{args.attempts} elapsed={clock()-started:.2f}s saved={len(samples['save_at_ms'])}", flush=True)
    row["saved_in_window"] = len(samples["save_at_ms"])
    row["failed_finishes_in_window"] = len(samples["failed_finish_at_ms"])
    row["wall_seconds"] = time.time()-wall
    row["timer_seconds"] = clock()-started
    row["resources"] = meter.finish()
    row["rates"] = rate_log
    row["visibility"] = page.evaluate("cameraHistory()")
    row["reported_delays"] = page.evaluate("samplingDelays()")
    row["summary"] = {name: stats(values) for name, values in samples.items() if not name.endswith("_at_ms")}
    row["interaction_end_to_end_ms"] = actions
    # Keep fault diagnostics outside the capacity window. Reconcile
    # everything through the end, including partial or unexpected jobs.
    if args.signal_tail:
        row["tail_begin"] = time.time()
        if args.signal_tail == "cut":
            source.disconnect()
        until = clock()+14
        while clock() < until:
            check()
            if args.signal_tail == "ready" and clock()-beat >= .95:
                tick()
            page.wait_for_timeout(250)
        row["tail_end"] = time.time()
    if args.side_lag_ms:
        row["side_buffer"] = page.evaluate("bench.sideBuffer || []")
        if [b["attempt"] for b in row["side_buffer"] if b["frames"]] != list(range(1, args.attempts+1)):
            report["failures"].append("The delayed side camera missed a tray change")
    if source and args.signal_tail != "cut":
        source.disconnect()
    target = clock()+30
    while clock() < target:
        check()
        successful = [one for one in receiver_log(home) if one.get("shots")]
        if len(successful) >= args.attempts:
            break
        page.wait_for_timeout(300)
    page.wait_for_timeout(500)
    # A slow last save can complete while the receiver catches up. Retain
    # the response time without treating that overrun as sustainable.
    row["after_window"] = page.evaluate("measurements()")["batch"]
    for key in ("save_at_ms", "working_at_ms", "http_error", "watch_problem_ms", "interaction_timeout"):
        samples[key].extend(row["after_window"].get(key, ()))
    if row["saved_in_window"] != args.attempts:
        report["failures"].append(f"Expected {args.attempts} save responses in the test window, observed {row['saved_in_window']}")
    reconcile(args, home, bench.station.home, page, report, row, samples)
    save()


def reconcile(args, home, station, page, report, row, samples):
    from station import runs
    # A rendering stall still fails this trial. Record whether an attempt
    # was lost or changed independently of latency and resource checks.
    record_failures = []

    def record_failure(reason):
        record_failures.append(reason)
        report["failures"].append(reason)

    calls = receiver_log(home)
    jobs = [r for r in calls if r.get("number")]
    saved = [json.loads(p.read_bytes()) for p in (station / "runs").glob("*/run.json")]
    records = [one for one in saved if one["kind"] == "work"]
    work = sorted((one for one in records if one.get("state") == "finished"),
                  key=lambda x: (x.get("sent") or {}).get("number", -1))
    row["unfinished"] = [dict(run=one["run"], state=one.get("state"), started=one.get("started"))
                         for one in records if one.get("state") != "finished"]
    if row["unfinished"]:
        record_failure(f"{len(row['unfinished'])} extra incomplete recordings")
    expected = {name for name, _ in roles(args.views)}
    row.update(saved=len(work), received=len(jobs), calls=calls,
               storage_bytes=sum(p.stat().st_size for p in station.rglob("*") if p.is_file()),
               network_body_bytes=sum(r["body_bytes"]+r["reply_bytes"] for r in calls))
    issues = report["failures"]
    row["intervals_over_500ms"] = sum(t > 500 for t in samples["observer_ms"])
    journal = station / "journal.jsonl"
    observed = row["intervals_over_500ms"]
    confirmed = len(samples["reported_delay_ms"])
    missed = len(samples["unreported_delay_ms"])
    row["delay_witness"] = dict(confirmed=confirmed, missed=missed)
    if observed != confirmed + missed or missed or confirmed > row["reported_delays"]["count"]:
        issues.append("Unreported observation delay")
    # The normal watch heartbeat can batch several intervals. Give the
    # last batch a turn, outside the timed window, without forcing a flush.
    started = clock()
    while True:
        events = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
        row["delay_log"] = [e for e in events if "longest_ms" in e]
        count = sum(e["intervals"] for e in row["delay_log"])
        if count >= confirmed:
            break
        if clock()-started > 12:
            issues.append("Observation delay absent from local journal")
            break
        page.wait_for_timeout(250)
    row["journal_wait_ms"] = (clock()-started)*1000
    row["evidence"] = []
    for run in sorted(records, key=lambda item: item["run"]):
        checked = []
        for shot in run["photos"] + run.get("withheld", []):
            path = station / "runs" / run["run"] / shot["file"]
            digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
            checked.append({"file": shot["file"], "at": shot["at"], "digest": digest,
                            "withheld": shot in run.get("withheld", [])})
            if digest is None or digest != shot["sha256"]:
                record_failure("Missing or changed saved photo")
        row["evidence"].append(dict(run=run["run"], state=run.get("state"), kept=run.get("kept"), shots=checked))
    if [event["n"] for event in row["events"]] != list(range(1, args.attempts+1)):
        record_failure("Missing or out-of-order fixture events")
    if len(work) != args.attempts or len(jobs) != args.attempts:
        record_failure(f"Expected {args.attempts} attempts, saved {len(work)}, received {len(jobs)}")
    if args.workload == "outage":
        when = row["reconnected"]
        backlog = [r for r in jobs if runs.moment(r["ended"]) < when]
        row["backlog"] = len(backlog)
        row["drain_s"] = max((r["at"]-when for r in backlog), default=None)
        row["outage_s"] = when-row["disconnected"]
        row["receiver_processing_s"] = sum(r["elapsed_ms"] for r in backlog)/1000
        if row["outage_s"] < 600:
            issues.append("Short outage")
        if not backlog or row["drain_s"] > 300:
            issues.append("Outage backlog empty or did not drain in time")
    if max(row.get("max_clock_difference_s", 0), abs(row["wall_seconds"]-row["timer_seconds"])) > 2:
        issues.append("Wall clock and monotonic time diverged")
    if samples["watch_problem_ms"] or samples["interaction_timeout"] or samples["http_error"]:
        issues.append("Watch fault, interaction timeout or HTTP error")
    if any(x > 1000 for x in samples["long_task_ms"]):
        issues.append("UI long task over one second")
    if not samples["observer_ms"] or max(samples["observer_ms"]) > 1000:
        issues.append("Missing observation or interval over one second")
    if len(row["streams"]["first"]) != args.views:
        issues.append("Missing first visible frame")
    for event, one, got in zip(row["events"], work, jobs):
        n = event["n"]
        trouble = []
        if (one.get("sent", {}).get("number") != n or got["number"] != n or not one.get("kept")
                or got.get("mismatch") or got["answer"] != event["expected"] or one.get("answer") != event["expected"]):
            trouble.append("answer or acknowledgment")
        if one.get("unseen") or (n > 1 and one.get("unwatched")):
            trouble.append("gap")
        if (one["started"], one["ended"]) != (got["started"], got["ended"]):
            trouble.append("timestamps")
        if [s["sha256"] for s in one["photos"]] != [s["sha256"] for s in got["shots"]]:
            trouble.append("digests")
        for when in ("before", "after"):
            if sorted(s["camera"] for s in got["shots"] if s["when"] == when) != sorted(expected):
                trouble.append(when)
        if not any(s["when"] == "during" for s in got["shots"]):
            trouble.append("during")
        for shot in got["shots"]:
            if shot["tag"] != n or (shot["when"] != "during" and shot["height"] != args.height):
                trouble.append("foreign or resized picture")
        source = "robot" if "signal_end" in event else "camera"
        if (one.get("timing") or {}).get("source") != source or got.get("timing") != one.get("timing"):
            trouble.append("source")
        if source == "robot" and (round(runs.moment(one["started"])*1000) != event["start"]
                                  or round(runs.moment(one["ended"])*1000) != event["signal_end"]):
            trouble.append("signal timing")
        if len(samples["working_at_ms"]) >= n:
            event["start_to_watching_ms"] = samples["working_at_ms"][n-1]-event["start"]
        if "signal_end" in event:
            last = [runs.moment(s["at"]) for s in got["shots"] if s["when"] == "after"]
            if last:
                event["end_to_photo_ms"] = round(max(last)*1000)-event["signal_end"]
        if len(samples["save_at_ms"]) >= n:
            event["end_to_saved_ms"] = samples["save_at_ms"][n-1]-event.get("signal_end", event["visible_end"])
        event["end_to_receiver_ms"] = got["at"]*1000-event.get("signal_end", event["visible_end"])
        if trouble:
            record_failure(f"Attempt {n} failed checks for {', '.join(sorted(set(trouble)))}")
    if len(samples["save_at_ms"]) != args.attempts:
        record_failure("Wrong number of saved responses")
    diagnostics = server_diagnostics(station.parent.parent / "app" / "station.log")
    if diagnostics:
        row["server_diagnostics"] = diagnostics
        issues.append("Server wrote a diagnostic log")
    row["operator"] = page.evaluate("""async () => {
      const {page} = await import('/page.js');
      return { today: page.state.today, unsent: page.state.fullshift.unsent,
               displayed: document.querySelector('.fact.huge dd')?.textContent };
    }""")
    local_day = runs.when(runs.now()).date()
    expected_today = dict.fromkeys(runs.ANSWERS, 0)
    for one in work:
        if runs.when(one["started"]).date() == local_day:
            expected_today[runs.answer(one)] += 1
    if row["operator"]["today"] != expected_today:
        record_failure("The screen did not match today's saved outcomes")
    if row["operator"]["unsent"] or row["operator"]["displayed"] != str(row["operator"]["today"]["finished"]):
        record_failure("Operator totals not settled")
    row["record_failures"] = record_failures
