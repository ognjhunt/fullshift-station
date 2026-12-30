"""A disposable Records workspace with fictional production, no controller and no background tasks."""

import os
import sys
import tempfile
import threading
import time
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from station import api, equipment, everything, jobs, ledger, place, runs, server, timing  # noqa: E402
from station.files import write_json  # noqa: E402

assert everything
HOUR = 3600000


def populate(s):
    """Only called inside the disposable example. No files from another station are read."""
    jobs.save(
        s,
        dict(
            words="Sort red pieces into a tray",
            title="Offline example · Sort red pieces",
            proof="One red piece is in the tray and the gripper is clear.",
            reject="A piece is missing, damaged or outside the tray.",
        ),
    )
    with s.edit() as facts:
        facts["example"] = True
        facts["equipment"] = dict(
            id="DEMO-01",
            name="Training cell",
            driver="Example arm",
            views=["main"],
            models={"main": "Example overhead camera"},
            armCount=1,
            workcell=dict(tool="Parallel gripper", fixture="Red tray", program="Sort one piece"),
        )
    scope = ledger.scope(s.facts)
    current = api.call("records.read", s, {})["targets"]
    api.call(
        "records.targets",
        s,
        dict(
            scope=scope,
            job=current["id"],
            revision=0,
            acceptedPerHour=30,
            costPerAcceptedUsd=0.65,
            interventionsPerHour=2,
            inferencePerHourUsd=None,
        ),
    )
    anchor = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    seq = 0
    for index, (version, accepted, other, help_count, downtime) in enumerate(
        [
            ("1.0", 22, 3, 4, 9),
            ("1.0", 24, 2, 3, 7),
            ("1.1", 31, 2, 2, 4),
            ("1.1", 33, 1, 1, 3),
            ("1.2", 20, 3, 3, 8),
        ]
    ):
        start = int((anchor - timedelta(days=5 - index)).timestamp()) * 1000
        kind = "test" if index == 4 else "production"
        config = equipment.identity(s, s.facts)
        model = dict(
            provider="Example provider",
            model="Sorter",
            version=version,
            controller="Example-1",
            sdk="Fixture",
            views={"overhead": "main"},
            callLimit=100,
            maxAgeSeconds=0.6,
        )
        key = timing.digest("fictional", model)
        config.update(
            id=timing.digest(config["id"], key),
            intelligence=model,
            controller="Example-1",
            fingerprint=key,
            assetId=timing.digest("demo-arm"),
            qualification=dict(machine=timing.digest("demo"), layout=timing.digest("example")),
        )
        api.call(
            "records.shift",
            s,
            dict(
                scope=scope,
                start=start,
                end=start + HOUR,
                kind=kind,
                rework=1 if other > 1 else 0,
                otherUsd="18.25",
                otherBasis="actual",
            ),
        )
        events = [("help", 2, "Realigned a piece in the feeder")] * help_count + [
            ("downtime", downtime, "Cleared a tray jam")
        ]
        if index == 2:
            events.append(("maintenance", None, "Replaced the gripper pads"))
        for j, (category, amount, note) in enumerate(events):
            api.call(
                "records.event",
                s,
                dict(
                    scope=scope,
                    id=timing.digest(index, j)[:32],
                    type=category,
                    at=start + (j + 1) * 9 * 60000,
                    amount=amount,
                    note=note,
                ),
            )
        with ledger.database(s.home, write=True) as db:
            for number in range(accepted + other):
                assisted = index == 0 and number == accepted
                seq += 1
                at = start + (number + 1) * 90000
                run = datetime.fromtimestamp(at / 1000).strftime("%Y%m%d-%H%M%S")
                signal = timing.digest("fictional", seq)
                photos = [
                    dict(
                        when=moment,
                        camera="main",
                        file=moment + "-main.jpg",
                        at=timing.iso(at + off),
                        sha256=timing.digest("fictional-photo", seq, moment),
                    )
                    for moment, off in (("before", 0), ("after", 15000))
                ]
                one = dict(
                    run=run,
                    kind="work",
                    state="finished",
                    started=timing.iso(at),
                    ended=timing.iso(at + 15000),
                    finished_at=timing.iso(at + 15000),
                    job=s.facts["job"],
                    views={"main": 1},
                    photos=photos,
                    v2_until=at // 1000 + 3600,
                    v2_expired=timing.iso(at + HOUR),
                    setup=dict(to="demo", number=1),
                    sent=dict(to="demo", number=seq, setup=1),
                    kept=timing.iso(at + 16000),
                    answer="finished" if number < accepted or assisted else "not finished",
                    office_helped=assisted,
                    timing=dict(source="robot", id=signal),
                    production=dict(scope=scope, kind=kind, configuration=config, agreement=None),
                )
                one["receipt"] = runs.evidence_id(one)
                folder = s.home / "runs" / run
                folder.mkdir(parents=True)
                write_json(folder / "run.json", one)
                ledger.append(
                    db,
                    scope,
                    "inference",
                    signal,
                    dict(
                        started=at + 1000,
                        durationMs=82,
                        signal=signal,
                        configuration=key,
                        provider=model["provider"],
                        model=model["model"],
                        version=version,
                        hardware="DEMO-01",
                        controller="Example-1",
                        status="returned",
                        basis="estimated",
                        microUsd=18000 if index < 2 else 10000,
                    ),
                )


class Example(server.App):
    def state(self, mark=None):
        data = super().state(mark)
        data.update(
            step="records",
            recent=[],
            cameras=[],
            hardware=None,
            execution=None,
            fullshift={"managed": True, "monitoring": False, "scheduled": True},
        )
        return data


class Preview(server.Handler):
    def send_header(self, key, value):
        if key == "Permissions-Policy":
            value = "camera=(), microphone=(), geolocation=()"
        super().send_header(key, value)

    def page(self, path):
        if path == "/screens.json":
            return self.send(200, ["records.js"])
        return super().page(path)

    def do_POST(self):
        if urlsplit(self.path).path not in (
            "/api/records.read",
            "/api/records.event",
            "/api/records.void",
            "/api/records.shift",
            "/api/records.voidShift",
            "/api/records.targets",
            "/api/records.export",
            "/api/page.bye",
            "/api/page.trouble",
        ):
            return self.refuse(403, "This offline example only supports Records.")
        return super().do_POST()


@contextmanager
def workspace():
    old = {k: v for k, v in os.environ.items() if k.startswith("FULLSHIFT_")}
    for key in old:
        del os.environ[key]
    previous = api.running
    try:
        with tempfile.TemporaryDirectory(prefix="station-records-example-") as folder:
            os.environ.update(
                FULLSHIFT_APP_HOME=str(Path(folder) / "app"),
                FULLSHIFT_STATIONS=str(Path(folder) / "data"),
                FULLSHIFT_LOCAL_STATUS_DISABLED="1",
            )
            app = Example(place.make("Fictional site"))
            api.running = app
            populate(app.station)
            before = set(threading.enumerate())
            with server.Server(("127.0.0.1", 0), Preview) as local:
                local.app, app.server = app, local
                thread = threading.Thread(
                    target=local.serve_forever, kwargs={"poll_interval": 0.25}, daemon=True
                )
                thread.start()
                try:
                    yield app, server.address("http://127.0.0.1:" + str(local.server_port))
                finally:
                    app.close()
                    local.shutdown()
                    thread.join(5)
                    # An answer that is still on its way may write a last file. The folder goes only after it.
                    for other in threading.enumerate():
                        if other not in before and other is not threading.current_thread():
                            other.join(2)
    finally:
        api.running = previous
        for key in list(os.environ):
            if key.startswith("FULLSHIFT_"):
                del os.environ[key]
        os.environ.update(old)


if __name__ == "__main__":
    with workspace() as (app, url):
        print("Opening a fictional Station record on this computer. Close the browser tab to finish.")
        if not webbrowser.open(url):
            print("Open this one-time link in a local browser", url)
        start = time.monotonic()
        last = None
        try:
            while not app.done.wait(1):
                if app.watched():
                    last = time.monotonic()
                elif time.monotonic() - (last or start) > (10 if last else 300):
                    break
        except KeyboardInterrupt:
            pass
