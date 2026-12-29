"""Scheduled windows and operator reports. Observing time cannot authorize a shift."""

import math
import time
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from . import api, equipment, ledger, timing, workcell
from .files import Trouble, lock


def agreement(station, *, reference, recordings, training, aggregate, until):
    """Install an existing customer agreement locally. The page cannot grant new rights."""
    if (
        not workcell.label(reference)
        or not all(type(v) is bool for v in (recordings, training, aggregate))
        or type(until) is not int
        or until <= time.time()
        or not station.facts.get("job")
    ):
        raise Trouble("Provide a current agreement and separate, explicit permissions.")
    with lock(station.home), ledger.database(station.home, write=True) as db:
        return ledger.append(
            db,
            ledger.scope(station.facts),
            "agreement",
            uuid4().hex,
            dict(
                reference=reference, recordings=recordings, training=training, aggregate=aggregate, until=until
            ),
        )


def rights(db, facts):
    value = ledger.latest(db, ledger.scope(facts), "agreement") or {}
    valid = type(value.get("until")) is int and time.time() < value["until"]
    days = facts.get("v2_retention")
    limit = (facts.get("record_limits") or {}).get(ledger.scope(facts))
    return dict(
        id=value.get("id") if valid else None,
        until=value.get("until"),
        recordings=valid and value.get("recordings") is True,
        training=valid and value.get("training") is True,
        aggregate=valid and value.get("aggregate") is True,
        days=min(days, limit) if limit and days else days,
        maximumDays=days,
    )


@api.offer("records.retention")
def retention(station, body):
    """Shorten future managed-photo retention without changing already captured evidence."""
    if set(body) != {"scope", "days"}:
        raise Trouble("Choose a shorter retention period for new photos.")
    with station.edit() as facts:
        ledger.current(station, body)
        maximum = facts.get("v2_retention")
        allowed = (facts.get("record_limits") or {}).get(body["scope"], maximum)
        days = body["days"]
        if type(maximum) is not int or type(days) is not int or not 1 <= days <= min(maximum, allowed):
            raise Trouble("Use a whole number of days within the current retention agreement.")
        facts.setdefault("record_limits", {})[body["scope"]] = days
    return {"days": days}


@api.offer("records.restrict")
def restrict(station, body):
    """Withdraw optional exports. A new grant requires a new agreement and new captures."""
    uses = ("recordings", "training", "aggregate")
    if set(body) != {"scope", "id"} and (set(body) != {"scope", "id", "use"} or body["use"] not in uses):
        raise Trouble("Refresh the agreement first.")
    with lock(station.home), ledger.database(station.home, write=True) as db:
        facts = ledger.current(station, body)
        if not body["id"] or body["id"] != rights(db, facts)["id"]:
            raise Trouble("The agreement changed. Refresh Records.")
        if "use" in body:
            # Preserve the capture agreement for remaining uses. Read the latest
            # revision inside this transaction so another withdrawal stays off.
            current = ledger.latest(db, body["scope"], "agreement")
            if current.get(body["use"]) is not True:
                raise Trouble("That permission is already off. Refresh Records.")
            values = {field: current.get(field) for field in (*uses, "reference", "until")}
            values[body["use"]] = False
            ledger.append(db, body["scope"], "agreement", current["id"], values)
        else:
            ledger.append(db, body["scope"], "agreement", uuid4().hex, dict(until=0))


def category(station, link):
    test = station.memory.get("setup_test")
    return "test" if test and test[0] == link and test[1].get("state") != "passed" else "production"


def capture(station, facts, link):
    """A frozen local attribution attached to a run, never uploaded with work photos."""
    context = dict(scope=ledger.scope(facts), kind=category(station, link), configuration=None, agreement=None)
    try:
        context["configuration"] = equipment.identity(station, facts)
        with ledger.database(station.home) as db:
            context["agreement"] = rights(db, facts)["id"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        # An accounting failure cannot block evidence or confer an optional data right.
        context["incomplete"] = True
    return context


def _time(start, end):
    if (
        type(start) is not int
        or type(end) is not int
        or not 0 < start < end < 253402300800000
        or end - start > 7 * 86400000
    ):
        raise Trouble("Check the scheduled start and end. Use the time the shift was due to start.")


def _overlap(shifts, identity, start, end):
    return any(key != identity and row["start"] < end and start < row["end"] for key, row in shifts.items())


def observe(station, there, reply):
    """Remember an office monitoring window. It is not the site's scheduled time.

    A monitor can open late, span multiple scheduled shifts, or stop early.
    Preserve it for reconciliation without automatically creating a denominator.
    """
    if reply.get("monitoring") is not True:
        station.memory.pop("record_window", None)
        return
    local = station.memory.get("local_shift") or {}
    permit = station.memory.get("execution") or {}
    end = reply.get("until")
    start = local.get("start") if local.get("link") == there["id"] else None
    if not start and permit.get("link") == there["id"] and permit.get("end") == end:
        start = permit.get("start")
    if not start:
        return  # No observation of the scheduled start. Never time it from the first photo.
    _time(start, end)
    facts = station.facts
    if not facts.get("job") or (there.get("job") and there["job"] != facts["name"]):
        return
    job = ledger.scope(facts)
    identity = timing.digest("monitor", job, start)
    marker = (job, start, end)
    if station.memory.get("record_window") == marker:
        return
    with ledger.database(station.home, write=True) as db:
        existing = ledger.latest(db, job, "monitor", identity)
        if not existing or existing["until"] != end:
            details = dict(
                start=start,
                until=end,
                kind=category(station, there["id"]),
                configuration=equipment.identity(station, facts),
            )
            if existing:
                details.update(kind=existing["kind"], configuration=existing["configuration"])
            ledger.append(db, job, "monitor", identity, details)
    station.memory["record_window"] = marker


def _optional(value, field, maximum, *, whole=False):
    if value is None:
        return None
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not 0 <= value <= maximum
        or (whole and type(value) is not int)
    ):
        raise Trouble(f"Check {field}. Leave it blank if unknown.")
    return value


def _money(value):
    """Operator amounts are decimal USD. Store integer millionths, including an explicit zero."""
    if value is None:
        return None
    try:
        dollars = Decimal(str(value))
        if not dollars.is_finite() or not 0 <= dollars <= 100000000 or dollars.as_tuple().exponent < -6:
            raise ValueError
        return int(dollars * 1000000)
    except (InvalidOperation, ValueError, TypeError):
        raise Trouble("Enter a nonnegative dollar amount with up to six decimal places.") from None


def _basis(amount, source):
    if amount is None:
        return None
    if source not in ("actual", "estimated"):
        raise Trouble("Specify whether each cost was measured or estimated.")
    return source


def _text(value):
    if not isinstance(value, str) or len(value) > 400 or value and not value.isprintable():
        raise Trouble("Keep each note to one line of up to 400 characters.")
    return value.strip()


@api.offer("records.shift")
def shift(station, body):
    """An operator supplies missing hours or reconciles a shift. Never modifies a verdict."""
    if set(body) - {
        "scope",
        "id",
        "revision",
        "start",
        "end",
        "kind",
        "assistanceMinutes",
        "interventions",
        "downtimeMinutes",
        "rework",
        "otherUsd",
        "otherBasis",
        "inferenceUsd",
        "inferenceBasis",
        "maintenance",
        "incident",
    }:
        raise Trouble("Use the shift details form.")
    start, end = body.get("start"), body.get("end")
    _time(start, end)
    kind = body.get("kind")
    if kind not in ("production", "test"):
        raise Trouble("Choose production or a test.")
    other, model = _money(body.get("otherUsd")), _money(body.get("inferenceUsd"))
    details = dict(
        assistanceMinutes=_optional(body.get("assistanceMinutes"), "minutes of help", 100000),
        interventions=_optional(body.get("interventions"), "interventions", 1000000, whole=True),
        downtimeMinutes=_optional(body.get("downtimeMinutes"), "downtime", (end - start) / 60000),
        rework=_optional(body.get("rework"), "rework", 10000000, whole=True),
        otherMicroUsd=other,
        otherBasis=_basis(other, body.get("otherBasis")),
        inferenceMicroUsd=model,
        inferenceBasis=_basis(model, body.get("inferenceBasis")),
        incident=_text(body.get("incident", "")),
        maintenance=_text(body.get("maintenance", "")),
    )
    with lock(station.home), ledger.database(station.home, write=True) as db:
        ledger.current(station, body)
        job = body["scope"]
        shifts = {k: v for k, v in ledger.versions(db, job, "shift").items() if not v.get("void")}
        identity = body.get("id") or uuid4().hex
        if not isinstance(identity, str):
            raise Trouble("Choose a recorded shift.")
        previous = shifts.get(identity)
        if body.get("id") or previous:
            if (
                not previous
                or type(body.get("revision")) is not int
                or body["revision"] != previous["revision"]
            ):
                raise Trouble("This shift has changed. Refresh Records and check the latest entry.")
        if _overlap(shifts, identity, start, end):
            raise Trouble("These hours overlap another shift. Edit the existing shift or check the times.")
        data = dict(start=start, end=end, kind=kind, source="operator", **details)
        saved = ledger.append(db, job, "shift", identity, data)
    return {"id": identity, "revision": saved["revision"]}


@api.offer("records.voidShift")
def void_shift(station, body):
    """Keep a mistaken manual schedule in the audit history. Never delete evidence or alter an office session."""
    if (
        set(body) != {"scope", "id", "revision"}
        or type(body["revision"]) is not int
        or not isinstance(body["id"], str)
    ):
        raise Trouble("Choose a recorded shift.")
    with lock(station.home), ledger.database(station.home, write=True) as db:
        ledger.current(station, body)
        previous = ledger.latest(db, body["scope"], "shift", body["id"])
        if (
            not previous
            or previous.get("void")
            or previous.get("source") != "operator"
            or previous["revision"] != body["revision"]
        ):
            raise Trouble("The shift changed. Refresh Records.")
        ledger.append(db, body["scope"], "shift", body["id"], {"void": True})
        return {"void": True}
