"""A station of its own for each test, and a stand-in for Fullshift. Nothing here touches a real camera, a robot, the internet or a person's own stations."""
import atexit
import base64
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# What still runs in the background when a test has ended writes here, never into a person's own folders.
AFTER = Path(tempfile.mkdtemp(prefix="station-after-"))
atexit.register(shutil.rmtree, AFTER, True)
os.environ.update(FULLSHIFT_APP_HOME=str(AFTER / "app"), FULLSHIFT_STATIONS=str(AFTER / "stations"))

from station import api, everything, fullshift, place, runs, server  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0 a drawn picture "


class Bench(unittest.TestCase):
    """`self.station` is a new station in a temporary folder. `self.do("run.start")` calls what the page calls."""

    def setUp(self):
        self.temp = Path(tempfile.mkdtemp(prefix="station-test-"))
        self.addCleanup(shutil.rmtree, self.temp, True)
        before = {name: os.environ.get(name) for name in ("FULLSHIFT_APP_HOME", "FULLSHIFT_STATIONS", "FULLSHIFT_HOME")}
        os.environ.update(FULLSHIFT_APP_HOME=str(self.temp / "app"), FULLSHIFT_STATIONS=str(self.temp / "stations"))
        os.environ.pop("FULLSHIFT_HOME", None)
        self.addCleanup(self._put_back, before)
        api.running = server.App(place.make("Bench"))
        self.addCleanup(setattr, api, "running", None)
        self.station = api.running.station
        api.running.pages["one"] = time.monotonic()

    @staticmethod
    def _put_back(before):
        for name, value in before.items():
            os.environ.pop(name, None) if value is None else os.environ.__setitem__(name, value)

    def do(self, name, **body):
        return api.call(name, self.station, body)

    def look(self, name):
        """One part of what the page would show."""
        return api.PIECES[name](self.station)

    # ------------------------------------------------------------ what a person does

    def cameras(self, *roles):
        self.do("camera.use", cameras=[{"role": role, "device": "dev-" + role, "label": "Work camera"} for role in roles or ("above", "side")])

    def job(self, words="Stack all the cubes into one tower"):
        return self.do("job.save", words=words)["job"]

    def run_once(self, kind, when=("before", "after"), tab="one", **more):
        """One run with a photo from each camera at each moment."""
        run = self.do("run.start", kind=kind, tab=tab)["run"]
        for moment in when:
            for role in self.station.cameras():
                self.do("run.photo", run=run, when=moment, camera=role, data=JPEG + (moment + role + run).encode())
        self.do("run.finish", run=run, **more)
        return run

    def examples(self):
        self.cameras()
        self.job()
        return self.run_once("practice"), self.run_once("mistake", when=("after",))

    def send(self):
        """What the program does by itself every two seconds, now."""
        self.station.memory.update(later=0, ask_at=0)
        fullshift.outbox(self.station)

    def ready(self):
        """A station that has done everything that comes before a shift."""
        self.fullshift = Fullshift(self)
        self.examples()
        self.do("fullshift.connect", code=self.fullshift.code)
        self.send()
        self.assertEqual(self.look("step"), "watch")
        self.do("watch.look", tab="one")


class Fullshift:
    """Says what the real calls say, and can be away, cut the line, or refuse."""

    def __init__(self, test):
        self.code, self.token, self.setups, self.jobs, self.calls = "0123456789ABCDEF", "a" * 64 + "." + "k" * 43, {}, {}, []
        self.away = self.cut = self.page = False           # away: no answer at all; cut: it saves, and then the line drops; page: somebody else answers
        self.answer, self.ready, self.refuse, self.forget = "finished", True, None, 0          # `answer` may be a function that looks at the job, `refuse` one that looks at (method, path)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *words):
                pass

            def reply(self, status, body):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def handle_one(self):
                data = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.calls.append((self.command, self.path))
                if outer.away:
                    return self.connection.close()
                if outer.page:
                    return self.reply(200, b"<html>Sign in to the guest network</html>")
                status, body = outer.take(self.command, self.path, json.loads(data) if data else None, self.headers["Authorization"][7:])
                if outer.cut:
                    outer.cut = False
                    return self.connection.close()
                self.reply(status, body)
            do_GET = do_PUT = do_POST = handle_one
        web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        web.handle_error = lambda *words: None
        threading.Thread(target=web.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        test.addCleanup(web.server_close)
        test.addCleanup(web.shutdown)
        before = fullshift.ADDRESS
        fullshift.ADDRESS = f"http://127.0.0.1:{web.server_address[1]}/api/fleet"
        test.addCleanup(setattr, fullshift, "ADDRESS", before)

    def take(self, method, path, body, key):
        _, kind, *rest = path[len("/api/fleet"):].split("/")
        if kind == "pair":
            return (200, {"token": self.token}) if key == self.code else (401, b"Unauthorized")
        refused = self.refuse(method, path) if callable(self.refuse) else self.refuse
        if refused:
            return refused
        if key != self.token:
            return 401, {"error": "This station is not connected any more. Connect it again.", "connected": False}
        number, table = int(rest[0]), self.setups if kind == "setups" else self.jobs
        if method == "PUT" and kind == "jobs" and body["setup"] not in self.setups:
            return 409, {"error": f"Send setup {body['setup']} first."}
        if method == "PUT" and table.setdefault(number, body) != body:
            return 409, {"error": "Used.", "next": max(table) + 1}
        if number not in table:
            return 404, {"error": "Not here."}
        if kind == "setups":
            return 200, {"setup": number, "ready": self.ready, "because": "" if self.ready else "It took the one with the mistake for a finished one."}
        kept = [hashlib.sha256(base64.b64decode(one["jpeg"])).hexdigest() for one in table[number]["photos"]]
        return 200, {"job": number, "answer": self.answer(table[number]) if callable(self.answer) else self.answer, "because": "It shows a tower.", "kept": kept[self.forget:]}


assert everything and runs
