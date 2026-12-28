"""Exercise standalone readers on socket pairs, loopback UDP, files and in-memory pictures."""
import io
import os
import subprocess
import tracemalloc
from datetime import datetime, timezone
from email.message import Message
from unittest import mock

from run import MIB, measure, room
from stills import frame
from workloads import profile


def controller(name, n):
    # Use the repository's protocol-specific synthetic peers and request whitelist.
    from test_robots import WORKING, ask, only_reads
    peers = []
    def sample():
        outcome, peer = ask(name, WORKING[name])
        assert outcome["state"] == "running" and outcome["reason"] is None
        peers.append(peer)
    _, row = measure(sample, n)
    row["request_bytes"] = []
    for peer in peers:
        sent = peer.sent()
        assert sent and all(only_reads(name, data) for data in sent)
        assert all(not thread.is_alive() for thread in peer.threads)
        row["request_bytes"].append(sum(map(len, sent)))
    return row


class Snapshot(io.BytesIO):
    def __init__(self, data, chunk):
        self.chunk = chunk
        self.headers = Message()
        self.headers["Content-Type"] = "multipart/x-mixed-replace" if chunk else "image/jpeg"
        super().__init__(b"--scene\r\nContent-Type: image/jpeg\r\n\r\n"+data+b"\r\n--scene\r\n" if chunk else data)

    def read1(self, n):
        return self.read(min(n, self.chunk or n))


def exercise(args, src, home, report, save):
    import cameras
    import robots
    from test_robots import WORKING
    assert set(WORKING) == set(robots.READERS)
    assert set(cameras.WAYS) == {"file", "newest", "url", "stream", "device"}
    results = report["measurements"]["interfaces"] = {}
    for name in sorted(WORKING):
        key = "controller_"+name
        results[key] = controller(name, args.samples)
        print(key, results[key]["summary"]["median"], flush=True)
        save()

    data, now = frame(1, "end", "side", args.height, "delivered"), datetime.now(timezone.utc)
    place = home/"pictures"
    room(home, 48*MIB+max(args.sizes)*8192)
    place.mkdir()
    current = place/"latest.jpg"
    current.write_bytes(data)
    def sample(name, kind, *, chunk=0, system="linux", **settings):
        camera = dict(id="test", picture=cameras._checked_way({"from": kind, **settings}))
        def open_frame(request, timeout):
            assert request.host == "127.0.0.1:9"
            return Snapshot(data, chunk)
        def simulated(command, **kwargs):
            assert command[0] == "synthetic-ffmpeg"
            assert (dict(linux="v4l2", darwin="avfoundation", win32="dshow")[system]
                    if kind == "device" else "concat") in command
            return subprocess.CompletedProcess(command, 0, data, b"")
        def take():
            picture = cameras.take(camera, home, now, opener=open_frame, run=simulated, system=system)
            assert picture["data"] == data and picture["from"] == kind
        with mock.patch.object(cameras.picture, "ffmpeg", new=lambda: "synthetic-ffmpeg"):
            _, row = measure(take, args.samples)
            if args.profile:
                # Include background timeout threads in allocation peaks. cProfile below is per-thread.
                tracemalloc.start()
                try:
                    take()
                    row["peak_python_bytes"] = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                if kind == "newest":
                    row["listing"] = profile(lambda: cameras._newest(place, settings["match"]))
                if chunk:
                    row["parser"] = profile(lambda: cameras._fetch(home, settings["address"], None, open_frame))
        row.update(frame_bytes=len(data), chunk=chunk, method=kind)
        results[name] = row
        print(name, row["summary"]["median"], flush=True)
        save()
    sample("still", "file", path="pictures/latest.jpg")
    sample("snapshot", "url", address="http://127.0.0.1:9/frame")
    for chunk in (65536, 1460):
        sample(f"mjpeg_{chunk}", "stream", chunk=chunk, address="http://127.0.0.1:9/video")
    sample("rtsp_stub", "stream", address="rtsp://127.0.0.1:9/live")
    for system, name in (("darwin", "Bench"), ("linux", "/dev/video123"), ("win32", "Bench")):
        sample(system+"_stub", "device", device=name, system=system)
    total = 0
    for size in sorted(set(args.sizes)):
        while total < size:
            if total % 128 == 0:
                room(home, 32*MIB)
            old = place/f"picture-{total:06d}.jpg"
            old.touch()
            os.utime(old, (1000000000+total,)*2)
            total += 1
        sample(f"newest_{size}", "newest", folder="pictures", match="*.jpg")
