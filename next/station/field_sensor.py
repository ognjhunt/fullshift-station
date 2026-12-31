"""Read-only single-part bench instrument. No commands, estimates from goals or camera opens."""
import base64
from collections import deque
import hashlib
import math
import time

from . import field
from .field import Hold, number, require
from .stereo import Stereo, array, decode, rigid
import cv2
import numpy as np


class Instrument:
    """Use the native, unscaled exposures already owned by Station's camera readers."""

    bodies = ("base", "table", "left", "right", "part")

    def __init__(self, record, eyes):
        self.eyes = eyes
        self.devices = record["observed"]["cameras"]
        self.survey = record["survey"]
        self.spec = spec = self.survey["instrument"]
        require(record["requested"] == "desk" and spec["kind"] == "stereo-aruco-v1")
        self.rig = Stereo(spec, self.bodies)
        require(self.rig.roles == ("above", "side"), "camera")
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

    def measure(self, frames):
        """The two jaw models have origins at their inside pad centers. +Z is up."""
        corners = self.rig.landmarks(frames)
        poses = {name: rigid(model, self.rig.triangulate(corners[name], 4))
                 for name, model in self.rig.models.items()}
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
                require(list(image.shape[::-1]) == size and image.std() >= self.contrast, "camera")
                # A time overlay alone can make an otherwise washed-out frame vary.
                counts = cv2.calcHist([image],[0],None,[256],[0,256]).ravel().cumsum()
                low, high = counts.searchsorted(np.array([.002,.998])*image.size)
                require(high-low >= self.contrast, "camera")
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
