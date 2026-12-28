"""Time real managed queue drains against a loopback receiver with or without HTTP persistence."""
import time
from unittest.mock import patch

from run import MIB, room
from workloads import jpeg


def exercise(args, src, home, report, save):
    from tests import bench as fixture
    from station import fullshift, runs

    accepted = []
    requests = []
    streams = []

    class Receiver(fixture.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0" if args.close_each else "HTTP/1.1"
        disable_nagle_algorithm = True

        def setup(self):
            super().setup()
            self.connection.settimeout(15)
            streams.append(time.perf_counter())

        def parse_request(self):
            if not super().parse_request():
                return False
            if self.command == "PUT" and "/jobs/" in self.path:
                requests.append(int(self.headers["Content-Length"]))
            return True

    item = jpeg(2026) if args.images else fixture.JPEG
    bench = fixture.Bench()
    room(home, 64*MIB+args.samples*args.attempts*(len(item)*6+32768))
    bench.setUp()
    try:
        with patch.object(fixture, "BaseHTTPRequestHandler", Receiver):
            bench.ready()
        row = report["measurements"]["drain"] = dict(trials=accepted, receiver=Receiver.protocol_version,
                                                     process_cpu="includes the in-process stand-in",
                                                     caller_cpu="outbox thread only")
        with patch.object(fixture, "JPEG", item):
            for i in range(args.samples):
                room(home, 16*MIB+args.attempts*(len(item)*6+32768))
                names = [bench.run_once("work") for _ in range(args.attempts)]
                assert len(fullshift.unsent(bench.station)) == args.attempts
                opened, issued = len(streams), len(requests)
                start, cpu, thread = time.perf_counter_ns(), time.process_time_ns(), time.thread_time_ns()
                bench.send()
                elapsed = dict(caller_cpu_ms=(time.thread_time_ns()-thread)/1e6, cpu_ms=(time.process_time_ns()-cpu)/1e6,
                               wall_ms=(time.perf_counter_ns()-start)/1e6, connections=len(streams)-opened,
                               requests=len(requests)-issued, body_bytes=sum(requests[issued:]))
                assert elapsed["requests"] == args.attempts and not fullshift.unsent(bench.station)
                for name in names:
                    saved = runs.read(bench.station, name)
                    assert saved["kept"] and saved["answer"] == "finished"
                    number = saved["sent"]["number"]
                    assert bench.fullshift.jobs[number]["photos"]
                    bench.fullshift.jobs[number] = {}  # free the receiver's copy of the images
                accepted.append(elapsed)
                if i % 10 == 0:
                    save()
        row.update(jobs=len(bench.fullshift.jobs), requests=len(requests),
                   connections=sum(one["connections"] for one in accepted))
        assert row["jobs"] == row["requests"] == args.samples*args.attempts
        print(row["jobs"], "accepted,", row["connections"], "connections", flush=True)
        save()
    finally:
        bench.doCleanups()
