"""Local evidence for one controller-owned movement. No commands or device access.

Adapters own units, tolerances, required steps and sensors. Controller feedback and
the independent instrument must describe the SAME movement in the SAME units.
A camera direction check is useful, but is never a measurement in robot units.
"""
import math
from dataclasses import dataclass


class Unconfirmed(ValueError):
    """Unusable or contradictory evidence. Never retry the movement."""


def valid(n):
    return type(n) in (float, int) and math.isfinite(n)


def require(ok, reason):
    if not ok:
        raise Unconfirmed(reason)


@dataclass(frozen=True)
class Limit:
    # Controller settling error, independent sensor tolerance, minimum travel.
    settled: float
    error: float
    minimum: float

    def __post_init__(self):
        require(all(valid(v) and v > 0 for v in (self.settled, self.error, self.minimum)),
                "invalid limits")


def compare(before, target, after, measured, limits):
    """Check moving AND held axes. An offset, wrong direction or stalled axis fails closed."""
    require(limits and all(isinstance(p, dict) and set(p) == set(limits) and all(map(valid, p.values()))
                           for p in (before, target, after, measured)), "incomplete measurements")
    moved = False
    for axis, limit in limits.items():
        wanted, actual = target[axis]-before[axis], after[axis]-before[axis]
        observed = measured[axis]
        require(abs(after[axis]-target[axis]) <= limit.settled, "target missed")
        require(abs(observed-actual) <= limit.error, "independent measurement disagrees")
        if abs(wanted) >= limit.minimum:
            moved = True
            require(all(.55 <= delta / wanted <= 1.45 for delta in (actual, observed)),
                    "missing or reversed travel")
        else:
            require(abs(observed) <= limit.settled + limit.error, "unexpected travel")
    require(moved, "no measurable move")


def verify_series(plan, record, *, setup, driver, now):
    """For a manufacturer with an independent instrument. Plan is local, never supplied by a job.

    The local plan binds axes and limits to ordered absolute goals, a tool and a sensor.
    Feed samples come from one connected controller and one physical instrument. Epoch seconds.
    """
    require(isinstance(plan, dict) and isinstance(record, dict) and valid(now), "missing measurements")
    require(plan["setup"] == setup == record["setup"] and plan["driver"] == driver == record["driver"]
            and plan["revision"] == record["revision"] and isinstance(plan["revision"], str)
            and plan["revision"] and record["simulated"] is False, "wrong controller or plan")
    ids = (plan["controller"], plan["instrument"])
    require(all(isinstance(x, str) and x.strip() for x in ids) and ids[0] != ids[1]
            and ids == (record["controller"], record["instrument"]), "wrong instrument")
    require(isinstance(record["connection"], str) and record["connection"], "missing connection")
    goals, steps = plan["goals"], record["steps"]
    require(isinstance(goals, list) and isinstance(steps, list)
            and 1 <= len(goals) <= 100 and len(steps) <= len(goals), "invalid step count")
    axes = plan["axes"]
    require(isinstance(axes, dict) and 1 <= len(axes) <= 32, "invalid axes")
    limits = {k: Limit(**v) for k, v in axes.items()}
    last, when = plan["start"], record["began"]
    require(valid(when) and 0 <= now-when < 900 and set(last) == set(limits)
            and all(map(valid, last.values())), "expired or invalid start")
    for index, (target, step) in enumerate(zip(goals, steps), 1):
        require(type(step["step"]) is int and step["step"] == index and step["target"] == target
                and step["connection"] == record["connection"] and step["settled"] is True
                and step["fault"] is False and step["observed"] is True, "unconfirmed command")
        times = (when, step["beforeAt"], step["sentAt"], step["settledAt"], step["observedAt"])
        require(all(map(valid, times)) and times[0] <= times[1] < times[2] < times[3] <= times[4] <= now
                and times[2]-times[1] <= 1 and times[4]-times[3] <= 1, "unpaired measurements")
        compare(step["before"], target, step["after"], step["travel"], limits)
        require(all(abs(step["before"][k]-last[k]) <= lim.settled for k, lim in limits.items()),
                "drift between steps")
        last, when = step["after"], times[4]
    return {"state": "measured" if len(steps) == len(goals) else "checking",
            "checked": len(steps), "total": len(goals)}
