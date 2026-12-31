"""Local independent metrology channel. A measurement can only veto a proposed step."""
import shutil
import threading
import time

from . import field
from .files import add_line, read_json, write_json
from .field import Hold, require


class Monitor:
    def __init__(self, folder, record, eyes=None):
        self.home, self.record = folder, record
        self.key = field.binding(record)
        self.previous = self.issue = self.signals = None
        self.instrument = self.last_robot = self.sample = None
        if "instrument" in record["survey"]:
            # The independent path must not fall back to tracking supplied in a file.
            require(eyes is not None, "camera")
            try:
                from .field_sensor import Instrument
                self.instrument = Instrument(record, eyes)
            except Hold:
                raise
            except (ImportError, KeyError, ValueError, AttributeError, TypeError, OverflowError, OSError):
                raise Hold("survey") from None
        self.observed = {}
        self.lock = threading.Lock()

    def read(self, *, after=None, stop=None):
        """Wait only for a newer capture after settling. Never wait for a fault to clear."""
        deadline = time.monotonic() + 2
        try:
            while True:
                with self.lock:
                    if self.issue:
                        raise Hold(self.issue)
                    row = read_json(self.home / "field-sample.json")
                    if isinstance(row, dict):
                        if row.get("connected") is False:
                            code = row.get("issue")
                            raise Hold(code if isinstance(code,str) and code in field.ACTIONS else "interrupted")
                        self.signals = {k: row[k] for k in ("connected", "responsive", "powered", "protected", "fault",
                                                           "temperature", "freeBytes") if type(row.get(k)) in (int, float, bool)}
                    now = time.time()
                    require(read_json(self.home / "installation.json") == self.record, "identity")
                    if self.instrument:
                        telemetry(self.record, row, now)
                        row = self.instrument.observe(row)
                        now = time.time()
                    if "instruments" in self.record["survey"]:
                        require("images" not in row and row["hands"].keys() ==
                                self.record["survey"]["instruments"].keys(),"camera")
                    result = field.inspect(self.record, row, now)
                    self.signals["freeBytes"] = min(shutil.disk_usage(self.home).free, row["freeBytes"])
                    require(self.signals["freeBytes"] > self.record["observed"]["limits"]["reserveBytes"], "storage")
                    shots = row["frames"]
                    require(shots.keys() == row["cameras"].keys(), "camera")
                    field.frames(shots, row["robotAt"], now, depth=self.record["requested"] == "tray")
                    require(self.last_robot is None or row["robotAt"] >= self.last_robot, "interrupted")
                    if self.sample:
                        for old,new in zip(self.sample.get("drives",()), row.get("drives",())):
                            require(new["at"] >= old["at"] and (new["at"] != old["at"] or new == old), "interrupted")
                    self.sample = row
                    self.last_robot = row["robotAt"]
                    for role, frame in shots.items():
                        prior = self.observed.get(role)
                        # Same sample can be polled twice. A new timestamp with an old ID is frozen.
                        require(not prior or frame == prior or
                                frame["at"] > prior["at"] and frame["id"] != prior["id"], "camera")
                    self.observed = shots
                if after is None or min([row["robotAt"], *(s["at"] for s in shots.values())]) > after:
                    break
                require(time.monotonic() < deadline and stop is not None and not stop.wait(.04), "camera")
            if after is not None:
                field.frames(shots, row["robotAt"], now, self.previous)
                self.previous = shots
            return row, result
        except Hold as why:
            self.issue = why.code
            raise
        except (KeyError, TypeError, ValueError, AttributeError, OSError, OverflowError):
            self.issue = "interrupted"
            raise Hold(self.issue) from None


class Run:
    """One local attempt. The replay contains only geometry and fixed labels."""
    def __init__(self, monitor, folder, stop, arm):
        self.monitor, self.folder, self.stop, self.arm = monitor, folder, stop, arm
        self.grip = field.Grip(monitor.record["survey"]["trackingTolerance"])
        self.replay = dict(events=[], tolerance=self.grip.tolerance)
        self.last = time.monotonic()
        self.turn = 0
        self.issue = None
        self.misses = 0
        self.save("start", configuration=monitor.key)

    def save(self, kind, **fields):
        add_line(self.folder / "timeline.jsonl", dict(kind=kind, at=time.time(), turn=self.turn, **fields))

    def failed(self, code):
        self.issue = self.issue or code
        self.monitor.issue = self.issue
        self.stop.set()
        self.save("hold", code=code)
        self.archive()
        write_json(self.folder / "field.json", dict(issue=self.issue, quality="uncertain"), private=True)
        raise Hold(code)

    def archive(self):
        if self.monitor.signals:
            self.replay.update(signals=self.monitor.signals, limits={
                k:self.monitor.record["observed"]["limits"][k] for k in ("temperature","reserveBytes")})
        write_json(self.folder / "replay.json", self.replay, private=True)

    def proposal(self, eyes):
        """Reobserve after inference. Reject even a small local change, including at a wrist."""
        import cv2
        import numpy as np
        self.turn += 1
        before = eyes.kept
        self.save("proposal", wait=time.monotonic()-self.last)
        eyes.look()
        require(not eyes.old and before.keys() == eyes.kept.keys(), "camera")
        change = 0
        for role, (then, old, *_) in before.items():
            at, new = eyes.kept[role][:2]
            require(then < at and old.shape == new.shape, "camera")
            # Compare local patches, not image means that hide a moved cube.
            delta = cv2.absdiff(old, new).max(axis=2).astype(np.float32)
            change = max(change, float(cv2.blur(delta, (8, 8)).max()))
        self.replay.setdefault("change", []).append(change)
        if change > 24:
            self.save("discard", code="stale", age=at-then)
            self.misses += 1
            if self.misses >= 2:
                self.failed("stale")
            return False
        self.misses = 0
        return True

    def before(self, goal):
        row, result = self.monitor.read()
        self.save("proposed", target=dict(goal), frames=row["frames"], robotAt=row["robotAt"])
        self.start = time.time()
        self.monitor.previous = row["frames"]
        self.opening = self.arm.read()["open"]
        self.action = "travel"
        if "claw" in goal:
            target = 50 - goal["claw"]
            if target < self.opening and target < 90:
                self.action = "close"
            elif target > self.opening and self.grip.stage in ("contact", "lifted", "retained"):
                self.action = "release"
                require(self.grip.stage == "retained", "proof")
        # Low approaches and closes must lie inside a measured, usable region.
        if self.action == "close":
            require(self.grip.stage in ("open","stable"), "proof")
            record = self.monitor.record
            margin = field.closing_margin(record["survey"], row, self.arm.robot.target, record["observed"]["workZones"])
            self.save("clearance", margin=margin, yaw=row["tracking"]["yaw"], opening=row["tracking"]["opening"])
        if self.grip.stage == "released":
            require(self.action == "travel" and "claw" not in goal, "release")
        if self.grip.stage == "contact":
            require(self.action == "travel" and goal.get("z",0) > self.arm.robot.target["z"]
                    and all(goal.get(k,v) == v for k,v in self.arm.robot.target.items() if k != "z"), "lift")
        if self.action == "close" or "z" in goal or "x" in goal or "y" in goal:
            predicted = {**self.arm.robot.target, **goal}
            observed = self.monitor.record["observed"]
            regions = self.monitor.record["survey"]["zones"]
            require(any(all(lo <= predicted[axis] <= hi
                            for axis, (lo, hi) in zip("xyz", regions[name]["bounds"]))
                        and result["zones"][name]["margin"] > 0 for name in observed["workZones"]), "accuracy")
        require(not self.stop.is_set(), "interrupted")

    def after(self, ended):
        settled = time.time()
        self.save("disposition", ended=ended, elapsed=settled-self.start,
                  volts=self.arm.robot.last_volts, pose=self.arm.read())
        if ended == "stopped":
            self.failed("interrupted")
        if ended in ("blocked", "near"):
            self.failed("play")
        row, _ = self.monitor.read(after=settled, stop=self.stop)
        self.save("measurement", frames=row["frames"], robotAt=row["robotAt"])
        if self.monitor.instrument:
            self.save("instrument", tracking=row["tracking"], drift=row["drift"])
        self.last = time.monotonic()
        if self.action == "travel" and self.grip.stage in ("open", "stable"):
            return
        observed = row["tracking"]
        event = dict(action=self.action, at=row["robotAt"], contact=self.arm.holds(),
                     visible=observed.get("visible") is True, separated=observed.get("separated") is True,
                     object=field.point(observed["object"]), tip=field.point(observed["tip"]))
        self.replay["events"].append(event)
        self.archive()
        stage = self.grip.observe(event)
        self.save("grasp", stage=stage)
        if stage == "lifted":
            # A second independent sample while stationary checks retention even
            # on a single pick with no intervening lateral transfer.
            require(not self.stop.wait(.25), "interrupted")
            self.action = "travel"
            self.after("retention")
        if stage == "empty":
            write_json(self.folder / "field.json", dict(issue=stage, quality="uncertain"), private=True)
            raise field.Reobserve(field.ACTIONS[stage] + " Reobserve and correct the approach before trying again.")

    def finish(self, done):
        if self.grip.stage not in ("open", "stable") or done and not self.grip.picks:
            self.failed("proof")
        self.monitor.read()

    def verdict(self, agreed):
        self.save("independent", agrees=agreed)
        self.replay["agreement"] = agreed is True
        self.archive()
        if agreed is not True:
            self.failed("proof")
        write_json(self.folder / "field.json", dict(issue=self.grip.first, quality="clear"), private=True)



def cycle_proof(record, sample, attempt, started, now):
    """Re-evaluate the independent inspector's attempt, never the controller's completion bit."""
    try:
        proof = sample["proof"]
        require(proof["attempt"] == attempt and proof["independent"] is True and proof["agrees"] is True
                and proof["stable"] is True and started < field.number(proof["at"]) <= sample["at"] <= now
                and now - proof["at"] < 2, "proof")
        if record["survey"].get("operation") == "process":
            return {}
        grips = proof["grips"]
        arms = {a["id"] for a in record["observed"]["arms"]}
        # Only hands participating in the commissioned manipulation require a pick.
        required = set(record["survey"].get("pickingArms", arms))
        require(required and required <= arms and set(grips) == required, "proof")
        results = {}
        for key, events in grips.items():
            grip = field.Grip(record["survey"]["trackingTolerance"])
            for event in events:
                require(started < field.number(event["at"]) <= proof["at"], "proof")
                grip.observe(event)
            require(grip.stage == "stable" and grip.picks > 0, "proof")
            results[key] = grip.picks
        return results
    except Hold:
        raise
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        raise Hold("proof") from None


class Cycle:
    """Durable intent before a controller start. Only a verified completion retires it."""
    def __init__(self, home, key):
        self.path, self.key = home / "cycle.pending", key
        self.start = self.record = None
        try:
            self.path.lstat()
        except FileNotFoundError:
            return
        except OSError:
            pass
        raise Hold("interrupted")

    def begin(self, attempt):
        import json
        import os
        self.start = time.time()
        self.record = dict(attempt=attempt, configuration=self.key, at=self.start)
        try:
            with open(self.path, "x", encoding="utf8", opener=lambda path, flags: os.open(path,flags,0o600)) as out:
                json.dump(self.record,out)
                out.flush()
                os.fsync(out.fileno())
            if os.name == "posix":
                fd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except OSError:
            raise Hold("interrupted") from None

    def verify(self, record, sample, attempt):
        require(self.record and read_json(self.path) == self.record and self.record["attempt"] == attempt, "interrupted")
        picks = cycle_proof(record,sample,attempt,self.start,time.time())
        add_line(self.path.parent / "cycle-evidence.jsonl", dict(self.record, picks=picks,
                 proof=sample["proof"], frames=sample["frames"], robotAt=sample["robotAt"]))
        self.path.unlink()
        self.record = None


def diagnosis(home):
    """Read-only summary. Do not let a replacement inherit a travel or calibration test."""
    record = read_json(home / "installation.json")
    row = read_json(home / "field-sample.json")
    if not isinstance(row, dict) or not 0 <= time.time() - (row.get("at") if type(row.get("at")) in (int, float) else 0) < 2:
        row = {}
    summary = {k: row.get(k) if type(row.get(k)) is bool else None for k in ("connected","powered","responsive")}
    summary.update(version=field.VERSION, calibrated=False, travelTested=False, readyForReview=False)
    try:
        monitor = Monitor(home, record)
        summary.update(requested=record["requested"], configuration=monitor.key)
        tests = record["tested"]
        for name, test in (("calibrated","alignment"),("travelTested","travel")):
            check = tests.get(test) or {}
            summary[name] = bool(row.get("configuration") == monitor.key == check.get("configuration")
                                 and check.get("physical") is True and check.get("passed") is True
                                 and field.named(check.get("evidence"))
                                 and check["at"] <= time.time() < check["expires"])
        monitor.read()
        Cycle(home,monitor.key)
        summary["stage"] = "monitoring" if field.PROFILES[record["requested"]]["feedback"] else "simulated"
        summary["readyForReview"] = summary["stage"] == "monitoring"
    except (TypeError, KeyError, ValueError, AttributeError, OverflowError, OSError) as exc:
        code = exc.code if isinstance(exc, Hold) else "survey"
        summary.update(issue=code, next=field.ACTIONS[code])
    return summary


def telemetry(record, row, now):
    """The native readers add camera identity and geometry, never physical health."""
    require(isinstance(row, dict) and not {"frames", "cameras", "tracking"}.intersection(row), "camera")
    require(row["configuration"] == field.binding(record)
            and row["arms"] == [a["id"] for a in record["observed"]["arms"]], "identity")
    field.signals(row, record["observed"]["limits"])
    require(0 <= now-field.number(row["at"]) < 2 and 0 <= now-field.number(row["robotAt"]) < 2
            and abs(row["at"] - row["robotAt"]) <= .25, "interrupted")
    field.number(row["drift"], 0)
    field.number(row["wear"], 0)


def capture(home, stream):
    """Accept NDJSON from an independent local inspector. Never open or command a device.

    No receipt timestamp substitutes for exposure. An invalid sample, stream closure
    or reader error invalidates the file immediately. A killed process ages out.
    """
    from .files import load
    path = home / "field-sample.json"
    stopped = dict(connected=False, responsive=False, powered=None, fault=True)
    write_json(path, stopped, private=True)
    record = read_json(home / "installation.json")
    previous = robot_at = None
    try:
        field.binding(record)
        reader = None
        if "instruments" in record["survey"]:
            require("instrument" not in record["survey"])
            from .field_sensor import WorkcellStereo
            reader = WorkcellStereo(record,home)
        for line in stream:
            row = load(line)
            now = time.time()
            require(read_json(home / "installation.json") == record, "identity")
            require(isinstance(row, dict), "interrupted")
            row["freeBytes"] = shutil.disk_usage(home).free
            if "instrument" in record["survey"]:
                telemetry(record, row, now)
            else:
                if reader:
                    reader.observe(row)
                    now = time.time()
                field.inspect(record, row, now)
                require(row["frames"].keys() == row["cameras"].keys(), "camera")
                field.frames(row["frames"], row["robotAt"], now, previous, depth=record["requested"] == "tray")
                previous = row["frames"]
            require(robot_at is None or row["robotAt"] > robot_at, "interrupted")
            robot_at = row["robotAt"]
            write_json(path, row, private=True)
    except Hold as failure:
        stopped["issue"] = failure.code
        raise
    except (KeyError, TypeError, ValueError, OSError, AttributeError, OverflowError):
        raise Hold("interrupted") from None
    finally:
        write_json(path, stopped, private=True)


if __name__ == "__main__":
    import argparse
    import sys
    from pathlib import Path
    parser = argparse.ArgumentParser(description=capture.__doc__)
    parser.add_argument("home", type=Path, help="Local job directory containing installation.json")
    try:
        capture(parser.parse_args().home, sys.stdin)
    except Hold as error:
        sys.exit(str(error))
