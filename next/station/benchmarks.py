"""Manual evaluation only. Targets never change a grade, permit, deployment or invoice."""

from . import api, equipment, ledger, operations, timing
from .files import Trouble, lock

FIELDS = ("acceptedPerHour", "costPerAcceptedUsd", "interventionsPerHour", "inferencePerHourUsd")


def revision(job):
    return timing.digest("job-requirements-1", job)


def conditions(config):
    """Match the physical assignment and requirements independently of the model build."""
    hardware = config["inventory"]
    if not hardware.get("hardware") or not config.get("assetId") or not config.get("qualification"):
        return None
    physical = {k: hardware.get(k) for k in ("hardware", "driver", "arms", "cameras", "alignment")}
    fixture = {k: v for k, v in hardware["plan"].items() if k != "program"}
    return timing.digest(
        "same-installation-1", config["job"], config["assetId"], config["qualification"], physical, fixture
    )


@api.offer("records.targets")
def edit(station, body):
    """Save local customer targets for precisely the displayed job revision."""
    if set(body) != {"scope", "job", "revision", *FIELDS}:
        raise Trouble("Use the job targets form.")
    values = {k: operations._optional(body[k], "targets", 100000000) for k in FIELDS}
    with lock(station.home), ledger.database(station.home, write=True) as db:
        facts = ledger.current(station, body)
        key = revision(equipment.requirements(station, facts))
        previous = ledger.latest(db, body["scope"], "targets", key) or {}
        if (
            body["job"] != key
            or type(body["revision"]) is not int
            or body["revision"] != previous.get("revision", 0)
        ):
            raise Trouble("The job or targets changed. Refresh Records.")
        item = ledger.append(db, body["scope"], "targets", key, values)
        return dict(revision=item["revision"])


def evaluate(group, goals):
    """Never call a missing number zero, or an estimated cost a measured pass."""
    result = {}
    for key in FIELDS:
        target, actual = goals.get(key), group.get(key)
        if target is None:
            continue
        if group.get("unresolved") and key in ("acceptedPerHour", "costPerAcceptedUsd"):
            result[key] = "pending"
        elif actual is None:
            result[key] = "unknown"
        elif (key == "costPerAcceptedUsd" and group.get("costBasis") != "actual") or (
            key == "inferencePerHourUsd" and group.get("inferenceBasis") != "actual"
        ):
            result[key] = "estimated"
        else:
            meets = actual >= target if key == "acceptedPerHour" else actual <= target
            result[key] = "met" if meets else "missed"
    return result
