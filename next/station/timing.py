"""Read-only job boundaries. A controller being busy, idle or homed is never a job signal."""
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import threading
import time

from .api import part_of_state
from .files import Trouble, read_json, write_json
from .manufacturer import Controller

TTL = 12  # seconds, the workcell heartbeat window
HISTORY = 16  # cover multiple transitions between UI polls without an ever-growing log
PROGRAM = "job-timing.json"
_previous_lock = threading.Lock()


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def valid_id(value):
    return isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable() and bool(value.strip())


class Clock:
    """One producer, one connected session. Keep both edges even when the next job starts immediately."""

    def __init__(self):
        self.latest = None

    def sample(self, source, phase, attempt, at, *, explicit_ready=True):
        if (phase not in ("ready", "running", "ending", "completed", "failed")
                or (phase != "ready" and not valid_id(attempt))
                or type(at) not in (float, int) or not math.isfinite(at) or not 0 <= time.time() - at <= 3):
            raise ValueError("Use a fresh job phase and the same attempt ID from start to finish.")
        stream = digest(*source)
        key = digest(stream, attempt)
        stamp = int(at * 1000)
        previous = self.latest or {}
        same = previous.get("stream") == stream
        if same and stamp < previous["seen"]:
            raise ValueError("Job reports arrived out of order.")
        spans = list(previous["spans"]) if same and stamp - previous["seen"] <= TTL * 1000 else []
        live = spans[-1] if spans and "end" not in spans[-1] else None
        if live and (phase == "ready" or key != live["id"]):
            # Lost the finish. Never close one attempt with another one's stop.
            spans.pop()
            live = None
        # Retain the tray boundary across a coalesced ready -> running
        # notification. Keep it outside spans on disk for older readers.
        resets = previous.get("resets", {}) if spans else {}
        if phase == "running" and not any(s["id"] == key for s in spans):
            if spans and "ready" in previous:
                resets = {**resets, key: previous["ready"]}
            spans.append(dict(id=key, start=stamp))
        elif phase == "ending" and live:
            # A bench can start resetting before it finishes reporting the
            # result. Photograph the stop now, confirm its reason separately.
            spans[-1] = dict(live, closing=live.get("closing", stamp))
        elif phase in ("completed", "failed") and live:
            spans[-1] = dict(id=key, start=live["start"], end=live.get("closing", stamp), failed=phase == "failed")
        self.latest = dict(stream=stream, seen=stamp, spans=spans[-HISTORY:])
        if resets:
            self.latest["resets"] = {s["id"]: resets[s["id"]] for s in self.latest["spans"] if s["id"] in resets}
        if explicit_ready and phase == "ready" and spans and "end" in spans[-1]:
            # Request a fresh photograph after a tray reset, once per return
            # to ready. Repeated heartbeats are not new jobs or new evidence.
            self.latest["ready"] = previous.get("ready", stamp)
        return self.latest


class Program(Controller):
    """Optional publisher in an already running site program without a workcell reader."""

    drivers = ("anvil", "i2rt", "vendor", "nexarm")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.clock = Clock()
        self.path = self.folder / PROGRAM

    def tick(self, phase, attempt=None, *, at, simulated):
        """Publish on every transition and during long jobs. Never sends or accepts a command."""
        try:
            facts = read_json(self.folder / "station.json") or {}
            p = facts.get("equipment") or {}
            if (facts.get("name") != self.job or p.get("id") != self.setup or p.get("workcell")
                    or p.get("driver") != self.profile["driver"] or simulated is not False):
                raise ValueError("Use the assigned live program. A workcell already supplies job phases.")
            source = (self.job, self.setup, p["driver"], self.connection)
            value = self.clock.sample(source, phase, attempt, at)
            write_json(self.path, dict(job=self.job, id=self.setup, driver=p["driver"], sim=False,
                                       connection=self.connection, timing=value), private=True)
        except Exception:
            self.disconnect()
            raise

    def disconnect(self):
        self.clock = Clock()
        current = read_json(self.path)
        if isinstance(current, dict) and current.get("connection") == self.connection:
            write_json(self.path, {}, private=True)


def bench(station, data, connection, measured):
    """Reuse the existing status read. Never copy goals, owner keys, results or images into page state."""
    mem = station.memory
    p = mem["kit"]
    if p.get("workcell"):
        return
    arm = data.get("arm") or {}
    trial = data.get("trial") or {}
    if (not connection or arm.get("connected") is not True or arm.get("motion_fault")
            or any(row.get("sim") or row.get("simulated") for row in (data, arm, trial))
            or data.get("station_work") or data.get("measuring")
            or (trial and mem.get("private_trial") and trial.get("id") != mem["private_trial"])):
        mem.pop("bench_clock", None)
        return
    if mem.get("bench_sample") == (connection, measured):
        return
    mem["bench_sample"] = connection, measured
    source = (station.facts["name"], p["id"], p["driver"], connection)
    clock = mem.setdefault("bench_clock", Clock())
    phase, attempt = trial.get("phase"), trial.get("id")
    if phase == "ended":
        outcome = (trial.get("result") or {}).get("ended")
        phase = "completed" if outcome == "reported" else "failed"
    if not trial:
        if mem.get("private_trial"):
            return  # The private driver has a separate terminal notification.
        phase = "ready"
    clock.sample(source, phase, attempt, time.time(), explicit_ready=trial.get("phase") == "ready")


def _previous_reader(station, source, row):
    """Earlier workcell readers retain a matched completion but omit the ID while running.

    Use only their observed running -> confirmed completion in the same
    session, never the completion already on disk when the page opens.
    """
    with _previous_lock:
        local = station.memory
        clock = local.setdefault("phase_clock", Clock())
        at, phase = row["at"], row["phase"]
        if not 0 <= time.time() - at <= 3:
            prior = clock.latest
            if prior and prior["stream"] == digest(*source):
                return prior
            return None
        if phase == "running":
            if local.get("phase_stream") != source or not local.get("phase_attempt"):
                local["phase_attempt"] = str(at)
                local["phase_stream"] = source
        elif phase == "completed" and not valid_id(row.get("completed")):
            phase = "ready"
        attempt = local.get("phase_attempt")
        if phase != "running":
            local.pop("phase_attempt", None)
        if not attempt and phase != "running":
            phase = "ready"
        # An old reader can repeat a completed report. Treat that as
        # idle for matching, without implying the tray was replaced.
        return clock.sample(source, phase, attempt, at, explicit_ready=row["phase"] == "ready")


def _status(p):
    from . import workcell
    return "robot-status.json" if p.get("driver") in workcell.NETWORK else "work-status.json"


def change_hint(station):
    """A cheap reason to recheck a running station sooner. Never a signal or permission."""
    if not station:
        return None
    memory = station.memory
    kit = memory.get("kit")
    if not isinstance(kit, dict) or not memory.get("watch") or memory.get("shift_end", 0) <= time.time():
        return None
    path = station.home / (_status(kit) if kit.get("workcell") else PROGRAM)
    try:
        info = path.stat()
        version = info.st_mtime_ns, info.st_ino, info.st_size
    except OSError:
        version = None
    clock = memory.get("bench_clock") if kit.get("driver") == "nexarm" else memory.get("program_clock")
    return version, getattr(clock, "latest", None)


def _read(station, p):
    from . import workcell
    name = station.facts["name"]
    if p.get("workcell"):
        row = read_json(station.home / _status(p))
        if not isinstance(row, dict) or row.get("actual") != p["workcell"]:
            return
        # A failed phase is a negative boundary, never permission to count or operate.
        stopped = row.get("phase") == "failed" and row.get("fault") is True
        sample = dict(row, fault=False, phase="ready") if stopped else row
        if workcell.evaluate(station, p, sample)["state"] != "trial" or row.get("calibrated") is False:
            return
        if station.memory.get("shift_end", 0) > time.time():
            state = workcell.status(station, p, sample)["state"]
            # A measured one-test grant already binds the program, site and asset.
            # Use its timestamps only. Inspection can never time work.
            grant = station.memory.get("one_test") or {}
            if state != "matched" and not (state == "commissioning" and grant.get("qualified") is True
                                            and grant.get("asset") == row.get("asset")
                                            and not station.memory.get("inspection")):
                return
        source = (name, p["id"], p["driver"], row["connection"], row["asset"])
        if "timing" not in row:
            return _previous_reader(station, source, row)
    else:
        row = read_json(station.home / PROGRAM)
        if not row or (isinstance(row, dict) and isinstance(row.get("timing"), dict)
                       and (row["timing"].get("seen") or 0) < (time.time()-TTL)*1000):
            clock = station.memory.get("bench_clock") if p["driver"] == "nexarm" else station.memory.get("program_clock")
            return getattr(clock, "latest", None)
        if (not isinstance(row, dict) or row.get("job") != name or row.get("id") != p["id"]
                or row.get("driver") != p["driver"] or row.get("sim") is not False
                or not valid_id(row.get("connection"))):
            return
        source = (name, p["id"], p["driver"], row["connection"])
    clock = row.get("timing")
    if isinstance(clock, dict) and clock.get("stream") == digest(*source):
        return clock


@part_of_state("timing")
def state(station, *, remember=True):
    """Missing, corrupt, stale or unrelated program data leaves the cameras in charge."""
    p = station.memory.get("kit")
    try:
        if not p or p != station.facts.get("equipment"):
            return None
        clock = _read(station, p)
        if not clock:
            return None
        stamp = clock["seen"]
        if type(stamp) is not int or not 0 <= time.time()*1000 - stamp < TTL*1000:
            return None
        spans = clock["spans"]
        if not isinstance(spans, list) or not 0 < len(spans) <= HISTORY:
            return None
        last, keys = 0, set()
        resets = clock.get("resets")
        spans = list(spans)
        for i, span in enumerate(spans):
            if (not isinstance(span, dict) or set(span) not in (
                    {"id", "start"}, {"id", "start", "closing"}, {"id", "start", "end", "failed"})
                    or not isinstance(span["id"], str) or not re.fullmatch("[a-f0-9]{64}", span["id"])
                    or span["id"] in keys or type(span["start"]) is not int or not last <= span["start"] <= stamp
                    or ("end" not in span and i != len(spans)-1)
                    or ("closing" in span and (type(span["closing"]) is not int
                                                or not span["start"] <= span["closing"] <= stamp))
                    or ("end" in span and (type(span["end"]) is not int or not span["start"] <= span["end"] <= stamp
                                            or type(span["failed"]) is not bool))):
                return None
            if isinstance(resets, dict):
                boundary = resets.get(span["id"])
                if type(boundary) is int and last <= boundary <= span["start"]:
                    spans[i] = dict(span, ready=boundary)
            last = span.get("end", stamp)
            keys.add(span["id"])
        sample = dict(stream=clock["stream"], until=stamp + TTL*1000, spans=spans)
        ready = clock.get("ready")
        if type(ready) is int and "end" in spans[-1] and spans[-1]["end"] <= ready <= stamp:
            sample["ready"] = ready
            sample["seen"] = stamp
        # A final photo may still be saving when the program disconnects.
        # Only completed, already observed pairs may finish an open recording.
        if remember and any("end" in span for span in spans):
            station.memory["timing_receipt"] = (_binding(station), sample)
        return sample
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError, Trouble, OSError):
        return None


def _binding(station):
    return digest(station.facts["name"], station.facts.get("equipment"), station.views(),
                  station.memory.get("cycle", 0))


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def _current(station):
    sample = state(station)
    if not sample:
        receipt = station.memory.get("timing_receipt")
        if (receipt and receipt[0] == _binding(station)
                and station.memory.get("kit") == station.facts.get("equipment")
                and time.time() * 1000 < receipt[1]["until"]):
            sample = receipt[1]
    return sample


def camera_window(station, started):
    """A fresh explicit tray change still separates photos if the page missed a signal."""
    sample = _current(station)
    if not sample:
        return None, None
    previous = None
    for edge in (*sample["spans"], sample):
        ready = edge.get("ready")
        if ready is not None:
            if ready > started:
                return previous, ready
            previous = ready
    return previous, None


def finish(station, run, key):
    """Use the paired local times, never a browser-supplied robot time or verdict."""
    sample = _current(station)
    spans = sample["spans"] if sample else []
    for index, span in enumerate(spans):
        if span["id"] != key or "end" not in span:
            continue
        start, end = span["start"], span["end"]
        # A ready tray can already belong to the next job before it starts.
        # A coalesced update carries that boundary on the following span.
        following = sample.get("ready")
        if index + 1 < len(spans):
            later = spans[index+1]
            following = later.get("ready", later["start"])
        run.update(started=iso(start), ended=iso(end),
                   timing=dict(source="stopped" if span["failed"] else "robot", id=key))
        return span.get("ready"), following
    raise Trouble("The job signal changed before the photos were saved.")
