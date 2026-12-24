"""Pure measurements for Station's optional camera watch. No device access."""
import math
import re
from datetime import datetime, timezone


def require(ok, message="Invalid camera data"):
    if not ok:
        raise ValueError(message)


def label(value):
    require(isinstance(value, str) and value.isprintable() and value.strip() == value
            and 0 < len(value) <= 160, "Expected a short nonempty label")
    return value


def number(value, low=0, high=1e9):
    require(type(value) in (int, float) and low <= value <= high, "Invalid camera measurement or limit")
    return value


def instant(text):
    d = datetime.fromisoformat(label(text).replace("Z", "+00:00"))
    require(d.utcoffset() is not None, "Camera timestamps need UTC offsets")
    return d.astimezone(timezone.utc).timestamp()


def vector(data, length, low=-1e6, high=1e6):
    require(isinstance(data, list) and len(data) == length)
    return [number(v, low, high) for v in data]


def points(data, width, height):
    require(isinstance(data, dict) and len(data) <= 128)
    for key, xy in data.items():
        label(key)
        x, y = vector(xy, 2, 0)
        require(x < width and y < height, "Reference point outside image")
    return data


def validate(b):
    require(b["format"] == "station-cameras-1" and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", b["job"]))
    label(b["station"])
    for field in ("robot", "gripper", "geometry", "software", "policy"):
        label(b["setup"][field])
    require(all(label(k) and label(v) for k,v in b["setup"].items()))
    lo, hi = vector(b["orders_per_hour"], 2, 0)
    require(lo <= hi)
    for field in ("technicians", "authorizers"):
        require(isinstance(b[field], list) and b[field] and all(label(x) for x in b[field]))
    require(type(b["escort_required"]) is bool)
    require(isinstance(b["cameras"], dict) and 0 < len(b["cameras"]) <= 32)
    number(b["max_gap_s"], 1, 3600)
    for name, c in b["cameras"].items():
        require(re.fullmatch("[a-z][a-z0-9_-]{0,39}", name))
        require(c["kind"] in ("wrist", "overhead", "side"))
        label(c["device"])
        label(c["calibration"])
        vector(c["mount"], 6)
        width, height = vector(c["size"], 2, 1, 65535)
        for field in ("max_drift_px", "max_mount_mm", "max_mount_deg", "max_error_px",
                      "max_delay_ms", "max_light_delta", "min_sharpness", "freeze_s"):
            number(c[field], 0.00001)
        number(c["min_coverage"], 0.001, 1)
        views = c["views"]
        require(isinstance(views, dict) and 0 < len(views) <= 32)
        if c["kind"] == "wrist":
            number(c["revisit_s"], 1, 86400)
            require("moving" not in views and "fixed" not in views, "Name each wrist reference pose")
        else:
            require(list(views) == ["fixed"], "Fixed cameras need one fixed view")
        for pose, v in views.items():
            label(pose)
            number(v["light"], 0, 255)
            label(v["reference"])
            marks = points(v["points"], width, height)
            require(len(marks) >= 4, "Use at least four stable reference points")
            xs, ys = zip(*marks.values())
            xy = list(zip(xs, ys))
            require(len(set(xy)) == len(xy) and any(
                (xs[1]-xs[0])*(y-ys[0]) != (ys[1]-ys[0])*(x-xs[0]) for x,y in xy[2:]),
                "Use distinct non-collinear reference points")
    require(len({v["device"] for v in b["cameras"].values()}) == len(b["cameras"]),
            "Use distinct camera identifiers")


def camera(ref, obs, at, memory, after, running=True):
    """Compare against a pinned baseline. Update freshness only from valid observations."""
    if not obs or obs.get("connected") is not True:
        return {"connection": "Disconnected or missing"}
    errors = {}
    if obs["device"] != ref["device"]:
        errors["replacement"] = "Different camera"
    if obs["size"] != ref["size"]:
        errors["calibration"] = "Image dimensions changed"
    frame = label(obs["frame"])
    captured = instant(obs["captured"])
    delay = number(obs["latency_ms"])
    if not 0 <= at - captured <= ref["max_delay_ms"] / 1000 or delay > ref["max_delay_ms"]:
        errors["connection"] = "Capture late or clock mismatch"
    prev = memory.get("captured")
    if prev is not None and (captured <= prev or memory["frame"] == frame):
        errors["connection"] = "Repeated frame ID or capture time"
    if obs.get("frozen") is not False:
        errors["connection"] = "Provider cannot confirm live video"
    digest = obs.get("digest")
    if digest is not None:
        label(digest)
        if not running or digest != memory.get("digest"):
            memory.update(digest=digest, changed=at)
        elif at - memory["changed"] >= ref["freeze_s"]:
            errors["connection"] = "Identical image for too long. Check for frozen video"
    if "connection" not in errors:
        memory.update(frame=frame, captured=captured)
    if number(obs["sharpness"]) < ref["min_sharpness"]:
        errors["obstruction"] = "Blurred view"
    if number(obs["coverage"], 0, 1) < ref["min_coverage"] or obs["obstructed"] is not False:
        errors["obstruction"] = "Coverage or visibility"
    mount = vector(obs["mount"], 6)
    delta = math.dist(mount[:3], ref["mount"][:3])
    angle = max(abs((x-y+180) % 360 - 180) for x,y in zip(mount[3:], ref["mount"][3:]))
    if delta > ref["max_mount_mm"] or angle > ref["max_mount_deg"]:
        errors["alignment"] = f"Mount offset {delta:.2f} mm, {angle:.2f}°"
    cal = obs["calibration"]
    verified = instant(cal["at"])
    error = number(cal["error_px"])
    if (verified > captured or cal["id"] != ref["calibration"]
            or cal["valid"] is not True or error > ref["max_error_px"]):
        errors["calibration"] = f"Calibration invalid or changed, residual {error:.2f} px"
    pose = obs["pose"]
    wrist = ref["kind"] == "wrist"
    seen = memory.setdefault("seen", {})
    if pose in ref["views"]:
        view = ref["views"][pose]
        if abs(number(obs["light"], 0, 255) - view["light"]) > ref["max_light_delta"]:
            errors["obstruction"] = "Lighting outside reference range"
        marks = points(obs["points"], *ref["size"])
        if view["points"].keys() - marks.keys():
            errors["obstruction"] = "Missing reference points"
        else:
            shift = max(math.dist(marks[k], xy) for k, xy in view["points"].items())
            memory["drift_px"] = round(shift, 3)
            if shift > ref["max_drift_px"]:
                errors["alignment"] = f"Reference moved {shift:.1f} px, limit {ref['max_drift_px']:g} px"
        if not errors:
            seen[pose] = captured
    elif not (wrist and pose == "moving"):
        errors["alignment"] = "Unrecognized reference pose"
    if wrist:
        # A parked robot owes no pose visits. Compare only after production restarts.
        # Require an initial visit to every view after commissioning and after repair.
        if not running:
            memory.pop("start", None)
        else:
            start = memory.setdefault("start", at)
            if any(at - max(seen.get(p, start), start) > ref["revisit_s"] for p in ref["views"]):
                errors["connection"] = "Wrist reference pose overdue"
    if verified < memory.get("verified", -1):
        errors["calibration"] = "Older calibration evidence"
    memory["verified"] = verified
    memory["pending"] = [p for p in ref["views"] if seen.get(p, -1) <= after]
    return errors


def inspect(b, sample, memories, after, affected=None):
    at = instant(sample["at"])
    require(sample["station"] == b["station"] and sample["job"] == b["job"], "Wrong station or job")
    require(sample["state"] in ("paused", "testing", "running", "unknown"))
    errors = {}
    cfg = sample["setup"]
    if cfg.get("policy") != b["setup"]["policy"] or cfg.get("software") != b["setup"]["software"]:
        errors["policy"] = ["Software or policy changed"]
    if cfg.get("geometry") != b["setup"]["geometry"]:
        errors["layout"] = ["Workstation geometry changed"]
    if cfg != b["setup"] and any(cfg.get(k) != b["setup"].get(k)
                                for k in cfg.keys() | b["setup"].keys() if k not in ("software", "policy", "geometry")):
        errors["equipment"] = ["Equipment configuration changed"]
    if sample["collision"] is not False:
        errors["collision"] = ["Collision reported or status unavailable"]
    require(isinstance(sample["cameras"], dict))
    if sample["cameras"].keys() - b["cameras"].keys():
        errors["equipment"] = ["Unexpected camera in station feed"]
    for name, ref in b["cameras"].items():
        memory = memories.setdefault(name, {})
        findings = camera(ref, sample["cameras"].get(name), at, memory, after, sample["state"] == "running")
        if findings and affected is not None:
            affected.add(ref["kind"])
        for cause, detail in findings.items():
            errors.setdefault(cause, []).append(f"{name} · {detail}")
    speed = sample.get("orders_per_hour")
    message = None
    if speed is not None and not b["orders_per_hour"][0] <= number(speed) <= b["orders_per_hour"][1]:
        message = f"Throughput outside the approved range ({speed:g}/h). Review the shift."
    return errors, message
