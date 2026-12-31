"""Read-only marked-part instruments for one or more hands. No commands, estimates from goals or camera opens."""
import base64
from collections import deque
import hashlib
import math
import time

from . import field
from .field import Hold, number, require
from .stereo import AlignedDepth, Stereo, array, decode, rigid
import cv2
import numpy as np


class Instrument:
    """Use the native, unscaled exposures already owned by Station's camera readers."""

    bodies = ("base", "table", "left", "right", "part")

    def __init__(self, record, eyes, *, instrument=None):
        self.eyes = eyes
        self.devices = record["observed"]["cameras"]
        self.survey = record["survey"]
        self.spec = spec = self.survey["instrument"] if instrument is None else instrument
        if instrument is not None and spec["kind"] == "aligned-depth-aruco-v1":
            self.rig = AlignedDepth(spec, self.bodies)
            camera = self.devices[self.rig.roles[0]]
            require(camera["stream"].get("depth") == "z16" and camera["stream"]["color"] == "rgb8"
                    and self.rig.residual <= number(self.survey["uncertainty"]), "camera")
        else:
            require(spec["kind"] == "stereo-aruco-v1")
            self.rig = Stereo(spec, self.bodies)
        if instrument is None:
            require(record["requested"] == "desk" and self.rig.roles == ("above","side"), "camera")
        else:
            for role in self.rig.roles:
                camera = self.devices[role]
                require(role not in ("wrist", "wrist2", "robot") and camera["mount"] == "fixed" and
                        [camera["stream"][k] for k in ("width","height")] == spec["lenses"][role]["size"], "camera")
        self.rotation = r = array(spec["baseRotation"], (3, 3))
        self.origin = array(spec["baseOriginMm"], (3,))
        require(np.allclose(r.T @ r, np.eye(3), atol=1e-5) and abs(np.linalg.det(r)-1) < 1e-5)
        self.lever = number(spec["leverMm"], .01)
        self.limit = number(spec["maxDriftMm"], .001, self.survey["trackingTolerance"])
        self.contrast = number(spec["minContrast"], .01, 127)
        self.digests = deque(maxlen=64)
        self.last = {}
        self.tracking = None
        self.offset = time.time() - time.monotonic()

    def measure(self, frames, depths=None):
        """The two jaw models have origins at their inside pad centers. +Z is up."""
        corners = self.rig.landmarks(frames)
        if isinstance(self.rig, AlignedDepth):
            depth = depths[self.rig.roles[0]]
            points = {name: self.rig.deproject(xy, depth) for name, xy in corners.items()}
        else:
            points = {name: self.rig.triangulate(xy, 4) for name, xy in corners.items()}
        poses = {name: rigid(model, points[name]) for name, model in self.rig.models.items()}
        base, origin = poses["base"]
        relative = {k: base.T @ (p - origin) for k, (_, p) in poses.items()}
        a, b, part = (relative[k] for k in ("left", "right", "part"))
        # Both the table and base plates are surveyed in the same base frame.
        # A displaced camera or table cannot quietly redefine that frame.
        table, datum = poses["table"]
        def drift(r, p):
            return float(np.linalg.norm(p-self.origin) + self.lever*np.linalg.norm(r-self.rotation, 2))
        change = max(drift(base, origin), drift(table, datum))
        require(change <= self.limit and all(np.linalg.norm(p) <= self.lever for p in (a,b,part)), "accuracy")
        direction = b-a
        tip = (a+b)/2
        opening = float(np.linalg.norm(direction))
        tol = self.survey["trackingTolerance"]
        require(abs(direction[2]) < tol and opening <= self.survey["opening"]+tol, "accuracy")
        axes = base.T @ poses["part"][0]
        # Bound the neglected tilt by the part's surveyed error allowance.
        width, length, height = self.survey["part"]
        tilt = math.hypot(axes[0,2],axes[1,2]) * math.hypot(width,length,height)
        require(axes[2,2] > 0 and tilt <= self.survey["uncertainty"], "accuracy")
        yaw = math.degrees(math.atan2(axes[1,0],axes[0,0]) - math.atan2(direction[1],direction[0]))
        below = number(self.spec["padBelowCenterMm"], 0)
        separated = tip[2] - below > part[2] + height/2 + tol
        return dict(visible=True, opening=opening, tip=tip.tolist(), object=part.tolist(),
                    yaw=yaw, separated=bool(separated)), change

    def quality(self, image, size):
        require(list(image.shape[::-1]) == size and image.std() >= self.contrast, "camera")
        # A time overlay alone can make an otherwise washed-out frame vary.
        counts = cv2.calcHist([image],[0],None,[256],[0,256]).ravel().cumsum()
        low, high = counts.searchsorted(np.array([.002,.998])*image.size)
        require(high-low >= self.contrast, "camera")

    def current(self):
        """Eyes can rename the readers during discovery. Verify the physical UID every time."""
        with self.eyes.lock:
            cameras = {role:self.eyes.open[k] for k, role in self.eyes.called.items()}
        require(cameras.keys() == self.devices.keys(), "camera")
        frames, images, hashes = {}, {}, set()
        for role, device in self.devices.items():
            feed = cameras[role].feed
            require(not feed.closed.is_set() and feed.config == {"it":device["id"]}, "camera")
            meta, jpeg = feed.current()["it"]
            size = self.spec["wristSize"] if role == "wrist" else self.spec["lenses"][role]["size"]
            require(meta["id"] == device["id"] and [meta["width"],meta["height"]] == size
                    and 4 < len(jpeg) == meta["bytes"] <= 2500000 and jpeg.endswith(b"\xff\xd9"), "camera")
            pts = number(meta["sample_pts_seconds"], 0)
            # Camera.swift timestamps receipt separately. Preserve exposure time across polls.
            at = pts + self.offset
            now = time.time()
            require(abs(now - time.monotonic() - self.offset) < .1 and 0 <= now-at < .55
                    and -.02 <= meta["utc"]-at < .55 and meta["utc"] <= now, "camera")
            digest = hashlib.sha256(jpeg).digest()
            prior = self.last.get(role)
            if prior and pts == prior[0]:
                require(prior[1] == digest, "camera")
            else:
                require((not prior or pts > prior[0]) and not any(digest in old for old in self.digests), "camera")
            require(digest not in hashes, "camera")
            hashes.add(digest)
            frames[role] = dict(at=at, id=round(pts*1000000), clock="station", clear=True)
            images[role] = (pts, digest, jpeg, size)
        stamps = [frame["at"] for frame in frames.values()]
        require(max(stamps)-min(stamps) <= .2, "camera")
        batch = {role:data[:2] for role,data in images.items()}
        if self.last != batch:
            decoded = {}
            for role, (_, _, jpeg, size) in images.items():
                image = decode(base64.b64encode(jpeg))
                self.quality(image,size)
                decoded[role] = image
            try:
                self.tracking, self.drift = self.measure(decoded)
            except Hold:
                raise
            except (ValueError, cv2.error, np.linalg.LinAlgError):
                raise Hold("proof") from None
            self.digests.append(hashes)
            self.last = batch
        return frames, self.tracking, self.drift

    def observe(self, row):
        try:
            frames, tracking, drift = self.current()
            return dict(row, tracking=tracking, frames=frames, drift=number(row["drift"], 0)+drift,
                        cameras={k:c["id"] for k,c in self.devices.items()})
        except Hold:
            raise
        except (OSError, KeyError, AttributeError, ValueError, TypeError, OverflowError, cv2.error, np.linalg.LinAlgError):
            raise Hold("camera") from None


class WorkcellStereo:
    """Process synchronized JPEGs from the site's existing camera owner. Never read controller goals."""
    def __init__(self, record, home):
        self.record, self.home = record, home
        survey = record["survey"]
        arms = {a["id"] for a in record["observed"]["arms"]}
        self.hands = {key:Instrument(record,None,instrument=spec)
                      for key,spec in survey["instruments"].items()}
        required = set(survey.get("pickingArms",arms))
        require(required and required <= arms and self.hands.keys() == required, "identity")
        self.roles = {role for hand in self.hands.values() for role in hand.rig.roles}
        self.recent = deque(maxlen=64)
        self.depth_roles = {hand.rig.roles[0] for hand in self.hands.values()
                            if isinstance(hand.rig, AlignedDepth)}
        self.depth_time = {}
        self.attempt = None
        # One hand cannot borrow the other hand's landmarks in a shared view.
        for role in self.roles:
            used = set()
            for hand in self.hands.values():
                if role in hand.rig.roles:
                    marks = {hand.spec[k]["marker"] for k in ("left","right","part")}
                    require(not marks.intersection(used), "identity")
                    used.update(marks)

    def _depths(self, row, hashes):
        inputs = row.pop("depths", {})
        require(isinstance(inputs, dict) and inputs.keys() == self.depth_roles, "camera")
        depths = {}
        for role, item in inputs.items():
            camera = self.record["observed"]["cameras"][role]
            w, h = (camera["stream"][k] for k in ("width", "height"))
            frame = row["frames"][role]
            at = number(item["at"])
            require(item["id"] == frame["id"] and item["sensor"] == camera["id"]
                    and frame.get("depth") is True and abs(at - frame["at"]) <= .01
                    and self.depth_time.get(role, 0) < at <= time.time(), "camera")
            encoded = item["z16"]
            require(isinstance(encoded, str) and len(encoded) == 4*((2*w*h+2)//3), "camera")
            data = base64.b64decode(encoded, validate=True)
            digest = hashlib.sha256(data).digest()
            require(len(data) == 2*w*h and digest not in hashes and
                    not any(digest in batch for batch in self.recent), "camera")
            hashes.add(digest)
            self.depth_time[role] = at
            depths[role] = np.frombuffer(data, dtype="<u2").reshape(h, w)
        return depths

    def observe(self, row):
        try:
            self._observe(row)
        except Hold:
            raise
        except (TypeError, KeyError, ValueError, OverflowError, cv2.error, np.linalg.LinAlgError):
            raise Hold("camera") from None

    def _observe(self, row):
        from .files import read_json
        require("hands" not in row and "tracking" not in row, "camera")
        images = row.pop("images")
        require(images.keys() == self.roles, "camera")
        decoded, hashes = {}, set()
        for role, image in images.items():
            require(isinstance(image,str) and len(image) <= 3400000, "camera")
            digest = hashlib.sha256(base64.b64decode(image,validate=True)).digest()
            require(digest not in hashes and not any(digest in batch for batch in self.recent), "camera")
            hashes.add(digest)
            decoded[role] = decode(image)
        depths = self._depths(row, hashes)
        self.recent.append(hashes)
        drift, row["hands"] = 0, {}
        for key, hand in self.hands.items():
            for role in hand.rig.roles:
                hand.quality(decoded[role],hand.spec["lenses"][role]["size"])
            track, change = hand.measure(decoded, depths)
            drift = max(drift,change)
            row["hands"][key] = track
        row["drift"] = number(row["drift"],0) + drift
        steps = row.pop("steps",{})
        require(isinstance(steps,dict) and set(steps) <= self.hands.keys(), "identity")
        if not steps and "proof" not in row:
            return
        pending = read_json(self.home/"cycle.pending")
        require(pending and pending["configuration"] == row["configuration"]
                and pending["attempt"] == row["attempt"] and pending["at"] < row["robotAt"], "interrupted")
        if self.attempt != pending:
            self.attempt = pending
            self.events = {k:[] for k in self.hands}
            self.grips = {k:field.Grip(self.record["survey"]["trackingTolerance"]) for k in self.hands}
            self.approach = set()
        for key,step in steps.items():
            track = row["hands"][key]
            action = step["action"]
            if action == "approach":
                require(self.grips[key].stage in ("open","stable"),"proof")
                field.closing_margin(self.record["survey"],dict(row,tracking=track),
                                     dict(zip("xyz",track["tip"])),self.record["observed"]["workZones"])
                self.approach.add(key)
                continue
            if action == "close":
                require(key in self.approach,"accuracy")
                self.approach.remove(key)
            event = dict(track,action=action,contact=step["contact"],at=row["robotAt"])
            self.grips[key].observe(event)
            self.events[key].append(event)
        if "proof" in row:
            require("grips" not in row["proof"], "proof")
            row["proof"]["grips"] = self.events
