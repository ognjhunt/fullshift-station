"""Independent reader for a controller's existing video feed. No USB, gestures or actuation.

The local supervisor supplies current fixture/guard observations. Neither a camera
match, a previous approval nor an HTTP parameter can stand in for the live inputs.
"""
import base64
from dataclasses import dataclass
import hashlib
import json
import os
import re
import stat
import subprocess
import time
import threading
import weakref

from . import workers
from .nexarm_position import Hold
from .nexarm_status import number

NATIVE = {"above":"overhead", "side":"side", "robot":"wrist"}


def check(value, why):
    if not value:
        raise Hold(why)


def read_profile(path, setup):
    """Only an installation-local file can assign native instruments. Never read a job path."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os,"O_NONBLOCK",0))
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            check(stat.S_ISREG(info.st_mode) and 0 < info.st_size < 65536, "invalid optical profile")
            raw = stream.read(65536)
            check(len(raw)==info.st_size, "incomplete optical profile")
            profile = json.loads(raw)
        check(profile["setup"] == setup and profile["driver"] == "nexarm" and
              isinstance(profile["revision"],str) and profile["revision"].strip() and
              set(profile["geometry"]["roles"]) == {"above","side"}
              and set(profile["cameras"]) == set(NATIVE), "wrong optical profile")
        ids = []
        for role, device in profile["cameras"].items():
            ids.append(device["id"])
            size = device["size"]
            check(isinstance(device["id"],str) and device["id"].strip() and len(size)==2
                  and all(type(n) is int and n>0 for n in size), "invalid camera assignment")
            if role != "robot":
                check(size == profile["geometry"]["lenses"][role]["size"], "unconfirmed native resolution")
        check(len(set(ids)) == len(ids), "duplicate device")
        return profile
    except Hold:
        raise
    except (KeyError, AttributeError, TypeError, ValueError, OSError, RecursionError) as error:
        raise Hold("missing or invalid optical profile") from error


@dataclass(frozen=True)
class Batch:
    at: float
    cameras: tuple
    images: dict
    sizes: dict


class Stream:
    """Read a synchronized set from LiveViews or an equivalent manufacturer source.

    The source owns acquisition. Identity, native mode, timestamps and content must
    remain current. Reading a frame never opens the controller or resets the camera.
    """
    def __init__(self, video, roles, devices):
        self.video, self.roles = video, dict(roles)
        self.devices = dict(devices)
        check(self.roles and set(self.roles) == set(devices) and
              set(self.roles.values()) == set(video.config) and
              len(set(self.roles.values())) == len(self.roles), "camera assignment incomplete")
        ids = [spec["id"] for spec in self.devices.values()]
        check(len(set(ids)) == len(self.roles) and all(isinstance(d,str) and d for d in ids),
              "duplicate camera")
        self.hashes = set()
        self.previous = -1.

    def sample(self):
        start = time.monotonic()
        limit = start + .55
        with self.video.changed:
            while True:
                frames = self.video.current(after=max(start,self.previous))
                check(not self.video.closed.is_set(), "stream closed")
                if set(frames) == set(self.roles.values()):
                    break
                remaining = limit-time.monotonic()
                check(remaining > 0, "camera late")
                self.video.changed.wait(remaining)
        now, wall = time.monotonic(), time.time()
        images, sizes, cameras, pts, digests, stamps = {}, {}, [], [], set(), []
        for role, name in self.roles.items():
            meta, jpeg = frames[name]
            expected = self.devices[role]
            t, utc = meta["sample_pts_seconds"], meta["utc"]
            size = [meta["width"],meta["height"]]
            check(self.video.config[name] == expected["id"] == meta["id"] and size == expected["size"],
                  "camera or native format changed")
            check(number(t) and number(utc) and start <= t <= now and t > self.previous
                  and now-t < .55 and -.02 <= wall-utc < .55, "old image")
            check(isinstance(jpeg,bytes) and 4 < len(jpeg) <= 2500000 and jpeg.startswith(b"\xff\xd8")
                  and jpeg.endswith(b"\xff\xd9") and meta.get("bytes",len(jpeg)) == len(jpeg), "bad frame")
            fingerprint = hashlib.sha256(jpeg).digest()
            check(fingerprint not in self.hashes and fingerprint not in digests,"repeated frame")
            digests.add(fingerprint)
            cameras.append((meta["id"],round(t*1000000)))
            pts.append(t)
            stamps.append(utc)
            images[role], sizes[role] = jpeg, size
        check(max(pts)-min(pts) <= .2 and max(stamps)-min(stamps) <= .2, "views out of sync")
        self.previous = max(pts)
        self.hashes.update(digests)
        return Batch(min(pts),tuple(cameras),images,sizes)


def _reap(process):
    if process.poll() is None:
        process.kill()
    process.wait()
    process.stdin.close()
    process.stdout.close()


class StereoWorker:
    """Load OpenCV before observing. Keep one isolated worker per observation sequence."""
    def __init__(self, python):
        try:
            self.process = subprocess.Popen([*workers.command("stereo", python), "--session"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError as exc:
            raise Hold("independent camera measurement unavailable") from exc
        self.close = weakref.finalize(self, _reap, self.process)
        self.lock = threading.Lock()
        try:
            # Startup is before the first sample. Never extend the deadline
            # for a frame, workspace report, movement or measurement.
            # The worker prints a text line, but the pipe is binary on both platforms.
            check(self.exchange(None, 15) in (b"ready\n", b"ready\r\n"), "camera reader did not start")
        except BaseException:
            self.close()
            raise

    def exchange(self, payload, timeout=2):
        check(self.close.alive and self.lock.acquire(blocking=False), "camera reader unavailable")
        try:
            process = self.process
            reply = []
            def read():
                try:
                    if payload is not None:
                        process.stdin.write(payload + b"\n")
                        process.stdin.flush()
                    reply.append(process.stdout.readline(8192))
                except (OSError, ValueError):
                    return

            # Bound both the write of the pictures and the wait for a reply.
            task = threading.Thread(target=read, daemon=True)
            task.start()
            task.join(timeout)
            if not reply or not reply[0].endswith(b"\n"):
                self.close()
                raise Hold("independent camera measurement unavailable")
            return reply[0]
        finally:
            self.lock.release()


def geometry(spec, pair, python=None, worker=None):
    """OpenCV worker is separate from the process that owns the arm. No target or feedback input."""
    try:
        roles = spec["roles"]
        photos = [{role:base64.b64encode(sample.images[role]).decode() for role in roles} for sample in pair]
        check(len(photos) in (1,2) and all(tuple(spec["lenses"][role]["size"]) == tuple(sample.sizes[role])
              for role in roles for sample in pair), "unverified camera mode")
        payload = json.dumps(dict(geometry=spec,images=photos)).encode()
        if worker is None:
            proc = subprocess.run(workers.command("stereo", python), input=payload,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=2, check=True)
            result = json.loads(proc.stdout)
        else:
            result = json.loads(worker.exchange(payload))
        check(isinstance(result,dict) and not result.get("error"), "cannot resolve both references")
        if len(pair)==1:
            check(set(result)=={"tool","base"},"unmeasured position")
            return result
        travel = result["travel"]
        check(set(travel) == {"x","y","z","pitch"} and all(map(number,travel.values())), "invalid travel")
        return travel
    except Hold:
        raise
    except (ValueError, AttributeError, KeyError, IndexError, TypeError, OverflowError, OSError,
            subprocess.SubprocessError) as exc:
        raise Hold("independent camera measurement unavailable") from exc


@dataclass(frozen=True)
class Reading:
    at: float
    connection: str
    setup: str
    cameras: tuple
    matches: tuple
    clear: bool
    empty: bool


class BenchObserver:
    """Local adapter for Bench.station_approach. A single approach consumes this reader."""
    def __init__(self, video, profile, *, connection, setup, workspace, python=None):
        check(isinstance(connection,str) and re.fullmatch("[0-9a-f]{32}", connection)
              and re.fullmatch("HW-[A-F0-9]{12}", setup) and callable(workspace), "unidentified installation")
        profile = json.loads(json.dumps(profile, allow_nan=False))
        check(profile["setup"] == setup and profile["driver"] == "nexarm" and
              profile["revision"] and set(profile["geometry"]["roles"]) == {"above","side"},
              "wrong optical profile")
        self.stream = Stream(video,NATIVE,profile["cameras"])
        self.spec, self.python = profile["geometry"], python
        self.workspace, self.connection, self.setup = workspace, connection, setup
        self.samples = {}
        self.latest = None
        self.used = False
        self.worker = None

    def guard(self, batch):
        # The local host supplies guard state tied to this exact observation.
        status = self.workspace(batch)
        now = time.monotonic()
        check(isinstance(status,dict) and status.get("connection")==self.connection
              and status.get("setup")==self.setup and status.get("frames")==batch.cameras
              and number(status.get("at")) and batch.at <= status["at"] <= now
              and now-batch.at < 1 and now-status["at"] < .5
              and status.get("clear") is True and status.get("empty") is True
              and len(status.get("matches",{})) == len(NATIVE)
              and all(status["matches"].get(k) is True for k in NATIVE)
              and not self.stream.video.closed.is_set(), "live workspace unconfirmed")
        return status

    def capture(self):
        check(len(self.samples) < 4, "observer consumed")
        if self.worker is None:
            self.worker = StereoWorker(self.python)
        try:
            return self._capture()
        except BaseException:
            self.worker.close()
            raise
        finally:
            if len(self.samples) == 4:
                self.worker.close()

    def _capture(self):
        batch = self.stream.sample()
        if len(self.samples) in (1,3):
            delta = geometry(self.spec, [self.latest,batch], worker=self.worker)
            check(all(abs(delta[k]) <= (0.4 if k=="pitch" else 1.) for k in delta),
                  "unsettled optical position")
        else:
            geometry(self.spec, [batch], worker=self.worker)
        status = self.guard(batch)
        self.samples[batch.cameras] = self.latest = batch
        return Reading(batch.at, self.connection, self.setup, batch.cameras,
                       tuple(status["matches"][name] for name in NATIVE), status["clear"], status["empty"])

    def current(self):
        if self.latest is None:
            return False
        frames = self.stream.video.current()
        for role,name in NATIVE.items():
            if name not in frames:
                return False
            meta = frames[name][0]
            camera = self.stream.devices[role]
            if meta["id"] != camera["id"] or [meta["width"],meta["height"]] != camera["size"]:
                return False
        self.guard(self.latest)
        return True

    def travel(self, first, second):
        check(not self.used and len(self.samples)==3 and (first,second) == tuple(self.samples)[1:],
              "wrong observation sequence")
        self.used = True
        travel = geometry(self.spec,[self.samples[first],self.samples[second]],worker=self.worker)
        check(abs(travel["y"]) <= 2., "unexpected lateral travel")
        return travel
