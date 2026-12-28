"""One local, read-only robot check. A request never contains executable content or motion parameters."""
import os
import re
import time

from .files import read_json, replace, write_json

REQUEST = "robot-check-request.json"
RESPONSE = "robot-check-response.json"
TTL = 30


def count(profile):
    return profile.get("armCount", 1)


def reset(mem):
    for key in ("robot_check", "robot_result", "robot_units", "robot_file", "robot_link", "robot_detail", "arm_sample_at",
                "anvil_report", "anvil_clock", "maker_health", "sdk_connection"):
        mem.pop(key, None)


def begin(station, profile, *, token=None):
    mem = station.memory
    run = dict(id=profile["id"], driver=profile["driver"], arms=count(profile),
               at=time.time(), token=token or os.urandom(16).hex())
    # An existing local adapter may answer this specific request. There is no shell,
    # remote URL, download or device open. Ordinary live publishers work too.
    write_json(station.home / REQUEST, run, private=True)
    mem["robot_check"] = dict(run, started=time.monotonic(), cycle=mem.get("cycle", 0))
    mem.pop("robot_result", None)


def current(mem):
    run = mem.get("robot_check")
    return run and run["id"] == mem["kit"]["id"] and run["cycle"] == mem.get("cycle", 0)


def publish_status(folder, row):
    """Keep the one requested observation even if a faster stream supersedes it."""
    if "reply_to" in row and "protection" in row:
        write_json(folder / RESPONSE, row, private=True)
    write_json(folder / "robot-status.json", row, private=True)


def response(station, sample):
    """Return only the response to this request, never one ahead of the live sample."""
    mem = station.memory
    if not current(mem):
        return None
    token = mem["robot_check"]["token"]
    row = read_json(station.home / RESPONSE)
    if not isinstance(row, dict) or row.get("reply_to") != token:
        row = sample
    if (row.get("reply_to") == token and type(row.get("at")) in (float, int)
            and type(sample.get("at")) in (float, int) and row["at"] <= sample["at"]):
        return row
    return None


def matches_request(mem, data):
    """A stream is independent of clicks. A one-shot response belongs to exactly one click."""
    if "reply_to" not in data:
        return True
    run = mem.get("robot_check")
    # While issuing a new automatic request the previous reply is useful as a
    # live health reading only. unattended.observe still requires the new nonce.
    if ((mem.get("kit") or {}).get("unattended") and type(data.get("at")) in (int, float)
            and (not current(mem) or data["at"] < run["at"])):
        return True
    return (current(mem) and data["reply_to"] == run["token"]
            and type(data.get("at")) in (int, float) and 0 <= data["at"]-run["at"] <= TTL)


def inspect_report(mem, profile, data):
    """Return a status for a file-based controller. Never infer joint calibration from connectivity."""
    if not isinstance(data, dict) or data.get("driver") != profile["driver"] or data.get("id") != profile["id"]:
        mem["robot_detail"] = "wrong" if data else "missing"
        return "offline"
    at = data.get("at")
    if type(at) not in (int, float) or not 0 <= time.time()-at <= TTL:
        mem["robot_detail"] = "expired"
        return "offline"
    if data.get("driver") == "i2rt" and "yam" in data:
        health = data["yam"]
        states = ("simulation","responding","unknown","stale","incomplete","fault","limits")
        if (not isinstance(health, list) or len(health) != count(profile) or any(
                not isinstance(row, list) or len(row) != 2 or row[0] not in states
                or type(row[1]) is not int or row[1] not in (0,6,7) for row in health)):
            return "check"
        mem["maker_health"] = {"yam": health}
        if any(status == "simulation" for status, _ in health):
            return "sim"
        if any(status in ("fault","limits") for status, _ in health):
            return "fault"
        if any(status != "responding" or not axes for status, axes in health):
            return "offline"
        if "arms" not in data and data.get("calibrated") is False:
            mem["robot_detail"] = "manufacturer"
    if data.get("sim") is True:
        return "sim"
    if data.get("fault") is True:
        return "fault"
    if not matches_request(mem, data):
        mem["robot_detail"] = "pending"
        return "check"
    if mem.get("robot_detail") == "manufacturer":
        return "check"
    if data.get("connected") is not True:
        return "offline"
    if data.get("fault") is not False or data.get("sim") is not False:
        return "check"
    units = data.get("arms")
    if units is not None or count(profile) > 1:
        if (not isinstance(units, list) or len(units) != count(profile)
                or any(type(value) is not bool for value in units)):
            mem["robot_detail"] = "count"
            return "check"
        mem["robot_units"] = units
        if not all(units):
            return "check"
    link = data.get("connection")
    if link is not None and (not isinstance(link, str) or not link):
        return "check"
    mem["robot_link"] = link
    if data.get("calibrated") is not True:
        return "check"
    return "online"


def finish(mem, profile, arm):
    if not current(mem):
        mem.pop("robot_result", None)
        return
    run = mem["robot_check"]
    if mem.get("robot_result") and (run.get("link") != mem.get("robot_link") or arm != "online"):
        mem.pop("robot_result", None)
        run["interrupted"] = True
    if (run.get("interrupted") or profile.get("movement") or profile["driver"] == "nexarm"
            or time.monotonic()-run["started"] > TTL):
        return
    if arm in ("sim", "fault"):
        run["interrupted"] = True
    elif arm == "online" and mem.get("robot_file"):
        run["link"] = mem.get("robot_link")
        mem["robot_result"] = True


def summary(mem, p, status, verified):
    # Local UI only. No unit IDs, file paths, nonce or technician notes leave Station.
    if not current(mem):
        return None
    run = mem["robot_check"]
    if status in ("fault", "sim"):
        reason = status
    elif verified and status == "online":
        reason = "passed"
    elif status == "offline":
        reason = mem.get("robot_detail", "offline")
    elif p.get("movement"):
        reason = "measurement"
    elif mem.get("robot_detail") == "sdk":
        reason = "sdk"
    elif p["driver"] == "nexarm":
        reason = "manufacturer"
    elif run.get("interrupted"):
        reason = "changed"
    elif status == "online" and not mem.get("robot_file"):
        reason = "manual"
    elif time.monotonic()-run["started"] > TTL:
        reason = "again"
    elif mem.get("robot_detail"):
        reason = mem["robot_detail"]
    else:
        reason = "manufacturer"
    return dict(reason=reason, arms=count(p), results=mem.get("robot_units", []) if status in ("online","check") else [])


def take_request(folder, profile):
    """Claim a fresh request once in the already running manufacturer's local process."""
    path = folder / REQUEST
    target = folder / (".claimed-" + os.urandom(12).hex())
    try:
        replace(path, target)
    except FileNotFoundError:
        return False
    try:
        row = read_json(target)
        if (isinstance(row, dict) and set(row) == {"id","driver","arms","at","token"}
                and row["id"] == profile["id"] and row["driver"] == profile["driver"]
                and type(row["arms"]) is int and row["arms"] == count(profile)
                and isinstance(row["token"], str) and re.fullmatch("[0-9a-f]{32}", row["token"])
                and type(row["at"]) in (float,int) and 0 <= time.time()-row["at"] <= TTL):
            return row["token"]
        return False
    finally:
        target.unlink(missing_ok=True)
