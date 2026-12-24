"""Generate an isolated Station replay with synthetic camera targets. No robot, payment or upload."""
import argparse
import copy
import json
import struct
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import camera_watch as watch
import monitor


def image():
    # Synthetic square fixtures for a 320 x 240 lab view, not pictures of an actual cell.
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))
    pix = bytearray()
    for y in range(240):
        pix.append(0)
        for x in range(320):
            black = min(abs(x - 42), abs(x - 278)) < 10 and min(abs(y - 38), abs(y - 202)) < 10
            pix.append(20 if black else 190)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 320, 240, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pix)) + chunk(b"IEND", b""))


def fixture(root):
    private = root / "camera-private"
    private.mkdir()
    who = watch.identity()
    b = dict(format="station-cameras-1", station="Packing station 01", job="packing",
             setup=dict(robot="Bench arm A", gripper="Tool 2", geometry="Desk v3", software="4.0", policy="Pick v2"),
             orders_per_hour=[75, 95], max_gap_s=45, escort_required=True,
             technicians=[who], authorizers=[who], cameras={})
    for view in ("overhead", "side", "wrist"):
        poses = {}
        for pose in (["pick", "place"] if view == "wrist" else ["fixed"]):
            name = view + "-" + pose + ".png"
            (private / name).write_bytes(image())
            poses[pose] = dict(light=186, reference=name, points={
                "nw":[42,38], "ne":[278,38], "se":[278,202], "sw":[42,202]})
        b["cameras"][view] = dict(kind=view, device=view+"-a", calibration="v3", mount=[0,0,0,0,0,0],
                                  size=[320,240], views=poses, max_drift_px=4, max_mount_mm=1,
                                  max_mount_deg=1, max_error_px=0.9, max_delay_ms=500, max_light_delta=20,
                                  min_sharpness=100, min_coverage=0.98, freeze_s=10, revisit_s=30)
    path = private / "baseline.json"
    path.write_text(json.dumps(b, indent=2), encoding="utf8")
    return path, b


def sample(b, when, wrist="pick", state="paused"):
    at = when.isoformat()
    data = dict(job=b["job"], station=b["station"], setup=copy.deepcopy(b["setup"]), at=at,
                collision=False, state=state, orders_per_hour=90, cameras={})
    for name, ref in b["cameras"].items():
        pose = wrist if ref["kind"] == "wrist" else "fixed"
        view = ref["views"].get(pose, {})
        data["cameras"][name] = dict(
            connected=True, frame=at, captured=at, latency_ms=40, frozen=False, sharpness=220,
            coverage=1, obstructed=False, light=186, mount=list(ref["mount"]), device=ref["device"],
            size=list(ref["size"]), pose=pose, points=copy.deepcopy(view.get("points", {})),
            calibration=dict(at=at, valid=True, id=ref["calibration"], error_px=0.24))
    return data


def feed(root, data):
    file = str(int(watch.instant(data["at"]) * 1000000)) + ".json"
    monitor.write(root / watch.FEED / file, data)


def replay(root, now, complete=False):
    root.mkdir(parents=True, exist_ok=False)
    (root / "records").mkdir()
    path, b = fixture(root)
    def t(sec):
        return now + timedelta(seconds=sec)
    watch.enroll(root, path, t(-12), "Lab commissioning only")
    feed(root, sample(b, t(-10), "pick", "running"))
    feed(root, sample(b, t(-8), "place", "running"))
    data = sample(b, t(-6))
    for xy in data["cameras"]["overhead"]["points"].values():
        xy[0] += 12
    feed(root, data)
    s = watch.scan(root, "packing", t(-5))
    print("\n".join(watch.summary(s, True)))
    def record(action, sec):
        return watch.scan(root, "packing", t(sec), (action, "Simulation only · "+action, 1))
    s = record("visit", -3)
    if not complete:
        return s
    record("access", 0)
    record("fixed", 5)
    feed(root, sample(b, t(10)))
    feed(root, sample(b, t(11), "place"))
    for sec, action in enumerate(("safety", "test", "quality", "authorize"), 12):
        record(action, sec)
    feed(root, sample(b, t(16), "pick", "running"))
    s = record("reconcile", 17)
    print("\n".join(watch.summary(s, True)))
    return s


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_folder", type=Path)
    parser.add_argument("--complete", action="store_true")
    args = parser.parse_args()
    replay(args.new_folder, datetime.now(timezone.utc) - timedelta(seconds=17 if args.complete else 0), args.complete)
