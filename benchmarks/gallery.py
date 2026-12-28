"""Return to a populated shift. Check the newest and oldest job over the real /files/ route."""
import base64
import time

from receiver import roles
from run import MIB, room, stats
from telemetry import Meter


def populate(bench, browser, args, script):
    from station.checkin import check_in
    from station.runs import SHOWN
    check_in(bench.station)
    room(bench.temp, 32*MIB + SHOWN*args.views*MIB)
    page = browser.new_page()
    try:
        page.evaluate("() => {"+script+"}")
        for number in range(1, SHOWN+1):
            name = bench.do("run.start", kind="work", tab="one")["run"]
            for when, scene in (("before", "start"), ("after", "done")):
                for camera, device in roles(args.views):
                    value = page.evaluate("([n,id,s]) => {bench.attempt=n; return bench.photo(id,s)}",
                                          [number, device, scene])
                    bench.do("run.photo", run=name, when=when, camera=camera, data=base64.b64decode(value))
            bench.do("run.finish", run=name)
            bench.send()
        recent = bench.look("recent")
        assert len(recent) == SHOWN and all(obj["answer"] == "finished" for obj in recent)
        return [obj["run"] for obj in recent]
    finally:
        page.close()


VISIBLE = """() => {
  const strip = document.querySelector(".screen.shift .strip");
  if (!strip) return false;
  const edge = strip.getBoundingClientRect();
  const visible = Array.from(strip.querySelectorAll("button")).filter(el => {
    const rect = el.getBoundingClientRect();
    return rect.left < edge.right && rect.right > edge.left;
  });
  return visible.length > 0 && visible.every(el => el.querySelector("img")?.naturalWidth > 0);
}"""


def until(page, condition):
    # Some engines enforce Station's CSP inside wait_for_function.
    deadline = time.monotonic() + 10
    while not page.evaluate(condition):
        if time.monotonic() > deadline:
            raise TimeoutError("Visible shift pictures did not arrive in ten seconds")
        page.wait_for_timeout(10)


def review(args, page, row, expected, station_pid, browser_pid):
    strip = page.locator(".screen.shift .strip")
    page.evaluate("observeStation()")
    page.get_by_text("Starting views captured.", exact=False).first.wait_for(timeout=60000)
    until(page, VISIBLE)
    received = []

    def picture(response):
        if "/files/" in response.url and response.request.resource_type == "image":
            assert response.status == 200
            assert "no-store" in response.headers["cache-control"]
            received.append(int(response.headers["content-length"]))

    page.on("response", picture)
    trials = row["trials"] = []
    interactions = row["interaction_ms"] = []
    meter = Meter(station=station_pid, browser=browser_pid)
    for _ in range(args.samples):
        received.clear()
        start = time.monotonic()
        page.reload(wait_until="domcontentloaded")
        until(page, VISIBLE)
        reload_ms = (time.monotonic()-start)*1000
        page.wait_for_timeout(500)
        opened = dict(reload_ms=reload_ms, reopen_bytes=sum(received), reopen_requests=len(received))
        page.locator('nav a[href="#/setup"]').click()
        page.locator(".screen.setup").wait_for()
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
        received.clear()
        start = time.monotonic()
        page.locator('nav a[href="#/shift"]').click()
        until(page, VISIBLE)
        wall = (time.monotonic()-start)*1000
        # Let speculative image requests start too. This interval is outside the latency measurement.
        page.wait_for_timeout(500)
        # Older builds carry the record ID only in the image URL.
        assert strip.locator("button").evaluate_all("""els => els.map(e =>
            e.dataset.run || decodeURIComponent(new URL(e.querySelector('img').src).pathname)
                .split('/').at(-2))""") == expected
        trials.append(dict(**opened, visible_ms=wall, image_bytes=sum(received), requests=len(received),
                           total_bytes=opened["reopen_bytes"] + sum(received)))
        row["page"] = page.evaluate("measurements()")
        batch = row["page"]["batch"]
        interactions.extend(batch.get("interaction_ms", []))
        assert not batch.get("interaction_timeout") and len(batch.get("interaction_ms", [])) == 2
        meter.sample()
    row["resources"] = meter.finish()
    row["summary"] = {k: stats([one[k] for one in trials]) for k in trials[0]}
    row["summary"]["interaction_ms"] = stats(interactions)
    # Keyboard review must still work after traversing a whole strip.
    last = strip.locator("button").last
    last.focus()
    until(page, """() => document.activeElement?.querySelector('img')?.naturalWidth > 0""")
    last.press("Enter")
    photos = page.locator("dialog[open] img")
    photos.first.wait_for()
    assert photos.count() == 2*args.views
    assert photos.evaluate_all("(els,id) => els.every(e => e.src.includes('/'+id+'/'))", expected[-1])
    until(page, """() => [...document.querySelectorAll("dialog[open] img")].every(e => e.naturalWidth > 0)""")
    row["reviewed"] = len(expected)
