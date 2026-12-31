"""Passive field measurements. No commands, network access or authority to approve work.

Local installer and independent inspection records are inputs, never controller text.
Distances are mm unless metrology explicitly takes metres. Times are Unix seconds.
"""
import hashlib
import json
import math
from pathlib import Path

from . import metrology
from .files import Trouble, read_json

CONTRACT = json.loads(Path(__file__).with_name("installation-v1.json").read_text(encoding="utf8"))
ACTIONS = CONTRACT["actions"]
VERSION = CONTRACT["version"]
PROFILES = CONTRACT["profiles"]


def profiles(driver, count):
    """Return possible installations. An ambiguous match needs a local selection."""
    return [name for name, kit in PROFILES.items()
            if kit["driver"] == driver and type(count) is int and kit["arms"] == count]


def specification(kind):
    """Reference kits stay exact. Third-party workcells supply their own tool, OS and views."""
    require(kind in PROFILES, "identity")
    if kind in ("desk", "tray"):
        return CONTRACT[kind]
    profile = PROFILES[kind]
    return dict(profile, setup=kind, arms=["single"] if profile["arms"] == 1 else ["left", "right"],
                mode="external" if profile["feedback"] and profile["driver"] in ("ur5e","ur10e","xarm6","anvil","i2rt") else "observe", host=None, tool=None,
                cameras={"main":"external"}, protection=["guard","stop","cutoff"])


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()).hexdigest()


class Reobserve(ValueError):
    """A measured empty close. No following step in this proposal is valid."""


class Hold(Trouble):
    def __init__(self, code):
        self.code = code
        super().__init__(ACTIONS[code])


def require(test, code="survey"):
    if not test:
        raise Hold(code)


def number(value, low=-math.inf, high=math.inf):
    require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high)
    return value


def point(row):
    require(isinstance(row, (tuple, list)) and len(row) == 3)
    return [number(x) for x in row]


def survey(spec, *, drift=0):
    """Worst held-out errors per zone. Never subtract errors of opposite signs."""
    width, length, height = [number(x, .01) for x in point(spec["part"])]
    opening = number(spec["opening"], .01)
    use = number(spec["wear"], 0) + number(spec["uncertainty"], 0) + number(drift, 0)
    angle = math.radians(number(spec["yaw"]))
    projected = width * abs(math.cos(angle)) + length * abs(math.sin(angle))
    clearance = (opening - projected) / 2
    depth = number(spec["engagement"], .01, height)
    vertical = min(depth, height - depth)
    result, locations = {}, set()
    for zone, group in spec["zones"].items():
        bounds = group["bounds"]
        require(len(bounds) == 3 and all(number(a) < number(b) for a,b in bounds))
        # Reference Z is the surveyed center between fingertips at engagement.
        table = number(group["table"])
        offset = abs(table - number(spec["basePlane"]))
        xy = z = 0
        errors, seen = [], set()
        for sample in group["checks"]:
            require(sample.get("heldOut") is True)
            ref, predicted, tips = (point(sample[k]) for k in ("target", "predicted", "fingertips"))
            require(all(a <= x <= b for x,(a,b) in zip(ref,bounds)))
            locations.add(tuple(ref[:2]))
            require(abs(ref[2] - (table + height - depth)) <= spec["uncertainty"], "accuracy")
            seen.add((sample["temperature"], sample["direction"]))
            xy = max(xy, math.dist(ref[:2], predicted[:2]) + math.dist(predicted[:2], tips[:2]))
            z = max(z, abs(ref[2] - predicted[2]) + abs(predicted[2] - tips[2]))
            errors.append([a - b for a, b in zip(tips, ref)])
        require({(t, d) for t in ("cold", "warm") for d in ("forward", "reverse")} <= seen)
        play = max(math.dist(a, b) for a in errors for b in errors)
        bias = [sum(col) / len(errors) for col in zip(*errors)]
        margin = min(clearance - xy, vertical - z - offset) - use
        cause = "play" if play >= min(clearance, vertical) else "bias" if math.hypot(*bias[:2]) >= clearance else "accuracy"
        result[zone] = dict(clearance=clearance, lateral=xy, vertical=z, play=play, bias=bias,
                            margin=margin, issue=None if margin > 0 else cause)
    require("center" in result and len(result) > 1 and len(locations) > 1)
    require(0 < number(spec["trackingTolerance"]) < min(clearance, vertical), "accuracy")
    return result


def closing_margin(spec, sample, target, names):
    """Check the actual angle relative to the jaws and observed fingertip center at closure."""
    tracking = sample.get("tracking")
    require(isinstance(tracking, dict) and tracking.get("visible") is True, "proof")
    obj, tip = point(tracking["object"]), point(tracking["tip"])
    live = dict(spec, yaw=number(tracking["yaw"]),
                opening=min(number(tracking["opening"], .01), spec["opening"]))
    zones = survey(live, drift=number(sample["drift"],0)+number(sample["wear"],0))
    remaining = []
    for name in names:
        group = spec["zones"][name]
        if all(lo <= target[k] <= hi and lo <= p <= hi for k,p,(lo,hi) in zip("xyz",tip,group["bounds"])):
            center = group["table"] + spec["part"][2] / 2
            engage = group["table"] + spec["part"][2] - spec["engagement"]
            error = max(math.dist(tip[:2],obj[:2]), abs(tip[2]-engage), abs(obj[2]-center))
            remaining.append(zones[name]["margin"] - error)
    require(remaining and min(remaining)>0, "accuracy")
    return min(remaining)


def fit_reference(baseline, latest, targets, now, lever_m, tolerance_m):
    """Compare independent surveys against the original mount, never yesterday's correction."""
    try:
        initial = metrology.assign(baseline, targets, baseline[0]["time"], tolerance_m)
        current = metrology.assign(latest, targets, now, tolerance_m)
        require(metrology.unchanged(initial, current, lever_m, tolerance_m), "camera")
        return {role: row[3] * 1000 for role, row in current.items()}
    except (KeyError, ValueError, IndexError, TypeError):
        raise Hold("camera") from None


def named(*values):
    return all(isinstance(v, str) and v.strip() and v.strip().lower() not in ("unknown", "none", "unbound")
               for v in values)


def required_tests(kind):
    tests = ["stop", "recovery", "alignment", "travel", "stream", "tool"]
    if kind != "desk":
        tests += ["guard", "startup", "powerLoss"]
    if len(specification(kind)["arms"]) == 2:
        tests += ["left", "right", "swept"]
    return tests


def draft(kind, discovered=None):
    """Unapproved installer worksheet. Leave physical facts blank until measured."""
    kit = specification(kind)
    actual = (discovered or {}).get("observed", {})
    arms = [dict(model=kit["model"], side=side, tool=kit["tool"], id=None, bus=None, payload=None,
                 firmware=next((a.get("firmware") for a in actual.get("arms",[]) if a["side"]==side),None))
            for side in kit["arms"]]
    cameras = {k:dict(id=None, bus=None, external=None, model=None if model=="external" else model,
                      source=actual.get("cameras",{}).get(k,{}).get("source"), stream=kit.get("stream"))
               for k,model in kit["cameras"].items()}
    if kind not in ("desk", "tray") and actual.get("cameras"):
        cameras = {k:dict(id=None, bus=None, external=None, model=None, source=c.get("source"), stream=None)
                   for k,c in actual["cameras"].items()}
    observed = dict(mode=kit["mode"], arms=arms, cameras=cameras, protection={k:None for k in kit["protection"]},
                    workZones=[], limits=dict(temperature=None,reserveBytes=None))
    for k in ("host","sdk","controller","owner","build","model","verifier","job","rules","alignment","hardware"):
        observed[k] = actual.get(k)
    spec = dict(part=[None]*3, opening=None, yaw=None, wear=None, uncertainty=None, engagement=None,
                trackingTolerance=None, basePlane=None, zones={
                    name:dict(table=None, bounds=[[None,None] for _ in "xyz"], checks=[
                        dict(temperature=t, direction=d, heldOut=False, target=[None]*3,
                             predicted=[None]*3, fingertips=[None]*3)
                        for t in ("cold","warm") for d in ("forward","reverse")])
                    for name in ("center","edge")})
    return dict(version=VERSION,requested=kind,observed=observed,survey=spec,
                tested={name:dict(configuration=None,physical=False,passed=False,evidence=None,at=None,expires=None)
                        for name in required_tests(kind)})


def binding(record):
    """The measured identity includes ordering, effective limits, job and the exact survey."""
    require(record["version"] == VERSION, "identity")
    kit, seen = specification(record["requested"]), record["observed"]
    custom = record["requested"] not in ("desk","tray")
    require(seen["mode"] == kit["mode"] and named(seen["host"]) and (custom or seen["host"] == kit["host"]) and
            named(*(seen[k] for k in ("sdk", "controller", "owner", "build", "model", "verifier", "job", "rules"))) and
            seen["model"] != seen["verifier"] and seen["limits"], "identity")
    require([a["side"] for a in seen["arms"]] == kit["arms"], "identity")
    for arm in seen["arms"]:
        require(arm["model"] == kit["model"] and named(arm["tool"]) and (custom or arm["tool"] == kit["tool"])
                and named(arm["firmware"], arm["bus"]) and number(arm["payload"], 0) >= 0, "identity")
    cameras = {role:"external" for role in seen["cameras"]} if custom else kit["cameras"]
    require(cameras and set(seen["cameras"]) == set(cameras), "camera")
    for role, model in cameras.items():
        camera = seen["cameras"][role]
        if custom:
            stream = camera["stream"]
            require(named(role,stream["color"]) and all(type(stream[k]) is int and stream[k] > 0
                    for k in ("width","height","fps")), "camera")
        require(camera.get("external") is True and named(camera["bus"], camera["model"], camera["source"])
                and (model == "external" or camera["model"] == model)
                and (not kit.get("stream") or camera["stream"] == kit["stream"]), "camera")
    ids = [a["id"] for a in seen["arms"]] + [c["id"] for c in seen["cameras"].values()]
    require(named(*ids) and len(ids) == len(set(ids)), "identity")
    sources = [c["source"] for c in seen["cameras"].values()]
    require(len(set(sources)) == len(sources), "camera")
    require(all(named(seen["protection"].get(p)) for p in kit["protection"]), "interlock")
    return fingerprint([VERSION, kit, seen, record["survey"]])


def signals(sample, limits):
    require(sample.get("connected") is True and sample.get("responsive") is True, "interrupted")
    require(sample.get("powered") is True, "power")
    require(sample.get("protected") is True and sample.get("fault") is False, "interlock")
    require(number(sample["temperature"]) < number(limits["temperature"]), "heat")
    require(number(sample["freeBytes"], 0) > number(limits["reserveBytes"], 1), "storage")


def inspect(record, sample, now):
    """A mismatched, expired or missing local sample cannot renew evidence."""
    try:
        key = binding(record)
        observed = record["observed"]
        require(sample["configuration"] == key and sample["arms"] == [a["id"] for a in observed["arms"]], "identity")
        require(sample["cameras"] == {k: c["id"] for k, c in observed["cameras"].items()}, "camera")
        require(0 <= now - number(sample["at"]) < 2, "interrupted")
        if record["requested"] != "desk":
            # The aggregate controller heartbeat cannot stand in for either bus.
            require(len(sample["drives"]) == len(observed["arms"]), "interlock")
            for drive, expected in zip(sample["drives"], observed["arms"]):
                require(drive["id"] == expected["id"] and drive["side"] == expected["side"], "identity")
                require(0 <= now - number(drive["at"]) < .25 and drive["healthy"] is True, "interlock")
                require(drive.get("powered") is True, "power")
                require(drive.get("following") is True, "interlock")
        signals(sample, observed["limits"])
        tests = record["tested"]
        required = required_tests(record["requested"])
        require(all(tests[k]["configuration"] == key and tests[k]["physical"] is True
                    and tests[k]["passed"] is True and named(tests[k]["evidence"])
                    and number(tests[k]["at"]) <= now < number(tests[k]["expires"]) for k in required))
        drift = number(sample["drift"], 0) + number(sample["wear"], 0)
        if record["survey"].get("operation") == "process":
            # Fixed process jobs can use an independent tolerance check instead of a grasp survey.
            require(record["requested"] not in ("desk","tray"))
            zones = {}
            for name, spec in record["survey"]["zones"].items():
                margin = number(spec["tolerance"], .001) - number(spec["uncertainty"], 0) - drift
                margin -= number(sample["error"][name], 0)
                zones[name] = dict(margin=margin,issue="accuracy" if margin <= 0 else None)
        else:
            zones = survey(record["survey"], drift=drift)
        for name in observed["workZones"]:
            require(name in zones)
            if zones[name]["issue"]:
                raise Hold(zones[name]["issue"])
        require(isinstance(observed["workZones"], list) and observed["workZones"])
        if "reference" in record["survey"]:
            ref = record["survey"]["reference"]
            fit_reference(ref["baseline"],sample["reference"],ref["targets"],now,
                          ref["lever"], min(.02, min(zones[z]["margin"] for z in observed["workZones"])/1000))
        kit = PROFILES[record["requested"]]
        stage = ("simulated" if not kit["feedback"] else
                 "supervised" if record["requested"] in ("desk","tray") else "monitoring")
        return dict(version=VERSION, configuration=key, stage=stage, zones=zones)
    except Hold:
        raise
    except (TypeError, ValueError, KeyError, OverflowError, AttributeError):
        raise Hold("survey") from None


def frames(shots, robot_at, now, previous=None, *, depth=False, skew=.25):
    """Use a single clock domain. Arrival time is explicitly separate from exposure."""
    require(shots and (not previous or shots.keys() == previous.keys()), "camera")
    require(type(robot_at) in (float, int), "camera")
    times = [robot_at]
    for role, frame in shots.items():
        at = frame.get("at")
        require(type(frame.get("id")) in (int,str) and bool(str(frame["id"]).strip()), "camera")
        require(type(at) in (float, int) and 0 <= now - at < 2 and frame.get("clock") == "station"
                and frame.get("clear") is True and frame.get("id") is not None
                and (not depth or frame.get("depth") is True), "camera")
        if previous:
            require(at > previous[role]["at"] and frame["id"] != previous[role]["id"], "camera")
        times.append(at)
    require(0 <= now - robot_at < 2 and max(times) - min(times) <= skew, "camera")


class Grip:
    """Independent object and tool coordinates, sampled after each action in one base frame."""

    def __init__(self, tolerance):
        self.tolerance = number(tolerance, .01)
        self.stage = "open"
        self.anchor = self.origin = self.placed = None
        self.last = -math.inf
        self.failures = {}
        self.first = self.hold = None
        self.picks = 0

    def fail(self, code, uncertain=True):
        self.first = self.first or code
        self.failures[code] = self.failures.get(code, 0) + 1
        if uncertain or self.failures[code] >= 2:
            self.hold = code
            raise Hold(code)
        return code

    def observe(self, row):
        try:
            return self._observe(row)
        except Hold as exc:
            if self.hold:
                raise
            return self.fail("proof")
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            return self.fail("proof")

    def _observe(self, row):
        if self.hold:
            raise Hold(self.hold)
        if row.get("action") not in ("close","travel","release") or row.get("visible") is not True or number(row["at"]) <= self.last:
            return self.fail("proof")
        self.last = row["at"]
        obj, tip = point(row["object"]), point(row["tip"])
        gap = [a-b for a, b in zip(obj, tip)]
        tol = self.tolerance
        if row["action"] == "close":
            if self.stage not in ("open", "stable"):
                return self.fail("proof")
            if row.get("contact") is False:
                self.stage = "open"
                return self.fail("empty", uncertain=False)
            if row.get("contact") is not True or math.hypot(*gap[:2]) >= tol:
                return self.fail("lift")
            self.anchor, self.origin, self.stage = gap, obj, "contact"
        elif self.stage in ("contact", "lifted", "retained"):
            if row["action"] == "release":
                if self.stage != "retained" or row.get("contact") is not False:
                    return self.fail("release")
                self.stage, self.placed = "released", obj
            elif row.get("contact") is not True or math.dist(gap, self.anchor) >= tol:
                return self.fail("lift" if self.stage == "contact" else "slip")
            elif self.stage == "contact":
                if obj[2] - self.origin[2] <= tol:
                    return self.fail("lift")
                self.stage = "lifted"
            else:
                self.stage = "retained"
        elif self.stage == "released":
            if (row["action"] != "travel" or row.get("contact") is not False or math.dist(obj, self.placed) >= tol
                    or row.get("separated") is not True):
                return self.fail("release")
            self.stage = "stable"
            self.picks += 1
        return self.stage


def replay(events, tolerance):
    grip = Grip(tolerance)
    outcomes = []
    try:
        for row in events:
            outcomes.append(grip.observe(row))
    except Hold as issue:
        outcomes.append(issue.code)
    return dict(events=outcomes, first=grip.first, hold=grip.hold, picks=grip.picks)


def regress(data):
    """Replay only observations. No device, network, credentials or current clock."""
    result = replay(data["events"], data["tolerance"])
    if result["hold"]:
        return result
    try:
        if "signals" in data:
            signals(data["signals"], data["limits"])
        if "agreement" in data:
            require(data["agreement"] is True and result["picks"], "proof")
        if "change" in data:
            require(not all(n > 24 for n in data["change"][-2:]) or len(data["change"]) < 2, "stale")
    except Hold as fault:
        result["hold"] = fault.code
    return result


def main():
    import argparse
    import time
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["draft", "binding", "survey", "inspect", "replay"])
    parser.add_argument("record", type=Path, help="JSON input or a draft profile from " + ", ".join(PROFILES))
    parser.add_argument("--sample", type=Path)
    args = parser.parse_args()
    record = read_json(args.record)
    if args.operation == "draft":
        kind = record.get("requested") if isinstance(record,dict) else str(args.record)
        if kind not in PROFILES:
            parser.error("Supply an installation profile or installation-observed.json")
        result = draft(kind, record)
    elif args.operation == "inspect":
        if not args.sample:
            parser.error("Supply --sample with the current inspection")
        row = read_json(args.sample)
        now = time.time()
        result = inspect(record, row, now)
        require(row["frames"].keys() == row["cameras"].keys(), "camera")
        frames(row["frames"], row["robotAt"], now, depth=record["requested"] == "tray")
    elif args.operation == "replay":
        result = regress(record)
    elif args.operation == "survey":
        result = survey(record["survey"])
    else:
        result = binding(record)
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    try:
        main()
    except Hold as failure:
        raise SystemExit(str(failure)) from None
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError, OSError):
        raise SystemExit(ACTIONS["survey"]) from None
