"""Single-organization pilot receiver. Bind only to loopback behind an HTTPS proxy."""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import secrets
import sqlite3
from pathlib import Path
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import common
from fleet import CAUSES, CHECKS, timestamp

BIGGEST = 16384              # bytes: a report with everything in it, or twenty incidents and twelve cameras, is under 5000


def database(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS stations(name TEXT PRIMARY KEY, credential TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS live(name TEXT PRIMARY KEY, status TEXT, received REAL);
    CREATE TABLE IF NOT EXISTS watch(name TEXT PRIMARY KEY, packet TEXT, at INTEGER);
    CREATE TABLE IF NOT EXISTS shifts(
        name TEXT, day TEXT, hours TEXT, report TEXT, received TEXT,
        PRIMARY KEY(name, day, hours));
    """)
    return db


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def forget(db, name):
    """What was true of a station's last moment is not true of the next one that connects under its name. Its shifts stay."""
    for table in ("live", "watch"):
        db.execute(f"DELETE FROM {table} WHERE name=?", (name,))


def enroll(db, name):
    token = secrets.token_urlsafe(32)
    with db:
        forget(db, name)
        db.execute("INSERT OR REPLACE INTO stations VALUES (?,?)", (name, digest(token)))
    return token


def count(n, most=10_000_000):
    return type(n) is int and 0 <= n <= most


def fits(d, known, perhaps="", most=10_000_000):
    """A dict with exactly these keys. `known` are whole counts, `perhaps` are counts or null for what nobody could know."""
    return (isinstance(d, dict) and set(d) == set((known + " " + perhaps).split()) and all(count(d[k], most) for k in known.split())
            and all(d[k] is None or count(d[k], most) for k in perhaps.split()))


def usage(r):
    """The AI totals and measured times that connected stations send: the same limits as on the Fullshift website."""
    times, ai, limit = r.get("controller_time"), r.get("ai"), r["minutes"] * 60
    if "ai_error" in r and (r["ai_error"] is not True or ai is not None):
        return False
    if "controller_time" in r and not (fits(times, "human_s", "offline_s") and r["operations"] and times["human_s"] <= limit
                                       and (times["offline_s"] or 0) <= r["operations"]["seconds"]):
        return False
    if ai is None:
        return True
    tried = r["delivered"] + r["failed"] + r["pending"]
    return (isinstance(ai, dict) and all(isinstance(ai.get(k), str) and re.fullmatch(r"(?!sk-|bearer )[\w .+()/-]{0,64}", ai[k], re.I)
                                         and ai[k] == ai[k].strip() for k in ("provider", "model")) and ai["provider"] != ""
            and fits({k: v for k, v in ai.items() if k not in ("provider", "model")},
                     "tracked calls errors cloud_calls cloud_attempts elapsed_ms", "micros human_s offline_s unassisted", 2**53 - 1)
            and 1 <= ai["tracked"] <= tried and max(ai["errors"], ai["cloud_calls"]) <= ai["calls"]
            and ai["cloud_attempts"] <= min(ai["tracked"], ai["cloud_calls"])
            and bool(ai["cloud_attempts"]) == bool(ai["cloud_calls"])
            and (ai["calls"] > 0 or not ai["elapsed_ms"]) and max(ai["human_s"] or 0, ai["offline_s"] or 0) <= limit
            and (ai["unassisted"] is None or (ai["tracked"] == tried and ai["human_s"] is not None
                                              and ai["unassisted"] <= (r.get("coverage") or {"accepted": 0})["accepted"])))


def watched(w):
    """The "watch" key of a report. It is counted by another part of Station, so nothing in it is checked against the units."""
    if not isinstance(w, dict) or set(w) != set("needed alone by_person held help time back".split()):
        return False
    return (fits({k: w[k] for k in ("needed", "alone", "by_person", "held")}, "by_person held", "needed alone")
            and (w["help"] is None or fits(w["help"], "here afar unsaid seconds"))
            and (w["time"] is None or (fits(w["time"], "working site idle stopped by_hand planned unknown")
                                       and sum(w["time"].values()) <= 1560 * 60))
            and (w["back"] is None or fits(w["back"], "middle longest times")))


def right_now(p, now):
    """The body of POST /watch: what is wrong at a station at this moment. `now` in milliseconds. Nothing in it is free text."""
    def time(n):
        return count(n, 2**53 - 1)

    if not isinstance(p, dict) or set(p) != set("at until state incidents held cameras round".split()):
        return False
    if (not time(p["at"]) or not now - 180_000 <= p["at"] <= now + 30_000 or not (p["until"] is None or time(p["until"]))
            or p["state"] not in ("running", "paused", "by hand", "fault", "unknown") or not (p["held"] is None or count(p["held"]))):
        return False
    incidents, cameras, last = p["incidents"], p["cameras"], p["round"]
    if not isinstance(incidents, list) or len(incidents) > 20 or not isinstance(cameras, list) or len(cameras) > 12:
        return False
    for one in incidents:
        if (set(one) != set("id kind level opened step again held".split()) or not re.fullmatch("[A-Za-z0-9-]{1,60}", one["id"])
                or not re.fullmatch("[a-z_]{1,40}", one["kind"]) or one["level"] not in ("danger", "now", "today")
                or not time(one["opened"]) or one["opened"] > p["at"] or one["step"] not in ("open", "owned", "checking", "release")
                or not count(one["again"], 1000) or type(one["held"]) is not bool):
            return False
    return (len({one["id"] for one in incidents}) == len(incidents)
            and all(set(one) == {"view", "state"} and one["view"] in ("overhead", "side", "wrist", "other")
                    and one["state"] in ("fine", "trouble", "cannot tell") for one in cameras)
            and (last is None or (time(last["at"]) and fits({k: v for k, v in last.items() if k != "at"}, "passed failed unknown"))))


def validate(r):
    if (not isinstance(r, dict) or set(r) - {"coverage", "watch", "controller_time", "ai", "ai_error"}
            != set("day hours minutes delivered failed pending causes operations checks checked".split())):
        return False
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]-(?:[01][0-9]|2[0-3]):[0-5][0-9]", r["hours"]):
        return False
    if str(date.fromisoformat(r["day"])) != r["day"] or not count(r["minutes"]) or not 1 <= r["minutes"] <= 1560:
        return False
    if not all(count(r[k]) for k in ("delivered", "failed", "pending")):
        return False
    c = r.get("coverage")
    if c is not None and (not isinstance(c,dict) or set(c) != set("assigned accepted rejected unresolved missing unexpected".split())
            or not all(map(count,c.values())) or c["assigned"] != sum(c[k] for k in ("accepted","rejected","unresolved","missing"))
            or c["accepted"] > r["delivered"] or c["rejected"] > r["failed"]
            or c["assigned"]-c["missing"]+c["unexpected"] > r["delivered"]+r["failed"]+r["pending"]):
        return False
    causes = r["causes"]
    if not isinstance(causes, dict) or not set(causes).issubset(CAUSES) or not all(map(count, causes.values())):
        return False
    if sum(causes.values()) != r["failed"]:
        return False
    ops = r["operations"]
    if ops is not None and (not isinstance(ops, dict) or set(ops) != {"fault", "intervention", "seconds"}
                            or not all(map(count, ops.values())) or ops["seconds"] > r["minutes"] * 60):
        return False
    if not usage(r) or ("watch" in r and not watched(r["watch"])):
        return False
    checks = r["checks"]
    if checks is None:
        return r["checked"] is None
    return (isinstance(checks, dict) and set(checks) == set(CHECKS)
            and all(type(v) is bool for v in checks.values())
            and timestamp(r["checked"]).isoformat(timespec="milliseconds") == r["checked"])


def dashboard(db):
    esc = html.escape
    rows = []
    for name, raw, received, active in db.execute("""
        SELECT s.name, r.report, r.received, s.credential IS NOT NULL FROM stations s
        LEFT JOIN shifts r ON r.name=s.name ORDER BY r.day DESC, r.hours DESC, s.name"""):
        label = esc(name) + ("" if active else " (revoked)")
        if raw is None:
            rows.append(f'<tr><th>{label}</th><td colspan="7">Awaiting first report</td></tr>')
            continue
        r = json.loads(raw)
        ops, checks = r["operations"], r["checks"]
        events = "<td>—</td>" * 3 if ops is None else (
            f'<td>{ops["seconds"]//60}m {ops["seconds"]%60}s</td><td>{ops["fault"]}</td><td>{ops["intervention"]}</td>')
        reason = " · ".join(f"{k} {v}" for k, v in r["causes"].items())
        status = "No check"
        if checks:
            gaps = ", ".join(k for k in CHECKS if not checks[k])
            status = ("Review " + gaps if gaps else "All four passed") + f'<small>{r["checked"][:16].replace("T"," ")} UTC</small>'
        rows.append(f"""<tr><th>{label}<small>{r['day']} · {r['hours']}</small>
            <small>Received {received} UTC</small></th>
            <td>{r['delivered']}<small>{r['delivered']*60/r['minutes']:.1f} / hr</small></td>
            <td>{r['failed']}<small>{reason}</small></td><td>{r['pending']}</td>
            {events}<td>{status}</td></tr>""")
    return """<!doctype html><html lang="en"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="300">
    <title>Fullshift · Fleet</title><style>
    body{background:#f5f6f1;color:#193730;font:16px system-ui;margin:5vw auto;width:92%;max-width:1350px}
    b{letter-spacing:.12em;color:#176354}h1{font-size:clamp(30px,4vw,48px);margin:.45em 0}
    section{overflow:auto;border:1px solid #d5dfdb;border-radius:12px;margin:2em 0;background:white}
    table{border-collapse:collapse;width:100%;text-align:left}th,td{padding:18px 14px;vertical-align:top}
    thead{background:#153e34;color:white;font-size:14px}tbody tr+tr{border-top:1px solid #ddd}
    small{display:block;font-weight:400;font-size:13px;margin-top:6px;color:#526760;white-space:nowrap}
    p{line-height:1.55;color:#435b55}td{font-variant-numeric:tabular-nums}
    </style><b>FULLSHIFT</b><h1>Fleet shifts</h1>
    <p>Completed shifts in station time. Rates use scheduled hours. A dash means no operations log.</p>
    <section><table><thead><tr><th>Station / job</th><th>Delivered</th><th>Failed</th><th>Pending</th>
    <th>Downtime</th><th>Faults</th><th>Interventions</th><th>Latest setup at sync</th></tr></thead><tbody>""" + (
        "".join(rows) or '<tr><td colspan="8">No stations enrolled yet.</td></tr>') + """
    </tbody></table></section><p>Counts reflect recorded attempts. Pending attempts need review.
    Setup includes the arm check, rehearsal and bad case. Check dates before relying on results.
    Reports do not establish current robot health or calibration.</p></html>"""


def fleet_rows(db):
    rows = []
    for name, active, status, received, packet in db.execute("""
            SELECT s.name, s.credential IS NOT NULL, l.status, l.received, w.packet
            FROM stations s LEFT JOIN live l USING(name) LEFT JOIN watch w USING(name) ORDER BY s.name"""):
        history = [json.loads(r[0]) for r in db.execute(
            "SELECT report FROM shifts WHERE name=? ORDER BY day DESC, hours DESC LIMIT 30", (name,))]
        rows.append(dict(name=name, active=bool(active), live=json.loads(status) if status else None,
                         watch=json.loads(packet) if packet else None, received=received, history=history))
    return rows


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def reply(self, code, body="", content="text/plain"):
        self.send_response(code)
        self.send_header("Content-Type", content + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                         "img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        if code == 401 and self.command == "GET":
            self.send_header("WWW-Authenticate", 'Basic realm="Fullshift fleet"')
        self.end_headers()
        self.wfile.write(body.encode())

    def owner(self):
        expected = b"Basic " + base64.b64encode(("fleet:" + self.server.password).encode())
        return secrets.compare_digest(self.headers.get("Authorization", "").encode(), expected)

    def do_GET(self):
        if self.path not in ("/", "/stations"):
            return self.reply(404)
        if not self.owner():
            return self.reply(401)
        if self.path == "/stations":
            return self.reply(200, json.dumps(dict(rows=fleet_rows(self.server.db),
                                                  now=datetime.now(timezone.utc).timestamp())), "application/json")
        self.reply(200, getattr(self.server, "v2", None) or dashboard(self.server.db), "text/html")

    def manage(self, db, data):
        if not self.owner() or self.headers.get("X-Fleet") != "manage":
            return self.reply(403)
        name, action = data["name"], data["action"]
        if not isinstance(name, str) or not name.strip() or len(name) > 160:
            return self.reply(400)
        if action == "disconnect":
            with db:
                db.execute("UPDATE stations SET credential=NULL WHERE name=?", (name,))
                forget(db, name)
            return self.reply(204)
        if action != "add":
            return self.reply(400)
        if db.execute("SELECT 1 FROM stations WHERE name=? AND credential IS NOT NULL", (name,)).fetchone():
            return self.reply(409)
        self.reply(200, json.dumps(dict(token=enroll(db, name))), "application/json")

    def do_POST(self):
        if self.path not in ("/shifts", "/live", "/watch", "/stations"):
            return self.reply(404)
        db = self.server.db
        auth = self.headers.get("Authorization", "")
        station = db.execute("SELECT name FROM stations WHERE credential=?", (digest(auth[7:]),)).fetchone()
        if self.path != "/stations" and (not auth.startswith("Bearer ") or not station):
            return self.reply(401)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= BIGGEST:
                return self.reply(413)
            r = common.parse(self.rfile.read(size))
            if self.path == "/stations":
                return self.manage(db, r)
            if self.path == "/watch":
                if not right_now(r, datetime.now(timezone.utc).timestamp() * 1000):
                    return self.reply(400)
                with db:                                     # an older one that arrives late is taken and changes nothing
                    db.execute("""INSERT INTO watch VALUES(?,?,?) ON CONFLICT(name) DO UPDATE SET packet=excluded.packet, at=excluded.at
                        WHERE excluded.at > watch.at""", (station[0], json.dumps(r), r["at"]))
                return self.reply(204)
            if self.path == "/live":
                if (not isinstance(r, dict) or set(r) != {"state", "current"} or
                        r["state"] not in ("running", "idle", "fault", "calibration", "unknown") or
                        (r["current"] is not None and not validate(r["current"]))):
                    return self.reply(400)
                with db:
                    db.execute("INSERT OR REPLACE INTO live VALUES(?,?,?)",
                               (station[0], json.dumps(r), datetime.now(timezone.utc).timestamp()))
                return self.reply(204)
            if not validate(r):
                return self.reply(400)
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
            return self.reply(400)
        with db:
            db.execute("""INSERT INTO shifts VALUES(?,?,?,?,?)
                ON CONFLICT(name,day,hours) DO UPDATE SET report=excluded.report, received=excluded.received""",
                       (station[0], r["day"], r["hours"], json.dumps(r), datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")))
        self.reply(204)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("database")
    parser.add_argument("action", choices=["enroll", "revoke", "serve"])
    parser.add_argument("name", nargs="?")
    parser.add_argument("--v2", type=Path, help="Trusted Fullshift-V2.html dashboard")
    args = parser.parse_args()
    db = database(args.database)
    if args.action == "serve":
        password = os.environ.get("FLEET_PASSWORD", "")
        if len(password) < 16:
            parser.error("Set a strong FLEET_PASSWORD of at least 16 characters")
        with HTTPServer(("127.0.0.1", 8765), Handler) as server:
            server.db, server.password = db, password
            if args.v2:
                page = args.v2.read_text(encoding="utf-8")
                server.v2 = page.replace("connect-src 'none'", "connect-src 'self'", 1).replace(
                    "<body>", '<body data-fleet="connected">', 1)
            server.serve_forever()
    elif not args.name:
        parser.error("Provide a station / job label")
    elif args.action == "enroll":
        print(enroll(db, args.name))
    else:
        with db:
            db.execute("UPDATE stations SET credential=NULL WHERE name=?", (args.name,))
            forget(db, args.name)
