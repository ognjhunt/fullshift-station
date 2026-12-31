"""Customer export. Rebuild from an allowlist, never copy the station directory or controller configuration."""

import csv
import hashlib
import io
import json
import os
import re
import stat
import tempfile
import time
import zipfile
from contextlib import contextmanager

from . import ledger, operations, performance, retention, runs, usage
from .files import Trouble, is_picture, read_json


def _json(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n"


def _summary(report):
    """A portable, human-readable view of exactly the same totals as the page."""
    job = report["current"]["configuration"]["job"]
    title = " ".join(str(job.get("title") or "Assigned job").split())
    generated = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(report["generated"] / 1000))
    lines = [
        "FULLSHIFT STATION  /  JOB RECORD",
        title,
        f"Exported {generated}",
        "",
        "Only closed scheduled shifts count. A unit is one independently accepted job.",
        "A dash means unknown or unavailable. All expenses are in USD.",
        "",
    ]
    if report["example"]:
        lines.insert(0, "FICTIONAL EXAMPLE  /  All work, costs and decisions are simulated.")
    columns = [report["totals"][kind] for kind in ("production", "test")]

    def cell(row, key, basis):
        value = row.get(key)
        if value is None or not row["shifts"] and key != "shifts":
            return "—"
        if basis:
            amount = value / 1e6 if key.endswith("MicroUsd") else value
            precision = 6 if amount < 0.01 else 4
            whole, decimals = f"{amount:,.{precision}f}".split(".")
            number = whole + "." + decimals.rstrip("0").ljust(2, "0")
            return "$" + number + (" est." if row[basis] == "estimated" else "")
        return f"{value:,.4f}".rstrip("0").rstrip(".")

    metrics = (
        ("Closed shifts", "shifts", None),
        ("Scheduled hours", "scheduledHours", None),
        ("Accepted units", "accepted", None),
        ("Assisted finishes", "assisted", None),
        ("Accepted per scheduled hour", "acceptedPerHour", None),
        ("Cost per accepted unit", "costPerAcceptedUsd", "costBasis"),
        ("Failed attempts", "failed", None),
        ("Unresolved attempts", "unresolved", None),
        ("Interrupted attempts", "interrupted", None),
        ("Interventions", "interventions", None),
        ("Person-minutes of help", "assistanceMinutes", None),
        ("Downtime in minutes", "downtimeMinutes", None),
        ("Reworked units", "rework", None),
        ("AI requests", "calls", None),
        ("Pending requests", "pendingCalls", None),
        ("AI expense", "inferenceMicroUsd", "inferenceBasis"),
        ("Other costs", "otherMicroUsd", "otherBasis"),
        ("Total operating costs", "totalMicroUsd", "costBasis"),
    )
    rows = [("Measure", "Production", "Test")]
    for label, key, basis in metrics:
        rows.append((label, *(cell(row, key, basis) for row in columns)))
    width = max(17, *(len(item) + 2 for row in rows for item in row[1:]))
    lines.extend(f"{label:<29}{production:>{width}}{test:>{width}}" for label, production, test in rows)
    lines.extend(
        [
            "",
            f"Outside scheduled hours or unmatched  /  {report['unassigned']} attempts, "
            f"{report['unassignedCalls']} AI requests",
            "Office-flagged assisted finishes are separate. Help minutes come from the operator.",
            "Check pending decisions, missing shifts and invoice amounts before relying on costs.",
            "Estimated costs carry the label est. Entered shift totals override individual entries.",
        ]
    )
    if report["warnings"] or report["warning"]:
        lines.append("Station reported a data issue. Review the warnings in production.json.")
    lines.extend(
        [
            "",
            "READ THE RECORD",
            "Open shifts.csv for the schedule and reported costs. attempts.csv lists each outcome.",
            "activity.csv contains help, downtime and maintenance. inference.csv lists AI requests.",
            "Use production.json for the full record, revisions, versions, targets and permissions.",
            "MicroUsd fields are millionths of a US dollar. Numeric times are Unix milliseconds",
            "except photo and permission expiry, which use Unix seconds. Blank amounts are unknown.",
            "Keep this copy private. Optional files remain subject to your agreement.",
        ]
    )
    if report["export"]["mode"] != "records":
        lines.append("photos.json lists the included originals and SHA-256 file hashes.")
    if report["export"]["mode"] == "training":
        lines.append("training.jsonl contains independently labeled photo sets, one per line.")
    return "\n".join(lines) + "\n"


def _csv(rows, fields):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(fields)
    for row in rows:
        values = [row.get(field) for field in fields]
        writer.writerow(
            [
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v
                for v in values
            ]
        )
    return text.getvalue()


def _members(folder, one):
    """Use only originals explicitly attached to this run. Never follow links or replace missing evidence."""
    if folder.parent.is_symlink() or folder.is_symlink() or (folder / "run.json").is_symlink():
        raise Trouble("The evidence folder changed. Refresh Records.")
    if read_json(folder / "run.json") != one or retention.due(one):
        raise Trouble("The evidence changed or expired. Refresh Records.")
    withheld = {shot["file"] for shot in one.get("withheld", [])}
    for index, shot in enumerate(one["photos"]):
        name = shot["file"]
        stem = re.escape(f"{shot['when']}-{shot['camera']}")
        if (
            name in withheld
            or shot["when"] not in runs.MOMENTS
            or shot["camera"] not in one["views"]
            or not runs.when(shot["at"])
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", shot["camera"])
            or not re.fullmatch(stem + r"(-[0-9]+)?\.jpg", name)
        ):
            continue
        path = folder / name
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > runs.MOST:
                continue
            with path.open("rb") as file:
                if not os.path.samestat(info, os.fstat(file.fileno())):
                    continue
                data = file.read(runs.MOST + 1)
        except OSError:
            continue
        if (
            len(data) <= runs.MOST
            and is_picture(data) == ".jpg"
            and hashlib.sha256(data).hexdigest() == shot.get("sha256")
        ):
            yield (
                data,
                dict(
                    path=f"photos/{one['run']}/{index:04}.jpg",
                    camera=shot["camera"],
                    when=shot["when"],
                    at=shot["at"],
                    sha256=shot["sha256"],
                ),
            )


def _media(archive, report, evidence, mode, shift):
    rights = report["rights"]
    if not rights.get("recordings") or mode == "training" and not rights["training"]:
        raise Trouble("The current agreement does not allow this export.")
    included, earliest = [], rights["until"]
    for item in report["attempts"]:
        if shift and item["shift"] != shift:
            continue
        if mode == "training" and item["outcome"] not in ("accepted", "failed"):
            continue
        if item["run"] not in evidence:
            continue
        folder, one = evidence[item["run"]]
        if (
            (one.get("production") or {}).get("agreement") != rights["id"]
            or retention.due(one)
            or one.get("v2_check")
            or one.get("v2_job")
            and type(one.get("v2_until")) is not int
        ):
            continue
        if mode == "training":
            # Validate the complete labeled set before copying even its first byte to the ZIP.
            # Stream it a second time to avoid retaining a shift of images in memory.
            verified = [photo for _, photo in _members(folder, one)]
            moments = {(p["when"], p["camera"]) for p in verified}
            if (
                one.get("unseen")
                or item["observationGap"]
                or one.get("office_helped") is True
                or one.get("withheld")
                or not one["views"]
                or len(verified) != len(one["photos"])
                or any((when, camera) not in moments for camera in one["views"] for when in ("before", "after"))
            ):
                continue
        shots = []
        for data, shot in _members(folder, one):
            archive.writestr(shot["path"], data, compress_type=zipfile.ZIP_STORED)
            shots.append(shot)
        if mode == "training" and shots != verified:
            raise Trouble("A photo changed during export. Refresh Records.")
        if shots:
            if type(one.get("v2_until")) is int:
                earliest = min(earliest, one["v2_until"])
            included.append(
                dict(
                    run=item["run"], outcome=item["outcome"], configuration=item["configuration"], photos=shots
                )
            )
    if not included:
        raise Trouble("No eligible, unchanged photos remain for this selection.")
    archive.writestr("photos.json", _json(included))
    if mode == "training":
        archive.writestr(
            "training.jsonl", "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in included)
        )
    return earliest


@contextmanager
def bundle(station, body):
    """Return a private, seekable ZIP for a single authenticated download, deleted on close."""
    if station is None or not isinstance(body, dict) or set(body) - {"scope", "mode", "shift"}:
        raise Trouble("Open Records and choose an export.")
    ledger.current(station, body)
    mode, shift = body.get("mode"), body.get("shift")
    if mode not in ("records", "recordings", "training"):
        raise Trouble("Choose an export type.")
    report, evidence = performance.collect(station)
    if (
        report["scope"] != body["scope"]
        or shift is not None
        and (not isinstance(shift, str) or shift not in {s["id"] for s in report["shifts"]})
    ):
        raise Trouble("The job or shift changed. Refresh Records.")
    with tempfile.SpooledTemporaryFile(max_size=4 * 1024 * 1024) as file:
        with zipfile.ZipFile(file, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            report["export"] = dict(
                mode=mode,
                photoShift=shift,
                money="USD",
                times="Unix milliseconds unless ISO 8601",
                retention="Photo expiry and permission dates are Unix seconds.",
            )

            def csv_for(rows, fields):
                if report["example"]:
                    return _csv([dict(row, example="FICTIONAL EXAMPLE") for row in rows], ("example", *fields))
                return _csv(rows, fields)

            archive.writestr("Summary.txt", _summary(report))
            archive.writestr("production.json", _json(report))
            # A partial shift can still be exported for corrections and training.
            # Reconciliation is required only for dedicated Office receipts.
            for receipt in usage.receipts(report, home=station.home) if mode == "records" else ():
                if (shift is None or shift == receipt["id"]) and re.fullmatch("[a-f0-9]{32}", receipt["id"]):
                    archive.writestr("office/" + receipt["id"] + ".json", _json(receipt))
            archive.writestr(
                "shifts.csv",
                csv_for(
                    report["shifts"],
                    (
                        "id",
                        "start",
                        "end",
                        "kind",
                        "source",
                        "configuration",
                        "scheduledHours",
                        "accepted",
                        "assisted",
                        "acceptedPerHour",
                        "failed",
                        "unresolved",
                        "interrupted",
                        "excluded",
                        "interventions",
                        "assistanceMinutes",
                        "downtimeMinutes",
                        "rework",
                        "calls",
                        "errors",
                        "inferenceMicroUsd",
                        "inferenceBasis",
                        "otherMicroUsd",
                        "otherBasis",
                        "costPerAcceptedUsd",
                        "costBasis",
                        "incident",
                        "maintenance",
                    ),
                ),
            )
            archive.writestr(
                "attempts.csv",
                csv_for(
                    report["attempts"],
                    (
                        "run",
                        "started",
                        "ended",
                        "shift",
                        "configuration",
                        "kind",
                        "timing",
                        "outcome",
                        "officeHelped",
                        "observationGap",
                        "photos",
                        "calls",
                        "errors",
                        "pendingCalls",
                        "meteredMicroUsd",
                        "meteredBasis",
                    ),
                ),
            )
            archive.writestr(
                "activity.csv",
                csv_for(
                    report["activity"], ("id", "start", "end", "type", "amount", "note", "void", "recorded")
                ),
            )
            archive.writestr(
                "inference.csv",
                csv_for(
                    report["usage"],
                    (
                        "id",
                        "started",
                        "durationMs",
                        "shift",
                        "run",
                        "configuration",
                        "provider",
                        "model",
                        "version",
                        "hardware",
                        "controller",
                        "status",
                        "microUsd",
                        "basis",
                    ),
                ),
            )
            if mode != "records":
                earliest = _media(archive, report, evidence, mode, shift)
        facts = ledger.current(station, body)
        if mode != "records":
            with ledger.database(station.home) as db:
                if operations.rights(db, facts) != report["rights"] or time.time() >= earliest:
                    raise Trouble("Export permission or retention changed. Refresh Records.")
        size = file.tell()
        file.seek(0)
        yield file, size
