"""What the station was made of at any moment: robot, tool, software, policy, cameras, bench. One number per combination.

When results get worse the first question is always "what changed?". It can only be answered when every change was written
down at the time, by whoever or whatever made it. So any change starts a new setup with a new number, and every unit, check
and stop belongs to the setup that was in force when it happened. Nothing has to be stamped: the time is enough.
"""
from pathlib import Path

import common
from common import moment, stamp, words

PARTS = ("robot", "controller", "firmware", "software", "sdk", "policy", "settings", "program", "tool", "camera", "light", "bench", "computer")
SAME = {"overheadcamera": "camera", "sidecamera": "camera", "wristcamera": "camera", "gripper": "tool", "model": "policy", "table": "bench"}


def _path(root):
    return Path(root) / "watch" / "setups.jsonl"


def every(root):
    """All setups, oldest first: [{"id","at","parts","changed","by","why"}]. Each holds everything, not only what changed."""
    out, parts = [], {}
    for one in common.lines(_path(root)):
        if one.get("at") and isinstance(one.get("changed"), dict):
            parts = dict(parts, **{key: change.get("to") for key, change in one["changed"].items() if isinstance(change, dict)})
            out.append({"id": f"s{len(out) + 1}", "at": one["at"], "parts": parts, "changed": one["changed"], "by": one.get("by"),
                        "why": one.get("why")})
    return out


def at(root, when, known=None):
    """The setup in force at a moment, or None when nothing had been written down yet."""
    best = None
    for one in known if known is not None else every(root):
        if moment(one["at"]) <= when:
            best = one
    return best


def change(root, now, new, by, why=None):
    """Write down what the station is made of now. `new` is {"policy": "v3", "camera side": "approved 12:04"}.

    Returns the new setup, or None when nothing is different: looking again is not a change.
    """
    before = (every(root) or [{"parts": {}}])[-1]["parts"]
    changed = {}
    for key, value in new.items():
        first, _, rest = words(key, 60).partition(" ")
        first = SAME.get(first.lower(), first.lower())
        if first not in PARTS:
            raise ValueError(f"{key!r}: say which part changed, one of: {', '.join(PARTS)}.")
        key, value = f"{first} {rest}".strip(), words(value, 120) if value not in (None, "") else None
        if before.get(key) != value:
            changed[key] = {"from": before.get(key), "to": value}
    if not changed:
        return None
    common.append(_path(root), {"at": stamp(now), "changed": changed, "by": words(by, 60), "why": words(why) if why else None})
    return every(root)[-1]


def says(one):
    """policy: v2 -> v3; tool: new pads"""
    return "; ".join(f"{key}: {change['from'] or 'not written down'} -> {change['to'] or 'none'}" for key, change in one["changed"].items())
