"""Separate local HTTP delivery from UI scheduling using one authenticated loopback connection."""
import json
import threading
import time
from contextlib import closing
from http.client import HTTPConnection
from urllib.parse import urlencode

from run import MIB, room


def request(client, headers, series, path, data=None):
    start = time.perf_counter_ns()
    cpu = time.process_time_ns()
    client.request("GET" if data is None else "POST", path, body=data, headers=headers)
    reply = client.getresponse()
    first = time.perf_counter_ns()
    answer = reply.read()
    end = time.perf_counter_ns()
    series["samples"].append(dict(
        headers_ms=(first-start)/1e6, body_ms=(end-first)/1e6,
        total_ms=(end-start)/1e6, cpu_ms=(time.process_time_ns()-cpu)/1e6,
        reply_bytes=len(answer), sent_bytes=len(data or b"")))
    assert reply.status == 200 and len(answer) == int(reply.getheader("Content-Length"))
    return answer


def exercise(args, src, home, report, save):
    from tests.bench import Bench
    from station import api, runs, server
    from photos import ROLES, pictures, verify
    from stills import storage
    if args.images:
        room(home, storage(args.samples, args.views, args.height) + (64+args.samples)*MIB)
    bench = Bench()
    info = report["measurements"]["local-http"] = {key: {"samples": []} for key in ("alive", "state", "script", "photo")}
    expected = (src/"next"/"web"/"eyes.js").read_bytes()
    seen = set()
    try:
        bench.setUp()
        bench.cameras(*ROLES[:args.views])
        bench.job()
        with server.Server(("127.0.0.1", 0), server.Handler) as web:
            web.app = api.running
            port = web.server_address[1]
            auth = server.word(web.app.key, "page", web.app.run, port)
            worker = threading.Thread(target=web.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
            worker.start()
            try:
                with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as client:
                    client.connect()
                    original = client.sock
                    headers = {"X-Station": auth, "Content-Type": "application/octet-stream"}
                    for i in range(1, args.samples+1):
                        alive = request(client, headers, info["alive"], "/alive")
                        assert json.loads(alive)["it"]
                        state = request(client, headers, info["state"], "/api/state")
                        assert json.loads(state)["n"]
                        script = request(client, headers, info["script"], "/eyes.js")
                        assert script == expected
                        if args.images:
                            frames = list(pictures(i, args.views, args.height))
                            name = bench.do("run.start", kind="practice", tab="one")["run"]
                            for moment, role, raw in frames:
                                query = urlencode(dict(run=name, camera=role, when=moment))
                                result = request(client, headers, info["photo"], "/api/run.photo?"+query, raw)
                                assert json.loads(result) == {"ok": True}
                            bench.do("run.finish", run=name)
                            verify(runs.folder(bench.station, name), runs.read(bench.station, name), frames, seen)
                            info["verified"] = len(seen)
                        assert client.sock is original, "Connection changed during trial"
                        if i % 10 == 0:
                            save()
            finally:
                web.shutdown()
                worker.join(5)
                assert not worker.is_alive()
    finally:
        bench.doCleanups()
