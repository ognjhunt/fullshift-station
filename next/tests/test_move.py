"""The old Office goes into one file: whole, without what opens its links, and without a change to the old one."""
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from station import move
from station.files import Trouble


def office(home, jobs):
    folder = home / ".local/share/fullshift-v2"
    folder.mkdir(parents=True)
    with closing(sqlite3.connect(folder / "business.sqlite")) as db:
        db.executescript("""
            CREATE TABLE library (id INTEGER PRIMARY KEY, data TEXT);
            CREATE TABLE cases (id TEXT PRIMARY KEY, data TEXT);
            CREATE TABLE access (job TEXT, kind TEXT, digest TEXT PRIMARY KEY, expires INTEGER);
            CREATE TABLE proof (job TEXT, digest TEXT, bytes BLOB, PRIMARY KEY(job,digest));""")
        db.executemany("INSERT INTO cases VALUES(?,?)", [(one["id"], json.dumps(one)) for one in jobs])
        db.execute("INSERT INTO access VALUES('FS-1','site','digest-of-a-private-link',9)")
        db.execute("INSERT INTO proof VALUES('FS-1','x',?)", (b"photo" * 9000,))
        db.commit()
    return folder / "business.sqlite"


class Moving(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for one in (patch.object(Path, "home", lambda: self.home), patch.multiple(move, made=None, counted=(None, None), waits=(0, 0))):
            one.start()
            self.addCleanup(one.stop)

    def test_nothing_is_said_without_an_old_office_or_with_practice_only(self):
        self.assertIsNone(move.state())
        office(self.home, [dict(id="FS-1", site="Lake", demo=True)])
        self.assertIsNone(move.state())

    def test_one_file_with_everything_but_the_links_and_the_old_office_as_it_was(self):
        path = office(self.home, [dict(id="FS-1", site="Cedar"), dict(id="FS-2", site="cedar "), dict(id="FS-3", site="Lake", demo=True)])
        (self.home / "Downloads").mkdir()
        self.assertEqual({k: move.state()[k] for k in ("jobs", "customers", "photos")}, dict(jobs=2, customers=1, photos=1))
        before = hashlib.sha256(path.read_bytes()).digest(), os.stat(path).st_mtime_ns, sorted(path.parent.iterdir())
        with closing(sqlite3.connect(path)) as busy:                       # the old Office is open and reads meanwhile
            busy.execute("BEGIN").execute("SELECT * FROM cases").fetchone()
            move.post("make", {})
        self.assertEqual(before, (hashlib.sha256(path.read_bytes()).digest(), os.stat(path).st_mtime_ns, sorted(path.parent.iterdir())))
        file, = (self.home / "Downloads").iterdir()
        self.assertEqual(move.state()["made"], file.name)
        if os.name != "nt":
            self.assertEqual(file.stat().st_mode & 0o77, 0)
        self.assertNotIn(b"digest-of-a-private-link", file.read_bytes())
        with closing(sqlite3.connect(file)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM cases").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT length(bytes) FROM proof").fetchone()[0], 45000)

    def test_what_was_never_sent_or_judged_is_counted_and_not_touched(self):
        path = office(self.home, [dict(id="FS-1", site="Cedar", benchRuns={"since": 1}, attempts=[dict(number=1), dict(number=2, mark={"answer": "finished"}), dict(number=3, issue="dark")])])
        done = dict(kind="work", state="finished")
        for name, one in dict(a=done, b=dict(done, kept=True), c=dict(done, refused="no"), d=dict(done, state="running"), e=dict(done, kind="practice"), f=done).items():
            folder = path.parent / "stations/FS-1/data/Fs-1/runs" / name
            folder.mkdir(parents=True)
            (folder / "run.json").write_text(json.dumps(one))
        files = {one: one.stat().st_mtime_ns for one in path.parent.rglob("*")}
        self.assertEqual({k: move.state()[k] for k in ("unsent", "unjudged")}, dict(unsent=2, unjudged=1))
        self.assertEqual(files, {one: one.stat().st_mtime_ns for one in path.parent.rglob("*")})

    def test_a_job_of_the_bench_without_a_run_yet_is_no_damage(self):
        office(self.home, [dict(id="FS-1", site="Cedar", benchRuns={"since": 1})])
        now = move.state()
        self.assertEqual((now["jobs"], now["unjudged"], now.get("broken")), (1, 0, None))

    def test_a_damaged_office_is_said_and_leaves_no_half_file(self):
        path = office(self.home, [dict(id="FS-1", site="Cedar")])
        path.write_bytes(b"no database" * 900)
        self.assertTrue(move.state()["broken"])
        with self.assertRaisesRegex(Trouble, "could not be read"):
            move.post("make", {})
        self.assertEqual([one.name for one in self.home.iterdir()], [".local"])

    def test_the_owners_computer_signs_in_with_its_key_and_any_other_one_shows_the_page_that_asks(self):
        asked, opened = [], []

        class Website(BaseHTTPRequestHandler):
            def do_POST(self):
                asked.append((self.path, self.headers["Authorization"], self.headers["Origin"]))
                self.send_response(200 if self.headers["Authorization"] == "Bearer spare" else 404)
                self.end_headers()
                self.wfile.write(b"ticket")

            def log_message(self, *_):
                pass
        web = HTTPServer(("127.0.0.1", 0), Website)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        there = f"http://127.0.0.1:{web.server_port}"
        with patch.object(move.webbrowser, "open", lambda url: opened.append(url) or True):
            with self.assertRaisesRegex(Trouble, "does not know the address"):
                move.post("open", {})
            real, ask = "https://office.example", move.urllib.request.urlopen

            def urlopen(wish, **more):                                     # the first address of the Office, and the one of today
                if wish == "https://old.example/jobs":
                    raise move.urllib.error.HTTPError(real + "/jobs", 404, "signed out", {}, io.BytesIO())
                self.assertTrue(wish.full_url.startswith(real))
                wish.full_url = wish.full_url.replace(real, there)
                return ask(wish, **more)
            with patch.object(move.urllib.request, "urlopen", urlopen):
                for key in ("spare", "wrong"):
                    with patch.object(move, "read_json", lambda _: dict(origin="https://old.example", key=key)):
                        move.post("open", {})
        self.assertEqual(opened, [real + "/session/open#ticket.move", "https://old.example/jobs#/jobs/move"])
        self.assertEqual(asked[0], ("/session/ticket", "Bearer spare", real))
        self.assertNotIn("spare", "".join(opened))
        with self.assertRaises(FileNotFoundError):
            move.post("delete", {})


if __name__ == "__main__":
    unittest.main()
