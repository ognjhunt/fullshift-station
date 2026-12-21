"""Read-only shift monitor. Join finished runs, local checks and independent site receipts by ID."""
import csv
import json
import os
import re
import runpy
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import fleet
from controller import Controller


def write(path, data):
    """Replace whole files, including credentials, without leaving a partial export."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False)
    os.replace(tmp.name, path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def setup(data):
    """A V2 template contains settings only. Never accept paths, keys, commands or startup preferences."""
    if (not isinstance(data, dict) or data.get("format") != "fullshift-setup-1"
            or data.get("mode") not in ("operator", "site")
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", data.get("job", ""))
            or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d", data.get("hours", ""))):
        raise ValueError("Choose a job ID like packing-01 and local hours like 08:00-16:00.")
    return {k: data[k] for k in ("format", "mode", "job", "hours")}


def bounds(day, hours):
    first, last = [datetime.strptime(t, "%H:%M").time() for t in hours.split("-")]
    return (datetime.combine(day, first).astimezone(timezone.utc),
            datetime.combine(day + timedelta(days=int(last <= first)), last).astimezone(timezone.utc))


def shift_day(at, hours):
    local = at.astimezone()
    return local.date() - timedelta(days=int(local.strftime("%H:%M") < hours[:5]))


def rows(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not reader.fieldnames or set(reader.fieldnames) != set(fields.split()) or len(reader.fieldnames) != len(fields.split()):
            raise ValueError(f"{path.name} needs columns {fields.replace(' ', ', ')}.")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Check line {reader.line_num} of {path.name}.")
            yield row


def identifier(key):
    if not isinstance(key, str) or not key.isprintable() or not key.strip() or key != key.strip() or len(key) > 200:
        raise ValueError("Use a unique nonempty ID without surrounding spaces.")
    return key


def unique(table, key, value):
    if table.setdefault(identifier(key), value) != value:
        raise ValueError(f"Conflicting records for {key}. Correct the source export.")


def inputs(root, job):
    """The selected folder must be dedicated to one cell and job. No imports from that folder."""
    runs, orders, checks = {}, {}, {}
    sources = []
    if (root / "attempts.csv").is_file():
        sources.append("attempts.csv")
        for row in rows(root / "attempts.csv", "attempt order ended"):
            unique(runs, row["attempt"], (identifier(row["order"]), fleet.timestamp(row["ended"])))
    if (root / "runs").is_dir():
        sources.append("runs")
        for path in (root / "runs").glob("*/run.json"):
            run = read(path)
            if run.get("kind", "work") in ("rehearsal", "test") or run["state"] == "running":
                continue
            if run.get("kind", "work") != "work" or run["state"] not in ("finished", "stopped"):
                raise ValueError(f"Unknown run type in {path.parent.name}.")
            key = identifier(run["run"])
            unique(runs, key, (identifier(run.get("order", key)), fleet.timestamp(run["ended"])))
    if (root / "orders.csv").is_file():
        sources.append("orders.csv")
        for row in rows(root / "orders.csv", "day order status attempt"):
            status, key = row["status"], row["attempt"]
            if status not in ("assigned", "accepted", "rejected") or (status == "assigned") != (key == ""):
                raise ValueError("A receipt needs its exact attempt ID. Leave it blank only for assigned orders.")
            unique(orders, row["order"], (date.fromisoformat(row["day"]), status, identifier(key) if key else ""))
    flags = checked = None
    if (root / "records").is_dir():
        sources.append("records")
        # Run only our bundled reader, never code in the selected data folder.
        module = runpy.run_path(str(Path(__file__).with_name("fullshift")), init_globals={"STATION_DATA_ROOT": root})
        station = SimpleNamespace(**module)
        saved, counted = station.everything()
        look = station.latest_station()
        if look and (look.get("job") or {}).get("id") == job:
            flags = {k: v == "done" for k, v in station.steps(look).items()}
            checked = look["recorded_utc"]
        if station.UNREADABLE:
            raise ValueError(station.left_out())
        for item in saved:
            if (item["id"] not in counted or station.kind_of(item) != "work"
                    or (item.get("job") or {}).get("id") != job):
                continue
            key = identifier(item["attempt"])
            at = fleet.timestamp(station.happened(item))
            order = (item.get("facts") or {}).get("order")
            if key not in runs:
                runs[key] = (identifier(order or key), at)
            elif order and order != runs[key][0]:
                raise ValueError(f"Order mismatch for {key}.")
            category = (item.get("facts") or {}).get("failure_category")
            checks[key] = (station.outcome(item), category if category in fleet.CAUSES else "unknown", at)
    if not any(x in sources for x in ("attempts.csv", "runs", "records")):
        raise ValueError("Choose the folder containing runs, attempts.csv or Station records.")
    return runs, orders, checks, flags, checked, sources


def reconcile(runs, orders, checks, covered):
    """Count attempts separately from orders. A retry can never earn two site receipts."""
    causes, counts = Counter(), Counter()
    coverage = dict(assigned=len(orders), accepted=0, rejected=0, missing=0, unresolved=0, unexpected=0)
    issues = []
    attempted = set(runs.values())
    for key, order in runs.items():
        result, cause, _ = checks.get(key, ("cannot tell", "unknown", None))
        if result not in ("delivered", "not delivered", "cannot tell"):
            raise ValueError("Unknown Station verdict.")
        status, matched = orders.get(order, ("assigned", ""))
        if key == matched:
            receipt = "delivered" if status == "accepted" else "not delivered"
            if result not in ("cannot tell", receipt):
                issues.append(f"{order} / {key} · Site and Station disagree")
                result = "cannot tell"
            else:
                result = receipt
                coverage[status] += 1
        if result == "cannot tell":
            issues.append(f"{order} / {key} · Check the attempt")
        if result == "not delivered":
            causes[cause] += 1
        counts[result] += 1
    if covered:
        for order, (status, key) in orders.items():
            if order not in attempted:
                coverage["missing"] += 1
                issues.append(f"{order} · No recorded attempt")
            elif not key or runs.get(key) != order:
                issues.append(f"{order} · Check the site receipt")
        extra = attempted - orders.keys()
        coverage["unexpected"] = len(extra)
        issues.extend(f"{order} · Not on the site list" for order in sorted(extra))
        coverage["unresolved"] = len(orders) - sum(coverage[k] for k in ("missing", "accepted", "rejected"))
    return dict(delivered=counts["delivered"], failed=counts["not delivered"], pending=counts["cannot tell"],
                causes=dict(causes), coverage=coverage if covered else None), issues


def snapshot(root, config, now):
    settings = setup(config)
    hours, job = settings["hours"], settings["job"]
    runs, orders, checks, flags, checked, sources = inputs(root, job)
    per_day, site = defaultdict(dict), defaultdict(dict)
    today = shift_day(now, hours)
    ops = root / "operations" / job
    controller = None
    if (root / "controller.csv").is_file():
        controller = Controller(root / "controller.csv", now)
        sources.append("controller.csv")
    days = {today}
    for key, (order, at) in runs.items():
        day = shift_day(at, hours)
        start, end = bounds(day, hours)
        if not start <= at < end or at > now:
            raise ValueError(f"{key} is outside shift hours or in the future. Check local times.")
        if key in checks and not start <= checks[key][2] < end:
            raise ValueError(f"{key} has a check from a different shift.")
        per_day[day][key] = order
    for order, (day, status, key) in orders.items():
        site[day][order] = (status, key)
    days.update(per_day)
    days.update(site)
    days.update(date.fromisoformat(p.name[:10]) for p in ops.glob(f"????-??-??-{hours[:5].replace(':','')}.json"))
    current, history, review = None, [], {}
    for day in sorted(days, reverse=True):
        start, end = bounds(day, hours)
        path = ops / f"{day}-{hours[:5].replace(':', '')}.json"
        if start > now or (end <= now and not (per_day[day] or site[day] or path.exists())):
            continue
        # No manifest rows for this shift means unknown coverage, never zero assigned.
        result, issues = reconcile(per_day[day], site[day], checks, bool(site[day]))
        review[str(day)] = issues
        report = dict(day=str(day), hours=hours, minutes=int((end-start).total_seconds()/60),
                      operations=(controller.totals(start, min(now, end)) if controller and not path.exists()
                                  else fleet.operations(path, start, min(now, end))),
                      checks=flags if now < end else None, checked=checked if now < end else None, **result)
        if now < end:
            current = report
        else:
            history.append(report)
    state = controller.state if controller else fleet.controller_state(ops / "status.json", now)
    return dict(format="fullshift-report-1", mode=settings["mode"], job=job, hours=hours,
                captured=int(now.timestamp()), state=state, current=current, history=history,
                sources=sources), review


def public(report):
    """Allow only fields understood by hosted Fleet. Local reconciliation stays private."""
    if report is None:
        return None
    return {k: report[k] for k in "day hours minutes delivered failed pending causes operations checks checked coverage".split()}


def upload(snapshot, pairing, sent):
    if any(snapshot[k] != pairing[k] for k in ("job", "hours", "mode")):
        raise ValueError("Pair this setup again before sharing.")
    token = pairing["token"]
    fleet.send(fleet.HOSTED, token, dict(current=public(snapshot["current"]), state=snapshot["state"]), "/live")
    for report in snapshot["history"]:
        day = report["day"]
        data = public(report)
        if day >= pairing["since"] and sent.get(day) != data:
            fleet.send(fleet.HOSTED, token, data)
            sent[day] = data


def submit(snapshot, pairing, sent):
    """A distinct job key can submit a first report only. Never approve or replace a shared shift."""
    if snapshot["mode"] != "operator" or any(snapshot[k] != pairing[k] for k in ("job", "hours")):
        raise ValueError("Connect the agreed job again before sharing.")
    conflicts = []
    for report in snapshot["history"]:
        day = report["day"]
        if day < pairing["since"]:
            continue
        coverage = report["coverage"]
        if not coverage or any(coverage[k] for k in ("unresolved", "missing", "unexpected")) or report["pending"]:
            if day in sent:
                conflicts.append(day)
            continue
        if day in sent:
            if sent[day] != public(report):
                conflicts.append(day)
            continue
        fleet.send(fleet.HOSTED, pairing["token"], public(report), "/submit")
        sent[day] = public(report)
    if conflicts:
        raise ValueError(", ".join(conflicts) + " changed after submission. Review the shared shift.")
