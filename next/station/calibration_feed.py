"""Optional camera handoff for a controller that already owns the approved video streams.

Only one local reader claims an active request. It measures two new images against
the original references. Neither the images nor camera addresses go into a reply.
"""
import base64
import os
import time
from pathlib import Path

from . import optical_feed, robot_check, workcell
from .files import Trouble, read_json, replace, write_json

REQUEST = "calibration-views-request.json"
RESULT = "calibration-views-result.json"


def valid(devices, views):
    return (isinstance(devices, dict) and set(devices) == set(views)
            and all(isinstance(d, dict) and set(d) == {"id", "size"}
                    and isinstance(d["id"], str) and d["id"].isprintable() and d["id"].strip() and len(d["id"]) <= 180
                    and isinstance(d["size"], list) and len(d["size"]) == 2
                    and all(type(n) is int and n > 0 for n in d["size"])
                    and d["size"][0] * d["size"][1] <= 6_000_000 for d in devices.values())
            and len({d["id"] for d in devices.values()}) == len(views))


def request(station, run, devices):
    p = station.memory["kit"]
    write_json(station.home / REQUEST, dict(id=p["id"], key=p["unattended"], at=run["at"],
               connection=run["link"], cameras=devices, ticket=run["ticket"]), private=True)


def on_check(folder, profile, *, connection, video, roles, devices):
    """Call on a non-real-time worker in the trusted camera program, beside its status loop.

    video is the existing LiveViews-compatible source used by optical_feed.Stream.
    Only local integration code supplies the stream, role mapping and native IDs.
    """
    from .hardware import solve

    folder = Path(folder)
    claim = folder / (".views-" + os.urandom(12).hex())
    try:
        replace(folder / REQUEST, claim)
    except FileNotFoundError:
        return False
    try:
        req = read_json(claim)
    finally:
        claim.unlink(missing_ok=True)
    if (not isinstance(req, dict) or req.get("id") != profile["id"] or req.get("connection") != connection
            or not workcell.number(req.get("at")) or not 0 <= time.time()-req["at"] < robot_check.TTL):
        return False
    row = dict(id=profile["id"], ticket=req.get("ticket"), connection=connection, changes={})
    try:
        facts = read_json(folder / "station.json")
        p, journal = facts["equipment"], read_json(folder / "calibration-check.json")
        if (p["id"] != profile["id"] or p["driver"] != profile["driver"] or p["unattended"] != req["key"]
                or not isinstance(journal, dict) or journal.get("key") != req["key"]
                or journal.get("state") != "checking" or journal.get("ticket") != req["ticket"]
                or not valid(devices, p["views"]) or devices != req["cameras"]):
            return False
        approved = read_json(folder / "alignment.json")
        refs = approved["features" if p["alignment"] == "scene" else "points"]
        stream = optical_feed.Stream(video, roles, devices)
        first, second = stream.sample(), stream.sample()
        changes = {}
        for role in p["views"]:
            # Without a browser's live wrist pose checks require a direct match.
            result = solve(dict(method=p["alignment"], pair=True, prior=refs[role], size=devices[role]["size"],
                                first=base64.b64encode(first.images[role]).decode("ascii"),
                                jpeg=base64.b64encode(second.images[role]).decode("ascii")))
            if result.get("ok") is not True:
                return False
            changes[role] = result["change"]
        if read_json(folder / "alignment.json") != approved or time.time()-req["at"] > robot_check.TTL:
            return False
        row["changes"] = changes
        return True
    except (optical_feed.Hold, Trouble, AttributeError, KeyError, TypeError, ValueError, OSError):
        return False
    finally:
        # A missing, interrupted or partial measurement is never a positive observation.
        write_json(folder / RESULT, dict(row, at=time.time()), private=True)


def result(station, run):
    data = read_json(station.home / RESULT)
    if not isinstance(data, dict) or data.get("ticket") != run["ticket"]:
        return None
    p = station.memory["kit"]
    changes = data.get("changes")
    return (data.get("id") == p["id"] and data.get("connection") == run["link"]
            and workcell.number(data.get("at")) and run["at"] < data["at"] <= time.time()
            and isinstance(changes, dict) and set(changes) == set(p["views"])
            and all(workcell.number(v) and 0 <= v <= 1.5 for v in changes.values()))
