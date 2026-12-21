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

from fleet import CAUSES, CHECKS, timestamp


def database(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS stations(name TEXT PRIMARY KEY, credential TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS live(name TEXT PRIMARY KEY, status TEXT, received REAL);
    CREATE TABLE IF NOT EXISTS shifts(
        name TEXT, day TEXT, hours TEXT, report TEXT, received TEXT,
        PRIMARY KEY(name, day, hours));
    """)
    return db


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def enroll(db, name):
    token = secrets.token_urlsafe(32)
    with db:
        db.execute("DELETE FROM live WHERE name=?", (name,))
        db.execute("INSERT OR REPLACE INTO stations VALUES (?,?)", (name, digest(token)))
    return token


def validate(r):
    def count(n):
        return type(n) is int and 0 <= n <= 10_000_000

    if not isinstance(r, dict) or set(r) - {"coverage"} != set("day hours minutes delivered failed pending causes operations checks checked".split()):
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
    for name, active, status, received in db.execute("""
            SELECT s.name, s.credential IS NOT NULL, l.status, l.received
            FROM stations s LEFT JOIN live l USING(name) ORDER BY s.name"""):
        history = [json.loads(r[0]) for r in db.execute(
            "SELECT report FROM shifts WHERE name=? ORDER BY day DESC, hours DESC LIMIT 30", (name,))]
        rows.append(dict(name=name, active=bool(active), live=json.loads(status) if status else None,
                         received=received, history=history))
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
                db.execute("DELETE FROM live WHERE name=?", (name,))
            return self.reply(204)
        if action != "add":
            return self.reply(400)
        if db.execute("SELECT 1 FROM stations WHERE name=? AND credential IS NOT NULL", (name,)).fetchone():
            return self.reply(409)
        self.reply(200, json.dumps(dict(token=enroll(db, name))), "application/json")

    def do_POST(self):
        if self.path not in ("/shifts", "/live", "/stations"):
            return self.reply(404)
        db = self.server.db
        auth = self.headers.get("Authorization", "")
        station = db.execute("SELECT name FROM stations WHERE credential=?", (digest(auth[7:]),)).fetchone()
        if self.path != "/stations" and (not auth.startswith("Bearer ") or not station):
            return self.reply(401)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                return self.reply(413)
            r = json.loads(self.rfile.read(size))
            if self.path == "/stations":
                return self.manage(db, r)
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
