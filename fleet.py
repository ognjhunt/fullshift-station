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
    events = json.loads(path.read_text(encoding="utf-8"))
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


def reports(station, job, since, hours, now, live=False):
    if job not in station.jobs():
        raise ValueError("Unknown job")
    first, last = [datetime.strptime(t, "%H:%M").time() for t in hours.split("-")]
    import camera_watch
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
    missing = 0
    for one in saved:
        if one["id"] not in counted or station.kind_of(one) != "work" or (one.get("job") or {}).get("id") != job:
            continue
        try:
            at = timestamp(station.happened(one)).astimezone()
        except ValueError:
            missing += 1
            continue
        day = at.date() - timedelta(days=int(at.time() < first))
        by_day.setdefault(day, []).append((at, one))
    if missing:
        print(f"{missing} attempts without usable times excluded for this job", file=sys.stderr)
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
            if start <= at < end and at <= now:
                result = station.outcome(one)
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
        status = json.loads(path.read_text(encoding="utf-8"))
        if 0 <= (now - timestamp(status["at"])).total_seconds() < 90:
            state = status["state"]
            if state not in ("running", "idle", "fault", "calibration"):
                raise ValueError("Invalid controller state")
    return state


def send(url, token, report, endpoint="/shifts"):
    target = urlsplit(url)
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
            raise ValueError(f"Fleet refused report (HTTP {status})")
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
            config = json.loads(path.read_text(encoding="utf-8"))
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
            share = input("Include camera incident times, camera types, fault categories, equipment status, "
                          "review steps and confirmed counts for Fleet and optional team email alerts? [y/N] ")
            token = pair(getpass.getpass("Fleet pairing code: "))
            config = dict(cameraAlerts=share.strip().lower() == "y", token=token, job=default, since=str(day), hours=f"{start:%H:%M}-{end:%H:%M}")
            with tempfile.NamedTemporaryFile(mode="w", dir=station.HOME, prefix=".fleet-", delete=False) as f:
                json.dump(config, f)
            os.replace(f.name, path)
        os.environ.update(FLEET_URL=HOSTED, FLEET_TOKEN=config["token"])
        print("Starting reports. Keep this open. Restart with ./fullshift sync.", flush=True)
        run(station, ["live", config["job"], config["since"], config["hours"]], camera_alerts=config.get("cameraAlerts", False))
    except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError, EOFError) as error:
        station.stop(str(error))


def run(station, words, camera_alerts=False):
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
    sent = {}
    hosted = args.mode == "live" and os.environ["FLEET_URL"] == HOSTED
    config = None
    while True:
        try:
            station.UNREADABLE.clear()
            # With robot exports, use exactly the desktop reader and Fleet upload.
            if hosted and (config or any((station.HOME / name).exists() for name in
                                         ("ai.csv", "attempts.csv", "runs", "controller.csv", ".camera-watch.sqlite", "camera-feed"))):
                import monitor
                if config is None:
                    config = dict(format="fullshift-setup-1", mode="site", root=station.HOME, job=args.job,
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
                monitor.upload(data, config, sent)
                time.sleep(60)
                continue
            if args.mode == "live":
                send(os.environ["FLEET_URL"], os.environ["FLEET_TOKEN"],
                     heartbeat(station, args.job, args.since, args.hours, station.now()), "/live")
            total = 0
            for report in reports(station, args.job, args.since, args.hours, station.now()):
                if args.mode == "preview":
                    print(json.dumps(report))
                else:
                    fingerprint = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).digest()
                    if sent.get(report["day"]) == fingerprint:
                        continue
                    send(os.environ["FLEET_URL"], os.environ["FLEET_TOKEN"], report)
                    sent[report["day"]] = fingerprint
                total += 1
            print(f"{total} completed shifts processed", file=sys.stderr, flush=True)
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, csv.Error) as error:
            if args.mode not in ("watch", "live"):
                station.stop(str(error))
            print(f"Fleet sync failed, will retry: {error}", file=sys.stderr, flush=True)
        if args.mode not in ("watch", "live"):
            break
        time.sleep(60 if args.mode == "live" else 300)
