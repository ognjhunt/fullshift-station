"""Observe the existing NexArm check. No trial access, owner gestures or USB access.

Only the current check folder can supply evidence. Controller poses / motion history,
local camera paths, identifiers and image data never enter the paired Jobs report.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from statistics import median

from .movement import Unconfirmed, require, valid
from .nexarm_status import STEPS, START, current_check
from .nexarm_position import same, pose_ok, at_start

ROLES = {"above": "overhead", "side": "side", "robot": "wrist"}
HOME = {k: v for k, (v, _) in START.items()}
# Check sequence, in pairs with returns. This adapter only validates the bench record.
LEGS = (("z", 220), ("y", 20), ("y", -20), ("x", 220), ("x", 180),
        ("claw", 0), ("z", 220), ("z", 220), ("z", 220), ("z", 220))


def vision(photos):
    python = os.environ.get("FULLSHIFT_HARDWARE_PYTHON") or sys.executable
    worker = str(Path(__file__).with_name("nexarm_vision.py"))
    proc = subprocess.run([python, "-I", "-B", worker], input=json.dumps(photos).encode(),
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, check=True)
    value = json.loads(proc.stdout)
    require(isinstance(value, dict) and "pixels" in value, "view")
    return value


def still(pair):
    pixels = pair["pixels"]
    return (set(pixels) == {"above", "side", "gap", "wrist"}
            and all(abs(n) <= 4 for k in ("above", "side") for n in pixels[k])
            and abs(pixels["gap"]) <= 4 and abs(pixels["wrist"]) <= 25)


def direction(measurement, axis, sign):
    """Signed visible displacement only. A human-reviewed bench result is still required."""
    px = measurement["pixels"]
    if axis == "claw":
        # Increasing claw angle means closing. Both views must show the gap changing.
        require(-sign * px.get("gap", 0) >= 8 and -sign * px.get("wrist", 0) >= 50, "view")
        return
    require("above" in px and "side" in px and "wrist" in px and "gap" in px, "view")
    x, y = px["above"]
    forward, down = px["side"]
    signals = {"x": (-x, forward), "y": (y,), "z": (-down,)}
    require(all(6 <= sign * v <= 120 for v in signals[axis]), "direction")
    require(max(abs(x), abs(y), abs(down), abs(forward)) <= 130, "view")
    require(abs(px["wrist"]) <= 80 and abs(px["gap"]) <= 20, "view")


def read(path, size):
    # No controller-provided paths. Ignore links, devices and partial files.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= size, "record")
        data = f.read(size+1)
        require(len(data) == info.st_size, "record")
        return data


def timestamp(row):
    d = datetime.fromisoformat(row["utc"])
    require(d.tzinfo is not None, "record")
    return d.timestamp()


def pictures(row, folder, index, ids, seen, previous):
    frames, stamps, pts = {}, [], {}
    require(set(row["images"]) == set(ROLES.values()), "view")
    for key, name in ROLES.items():
        info = row["images"][name]
        uid, digest = info["id"], info["sha256"]
        require(not info.get("error") and uid and ids.setdefault(key, uid) == uid
                and digest not in seen and valid(info["utc"]) and valid(info["sample_pts_seconds"])
                and info["sample_pts_seconds"] > previous.get(key, -1)
                # Event timestamps are truncated to milliseconds by the bench.
                and -.001 < timestamp(row)-info["utc"] <= 1, "view")
        seen.add(digest)
        pts[key] = info["sample_pts_seconds"]
        stamps.append(info["utc"])
        raw = read(folder / f"{index:02d}-{name}.jpg", 2_500_000)
        require(raw.startswith(b"\xff\xd8") and hashlib.sha256(raw).hexdigest() == digest, "view")
        frames[key] = base64.b64encode(raw).decode()
    require(len(set(ids.values())) == len(ROLES) and max(stamps)-min(stamps) < .4
            and max(pts.values())-min(pts.values()) < .4, "view")
    previous.update(pts)
    return frames, min(stamps)


def expected(index):
    axis, value = LEGS[(index-1)//2]
    goal = dict(HOME)
    if index % 2:
        goal[axis] = value
    return axis, goal


def offset(lifts):
    result = {}
    for axis, target, limit, spread, dead in (("z",220,8,2,1), ("pitch",0,3,1,.5)):
        errors = [target-v[axis] for v in lifts]
        require(len(errors) == 3 and max(map(abs,errors)) <= limit and max(errors)-min(errors) <= spread,
                "feedback")
        value = median(errors)
        value = 0 if abs(value) <= dead else value
        require(axis != "z" or value >= 0, "feedback")
        result[axis] = round(value, 1) if axis == "pitch" else round(value)
    return result


def readings(index, request, row, prior, lifts):
    axis, goal = expected(index)
    before, after = row["before"], row["pose"]
    require(request["step"] == index and request["goal"] == goal == row["target"]
            and row["sent"] is True and row["outcome"] in ("reached","short")
            and not row.get("hold") and not row.get("correction") and "still changing" not in row.get("note","")
            and pose_ok(before) and pose_ok(after) and set(before) == set(after) == set(goal), "feedback")
    require(all(abs(before[k]-prior[k]) <= (3 if k in "xyz" else 2) for k in goal)
            and all(abs(goal[k]-after[k]) <= START[k][1] for k in goal), "feedback")
    for k, tolerance in (("z", 4), ("pitch", 3)):
        require(k == axis or abs(before[k]-after[k]) <= tolerance, "feedback")
    wanted, actual = goal[axis]-before[axis], after[axis]-before[axis]
    require(abs(wanted) >= 8 and .55 <= actual/wanted <= 1.45, "feedback")
    start, end = row["before_servos"], row["servos"]
    require(len(start) == len(end) == 6 and all(map(valid, start+end)), "feedback")
    wire = dict(goal)
    if axis == "z" and wanted > 0:
        require(at_start(before) and end[1]-start[1] > 3, "feedback")
        if index >= 17:
            for k, correction in offset(lifts).items():
                wire[k] = round(goal[k]+correction, 1)
                error = abs(after[k]-goal[k])
                require(error <= (2 if k == "z" else 1) and (not correction or error < abs(correction)), "feedback")
        else:
            lifts.append(after)
    require(row["wire_target"] == wire, "feedback")
    return axis, 1 if wanted > 0 else -1


def audit(check, pose, cache, root=None, measure=vision):
    """Replay one active supervised session from the first frame. Cache only pixel deltas by digest."""
    sample, phase = check["sample"], check["phase"]
    require(re.fullmatch(r"[0-9]{8}T[0-9]{6}\.[0-9]{6}Z-fullshift", sample)
            and current_check(check) and check["reserved"] is True, "expired")
    require(phase in ("ready", "review", "verified", "enabled"), "record")
    frame = check["frame"]
    require(type(frame) is int and 1 <= frame <= STEPS+1, "record")
    count = frame - 1
    if phase in ("verified", "enabled"):
        require(count == STEPS, "record")
    else:
        step = count if phase == "review" else count+1
        require(1 <= step <= STEPS and str(check["next"]).startswith(f"{step}/{STEPS} "), "record")
    root = root or Path(os.environ.get("FULLSHIFT_BENCH_CHECKS", Path.home()/".local/share/nexarm/checks"))
    require(root.is_absolute() and root.is_dir() and not root.is_symlink(), "record")
    folder = root / sample
    require(folder.is_dir() and not folder.is_symlink(), "record")
    raw = read(folder / "events.jsonl", 4_000_000)
    require(raw.endswith(b"\n"), "record")
    events = iter(json.loads(line) for line in raw.splitlines())
    began = datetime.strptime(sample,"%Y%m%dT%H%M%S.%fZ-fullshift").replace(tzinfo=timezone.utc).timestamp()
    previous_time = began-.001

    def take(event):
        nonlocal previous_time
        row = next(events, None)
        require(isinstance(row, dict) and row.get("event") == event, "record")
        now = timestamp(row)
        require(previous_time <= now <= datetime.now(timezone.utc).timestamp()+.01, "record")
        previous_time = now
        return row

    start = take("start")
    prior = start["state"]["pose"]
    require(at_start(prior) and len(start["state"]["servos"]) == 6, "feedback")
    initial, ids, seen, pts, lifts = take("pictures"), {}, set(), {}, []
    require(initial["label"] == "before", "record")
    first, _ = pictures(initial, folder, 1, ids, seen, pts)
    def identity(event):
        return tuple((event["images"][name]["id"], event["images"][name]["sha256"])
                     for name in ROLES.values())
    prior_images = identity(initial)
    if cache.get("sample") != sample:
        cache.clear()
        cache.update(sample=sample, pairs={})
    for index in range(1,count+1):
        request, row, pic, settled = take("request"), take("motion"), take("pictures"), take("settled")
        require(pic["label"] == f"after {index} " + request["name"] and
                valid(request["volts"]) and valid(settled["volts"]), "record")
        axis, sign = readings(index, request, row, prior, lifts)
        second, when = pictures(pic, folder, index+1, ids, seen, pts)
        require(when >= timestamp(row)-.002, "view")
        # Preserve order, role and device. A set of digests also accepts swapped pictures.
        current_images = identity(pic)
        key = (prior_images, current_images)
        prior_images = current_images
        if index not in cache["pairs"] or cache["pairs"][index][0] != key:
            cache["pairs"][index] = key, measure([first, second])
        direction(cache["pairs"][index][1], axis, sign)
        if index < count or phase != "review":
            require(take("visual_agreement")["step"] == index, "record")
        first, prior = second, row["pose"]
    require(same(prior, pose), "feedback")
    if phase in ("verified", "enabled"):
        require(take("result")["passed"] is True and check["offset"] == offset(lifts), "record")
        if phase == "enabled":
            require(take("enabled")["offset"] == check["offset"], "record")
    require(next(events, None) is None and current_check(check), "record")
    return {"state": "reviewed" if phase in ("verified", "enabled") else "checking",
            "checked": count, "total": STEPS}


def progress(data, detail, cache):
    stage = detail.get("stage")
    summary = {"state": "waiting", "checked": 0, "total": STEPS}
    if stage not in ("review", "ready", "verified", "enabled"):
        return summary
    try:
        return audit(data["station_check"], data["arm"]["pose"], cache)
    except Unconfirmed as error:
        reason = str(error)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError,
            subprocess.SubprocessError, IndexError, RecursionError):
        reason = "record"
    return dict(summary, state="held", reason=reason)
