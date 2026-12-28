"""Read-only shift monitor. Join finished runs, local checks and independent site receipts by ID."""
import csv
import hashlib
import io
import json
import os
import re
import stat
import time
from collections import Counter, defaultdict, namedtuple
from datetime import date, datetime, time as time_of_day, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import common
import fleet
import camera_watch
import incidents
import share
from controller import Controller


def write(path, data):
    """Replace whole files, including credentials, without leaving a partial export.

    What begins with _ (snapshot) is for this program alone: V2 refuses a shift.json with keys it does not know."""
    data = {key: value for key, value in data.items() if not key.startswith("_")}
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    common.replace_text(path, json.dumps(data, ensure_ascii=False))


def read(path):
    return common.parse(path.read_text(encoding="utf-8-sig"))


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
    # Compare the local wall clock, including both readings of a repeated hour.
    day = local.date()
    return day - timedelta(days=1) if local.time() < time_of_day.fromisoformat(hours[:5]) else day


def rows(path, fields, optional="", *, raw=None):
    source = (path.open(encoding="utf-8-sig", newline="") if raw is None else
              io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8-sig", newline=""))
    with source as stream:
        reader = csv.reader(stream, strict=True)
        names = next(reader, [])
        if not set(fields.split()) <= set(names) <= set((fields + " " + optional).split()) or len(names) != len(set(names)):
            raise ValueError(f"{path.name} needs columns {fields.replace(' ', ', ')}"
                             + (f" and may have {optional.replace(' ', ', ')}." if optional else "."))
        for row in reader:
            if not row:
                continue
            if len(row) != len(names):
                raise ValueError(f"Check line {reader.line_num} of {path.name}.")
            yield dict(zip(names, row))


def identifier(key):
    if not isinstance(key, str) or not key.isprintable() or not key.strip() or key != key.strip() or len(key) > 200:
        raise ValueError("Use a unique nonempty ID without surrounding spaces.")
    return key


def unique(table, key, value):
    if table.setdefault(identifier(key), value) != value:
        raise ValueError(f"Conflicting records for {key}. Correct the source export.")


class SiteList(dict):
    """The site's own list, read once and the same way for everybody who counts: {attempt: "accepted", "rejected" or "unclear"}.

    A line that Station cannot read settles nothing and silences nothing: what it names is "unclear" and waits for a person, and how
    many orders its shift had is not known. `whole` is False when the file itself cannot be read. Then every unit is unclear."""

    def __init__(self):
        super().__init__()
        self.orders, self.open, self.days, self.odd, self.whole = {}, set(), set(), [], True

    def snapshot(self):
        other = SiteList()
        other.update(self)
        other.orders, other.open, other.days = self.orders.copy(), self.open.copy(), self.days.copy()
        other.whole, other.odd = self.whole, self.odd.copy()
        return other


def _csv_input(path, recent, parse):
    """Check the exact bytes each time. Keep one parsed, bounded projection
    per input in this open view, never raw CSV or a reconciled decision."""
    prior = recent.pop(path.name, None) if recent is not None else None
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path.name} must be a CSV file.")
    if recent is None or info.st_size > 2 * 1024 * 1024:
        return parse(path, None)
    with path.open("rb") as source:
        raw = source.read(info.st_size + 1)
    if len(raw) != info.st_size:
        return parse(path, None)
    identity = (path, hashlib.sha256(raw).digest(), os.environ.get("TZ"), time.tzname,
                time.timezone, datetime.now().astimezone().tzinfo)
    if prior and prior[0] == identity:
        result = prior[1]
    else:
        result = parse(path, raw)
    if len(result) <= 10000 and not (isinstance(result, SiteList) and (result.odd or len(result.orders) > 10000)):
        recent[path.name] = identity, result
        return result.snapshot() if isinstance(result, SiteList) else result.copy()
    return result


def _attempts(path, raw):
    runs = {}
    for row in rows(path, "attempt order ended", "started setup", raw=raw):
        unique(runs, row["attempt"], (identifier(row["order"]), fleet.timestamp(row["ended"])))
    return runs


def site_list(root):
    return read_site_list(common.export_file(root, "orders.csv"))


def read_site_list(path, recent=None):
    if path is None:
        if recent is not None:
            recent.pop("orders.csv", None)
        return SiteList()
    try:
        return _csv_input(path, recent, _orders)
    except (OSError, ValueError, csv.Error) as problem:
        out = SiteList()
        out.whole, out.days, out.odd = False, {None}, [common.words(problem)]
        return out


def _orders(path, raw):
    out, given, accepted, conflicts = SiteList(), {}, {}, set()

    def odd(day, line, what):
        out.days.add(day)                                    # None: it may belong to any shift
        out.odd.append(f"line {line} {what}")
    for line, row in enumerate(rows(path, "day order status attempt", raw=raw), 2):
        order, status, key = row["order"].strip(), row["status"].strip().lower(), row["attempt"].strip()
        try:
            day = date.fromisoformat(row["day"].strip())
        except ValueError:
            day = None
            odd(day, line, "has a day that is not written like 2026-12-24")
        if status not in ("assigned", "accepted", "rejected"):
            odd(day, line, "has a status that is not assigned, accepted or rejected")
            if key:
                out[key] = "unclear"
            status = "assigned"
        elif status != "assigned" and not key:
            odd(day, line, "does not say which attempt was " + status)
            out.open.add(order)
            status = "assigned"
        elif status != "assigned" and out.setdefault(key, status) != status:
            odd(day, line, "says something else about the same attempt than a line before it")
            out[key] = "unclear"
        if given.setdefault(order, (day, status, key)) != (day, status, key):
            odd(day, line, "has an order that is on another line too")
        if status == "accepted" and accepted.setdefault(order, key) != key:
            conflicts.update((accepted[order], key))
        given[order] = day, status, key
    # One order earns one receipt. Include *every* accepted attempt in a conflict.
    out.update(dict.fromkeys(conflicts, "unclear"))
    for order, (day, status, key) in given.items():
        settled = status != "assigned" and out[key] == status
        out.orders[order] = day, status if settled else "assigned", key if settled else ""
    return out


AI_FIELDS = "provider model calls cloud_calls errors elapsed_ms cost_usd human_s offline_s"


def ai_record(row):
    """Whitelist aggregate fields only. Never copy raw provider responses into a report."""
    if not isinstance(row, dict) or set(row) != set(AI_FIELDS.split()):
        raise ValueError("Check AI fields.")
    if not row["provider"]:
        raise ValueError("Missing AI provider.")
    out = dict(provider=public_label(row["provider"]) or "Not named", model=public_label(row["model"]))
    for key in ("calls", "cloud_calls", "errors", "elapsed_ms", "human_s", "offline_s"):
        value = row[key]
        if key in ("human_s", "offline_s") and value in (None, ""):
            out[key] = None
        elif re.fullmatch(r"[0-9]{1,9}", str(value)):
            out[key] = int(value)
        else:
            raise ValueError("Invalid AI count or duration.")
    cost = row["cost_usd"]
    if isinstance(cost, float):
        cost = format(Decimal(str(cost)), "f")
    if cost in (None, ""):
        out["micros"] = None
    elif re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6})?", str(cost)):
        out["micros"] = int(Decimal(str(cost)) * 1_000_000)
    else:
        raise ValueError("Invalid AI cost.")
    if (max(out["cloud_calls"], out["errors"]) > out["calls"]
            or (not out["calls"] and out["elapsed_ms"])):
        raise ValueError("Invalid AI totals.")
    return out


def public_label(text):
    """The name of a model or of who runs it, or "" for what may be a key, a phone number or an account. The numbers beside it still count."""
    if (not isinstance(text, str) or not re.fullmatch(r"[\w .+()/-]{0,64}", text) or text != text.strip() or text.startswith(("+", "("))
            or text.lower().startswith(("sk-", "bearer ")) or len(re.sub(r"\D", "", re.sub(r"20\d\d-?[01]\d-?[0-3]\d", "", text))) > 8):
        return ""
    return text


def ai_totals(usage, runs, accepted, seconds):
    """Each attempt costs money once. Count accepted orders once, including their retries."""
    entries = [usage[key] for key in runs if key in usage]
    if not entries:
        return None
    labels = {(e["provider"], e["model"]) for e in entries if e["calls"]}
    provider, model = (next(iter(labels)) if len(labels) == 1 else
                       ("Mixed" if labels else "No calls", ""))
    totals = dict(provider=provider, model=model, tracked=len(entries),
                  cloud_attempts=sum(e["cloud_calls"] > 0 for e in entries))
    for key in ("calls", "cloud_calls", "errors", "elapsed_ms", "micros", "human_s", "offline_s"):
        values = [e[key] for e in entries]
        totals[key] = None if None in values else sum(values)
        if (totals[key] or 0) > (seconds if key in ("human_s", "offline_s") else 2**53 - 1):
            raise ValueError("Invalid shift usage.")
    totals["unassisted"] = None
    if totals["tracked"] == len(runs) and totals["human_s"] is not None:
        helped = {order for key, order in runs.items() if usage[key]["human_s"]}
        totals["unassisted"] = len(accepted - helped)
    return totals


def ai_lines(report):
    times = report.get("controller_time")
    duration_line = []
    if times:
        duration_line = [f"Human help {times['human_s']}s · Connection downtime "
                         + ("—" if times["offline_s"] is None else f"{times['offline_s']}s")]
    if report.get("ai_error"):
        return duration_line + ["AI usage unavailable · Check ai.csv or the AI fields in run.json."]
    ai = report.get("ai")
    if not ai:
        return duration_line
    n = report["delivered"] + report["failed"] + report["pending"]
    name = (ai["provider"] + " " + ai["model"]).strip()
    if ai["tracked"] != n:
        return duration_line + [f"Robot AI · {name} · Only {ai['tracked']} of {n} attempts logged. Shift metrics incomplete."]
    calls, cloud = ai["calls"], ai["cloud_calls"]
    mode = "Local" if not cloud else "Cloud" if cloud == calls else "Local + cloud"
    accepted = (report["coverage"] or {}).get("accepted")
    cost, auto = ai["micros"], ai["unassisted"]
    def money(micros):
        return "<$0.000001" if 0 < micros < 1 else f"${micros / 1_000_000:.6f}".rstrip("0").rstrip(".")
    def seconds(key):
        value = times[key] if times and times[key] is not None else ai[key]
        return "—" if value is None else f"{value}s"
    total = money(cost) if cost is not None else "—"
    unit = money(cost / accepted) if accepted and cost is not None else "—"
    share = f"{100 * auto / accepted:.1f}%" if accepted and auto is not None else "—"
    lines = ["Robot AI · " + name + (" · " + mode if calls else ""),
             f"{total} spent · {unit} per accepted order · {share} unassisted",
             f"Cloud used on {ai['cloud_attempts']}/{n} attempts · Human help {seconds('human_s')} · "
             f"Connection downtime {seconds('offline_s')}"]
    if calls:
        lines.append(f"{calls} calls · {ai['errors']} errors · {ai['elapsed_ms'] / calls:.1f} ms avg")
    return lines


def _version(info):
    # Windows ctime may be the creation date. A coarse timestamp is also
    # insufficient to detect an in-place correction with preserved mtime.
    if info.st_ino and info.st_ctime_ns % 1_000_000 and info.st_size <= 32768:
        return info.st_dev, info.st_ino, info.st_size, info.st_ctime_ns, info.st_mtime_ns


def exported_runs(folder, saved=None):
    """Open the named export. A long-lived monitor can reuse a verified small projection."""
    fresh = {}
    track = saved is not None and os.name == "posix"
    settled = time.time_ns() - 1_000_000_000
    with os.scandir(folder) as entries:
        for entry in entries:
            if not entry.is_dir():
                continue
            path = os.path.join(entry.path, "run.json")
            try:
                if track and len(fresh) < 10000 and path in saved and saved[path][0] == _version(os.stat(path)):
                    fresh[path] = saved[path]
                    yield entry.name, fresh[path][1]
                    continue
                with open(path, encoding="utf-8-sig") as stream:
                    info = os.fstat(stream.fileno()) if track and len(fresh) < 10000 else None
                    run = common.parse(stream.read())
            except FileNotFoundError:
                if os.path.lexists(path):
                    raise
                continue  # A work folder can exist before it has an export.
            if info and info.st_ctime_ns < settled and isinstance(run, dict) and "ai" not in run:
                version = _version(info)
                if version and run.get("state") in ("finished", "stopped"):
                    # Keep no images, notes, credentials or raw provider output.
                    fields = {k: run[k] for k in ("kind", "state", "run", "order", "ended") if k in run}
                    if all(isinstance(v, str) and len(v) <= 200 for v in fields.values()):
                        fresh[path] = version, fields
            yield entry.name, run
    if saved is not None:
        saved.clear()
        saved.update(fresh)


Check = namedtuple("Check", "result cause why at answered decided")
Joined = namedtuple("Joined", "key versions runs checks flags checked left")


def inputs(root, job, *, exports=None, briefs=None, recent=None):
    """The selected folder must be dedicated to one cell and job. No imports from that folder."""
    prior = recent.pop("last", None) if recent is not None else None
    versions = None
    orders = common.export_file(root, "orders.csv")
    runs, checks, said, left = {}, {}, read_site_list(orders, recent), []
    sources, usage = [], {}
    attempts = common.export_file(root, "attempts.csv")
    if attempts is not None:
        sources.append("attempts.csv")
        runs = _csv_input(attempts, recent, _attempts)
    elif recent is not None:
        recent.pop("attempts.csv", None)
    if (root / "runs").is_dir():
        sources.append("runs")
        for name, run in exported_runs(root / "runs", exports):
            if run.get("kind", "work") in ("rehearsal", "test") or run["state"] == "running":
                continue
            if run.get("kind", "work") != "work" or run["state"] not in ("finished", "stopped"):
                raise ValueError(f"Unknown run type in {name}.")
            key = identifier(run["run"])
            unique(runs, key, (identifier(run.get("order", key)), fleet.timestamp(run["ended"])))
            if "ai" in run and usage is not None:
                try:
                    unique(usage, key, ai_record(run["ai"]))
                except ValueError:
                    usage = None
    if orders is not None:
        sources.append("orders.csv")
    flags = checked = None
    if (root / "records").is_dir():
        sources.append("records")
        # Run only our bundled reader, never code in the selected data folder.
        station = common.reader(root)
        # Only reuse the read-only join for a records-only folder in this view.
        # Site receipts, other exports, holds, shift boundaries and camera checks
        # are always read again. Keep neither original answers nor review notes.
        if (recent is not None and sources == ["records"] and not station.SHARED and not (root / "ai.csv").is_file()
                and not said and not said.orders and not said.odd and said.whole):
            view_key = (root, job, os.environ.get("TZ"), time.tzname, time.timezone, datetime.now().astimezone().tzinfo)
            if prior and prior.key == view_key and station.same_records(prior.versions):
                recent["last"] = prior
                return (prior.runs.copy(), said, prior.checks.copy(), prior.flags and prior.flags.copy(),
                        prior.checked, sources, usage, prior.left.copy())
            versions = {}
        saved, counted = station.everything(with_days=False, briefs=briefs, versions=versions)
        looks = station.all_stations(versions)
        look = station.latest_station(looks)
        if look and (look.get("job") or {}).get("id") == job and common.dated(look["recorded_utc"]):
            flags = {k: v == "done" for k, v in station.steps(look, camera=False, found=(saved, counted), looks=looks).items()}
            checked = common.dated(look["recorded_utc"]).isoformat(timespec="milliseconds")      # nothing but a time ever goes out as one
        if station.damaged():
            raise ValueError(station.left_out())
        named = {attempt for attempt, word in said.items() if word != "unclear"}
        left += station.gone(saved, counted, job)
        mine = [one for one in saved if one["id"] in counted and (one.get("job") or {}).get("id") == job]
        worked = {one["attempt"] for one in mine if station.kind_of(one) == "work"} | named
        for one in mine:                                     # the robot's own list holds rehearsals too, and does not call them so
            if one["attempt"] not in worked and one["attempt"] in runs:
                left.append(runs.pop(one["attempt"])[1])
        for item in mine:
            if station.kind_of(item) != "work":
                continue
            key = identifier(item["attempt"])
            try:
                at = fleet.timestamp(station.happened(item))
            except ValueError:                               # "unknown" is an answer the recorder may give
                at = None
            order = (item.get("facts") or {}).get("order")
            if key not in runs:
                runs[key] = (identifier(order or key), at)
            elif order and order != runs[key][0]:
                raise ValueError(f"Order mismatch for {key}.")
            category = (item.get("facts") or {}).get("failure_category")
            # Never the robot's work unless a person or the site says so. Where the site's list names it, that is compared like any other.
            helped = fleet.by_person(item) and key not in named
            checks[key] = Check(result="cannot tell" if helped else station.outcome(item),
                                cause=category if category in fleet.CAUSES else "unknown",
                                why="A person finished it. The site decides whether it counts" if helped else "Check the attempt",
                                at=at, answered=common.dated(station.rests_on(item)), decided=bool(item.get("decision")))
    if not any(x in sources for x in ("attempts.csv", "runs", "records")):
        raise ValueError("Choose the folder containing runs, attempts.csv or Station records.")
    if (root / "ai.csv").is_file() and usage is not None:
        sources.append("ai.csv")
        try:
            for row in rows(root / "ai.csv", "attempt " + AI_FIELDS):
                key = row.pop("attempt")
                if key in runs:
                    unique(usage, key, ai_record(row))
        except (OSError, ValueError, csv.Error):
            usage = None
    for order, (_, _, key) in said.orders.items():           # nobody here wrote down which order it was, and the site did
        if key in runs and runs[key][0] == key:
            runs[key] = order, runs[key][1]
    if versions is not None and len(versions) <= 10000 and None not in versions.values() and sources == ["records"]:
        recent["last"] = Joined(view_key, versions, runs.copy(), checks.copy(), flags and flags.copy(), checked, left.copy())
    return runs, said, checks, flags, checked, sources, usage, left


NOTHING = MappingProxyType({})       # what the site's list says where there is no such list


def unsettled(why):
    """In the place of a check: nobody knows yet how this unit came out, and `why` tells a person what it waits for."""
    return SimpleNamespace(result="cannot tell", cause="unknown", why=why, at=None, decided=False)


def reconcile(runs, orders, checks, covered, said=NOTHING):
    """Count attempts separately from orders. A retry can never earn two site receipts.

    `said` is what the site's whole list says of each attempt (site_list). Its word on a unit stands also where the day or the order
    number in the list does not fit, as it does in the count. Only the orders are then not settled."""
    causes, counts = Counter(), Counter()
    coverage = dict(assigned=len(orders), accepted=0, rejected=0, missing=0, unresolved=0, unexpected=0)
    issues, accepted = [], set()
    attempted = set(runs.values())
    for key, order in runs.items():
        check = checks.get(key) or unsettled("Check the attempt")
        result = check.result
        if result not in ("delivered", "not delivered", "cannot tell"):
            raise ValueError("Unknown Station verdict.")
        status, matched = orders.get(order, ("assigned", ""))
        word = status if key == matched else incidents.site_word(said, key, order)
        receipt = incidents.SITE_SAYS.get(word)
        if word == "unclear" and not check.decided:
            check, result = unsettled(incidents.UNCLEAR), "cannot tell"
        elif receipt and result not in ("cannot tell", receipt):
            issues.append(f"{order} / {key} · Site and Station disagree")
            result = "cannot tell"
        elif receipt:
            result = receipt
            if key == matched:
                coverage[status] += 1
                if status == "accepted":
                    accepted.add(order)
            else:
                issues.append(f"{order} / {key} · The site's list has it under another day or another order")
        if result == "cannot tell":
            issues.append(f"{order} / {key} · {check.why}")
        if result == "not delivered":
            causes[check.cause] += 1
        counts[result] += 1
    if covered:
        for order, (status, key) in orders.items():
            if order not in attempted:
                coverage["missing"] += 1
                issues.append(f"{order} · No attempt recorded in this shift")
            elif not key or runs.get(key) != order:
                issues.append(f"{order} · Check the site receipt")
        extra = attempted - orders.keys()
        coverage["unexpected"] = len(extra)
        issues.extend(f"{order} · Not on the site list" for order in sorted(extra))
        coverage["unresolved"] = len(orders) - sum(coverage[k] for k in ("missing", "accepted", "rejected"))
    return dict(delivered=counts["delivered"], failed=counts["not delivered"], pending=counts["cannot tell"],
                causes=dict(causes), coverage=coverage if covered else None), issues, accepted if covered else set()


def place(runs, hours, now):
    """Which shift each unit belongs to: {day: {attempt: order}}, and the units that belong to none: {day: [line]}.

    Those are never dropped and never put into a shift they were not made in. Each keeps a line in the review of the shift it
    came after. One of them says nothing about any other unit, so it does not stop the count.
    """
    inside, outside, today, days = defaultdict(dict), defaultdict(list), shift_day(now, hours), {}
    for key, (order, at) in runs.items():
        name = f"{order} / {key}"
        if at is None:
            outside[today].append(f"{name} · Nobody wrote down when it ended, so it is counted in no shift")
            continue
        day = shift_day(at, hours)
        start, end = days.get(day) or days.setdefault(day, bounds(day, hours))
        said = "" if start <= at < end and at <= now else f"{at.astimezone():%d %b}, {common.clock(at)}"
        if at > now:
            outside[today].append(f"{name} · Dated in the future ({said}), so it is not counted yet. Check the clock that wrote it")
        elif not start <= at < end:
            outside[day].append(f"{name} · Ended after the shift ({said}), so it is not counted in it")
        else:
            inside[day][key] = order
    return inside, outside


def holds(root, runs, said, checks):
    """The units that count for nothing yet because something was wrong when they were made: {attempt: what was wrong}.

    The same units the watch holds (watch.units_since): by when the station's own answer says a unit ended, and not when a
    person decided it, the site's receipt names it, or it was answered again after the trouble was over.
    """
    stretches = incidents.held(root)
    titles = {one["id"]: one["title"] for _, _, one in stretches}
    receipts = {key for key, word in said.items() if word in incidents.SITE_SAYS}
    out = {}
    for key, (_, at) in runs.items() if stretches else ():
        check = checks.get(key) or unsettled("")
        # An answer that does not say when its unit ended cannot say either that it came after the trouble. A unit with a
        # receipt keeps its own answer: if the two disagree a person has to see that, and not only that it was held.
        ended, answered = (check.at, check.answered) if check.at else (at, None)
        name = ended and incidents.is_held(stretches, ended, answered, key in receipts or check.decided)
        if name:
            out[key] = titles[name]
    return out


def snapshot(root, config, now, *, exports=None, briefs=None, recent=None):
    """The current shift, the finished ones, and what a person has to look at in each.

    Keys that begin with _ stay in this program: "_camera_count", "_watch" with what the watch knows of each shift, and
    "_outside" with the units that are in no shift.
    """
    settings = setup(config)
    hours, job = settings["hours"], settings["job"]
    watch = camera_watch.scan(root, job, now)
    runs, said, checks, flags, checked, sources, usage, left = inputs(root, job, exports=exports, briefs=briefs, recent=recent)
    if watch:
        sources.append("camera watch")
        if flags and camera_watch.unavailable(watch):
            flags["set up"] = False
    if "ai.csv" in config.get("sources", []) and "ai.csv" not in sources:
        usage = None
    held = holds(root, runs, said, checks)
    per_day, outside = place(runs, hours, now)
    for key, title in held.items():
        checks[key] = unsettled(f"Held: {title}. It counts once a person decides it or the site's receipt does")
    site = defaultdict(dict)
    today = shift_day(now, hours)
    ops = root / "operations" / job
    controller = None
    if (root / "controller.csv").is_file():
        controller = Controller(root / "controller.csv", now)
        sources.append("controller.csv")
    if said.odd:
        outside[today] += [f"The site's list (orders.csv): {line}" for line in said.odd]
    # A shift that lost its last unit, to a rehearsal or to another day, is told once more, or the website would keep the old count.
    emptied = {shift_day(at, hours) for at in left if at and at <= now and bounds(shift_day(at, hours), hours)[1] > at}
    days = {today} | emptied
    for order, (day, status, key) in said.orders.items():
        if day:
            site[day][order] = (status, key)
    days.update(per_day)
    days.update(site)
    days.update(date.fromisoformat(p.name[:10]) for p in ops.glob(f"????-??-??-{hours[:5].replace(':','')}.json"))
    current, history, review, extra, kept = None, [], {}, {}, {}
    for day in sorted(days, reverse=True):
        start, end = bounds(day, hours)
        for key in per_day[day]:
            if key in checks and checks[key].at and not start <= checks[key].at < end:
                checks[key] = unsettled("Its check is from another shift. Check the attempt")
        path = ops / f"{day}-{hours[:5].replace(':', '')}.json"
        if start > now or (end <= now and not (per_day[day] or site[day] or day in emptied or path.exists())):
            continue
        # No manifest rows for this shift means unknown coverage, never zero assigned.
        result, issues, accepted = reconcile(per_day[day], site[day], checks, bool(site[day]) and not said.days & {day, None}, said)
        review[str(day)] = issues
        seen = controller.totals(start, min(now, end)) if controller and not path.exists() else None
        if seen and not seen["whole"]:
            issues.append(partly(seen))
        report = dict(day=str(day), hours=hours, minutes=int((end-start).total_seconds()/60),
                      # The website takes whole totals only, so a part of one is shown here and never sent as if it were all.
                      operations=({key: seen[key] for key in ("seconds", "fault", "intervention")} if seen and seen["whole"] else
                                  None if controller and not path.exists() else fleet.operations(path, start, min(now, end))),
                      checks=flags if now < end else None, checked=checked if now < end else None, **result)
        if watch and camera_watch.blocks(watch, start, end):
            report["camera_review"] = True
            i = watch["incident"]
            if i and start.timestamp() <= i["opened"] < end.timestamp() and result["coverage"]:
                cutoff = watch["holds"][-1]["start"]
                count = sum(1 for key, order in per_day[day].items()
                            if order in accepted and site[day].get(order) == ("accepted", key)
                            and runs[key][1].timestamp() <= cutoff)
                extra["_camera_count"] = (i["id"], count)
            issues.insert(0, "Camera incident · Shift held locally pending order review")
        # Keep the hosted operations contract unchanged. Never add overlapping timers.
        if seen and seen["whole"]:
            report["controller_time"] = {key: seen[key] for key in ("human_s", "offline_s")}
        try:
            found = share.facts(root, start, end, now)
        except (OSError, ValueError, KeyError, TypeError):   # a damaged sheet costs its own numbers and nothing else
            found = None
            issues.append("What the watch knows of this shift could not be read")
        if found:
            kept[str(day)] = found
        if usage is None:
            report["ai_error"] = True
        elif usage:
            try:
                report["ai"] = ai_totals(usage, per_day[day], accepted, report["minutes"] * 60)
            except ValueError:
                report["ai_error"] = True
        if now < end:
            current = report
        else:
            history.append(report)
    shown = [report["day"] for report in ([current] if current else []) + history]
    for day, lines in outside.items():                       # a shift with nothing else in it has no page of its own
        review.setdefault(str(day) if str(day) in review else shown[0] if shown else str(day), []).extend(lines)
    if outside:
        extra["_outside"] = [line for lines in outside.values() for line in lines]
    if kept:
        extra["_watch"] = kept
    if said.odd:
        extra["_list"] = "whole" if said.whole else "unreadable"
    state = controller.state if controller else fleet.controller_state(ops / "status.json", now)
    return dict(format="fullshift-report-1", mode=settings["mode"], job=job, hours=hours,
                captured=int(now.timestamp()), state=state, current=current, history=history,
                sources=sources, **extra), review


def partly(seen):
    """What a controller with gaps does show, for this computer only."""
    why = (f"No reading for {common.spoken(seen['unknown_s'])}" if seen["unknown_s"] else
           "Something was already going on at the first reading")
    return (f"Controller · {why}, so this shift has no totals. Seen in the rest: faults {seen['fault']}, "
            f"down {common.spoken(seen['seconds'])}, assists {seen['intervention']}, help {common.spoken(seen['human_s'])}")


def collect(config, now, *, exports=None, briefs=None, recent=None):
    data, issues = snapshot(Path(config["root"]), config, now, exports=exports, briefs=briefs, recent=recent)
    missing = set(config.get("sources", [])) - set(data["sources"]) - {"ai.csv"}
    if missing:
        raise ValueError("Restore the missing export: " + ", ".join(sorted(missing)))
    return data, issues


def public(report):
    """Shared job facts. Never include Fleet-only metrics in a job submission."""
    if report is None:
        return None
    return {k: report[k] for k in "day hours minutes delivered failed pending causes operations checks checked coverage".split()}


def fleet_report(report, watch=None):
    """Only per-shift totals and display labels go to authorized station members. `watch` is share.facts(), when it may be told."""
    if report is None:
        return None
    data = public(report)
    if watch:
        data["watch"] = watch
    if report.get("controller_time"):
        data["controller_time"] = {k: report["controller_time"][k] for k in ("human_s", "offline_s")}
    if report.get("ai_error"):
        data["ai_error"] = True
    elif report.get("ai"):
        fields = ("provider model tracked calls errors cloud_calls cloud_attempts elapsed_ms "
                  "micros human_s offline_s unassisted")
        data["ai"] = {k: report["ai"][k] for k in fields.split()}
    return data


def upload_camera(config, pairing, watch, confirmed=None):
    """Independent of the shift upload so bad order exports cannot silence a fault."""
    if not watch or not pairing or not pairing.get("cameraAlerts"):
        return
    if any(config[k] != pairing[k] for k in ("job", "hours", "mode")):
        raise ValueError("Pair this setup again before sharing.")
    since = bounds(date.fromisoformat(pairing["since"]), pairing["hours"])[0]
    if watch["incident"] and watch["incident"]["opened"] < since.timestamp():
        confirmed = None
    packet = camera_watch.fleet_packet(watch, confirmed)
    fleet.send(fleet.HOSTED, pairing["token"], packet, "/camera")


def upload(snapshot, pairing, sent):
    """Send this moment, then every finished shift that is new or has changed. One that is refused never holds back the others."""
    if any(snapshot[k] != pairing[k] for k in ("job", "hours", "mode")):
        raise ValueError("Pair this setup again before sharing.")
    token, now, refused = pairing["token"], datetime.fromtimestamp(snapshot["captured"], timezone.utc), None

    def told(report):
        found = snapshot.get("_watch", {}).get(report["day"]) if report and share.wanted(pairing, now) else None
        return fleet_report(report, share.beside(found, report))
    current = snapshot["current"]
    if current and current["day"] < pairing["since"]:
        current = None
    if current and current.get("camera_review"):
        current = None
    try:
        share.send_report(fleet.HOSTED, token, dict(current=told(current), state=snapshot["state"]), "/live", pairing, now)
    except fleet.Refused as problem:
        refused = problem
    if snapshot.get("_list") == "unreadable":                # what was sent of the finished shifts stays until the list can be read again
        raise ValueError("Finished shifts wait: the site's list (orders.csv) cannot be read. Export it again.")
    for report in snapshot["history"][:30]:  # Fleet retains the latest 30 completed shifts.
        if report.get("camera_review"):
            continue
        day = report["day"]
        data = told(report)
        if day >= pairing["since"] and sent.get(day) != data:
            try:
                sent[day] = share.send_report(fleet.HOSTED, token, data, "/shifts", pairing, now)
            except fleet.Refused as problem:
                if problem.status not in fleet.ABOUT_ONE:    # it is not about this shift: the website takes nothing right now
                    raise
                refused = refused or problem
    if refused:
        raise refused


def submit(snapshot, pairing, sent):
    """A distinct job key can submit a first report only. Never approve or replace a shared shift."""
    if snapshot["mode"] != "operator" or any(snapshot[k] != pairing[k] for k in ("job", "hours")):
        raise ValueError("Connect the agreed job again before sharing.")
    if snapshot.get("_list"):                                # these are what pay rests on
        raise ValueError("Nothing is submitted while a line of the site's list (orders.csv) cannot be read. The review names it.")
    conflicts, refused = [], None
    for report in snapshot["history"]:
        day = report["day"]
        if day < pairing["since"]:
            continue
        if report.get("camera_review"):
            if day in sent:
                conflicts.append(day)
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
        try:
            fleet.send(fleet.HOSTED, pairing["token"], public(report), "/submit")
        except fleet.Refused as problem:                     # one that was entered by hand holds none of the others back
            if problem.status not in fleet.ABOUT_ONE:
                raise
            refused = refused or ValueError(f"The website did not take {day} (HTTP {problem.status}). Look at that shift there.")
            continue
        sent[day] = public(report)
    if conflicts:
        raise ValueError(", ".join(conflicts) + " changed after submission. Review the shared shift.")
    if refused:
        raise refused
