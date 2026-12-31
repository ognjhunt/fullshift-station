"""The page's own small web server. It answers this computer only, and only the browser Station opened."""
from contextlib import closing
import hmac
from html import escape
import json
import os
import secrets
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import VERSION, api, join, place, retention, runs, timing
from .facts import Station
from .files import Trouble, hold, inside, let_go, now, read_json, write_json

PORT = 8757                                        # always the same one, because browsers remember a camera permission per address. The real program has 8747
QUIET_MINUTES = 10                                 # nobody looking and nothing to send: the server goes away by itself
ROOM = 100_000_000                                 # bytes on the disk. A job takes about two million
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".svg": "image/svg+xml", ".woff2": "font/woff2", ".jpg": "image/jpeg"}
SAFE = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; "
                               "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin", "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
}


class App:
    """The running program: which station is open, what the page last saw, and who is looking."""

    def __init__(self, home=None):
        self.key = _key()
        self.used = set()                          # the passes that opened the door already
        self.guard = threading.RLock()
        self.changed = threading.Condition()
        self.done = threading.Event()
        self.upload = threading.Event()
        self.turn = 0
        self.pages = {}                            # tab → when it last asked
        self.station = None
        self.server = None
        self.join = None                           # how this computer gets connected to its robot, when the program came from Fullshift's Office
        self.trouble = None                        # what the page shows about the station that was used last when it did not open
        self.run = secrets.token_hex(8)            # this run of the program: its clock says which of two answers is the newer one, and the words for the browser end with it
        if home:
            self.open(home)

    def open(self, home):
        """Show another station."""
        station = Station(home)
        try:
            view(station)
        except Exception as problem:               # the one before stays open, also after a restart
            if self.station:
                place.remember(self.station.home)
            raise Trouble(why(problem)) from None
        with self.guard:
            self.station, self.trouble = station, None
        self.touch()
        return station

    def touch(self):
        """Something changed that no file shows."""
        with self.changed:
            self.turn += 1
            self.changed.notify_all()

    def close(self):
        with self.changed:
            self.done.set()
            self.upload.set()
            self.changed.notify_all()

    def mark(self):
        """A short text that is different whenever the page could show something different."""
        station = self.station
        if station is None:
            return f"{self.turn}-none"
        try:
            times = [station.version()]
        except Trouble:
            times = [None]
        for name in ("journal.jsonl", "jobs", ".fullshift.json"):
            try:
                times.append(str((station.home / name).stat().st_mtime_ns))
            except OSError:
                times.append("-")
        for name in ("watch", "hardware"):            # a window that died is news that no file shows
            try:
                times.append(str(api.PIECES[name](station)) if name in api.PIECES else "")
            except Exception:                      # view() says what is wrong with it
                times.append("-")
        try:
            times.append(str(runs.revision(station)))
        except runs.HistoryUnavailable:
            times.append("history unavailable")   # wake the page on both loss and recovery
        # Wake on job edges and loss of the feed, never for every high-rate
        # heartbeat. Refresh the browser's independent expiry while it is live.
        timing = api.PIECES["timing"](station)
        if timing:
            ready = timing.get("ready")
            # A tray can change across several 250 ms looks. Deliver the
            # first confirmation after three looks, then keep the ordinary
            # three-second cadence relative to that tray, not wall time.
            refresh = (timing["seen"] - ready - 750 if ready is not None else timing["until"])
            times.append(str((timing["stream"], timing["spans"], ready, refresh // 3000)))
        times.append(str(station.memory.get("setup_test")))
        if (station.memory.get("kit") or {}).get("workcell"):
            times.append(str(api.PIECES["execution"](station)))
        # The receiver starts and ends monitoring without touching a file. Wake a long poll at expiry, too.
        times.append(str((station.memory.get("shift_end", 0) > time.time(), bool(station.memory.get("unreachable")))))
        times.append(str((station.memory.get("away"), station.memory.get("tries", 0) > 1, self.full())))
        return f"{self.turn}-{abs(hash((str(station.home), *times))):x}"

    def wait(self, after, seconds, gone=lambda: False):
        """Return once there is something newer than `after`, or when time is up. None when nobody waits for the answer any more."""
        until = time.monotonic() + seconds
        while True:
            if self.done.is_set() or gone():
                return None
            turn = self.turn
            hint = timing.change_hint(self.station) if after else None
            mark = self.mark()
            if mark != after or time.monotonic() >= until:
                return None if self.done.is_set() else mark
            # Do the complete recheck on its usual schedule. During a live
            # managed watch, a changed program file can wake it sooner.
            refresh = min(until, time.monotonic() + 0.4)
            while True:
                with self.changed:
                    left = refresh - time.monotonic()
                    if left <= 0 or turn != self.turn or self.done.is_set():
                        break
                    self.changed.wait(left if hint is None else min(0.1, left))
                if (hint is None or time.monotonic() >= refresh or self.done.is_set()
                        or turn != self.turn or timing.change_hint(self.station) != hint):
                    break

    def watched(self, seconds=40):
        at = time.monotonic()
        return any(at - seen < seconds for seen in tuple(self.pages.values()))

    def forget_closed_tabs(self):
        # A crashed page never sends page.bye. Only forget tabs after their watch lease expired.
        cutoff = time.monotonic() - runs.LOST
        with self.guard:
            for tab, seen in list(self.pages.items()):
                if seen < cutoff:
                    self.pages.pop(tab, None)

    def full(self):
        """Whether the disk has no room for more photos."""
        try:
            return bool(self.station and shutil.disk_usage(str(self.station.home)).free < ROOM)
        except OSError:
            return False

    def state(self, mark=None):
        """Everything the page shows, in one piece. Of a station that cannot be read, because its disk was pulled out for instance, it is what the trouble is."""
        read = [self.run, int(time.perf_counter() * 1e6)]
        out = {"n": mark or self.mark(), "read": read, "full": self.full(), "join": self.join and self.join.look(), "app": {"version": VERSION, "stations": place.known(), "now": now()}}
        trouble = self.trouble
        if self.station:
            try:
                return {**out, **view(self.station)}
            except Exception as problem:
                trouble = closed(self.station.home, problem)
        return {**out, "station": None, "step": "cameras", "trouble": trouble}


def closed(home, problem):
    """What the page shows about a station that cannot be read."""
    facts = read_json(Path(home) / "station.json")
    return {"path": str(home), "name": str((facts if isinstance(facts, dict) else {}).get("name") or Path(home).name)[:60], "why": why(problem)}


def why(problem):
    """What a person reads about a station that does not open."""
    return str(problem) if isinstance(problem, Trouble) else f"This station cannot be read. The log has more under {log(traceback.format_exc())}."


def view(station):
    from . import fullshift
    facts = station.facts
    out = {"station": facts, "job": station.job(facts), "home": str(station.home), "history": station.history(40)}
    inputs = None
    for name, piece in api.PIECES.items():
        try:
            if piece is fullshift.state or piece is fullshift.step:
                if inputs is None:
                    inputs = fullshift.page_inputs(station, facts)
                out[name] = piece(station, inputs)
            else:
                out[name] = piece(station)
        except runs.HistoryUnavailable:
            raise
        except Trouble as trouble:
            out[name] = {"trouble": str(trouble)}
        except Exception:                          # one broken piece must not take the page down
            out[name] = {"trouble": f"This part could not be read. The log has more under {log(traceback.format_exc())}."}
    if isinstance(out["step"], dict):              # without this one the page does not know what to show
        raise Trouble(out["step"]["trouble"])
    return out


_logged = threading.Lock()


def log(text):
    """Keep an error on this computer, under a short name a person can read out. Returns the name."""
    name = secrets.token_hex(3)
    try:
        path = place.app_home() / "station.log"
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _logged:
            if path.exists() and path.stat().st_size > 2_000_000:
                path.replace(path.with_suffix(".log.1"))
            with path.open("a", encoding="utf-8") as file:
                file.write(f"\n{now()} {name}\n{text.rstrip()}\n")
    except OSError:
        pass
    return name


def _key():
    """The secret between this program and the browser it opens. Made once, readable by this user only.

    Not in `key`: an earlier version gave that one to the browser as a cookie, and the browser shows a cookie to every program on this computer."""
    path = place.app_home() / "secret"
    try:
        value = path.read_text(encoding="ascii").strip()
        if len(value) == 43:
            return value
    except OSError:
        pass
    value = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w") as file:
        file.write(value)
    return value


def word(key, *what):
    """A word for one purpose, made from the key. The key itself never leaves this program."""
    return hmac.new(key.encode(), " ".join(map(str, what)).encode(), "sha256").hexdigest()


def _sharing_error(error):
    # Python's file object can report a Windows sharing violation as EACCES
    # without the native error number. A second open still requires permission.
    return (sys.platform == "win32" and isinstance(error, PermissionError)
            and getattr(error, "winerror", None) in (None, 32, 33))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    # Headers and body are separate writes. A small reply on a reused
    # loopback connection must not wait for the header acknowledgment.
    disable_nagle_algorithm = True
    server_version = "Station"
    sys_version = ""
    timeout = 60

    def log_message(self, *words):
        pass

    # ------------------------------------------------------------------ answers

    def send(self, code, body=b"", kind="application/json", extra=()):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.headers_for(code, kind, len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def headers_for(self, code, kind, length, extra):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:                  # say so, or the browser sends its next question into a closed line
            self.send_header("Connection", "close")
        for name, value in list(SAFE.items()) + list(extra):
            self.send_header(name, value)
        self.end_headers()

    def refuse(self, code, words):
        self.close_connection = True
        self.send(code, {"error": words})

    # ------------------------------------------------------------------ who may ask

    @property
    def app(self):
        return self.server.app

    def allowed_host(self):
        """A web page elsewhere cannot reach this by pretending that its own name is this computer."""
        port = self.server.server_address[1]
        return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def word(self, *what):
        return word(self.app.key, *what, self.server.server_address[1])

    def known(self):
        """The page says this with everything it asks. A cookie would go to every other program that has a port on this computer.
        It is good for one run: a window that stays open after Station has ended says it to whoever has the port then."""
        return hmac.compare_digest(self.headers.get("X-Station", "").encode(), self.word("page", self.app.run).encode())

    # ------------------------------------------------------------------ GET

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.allowed_host():
            return self.refuse(403, "Open Station at http://127.0.0.1.")
        if self.headers["Host"].startswith("localhost"):   # one address: the browser's yes to the cameras belongs to it
            port = self.server.server_address[1]
            return self.send(303, b"", "text/plain", [("Location", f"http://127.0.0.1:{port}/" + self.path.lstrip("/"))])
        target = urlsplit(self.path)
        query = {name: values[-1] for name, values in parse_qs(target.query).items()}
        try:
            if target.path == "/open":
                return self.first(query)
            if target.path.startswith("/joined/") and self.app.join:        # the browser comes back from Fullshift's page
                if self.app.join.receive(target.path[8:]):
                    return self.send(303, b"", "text/plain", [("Location", "/")])
                return self.send(200, join.BACK, TYPES[".html"])
            if target.path == "/alive":            # lets a second launch find the running one, which shows that it is Station. It tells nobody anything else
                return self.send(200, {"it": self.word("alive", query.get("n", "")[:64])})
            if target.path.startswith("/api/") and not self.known():
                return self.refuse(401, "Open Station again from its icon.")
            if target.path == "/api/state":
                return self.state(query)
            if target.path.startswith("/files/"):
                return self.picture(target.path[7:])
            return self.page(target.path)
        except Trouble as trouble:
            self.refuse(404, str(trouble))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            self.refuse(500, f"Something went wrong inside Station. The log has more under {log(traceback.format_exc())}.")

    def first(self, query):
        """A pass opens the door once. What the browser keeps then belongs to this one address, and no other port gets to see it."""
        until, _, said = query.get("k", "").partition(".")
        with self.app.guard:
            fine = hmac.compare_digest(said.encode(), self.word("open", until).encode()) and time.time() < int(until.split("-")[0]) and until not in self.app.used
            if fine:
                self.app.used.add(until)
        if not fine:                               # an old way in, or a made-up one. The way in is always the same: open Station itself
            return self.send(401, "<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                                  "<title>Fullshift Station</title><link rel=stylesheet href=/app.css><main class=stranger><h1>Open Station from its icon.</h1>"
                                  "<p>This page only answers the browser window that Station opened.</p></main></html>", TYPES[".html"])
        activate = escape(self.app.join and self.app.join.visit(self.server.server_address[1]) or "", quote=True)
        self.send(200, f"<!doctype html><html lang=en><meta charset=utf-8><title>Fullshift Station</title><meta name=station data-visit=\"{activate}\" content={self.word('page', self.app.run)} data-files={self.word('files', self.app.run)}>"
                       "<script src=/open.js></script></html>", TYPES[".html"])

    def page(self, path):
        web = place.ROOT / "web"
        if path == "/screens.json":                # every screen in the folder, so adding one means adding one file
            return self.send(200, sorted(one.name for one in (web / "screens").glob("*.js")))
        name = "index.html" if path in ("", "/") else path.lstrip("/")
        file = inside(place.ROOT / "assets", name[6:]) if name.startswith("fonts/") else inside(web, name)
        if not file.is_file() or file.suffix not in TYPES:
            return self.send(404, {"error": "There is nothing here."})
        self.send(200, file.read_bytes(), TYPES[file.suffix])

    def picture(self, name):
        said, _, name = name.partition("/")        # an <img> can send nothing but its address
        if not hmac.compare_digest(said.encode(), self.word("files", self.app.run).encode()):
            return self.refuse(401, "Open Station again from its icon.")
        station = self.app.station
        try:
            data = self._picture(station, name, first=True)
        except PermissionError as error:
            if not _sharing_error(error):
                raise
            # A writer can briefly hold either the photo or its record.
            # Check the station, path and retention again before reading.
            time.sleep(0.02)
            data = self._picture(station, name, first=False)
        self.send(200, data, TYPES[".jpg"])

    def _picture(self, station, name, *, first):
        file = station and station is self.app.station and inside(station.home, unquote(name))
        if not file or file.suffix != ".jpg" or not file.is_file():
            raise Trouble("That picture is not here.")
        if file.relative_to(station.home).parts[0] in ("runs", "older"):
            try:
                run = read_json(file.parent / "run.json", require_read=first)
            except OSError as error:
                if _sharing_error(error):
                    raise
                run = None
            if (not isinstance(run, dict) or retention.due(run)
                    or not isinstance(run.get("withheld", []), list)
                    or any(not isinstance(p, dict) or p.get("file") == file.name for p in run.get("withheld", ()))):
                raise Trouble("That picture is not here.")
        return file.read_bytes()

    def gone(self):
        """Whether the browser hung up while it waited."""
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except (OSError, ValueError):
            return True

    def state(self, query):
        tab = query.get("tab", "page")[:40]
        with self.app.guard:
            seen = self.app.pages[tab] = time.monotonic()
        after = query.get("after")
        mark = self.app.wait(after, 25 if after else 0, self.gone)
        with self.app.guard:
            if mark is None:                       # the window died, or it asks anew: five more seconds for that
                if self.app.pages.get(tab) == seen:
                    self.app.pages[tab] = time.monotonic() - 35
                self.close_connection = True
                return
            if tab in self.app.pages:              # it may have said goodbye while it waited
                self.app.pages[tab] = time.monotonic()
        if after == mark and query.get("unchanged") == "1":
            return self.send(200, {"unchanged": True, "n": mark})
        self.send(200, self.app.state(mark))

    # ------------------------------------------------------------------ POST

    def do_POST(self):
        if not self.allowed_host():
            return self.refuse(403, "Open Station at http://127.0.0.1.")
        if not self.known():
            return self.refuse(401, "Open Station again from its icon.")
        target = urlsplit(self.path)
        name = target.path[5:] if target.path.startswith("/api/") else ""
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self.refuse(400, "Expected a length.")
        if size > 8_000_000:
            return self.refuse(413, "That is too big for Station.")
        try:
            data = self.rfile.read(size)
            if self.headers.get("Content-Type", "").startswith("application/octet-stream"):
                body = {key: values[-1] for key, values in parse_qs(target.query).items()}
                body["data"] = data
            else:
                body = json.loads(data.decode("utf-8")) if data else {}
            if name == "records.export":
                from . import portable
                station = self.app.station
                with portable.bundle(station, body) as (file, length):
                    if station is not self.app.station:
                        raise Trouble("The station changed. Open Records again.")
                    self.headers_for(200, "application/zip", length, [
                        ("Content-Disposition", 'attachment; filename="Fullshift-records.zip"')])
                    shutil.copyfileobj(file, self.wfile, length=128*1024)
                return
            answer = api.call(name, self.app.station, body)
            # An in-progress photo isn't shown until the run finishes. Calling
            # touch for each one makes every tab reload the entire history.
            if name not in ("run.photo", "records.read"):
                self.app.touch()
            self.send(200, {"ok": True, **answer})
        except Trouble as trouble:
            self.send(400, {"error": str(trouble)})
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.refuse(400, "Expected JSON.")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            self.send(500, {"error": f"Something went wrong inside Station. The log has more under {log(traceback.format_exc())}."})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"  # on Windows this would let two programs share the port
    request_queue_size = 64

    def server_bind(self):
        """Without asking the network for this computer's name, as the library does. Where nobody answers that, Station would need half a minute to start."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, request, client_address):
        pass


def bind(port=PORT):
    """The usual port, or the next free one when something else on this computer has it."""
    for choice in [port + n for n in range(10)] + [0]:
        try:
            return Server(("127.0.0.1", choice), Handler)
        except OSError:
            continue
    raise Trouble("No free port on this computer.")


def running():
    """The address of a Station that is already open on this computer, or None. The usual port too, for a disk so full that it could not write down which one it has."""
    known = read_json(place.app_home() / "app.json")
    return next((base for port in dict.fromkeys([known.get("port") if isinstance(known, dict) else None, PORT]) if isinstance(port, int) for base in [_there(port)] if base), None)


def _unused_port(port):
    """On Windows, a refused loopback connection can consume the entire startup probe timeout."""
    try:
        import ctypes
        word32 = ctypes.c_uint32

        class Row(ctypes.Structure):  # Windows MIB_TCPROW
            _fields_ = [(name, word32) for name in ("state", "local", "local_port", "remote", "remote_port")]

        class Table(ctypes.Structure):
            _fields_ = [("count", word32), ("rows", Row * 512)]

        # TCP_TABLE_BASIC_LISTENER (0), IPv4 only. Never reserve the port
        # being opened by a simultaneous launch. No process details or logs.
        table = Table()
        length = word32(ctypes.sizeof(table))
        api = ctypes.WinDLL("iphlpapi.dll", winmode=0x800)  # System32
        status = api.GetExtendedTcpTable(ctypes.byref(table), ctypes.byref(length), 0, socket.AF_INET, 0, 0)
        used = Table.rows.offset + ctypes.sizeof(Row) * table.count
        if status or not used <= length.value <= ctypes.sizeof(table):
            return False
        return all(socket.ntohs(table.rows[i].local_port & 0xffff) != port for i in range(table.count))
    except (AttributeError, ImportError, OSError):
        return False


def _there(port):
    """The address with this port when Station really is there, or None."""
    if sys.platform == "win32" and _unused_port(port):
        return None
    client, once = HTTPConnection("127.0.0.1", port, timeout=1.5), secrets.token_hex(16)
    try:
        client.request("GET", "/alive?n=" + once)  # another program can have that port by now: it gets no pass until it has shown that it is Station
        said = json.loads(client.getresponse().read(4096)).get("it")
        return f"http://127.0.0.1:{port}" if hmac.compare_digest(str(said).encode(), word(_key(), "alive", once, port).encode()) else None
    except (OSError, ValueError, AttributeError, HTTPException):
        return None
    finally:
        client.close()


def address(base):
    """The way in, once and within five minutes. Whoever reads it later, in the list of running programs or in a browser's history, has nothing."""
    until = f"{int(time.time()) + 300}-{secrets.token_hex(4)}"
    return f"{base}/open?k={until}.{word(_key(), 'open', until, urlsplit(base).port)}"


def show(url):
    """The person's own browser. False when this computer has none to open."""
    try:
        return webbrowser.open(url)
    except (OSError, webbrowser.Error):
        return False


def launch(script=None, *, installed=None):
    """Open the page and come back at once. The program that serves it runs on its own, and leaves when nobody needs it.

    On a Mac this also matters for the icon: an app that is still "running" is only brought to the front by a second click,
    never started again, so the one that was clicked has to end.
    """
    there = running()
    if not there:
        # For a just-installed Mac app, start the long-lived server and its
        # camera workers from Applications. Downloads can be moved at once.
        frozen = getattr(sys, "frozen", False)
        command = [str(installed) if frozen and installed else sys.executable]
        if not frozen:
            # The managed script supplies its own import path. The standalone
            # desktop entry relies on Python including its script directory.
            command.extend(["-I", "-B", str(script)] if script else [str(place.ROOT / "desktop.py")])
        command.append("--serve")
        env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
        how = {"creationflags": 0x00000008 | 0x00000200 | 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
        options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **how)
        try:
            program = subprocess.Popen(command, **options)
        except OSError:
            if not (installed and frozen):
                raise
            # A managed Mac can allow the download but restrict Applications.
            program = subprocess.Popen([sys.executable, "--serve"], **options)
        until, ended = time.monotonic() + 30, False
        while not there and not ended and time.monotonic() < until:
            time.sleep(0.1)
            ended = program.poll() is not None     # it also ends when another one is there already
            there = running()
        if not there and shutil.disk_usage(str(Path.home())).free < ROOM:
            raise Trouble("Station did not start, because this computer's disk is full. Make some room, then open it again.")
        if not there:
            raise Trouble(f"Station did not start. The log may say why: {place.app_home() / 'station.log'}")
    show(address(there))
    return there


def _first(seconds=20):
    """(address, None) of a Station that is open already, or (None, a file) that keeps every other one from starting.

    Somebody who presses the icon twice starts two programs at once, and two on one folder would count the same job twice.
    So the second one waits until the first one answers, or is gone."""
    until = time.monotonic() + seconds
    while True:
        there = running()
        if there:
            return there, None
        try:
            place.app_home().mkdir(parents=True, exist_ok=True, mode=0o700)
            return None, hold(place.app_home() / ".one", 0.3)
        except Trouble:
            if time.monotonic() > until:           # it runs and does not answer: better two than none
                return None, None
        except OSError:                            # a disk that takes no file is no reason not to start
            return None, None


def serve(home=None, port=None, ready=None, office=False):
    """Run Station here until it is told to stop or nobody needs it. Returns at once when another one is running.

    `office`: the program came from Fullshift's Office and belongs beside one robot. Somebody has to say which one."""
    there, alone = _first() if port is None else (None, None)
    if there:
        return there
    from . import everything                       # noqa: F401  every module that offers something to the page
    app, home = App(), home or place.home()
    if office:
        join.resume(home)
        app.join = join.of_station(app)
    if home:
        try:
            app.open(place.adopt(home))
        except Exception as problem:               # one damaged folder does not keep Station from starting. The page says what it is, and offers the others
            app.trouble = closed(home, problem)
    server = bind(PORT if port is None else port)
    server.app, app.server, api.running = app, server, app
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        place.app_home().mkdir(parents=True, exist_ok=True, mode=0o700)
        write_json(place.app_home() / "app.json", {"port": server.server_address[1], "pid": os.getpid(), "since": now()}, private=True)
    except OSError:                                # a full disk. The page says so
        log(traceback.format_exc())
    threading.Thread(target=_housekeeping, args=(app,), daemon=True).start()
    if app.join:
        threading.Thread(target=app.join.listen, args=(app.done,), daemon=True).start()
    for seconds, function in api.BACKGROUND:
        threading.Thread(target=_again, args=(app, seconds, function), daemon=True).start()
    if ready:
        ready(app, base)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        app.close()
        server.server_close()
        if (read_json(place.app_home() / "app.json") or {}).get("pid") == os.getpid():
            try:
                (place.app_home() / "app.json").unlink()
            except OSError:
                pass
        let_go(alone)
    return base


def _again(app, seconds, function):
    """One background job. It sees whichever station is open, and a failure waits for its next turn."""
    from .fullshift import outbox
    wake = app.upload if function is outbox else app.done
    last = None
    while True:
        wake.wait(seconds)
        if app.done.is_set():
            return
        if wake is app.upload:
            # Read the queue after clearing. A finish during this batch
            # leaves the event set for the next turn of this same worker.
            wake.clear()
        station = app.station
        if station is None:
            continue
        try:
            function(station)
            last = None
        except Exception:
            text = traceback.format_exc()
            if text != last:                       # the same failure every few seconds is written down once
                log(text)
            last = text


def _watch_pause(app, seconds):
    """Use a folder change to prompt a fresh check, never as evidence of a job.

    The existing periodic checks still handle in-place changes, in-memory
    signals, unsupported filesystems and platforms without kqueue.
    """
    station = app.station
    if (not hasattr(select, "kqueue") or not hasattr(os, "O_DIRECTORY")
            or app.done.is_set() or not station or not app.watched()):
        return app.done.wait(seconds)
    deadline = time.monotonic() + seconds
    try:
        if timing.change_hint(station) is None:
            return app.done.wait(seconds)
        with closing(select.kqueue()) as queue:
            folder = os.open(station.home, getattr(os, "O_EVTONLY", os.O_RDONLY) | os.O_DIRECTORY)
            try:
                event = select.kevent(folder, filter=select.KQ_FILTER_VNODE,
                                      flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR, fflags=select.KQ_NOTE_WRITE)
                queue.control([event], 0, 0)
                # A busy directory mustn't turn this shortcut into a busy loop.
                # After 50 notices per second on average, use the normal checks.
                for _ in range(int(50 * seconds)):
                    left = deadline - time.monotonic()
                    if left <= 0 or app.done.is_set() or app.station is not station:
                        break
                    notices = queue.control([], 1, min(left, 1))
                    if notices:
                        if notices[0].flags & (select.KQ_EV_EOF | select.KQ_EV_ERROR):
                            break
                        with app.changed:
                            app.changed.notify_all()
            finally:
                os.close(folder)
    except (OSError, AttributeError, TypeError, NotImplementedError):
        # A platform may expose only some events, the station can
        # close, or a filesystem can decline the subscription.
        pass
    return app.done.wait(max(0, deadline - time.monotonic()))


def _housekeeping(app):
    """Leave when nobody needs it: no page open, and nothing left to send."""
    from .fullshift import link, unsent
    from .unattended import background
    quiet = 0                                      # seconds, counted here: some computers count the hours they sleep, and then a window has no time to say that it is there
    while not _watch_pause(app, 5):
        app.forget_closed_tabs()
        try:
            busy = app.watched() or bool(app.station and link(app.station)
                                         and (unsent(app.station) or background(app.station)))
        except Trouble:
            busy = False
        quiet = 0 if busy else quiet + 5
        if quiet > QUIET_MINUTES * 60:
            app.server.shutdown()
            return


@api.offer("join.press", needs_station=False)
def press_join(station, body):
    api.running.join.press(body.get("do"))
    return {}


@api.offer("station.make", needs_station=False)
def make_station(station, body):
    home = place.make(body.get("name") or "My station")
    if api.running:
        api.running.open(home)
    Station(home).note("The station was made.")
    return {"path": str(home)}


@api.offer("station.open", needs_station=False)
def open_station(station, body):
    """One of this computer's own. A folder from somewhere else could name anybody's camera."""
    if body.get("path") not in [one["path"] for one in place.known()]:
        raise Trouble("That station is not on this computer.")
    home = place.adopt(body["path"])
    if api.running:
        api.running.open(home)
    return {"path": str(home)}


@api.offer("station.name")
def name_station(station, body):
    name = " ".join(str(body.get("name") or "").split())[:60]
    if not name:
        raise Trouble("Give the station a name.")
    with station.edit() as facts:
        facts["name"] = name
    return {}


@api.offer("page.bye", needs_station=False)
def page_bye(station, body):
    """A window of the page was closed."""
    if api.running:
        with api.running.guard:
            api.running.pages.pop(str(body.get("tab")), None)
    if station:
        runs.closed(station, str(body.get("tab")), body.get("since"), body.get("delayed"))
    return {}


@api.offer("page.trouble", needs_station=False)
def page_trouble(station, body):
    """An error in the page itself, kept in the same log."""
    return {"name": log("page: " + str(body.get("what"))[:4000])}
