"""Aggregate one job locally. Only the fixed report fields cross the network."""
import argparse
import csv
import getpass
import re
import tempfile
import hashlib
import http.client
import json
import os
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import common
import incidents

CAUSES = ("grip", "placement", "vision", "material", "equipment", "other", "unknown")
CHECKS = ("set up", "arm check", "rehearsal", "bad case")


def timestamp(value):
    if not isinstance(value, str) or len(value.strip()) <= 10:
        raise ValueError("Expected a timestamp with date and time")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def operations(path, start, end):
    """One complete export per shift. Merge overlapping stops before summing."""
    if not path.exists():
        return None
    events = common.parse(path.read_text(encoding="utf-8"))
    if not isinstance(events, list):
        raise ValueError("Expected a list of events")
    seen, stops = {}, []
    counts = {"fault": 0, "intervention": 0}
    for event in events:
        key = event["id"]
        if not isinstance(key, str) or not key or (key in seen and seen[key] != event):
            raise ValueError("Missing or conflicting event ID")
        if key in seen:
            continue
        seen[key] = event
        at = timestamp(event["at"])
        kind = event["kind"]
        if kind == "downtime":
            until = timestamp(event["until"])
            if until <= at:
                raise ValueError("Downtime must end after it begins")
            if at < end and until > start:
                stops.append((max(start, at), min(end, until)))
        elif kind in counts:
            counts[kind] += int(start <= at < end)
        else:
            raise ValueError("Unknown event kind")
    seconds, cursor = 0, start
    for left, right in sorted(stops):
        if right > cursor:
            seconds += (right - max(cursor, left)).total_seconds()
            cursor = right
    return dict(counts, seconds=int(seconds))


def held(stretches, ended, recorded=None, settled=False):
    """The trouble that holds a finished unit, or None. The watch asks incidents.is_held the same question (watch.units_since).

    `stretches` is incidents.held(root). `recorded` is the "recorded_utc" of the station's own answer: without a usable one
    nobody can say that it came after the trouble, and the unit stays held. `settled`: a person decided the unit, or the
    site's own receipt did. The watch keeps whole seconds, so this does too: a unit at the very edge of a stretch must never
    be held there and counted here.
    """
    try:
        answered = timestamp(recorded)
    except ValueError:
        answered = None
    return incidents.is_held(stretches, ended.replace(microsecond=0), answered, settled)


def by_person(one):
    """Did a person finish this unit, and has nobody yet said that it counts? Then it is not the robot's work. The site decides."""
    facts = one.get("facts")
    return isinstance(facts, dict) and facts.get("finished_by") == "person" and not one.get("decision") and one.get("verdict") == "delivered"


def reports(station, job, since, hours, now, live=False):
    if job not in station.jobs():
        raise ValueError("Unknown job")
    first, last = [datetime.strptime(t, "%H:%M").time() for t in hours.split("-")]
    import camera_watch
    import monitor
    watch = camera_watch.scan(station.HOME, job, now)
    saved, counted = station.everything()
    look = station.latest_station()
    checks = None
    if look and (look.get("job") or {}).get("id") == job:
        checks = {k: v == "done" for k, v in station.steps(look, camera=False).items()}
    if watch and checks and camera_watch.unavailable(watch):
        checks["set up"] = False
    if station.UNREADABLE:
        raise ValueError("Unreadable station records. Repair before reporting.")
    by_day = {}
    missing = outside = 0
    for one in saved:
        if one["id"] not in counted or station.kind_of(one) != "work" or (one.get("job") or {}).get("id") != job:
            continue
        try:
            at = timestamp(station.happened(one)).astimezone()
        except ValueError:
            missing += 1
            continue
        day = at.date() - timedelta(days=int(at.time() < first))
        start, end = monitor.bounds(day, hours)
        if at > now or not start <= at < end:
            outside += 1
            continue
        by_day.setdefault(day, []).append((at, one))
    if missing:
        print(f"{missing} attempts without usable times excluded for this job", file=sys.stderr)
    if outside:
        print(f"{outside} attempts that ended after the shift, or in the future, excluded for this job", file=sys.stderr)
    stretches, receipts = incidents.held(station.HOME), {}
    if (stretches or any(map(by_person, saved))) and (station.HOME / "orders.csv").is_file():
        receipts = {row["attempt"]: {"accepted": "delivered", "rejected": "not delivered"}.get(row["status"])
                    for row in monitor.rows(station.HOME / "orders.csv", "day order status attempt")}
    folder = station.HOME / "operations" / job
    days = set(by_day)
    for path in folder.glob(f"????-??-??-{first:%H%M}.json"):
        days.add(date.fromisoformat(path.name[:10]))
    if live:
        local = now.astimezone()
        days = {local.date() - timedelta(days=int(local.time() < first))}
    for day in sorted(days, reverse=True):
        if day < since:
            continue
        start = datetime.combine(day, first).astimezone(timezone.utc)
        end = datetime.combine(day + timedelta(days=int(last <= first)), last).astimezone(timezone.utc)
        if live != (start <= now < end) or start > now:
            continue
        if end <= start:
            raise ValueError("Invalid local shift times")
        if watch and camera_watch.blocks(watch, start, end):
            print(f"{day} held for camera review", file=sys.stderr)
            continue
        outcomes, causes = Counter(), Counter()
        for at, one in by_day.get(day, []):
            result = station.outcome(one)
            # A receipt that says something else settles nothing: that unit still waits for a person.
            settled = bool(one.get("decision")) or receipts.get(one.get("attempt")) == result
            if held(stretches, at, one.get("recorded_utc"), settled) or by_person(one) and not settled:
                result = "cannot tell"
            outcomes[result] += 1
            if result == "not delivered":
                facts = one.get("facts")
                category = facts.get("failure_category") if isinstance(facts, dict) else None
                causes[category if category in CAUSES else "unknown"] += 1
        path = folder / f"{day}-{first:%H%M}.json"
        ops = operations(path, start, min(now, end))
        if live or outcomes or ops is not None:
            yield {"day": str(day), "hours": hours, "minutes": int((end-start).total_seconds()/60),
                   "delivered": outcomes["delivered"], "failed": outcomes["not delivered"],
                   "pending": outcomes["cannot tell"], "causes": dict(causes), "operations": ops,
                   "checks": checks, "checked": look["recorded_utc"] if checks else None}


def heartbeat(station, job, since, hours, now):
    current = next(reports(station, job, since, hours, now, live=True), None)
    return {"current": current, "state": controller_state(station.HOME / "operations" / job / "status.json", now)}


def controller_state(path, now):
    # Only an explicit fresh controller reading can claim motion or a fault.
    state = "unknown"
    if path.exists():
        status = common.parse(path.read_text(encoding="utf-8"))
        if 0 <= (now - timestamp(status["at"])).total_seconds() < 90:
            state = status["state"]
            if state not in ("running", "idle", "fault", "calibration"):
                raise ValueError("Invalid controller state")
    return state


class Refused(ValueError):
    """The website answered, and did not take it. `status` says why."""

    def __init__(self, status):
        super().__init__(f"Fleet refused report (HTTP {status})")
        self.status = status


def send(url, token, report, endpoint="/shifts"):
    target = urlsplit(url)
    if not isinstance(token, str) or not re.fullmatch("[!-~]+", token):
        # http.client would put the whole token into its own complaint about it.
        raise ValueError("The saved connection is damaged. Get a new code from Fleet and connect again.")
    if not target.hostname or target.username is not None or target.path not in ("", "/", "/api/fleet") or target.query or target.fragment:
        raise ValueError("Use the fleet origin or Fullshift /api/fleet URL")
    connection = http.client.HTTPSConnection
    if target.scheme == "http" and target.hostname == "127.0.0.1":
        connection = http.client.HTTPConnection
    elif target.scheme != "https":
        raise ValueError("HTTPS required outside loopback")
    client = connection(target.hostname, target.port, timeout=15)
    try:
        client.request("POST", target.path.rstrip("/") + endpoint, json.dumps(report), {"Authorization": "Bearer " + token,
                                                             "Content-Type": "application/json"})
        status = client.getresponse().status
        if status == 401 and url == HOSTED:
            raise SystemExit("Station disconnected. Get a new code from Fleet and run ./fullshift connect.")
        if status != 204:
            raise Refused(status)
    finally:
        client.close()


HOSTED = "https://tryblueprint.io/api/fleet"


def pair(code, purpose="fleet"):
    code = code.replace("-", "").strip().upper()
    if not re.fullmatch("[A-F0-9]{16}", code):
        raise ValueError("Paste the 16-character code shown in Fleet.")
    target = urlsplit(HOSTED)
    client = http.client.HTTPSConnection(target.hostname, timeout=15)
    try:
        client.request("POST", target.path + ("/job-pair" if purpose == "job" else "/pair"), "{}", {"Authorization": "Bearer " + code,
                                                             "Content-Type": "application/json"})
        response = client.getresponse()
        if response.status != 200:
            raise ValueError(f"Pairing failed (HTTP {response.status}). Request a fresh code in Fleet.")
        token = json.loads(response.read(4096))["token"]
        if not re.fullmatch(r"[0-9a-f]{64}\.[A-Za-z0-9_-]{43}", token):
            raise ValueError("Invalid pairing response.")
        return token
    finally:
        client.close()


def connect(station, resume=False):
    """One station folder per live job. Keep the write-only credential outside exported records."""
    path = station.HOME / ".fleet.json"
    try:
        if resume:
            if not path.exists():
                raise ValueError("Run ./fullshift connect first.")
            config = common.parse(path.read_text(encoding="utf-8"))
        else:
            look = station.latest_station() or {}
            default = (look.get("job") or {}).get("id")
            if not default:
                print("Available jobs:", ", ".join(station.jobs()))
                default = input("Job name: ").strip()
            if default not in station.jobs():
                raise ValueError("Set up this job in Station before connecting.")
            print(f"Share {default} counts, checks, operations and any AI costs, usage and model names with your Fleet team starting this shift.")
            print("Photos, order IDs and raw logs stay out of reports.")
            hours = input("Local shift hours [00:00-00:00 for all day]: ").strip() or "00:00-00:00"
            start, end = [datetime.strptime(part, "%H:%M").time() for part in hours.split("-")]
            local = station.now().astimezone()
            day = local.date() - timedelta(days=int(end <= start and local.time() < end))
            if path.exists() and input("Replace this station's saved connection? [y/N] ").lower() != "y":
                return
            print("Station can also tell Fleet when something is wrong here, and send optional team email alerts:")
            print("- camera incident times, camera types, fault categories, equipment status, review steps and confirmed counts")
            print("- what kind of trouble is open, since when, whether somebody has it, and how many units wait because of it")
            print("- whether each camera is fine, how many of the last round's checks passed, and where each shift's time and help went")
            print("Never sent: pictures, names, phone numbers, order IDs, robot logs, and anything a person or an agent wrote.")
            share = input("Include trouble, camera state and check results? [y/N] ").strip().lower() == "y"
            token = pair(getpass.getpass("Fleet pairing code: "))
            config = dict(cameraAlerts=share, watch=share, token=token, job=default, since=str(day), hours=f"{start:%H:%M}-{end:%H:%M}")
            with tempfile.NamedTemporaryFile(mode="w", dir=station.HOME, prefix=".fleet-", delete=False) as f:
                json.dump(config, f)
            os.replace(f.name, path)
        os.environ.update(FLEET_URL=HOSTED, FLEET_TOKEN=config["token"])
        print("Starting reports. Keep this open. Restart with ./fullshift sync.", flush=True)
        run(station, ["live", config["job"], config["since"], config["hours"]], camera_alerts=config.get("cameraAlerts", False),
            trouble=config.get("watch") is True)
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError, EOFError) as error:
        station.stop(str(error))


def fingerprint(report):
    return hashlib.sha256(json.dumps(report, sort_keys=True).encode()).digest()


def run(station, words, camera_alerts=False, trouble=False):
    """Send reports until stopped. `camera_alerts` and `trouble` are what the person who paired said yes to."""
    parser = argparse.ArgumentParser(prog="fullshift fleet")
    parser.add_argument("mode", choices=("preview", "send", "watch", "live"))
    parser.add_argument("job")
    parser.add_argument("since", type=date.fromisoformat)
    parser.add_argument("hours", help="local shift, e.g. 08:00-16:00")
    args = parser.parse_args(words)
    try:
        args.hours = "-".join(datetime.strptime(t, "%H:%M").strftime("%H:%M") for t in args.hours.split("-"))
        if args.hours.count("-") != 1:
            raise ValueError
    except ValueError:
        parser.error("Use local hours like 08:00-16:00")
    if args.job not in station.jobs():
        parser.error("Unknown job")
    if args.mode != "preview" and not all(os.getenv(k) for k in ("FLEET_URL", "FLEET_TOKEN")):
        parser.error("Set FLEET_URL and FLEET_TOKEN in the reporting process")
    import monitor
    import share
    sent, outside, pairing = {}, [], {"watch": trouble}
    hosted = args.mode == "live" and os.environ["FLEET_URL"] == HOSTED
    config = None

    def with_watch(report, now):
        """The same report, with what the watch knows of that shift when it may be told."""
        if not report or not share.wanted(pairing, now):
            return report
        try:
            found = share.facts(station.HOME, *monitor.bounds(date.fromisoformat(report["day"]), report["hours"]), now)
        except (OSError, ValueError, KeyError, TypeError):   # a damaged sheet costs its own numbers and nothing else
            print(f"What the watch knows of {report['day']} could not be read", file=sys.stderr, flush=True)
            found = None
        return dict(report, watch=found) if found else report

    while True:
        refused = None
        try:
            station.UNREADABLE.clear()
            # With robot exports, use exactly the desktop reader and Fleet upload.
            if hosted and (config or any((station.HOME / name).exists() for name in
                                         ("ai.csv", "attempts.csv", "runs", "controller.csv", ".camera-watch.sqlite", "camera-feed"))):
                if config is None:
                    config = dict(format="fullshift-setup-1", mode="site", root=station.HOME, job=args.job, watch=trouble,
                                  hours=args.hours, since=str(args.since), token=os.environ["FLEET_TOKEN"])
                    sent.clear()
                now = station.now()
                if camera_alerts:
                    config["cameraAlerts"] = True
                    watch = monitor.camera_watch.scan(station.HOME, args.job, now)
                    try:
                        data, _ = monitor.collect(config, now)
                    except Exception:
                        monitor.upload_camera(config, config, watch)
                        raise
                    try:
                        monitor.upload_camera(config, config, watch, data.get("_camera_count"))
                    except (ValueError, OSError, http.client.HTTPException) as error:
                        print(f"Camera update failed, will retry: {error}", file=sys.stderr, flush=True)
                else:
                    data, _ = monitor.collect(config, now)
                config["sources"] = sorted(set(config.get("sources", [])) | set(data["sources"]))
                if data.get("_outside", []) != outside:
                    outside = data.get("_outside", [])
                    print("\n".join(outside) or "Every unit is in a shift again.", file=sys.stderr, flush=True)
                monitor.upload(data, config, sent)
                time.sleep(60)
                continue
            if args.mode == "live":
                try:
                    now = station.now()
                    beat = heartbeat(station, args.job, args.since, args.hours, now)
                    share.send_report(os.environ["FLEET_URL"], os.environ["FLEET_TOKEN"],
                                      dict(beat, current=with_watch(beat["current"], now)), "/live", pairing, now)
                except (KeyError, TypeError, ValueError) as problem:     # this one moment never holds back finished shifts
                    refused = problem
            total, now = 0, station.now()
            for report in reports(station, args.job, args.since, args.hours, now):
                if args.mode == "preview":
                    print(json.dumps(report))
                else:
                    report = with_watch(report, now)
                    if sent.get(report["day"]) == fingerprint(report):
                        continue
                    report = share.send_report(os.environ["FLEET_URL"], os.environ["FLEET_TOKEN"], report, "/shifts", pairing, now)
                    sent[report["day"]] = fingerprint(report)
                total += 1
            print(f"{total} completed shifts processed", file=sys.stderr, flush=True)
            if refused:
                raise refused
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, csv.Error) as error:
            if args.mode not in ("watch", "live"):
                station.stop(str(error))
            print(f"Fleet sync failed, will retry: {error}", file=sys.stderr, flush=True)
        if args.mode not in ("watch", "live"):
            break
        time.sleep(60 if args.mode == "live" else 300)
