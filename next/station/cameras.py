"""Which camera sees what, and what each one is doing right now."""
import threading

from . import hardware
from .api import offer, part_of_state
from .facts import camera_name, capital
from .files import Trouble, now, slug

STATES = {"on": "sends pictures", "lost": "stopped", "frozen": "is stuck on one picture", "dark": "sees only black"}


# A late report cannot publish the previous camera's state between a
# replacement and the station file commit. Loss reports need this short
# lock alone to change live status, even while a controller read is slow.
_changes = threading.Lock()


def _forget(station, role):
    station.live.pop(role, None)
    hardware.camera_lost(station, role, "changed")


@offer("camera.use")
@hardware.serial_read
def use(station, body):
    """The cameras this station works with, after a person said which is which. Naming the same one again changes nothing."""
    wanted = body.get("cameras")
    if not isinstance(wanted, list) or not wanted:
        raise Trouble("Say what at least one camera sees.")
    roles = [slug(one.get("role") or "", "main")[:40].strip("-") for one in wanted]
    kit = station.memory.get("kit")
    if kit and sorted(roles) != sorted(kit["views"]):
        raise Trouble("Choose every camera in the assigned setup.")
    if len(set(roles)) < len(roles):
        raise Trouble("Two cameras have the same place. Give each its own.")
    if kit:
        devices = [one.get("device") for one in wanted]
        if not all(isinstance(d, str) and d for d in devices) or len(set(devices)) != len(devices):
            raise Trouble("Choose a different work camera for each view.")
    if not set(roles) - {"robot", "wrist2"}:
        raise Trouble("One camera has to stand still and see the whole job.")
    with _changes, station.edit() as facts:
        parts = facts["parts"]
        for role, one in zip(roles, wanted):
            name, old = "camera:" + role, parts.get("camera:" + role) or {}
            values = {"mount": "moving" if role in {"robot", "wrist2"} else "fixed", "label": str(one.get("label") or "Camera")[:80], "source": {"kind": "browser", "device": one.get("device")}}
            same = old and not old.get("gone") and old.get("label") == values["label"] and (old.get("source") == values["source"] or one.get("same"))
            if old and (not same or old.get("source") != values["source"]):
                _forget(station, role)
            if not same:                           # another camera: photos made with the old one say nothing about it
                values.update(rev=int(old.get("rev", 0)) + 1, since=now())
                station.note(f"The {camera_name(role)} {'was added' if not old else 'is back' if old.get('gone') else 'is another camera now'}.")
            parts[name] = {**{key: value for key, value in old.items() if key != "gone"}, **values}
        for name in [name for name in parts if name.startswith("camera:") and not parts[name].get("gone") and name.split(":", 1)[1] not in roles]:
            parts[name]["gone"] = True
            _forget(station, name.split(":", 1)[1])
            station.note(f"The {camera_name(name.split(':', 1)[1])} was taken away.")
    return {"cameras": station.cameras()}


@offer("camera.state")
def state(station, body):
    """What a camera is doing right now, as the page sees it. A stop and a return each get one line in the history."""
    role, value = str(body.get("role") or ""), body.get("state")
    with _changes:
        part = station.facts["parts"].get("camera:" + role)
        if not part or part.get("gone") or value not in STATES:
            return {}
        # A page can be reporting on the old device while another page replaces it.
        if "rev" in body and body["rev"] != part.get("rev", 1):
            return {}
        if "device" in body and body["device"] != (part.get("source") or {}).get("device"):
            return {}
        before = station.live.get(role)
        station.live[role] = value
    if value != "on":
        hardware.camera_lost(station, role)
    if before != value and (value != "on" or before in ("lost", "frozen", "dark")):
        station.note(f"{capital('the ' + camera_name(role))} {'works again' if value == 'on' else STATES[value]}.")
    return {}


@part_of_state("cameras")
def cameras(station):
    """Each camera in use, and what it is doing."""
    facts = station.facts                          # once: they can change between two looks
    parts = facts["parts"]
    return [{"role": role, "name": capital("the " + camera_name(role)), "label": parts["camera:" + role]["label"], "mount": parts["camera:" + role]["mount"],
             "state": station.live.get(role)} for role in station.cameras(facts)]
