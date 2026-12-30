"""The Fullshift app: one icon, one program and one page on the computer beside a robot.

    (nothing)        what the icon does: show the page, and start the program behind it when it does not run yet
    --serve          the program itself, with --open also its page. So a computer starts it after a power cut
    --app            the same inside a window of its own, as on a Mac. It opens no browser, and talks with the window (`Window`)
    --check-build    whether everything was packed into the app
    --measure FOLDER a robot of `own_robots` works something out in a program of its own, so that a Stop can end it

It opens to the right thing by itself. A robot is set up here, or its cable is plugged in: its page (`station.robot`). Something needs a
person, such as an arm that does not answer: that first. Neither: the picture that connects this computer to a site's robot.

The program owns the arm, the cameras and the page, so there is only one of it. STARTING IT, OPENING THE PAGE AND CONNECTING A
ROBOT NEVER MOVE AN ARM: where a hand moves when its arm is connected, a person presses for that first. Closing the page ends
nothing. The program ends when somebody presses "Close Fullshift", when nobody has looked for ten minutes, or when the computer
shuts down, and each time only once no arm stands out where it would fall.

Everything of the app lies in one folder, `~/.local/share/fullshift`: `app.json` says which robot opens, `robots/NAME` is one robot,
`app.log` is for whoever looks after it. Fullshift's own build adds robots that this repository does not have: a module `own_robots`
with a list ROBOTS of `Kind`, and `measure(folder)` for that last word.
"""

import contextlib
import importlib.util
import json
import os
import queue
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path

from . import api, autostart, brains, fullshift, robot, server, setups
from .files import Trouble, hold, let_go, read_json, write_bytes, write_json
from .robot import WEB, Page

ROOT = WEB.parent
QUIET = 10 * 60  # seconds without anybody at the page before a program that nobody asked to stay ends
AGAIN = 20  # seconds between two looks at something that comes back by itself, such as the internet
SILENT = 4  # seconds without a word from the window while an arm moves, after which it is stopped. The window waits as long for a word from here
RESTS = {"ready": "rests", "held": "out", "hands": "out"}  # in every other phase an arm moves, or may at any moment
KEY = "google.key"
GOOGLE = "https://generativelanguage.googleapis.com/v1beta"
# Who thinks for a robot without Fullshift's Office. Dollars for a million tokens in and out, and for repeated text, by
# ai.google.dev/gemini-api/docs/pricing on 29 December 2026.
AI = dict(name="Gemini 4 Helium", kind="gemini", url=GOOGLE, model="gemini-helium", price={"million": [1.5, 7.5], "cached": 0.075}, think="low", points="yx1000")
OUT = "An arm is still out there, and may fall when nobody holds it any more. End the try, or bring the arm back first."


def data():
    return Path(os.environ.get("FULLSHIFT_DATA") or Path.home() / ".local/share/fullshift")


class Left(Exception):
    """The person chose something else, or the program ends."""


@dataclass
class Kind:
    """A robot to choose from. `make(app, folder)` gives it to its page (a `station.robot.Robot`), and asks with `app.step` and
    `app.person` for what has to be there first. It runs in the main thread, because a Mac asks for its cameras only there.
    When it gives words instead, something else was opened, and the page says them. It may show a page of its own meanwhile (`App.getting`)."""

    name: str
    title: str
    words: str
    make: object
    drawn: bool = False  # nothing real is behind it
    folder: Path = None  # where it keeps its things, when that is not `robots/NAME`
    there: object = None  # whether its cable is in this computer now. Then it opens by itself, because opening it moves nothing. See also `App._before`


# ---------------------------------------------------------------- the robots that can be chosen here

def kinds():
    """{name: Kind}, in the order in which the page shows them."""
    found = []
    if importlib.util.find_spec("own_robots"):
        try:
            found += importlib.import_module("own_robots").ROBOTS
        except Exception:  # the page and every other robot go on without them, and the log says why
            print(traceback.format_exc(), flush=True)
    if sys.platform == "linux":  # the makers' software for these arms runs nowhere else
        found += [Kind(name, one["title"], "Behind a closed guard. So far only tried with simulated arms.", _own) for name, one in setups.SETUPS.items() if name != "own"]
    found.append(Kind("fullshift", "The robot of this site", "Fullshift looks after it.", _fullshift))
    found.append(Kind("practice", "Two arms, drawn", "The same page and the real AI, but nothing real moves.", _practice, drawn=True))
    return {one.name: one for one in found}


def _practice(app, folder):
    ai(app, folder)
    return app.step("The drawn arms", lambda: (robot.practice(folder), "They are ready."), (robot.Missing,))


def _own(app, folder):
    """A real robot of a setup that Station knows, without Fullshift's Office."""
    if not (folder / "cell.json").is_file():
        write_json(folder / "cell.json", {"setup": folder.name})
    ai(app, folder)
    return _real(app, folder)


def _fullshift(app, folder):
    """The robot of a site. The Office says which one it is, and which AI thinks for it."""
    def ask():
        answers = brains.ask_office(folder, "ready", [])
        if not brains.linked(folder):
            raise Left  # Fullshift cut this computer off, or another one took its place. The first page shows a new picture
        if not brains.told(folder) and not (folder / "cell.json").is_file():
            raise Trouble("Fullshift has not chosen the setup of this robot yet. Please call Fullshift. I ask again by myself." if answers
                          else "Fullshift does not answer. Is this computer on the internet? I ask again by myself.")
        return None, "It knows this robot." if answers else "It does not answer now. The robot works as before, if its AI can be reached."
    app.step("Fullshift", ask, again=AGAIN)
    if (folder / "station.json").is_file():  # what it still has to send goes out meanwhile
        with contextlib.suppress(Trouble):
            app.watch()
    if importlib.util.find_spec("own_robots"):
        extension = importlib.import_module("own_robots")
        if hasattr(extension, "rehearsal"):
            from urllib.parse import urlsplit
            local = urlsplit(fullshift.ADDRESS)
            if local.scheme != "https" or local.hostname not in ("127.0.0.1","127.0.0.2"):
                raise Trouble("This test build can only use a local simulated installation.")
            return extension.rehearsal(app,folder)
    return _real(app, folder)


def _real(app, folder):
    def connect():
        app.person(connectArms=True, title="Look at the robot.", yes="Yes, connect the arms", words="Do the arms lie folded, are the hands empty, is the guard shut and nobody near? Then connect them. Each hand closes and opens once.")
        app.moves = True  # no other step of this program moves anything
        try:
            return robot.real(folder), "They answer."
        except SystemExit as problem:  # the words of `station.robot` for its own window
            raise Trouble(str(problem)) from None
        finally:
            app.moves = False
    return app.step("The arms", connect)


def ai(app, folder):
    """The AI of a robot without an Office, and its key. The key is typed once, kept for this account only, and goes to its maker."""
    kept = read_json(folder / brains.FILE) or {}
    if kept.get("url") not in (None, AI["url"]):
        return  # somebody chose another one for this robot

    def look():
        path = data() / KEY
        key = path.read_text().strip() if path.is_file() else ""
        if not key:
            key = str(app.person(title="Your Gemini API key.", field="Paste the key", yes="Use this key",
                                 words="It comes from aistudio.google.com/apikey, with billing switched on there. It stays on this computer, for your account only, and goes to Google and to nobody else.") or "").strip()
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise Trouble("That was no key. It is one long word.")
        try:
            brains._open(urllib.request.Request(f"{AI['url']}/models/{AI['model']}", headers={"x-goog-api-key": key}), 15).close()
        except urllib.error.HTTPError as problem:
            if problem.code in (400, 401, 403):
                path.unlink(missing_ok=True)
                raise Trouble("Google does not take this key. A new key can need a minute.") from None
            raise Trouble(f"Google answered {problem.code}. Look again in a minute.") from None
        except OSError:
            if brains.current(folder):  # the page and Stop work without the internet
                return None, "Google does not answer now. Is this computer on the internet?"
            raise Trouble("Google does not answer. Is this computer on the internet?") from None
        write_bytes(path, key.encode())
        brains.keep(folder, dict(AI, key=key))
        return None, f"{AI['name']} takes your key."
    app.step("The AI", look)


# ---------------------------------------------------------------- what else lies on this computer, and what other modules add

def office():
    """The address of the Office, for the few computers where somebody set it up. A site never sees it."""
    there = (read_json(data() / "app.json") or {}).get("office") or (read_json(Path.home() / ".config/fullshift-v2/remote-office.json") or {}).get("origin")
    return there if isinstance(there, str) and there.startswith("https://") else None


def called(value, number):
    """The same words, with the number wherever somebody is told to call Fullshift. Nothing else on a page knows it."""
    if isinstance(value, str):
        return value.replace("all Fullshift", f"all Fullshift ({number})")
    if isinstance(value, dict):
        return {key: one if key in ("job", "approved", "events", "tries") else called(one, number) for key, one in value.items()}  # a person's or an AI's own words
    return [called(one, number) for one in value] if isinstance(value, list) else value


def also(name):
    """`station.join` connects a computer to Fullshift, `station.move` takes an old Office to the website. None where that is not built in."""
    return importlib.import_module(f"{__package__}.{name}") if importlib.util.find_spec(f"{__package__}.{name}") else None


# ---------------------------------------------------------------- the program

class Window:
    """The window of its own around this program. It reads these lines, and nothing else that this program says begins like them:

        The page: http://127.0.0.1:PORT/WORD/
        Arm: rests | moves | out | lost    on every change, and once a second as a sign of life
        Cameras: ask                       a camera is there, and the computer has not been asked yet whether this app may use it
        Open: camera settings              somebody pressed the button for it

    `moves` begins with the press, also while an AI still reads what somebody wrote. `lost`: no Stop reaches the arm any more.
    From the window the line "here" is a sign of life, twice a second. Every other line is a Stop. So are four seconds without a word while an
    arm moves: the window hangs then, and nobody can press Stop there. The end of its lines means that it is gone: a Stop, and the end."""

    def __init__(self, out):
        self.out, self.app, self.here, self.gone = out, None, time.monotonic(), threading.Event()
        self.signs = threading.Thread(target=self._signs, name="signs", daemon=True)
        threading.Thread(target=self._listen, name="window", daemon=True).start()

    def say(self, words):
        with contextlib.suppress(OSError, ValueError):  # a window that is gone takes no more words
            print(words + "\n", end="", file=self.out, flush=True)  # in one piece, whatever else is said at the same moment

    def around(self, app):
        """From now on it is the window of this program."""
        self.app = app
        self.say(f"The page: {app.page.url}")
        self.signs.start()
        if self.gone.is_set():
            app.leave()

    def _listen(self):
        with contextlib.suppress(OSError, ValueError), open(0, "rb", buffering=0, closefd=False) as lines:  # a buffer would be locked when the program ends
            for word in lines:
                if word.strip() == b"here":
                    self.here = time.monotonic()
                elif self.app:
                    self.app.stop()
        self.gone.set()
        if self.app:
            self.app.stop()
            self.app.leave()

    def _signs(self):
        """When these lines stop while an arm moves, the window tells people to cut its power."""
        last, at, since = None, 0, 0
        while not self.app.done.is_set():
            now = self.app.arm()
            if now != last:
                since = time.monotonic()
            if now != last or time.monotonic() - at >= 1:
                last, at = now, time.monotonic()
                self.say(f"Arm: {now}")
            if now == "moves" and time.monotonic() - max(self.here, since) > SILENT:
                since = time.monotonic()
                self.app.stop()
            time.sleep(0.05)

    def bye(self):
        """The last word, before the program lets go of the arm. The window must not believe that it still moves."""
        self.signs.join()
        self.say(f"Arm: {self.app.arm()}")


class App:
    """Which robot is open here, what is still missing, and when this program may end. `run` is the main thread."""

    def __init__(self, window=None):
        self.window = window
        self.kinds, self.steps, self.asks, self.ask, self.answers = kinds(), [], 0, None, queue.Queue()
        self.site = data() / "robots/fullshift"  # the robot of a site that works with Fullshift
        self.wanted, self.joined, self.done = self._before(), False, threading.Event()
        self.aside, self.looked = set(), 0  # robots whose cable is in, but that somebody closed. They wait until it was out
        there = also("join")
        if there:
            there.resume(self.site)
        self.join = there and getattr(there, "of_app", there.of_robot)(self.site)  # how this computer gets connected to Fullshift
        if self.join:
            self.join.number = self.number
            self.join.on = self.join.on or bool(fullshift.GIVEN)
        self.trouble = self.told = self.lock = self.awake = None
        self.leaving = self.other = self.again = self.cut = self.moves = False
        self.getting = None  # what shows a page of its own until its robot is ready: `get(path)`, None for what it does not have, and `post(path, body)`
        self.seen = time.monotonic()
        self.page = Front(self)

    robot = property(lambda self: self.page.robot)

    def _before(self):
        """What was open the last time. A robot of somebody's own that was used on this computer before opens without its cable too: its page
        says what to plug in. A drawn one looks like the real one, so it does not come back where there is such a robot, or one is plugged in."""
        last, own = self.saved("open"), [one for one in self.kinds.values() if one.there]
        used = next((one.name for one in own if one.folder and (one.folder / "cell.json").is_file()), None)
        if last and not (last in self.kinds and self.kinds[last].drawn and (used or any(one.there() for one in own))):
            return last
        return used

    # ------------------------------------------------------------ for whoever gets a robot ready

    def step(self, name, look, missing=(), again=None, without=None):
        """Do one thing, and show on the page how it went. `look` gives (what it found, words). When it raises a Trouble or one of
        `missing`, the page shows its words and this waits for "Look again", or for `again` seconds (or what it gives as a function, None
        for not by itself). `without` is a second button that goes on all the same, and then this gives None."""
        row = dict(name=name, how="doing", words="")
        self.steps.append(row)
        while True:
            try:
                found, words = look()
                row.update(how="there")
                print(f"{name}: {words}", flush=True)  # what it found is for the log. The page only says that it is there
                return found
            except (Trouble, *missing) as problem:
                row.update(how="missing", words=str(problem))
            if self.person(again() if callable(again) else again, yes="Look again", without=without) == "without":
                return row.update(how="left out")
            row.update(how="doing", words="")

    def person(self, wait=None, **ask):
        """Ask the person at the page and wait for the answer: `title`, `words`, `yes` for the button, `checks` to tick before it, `field`
        for one secret word. None when nobody answered within `wait` seconds."""
        self.asks += 1
        self.answers, self.ask, until = queue.Queue(), dict(ask, id=self.asks), time.monotonic() + (wait or 1e9)
        try:
            while time.monotonic() < until:
                self.stay()
                with contextlib.suppress(queue.Empty):
                    return self.answers.get(timeout=0.2)
        finally:
            self.ask = None

    def stay(self, seconds=0):
        """Wait a moment while a robot gets ready, or end that when nobody wants it any more."""
        time.sleep(seconds)
        if self.leaving or self.other or self.cut or self._alone():
            raise Left

    # ------------------------------------------------------------ the main thread

    def run(self):
        if getattr(self, "background", False):
            from .site_account import Site
            Site(self).start()
        if self.join:
            threading.Thread(target=self.join.listen, args=(self.done,), name="join", daemon=True).start()
            threading.Thread(target=self._still, name="still", daemon=True).start()
        while not self._over():
            if self.other and self.safe():
                self._close()
                self.aside.add(self.wanted)
                self.wanted = None
            elif self.again and self.safe():  # its plug was pulled out at rest, so it gets ready anew
                self._close()
            self.other = self.again = False
            joined, self.joined, self.cut = self.joined, brains.linked(self.site), False
            if joined and not self.joined and self._watched():  # nothing of this robot is open any more when the next one comes
                api.running.server.shutdown()
            if self.robot and self.wanted == "fullshift" and not self.joined and self.safe():
                self._close()
                self.wanted = None
            if self.joined and not joined:  # its page says from now on where this computer belongs
                if getattr(self.join, "where", None) is not None:
                    self._remember(place=self.join.where)
                    self.join.press("right")
                if not getattr(self, "background", False) and not self.saved("starts"):  # once. Who does not want it says so in the settings of the computer
                    self._remember(starts=True)
                    with contextlib.suppress(Trouble, OSError):
                        autostart.turn(True)
                self.wanted = self.wanted or "fullshift"
            if getattr(self, "background", False):
                if not self.joined and not self.robot:
                    self.wanted = None
            elif not self.wanted:
                self._plugged()
            if self.wanted and not self.robot:
                self._open(self.kinds.get(self.wanted))
            time.sleep(0.2)
        self.done.set()
        if self.window:
            self.window.bye()
        self._close()

    def _still(self):
        """Whether a site's robot that waits for a person still belongs to this computer. An open one asks by itself."""
        next_check = time.monotonic() + AGAIN
        while not self.done.wait(min(AGAIN, robot.SOON)):
            if self.joined and not self.robot:
                if not (self.site / ".managed-job").is_file() and time.monotonic() < next_check:
                    continue
                next_check = time.monotonic() + AGAIN
                brains.ask_office(self.site, "ready", [])
                self.cut = not brains.linked(self.site)

    def _plugged(self):
        """The one robot whose cable is in opens without a question."""
        if time.monotonic() - self.looked < 1:
            return
        there = {one.name for one in self.kinds.values() if one.there and one.there()}
        self.aside, self.looked = self.aside & there, time.monotonic()
        if len(there - self.aside) == 1:
            (self.wanted,) = there - self.aside

    def _over(self):
        """Whether to end now. Somebody asked for it, or nobody needs this any more, and nothing can fall."""
        safe = self.safe()
        self.leaving = self.leaving or safe and self._alone() and self.arm() != "out"
        self._keep_awake(not safe)
        if self.leaving and not safe:
            self.robot.stopped.set()  # a try ends and the arms go home. What is on hold waits for a person, however long that takes
        return self.leaving and safe

    def _alone(self):
        """Nobody has looked for a while, and this is not the computer of a robot that works for its site. A window counts as somebody."""
        return not getattr(self, "background", False) and not self.window and time.monotonic() - self.seen > QUIET and self.wanted != "fullshift" and not autostart.on() and not self._watched()

    @staticmethod
    def _watched():
        """Whether the older program (`watch`) runs in here. It ends by itself once its page is closed and everything is sent."""
        return bool(api.running and not api.running.done.is_set())

    def safe(self):
        return not self.robot or self.robot.safe()

    def _open(self, kind):
        self.steps, self.trouble, self.told, self.getting = [], None, None, None
        try:
            if not kind:
                raise Trouble("This version of Fullshift does not know the robot that was open here.")
            folder = kind.folder or data() / "robots" / kind.name
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            try:
                self.lock = hold(folder / ".robot.lock", 0)  # the same one as `station.robot`: two programs must never command the same arm
            except Trouble:
                raise Trouble("Another program on this computer has this robot open. Close that one first, then press Open.") from None
            made = kind.make(self, folder)
            if isinstance(made, str):
                self.told = made
                self._remember(open=None)
                raise Left
            made.join = None  # one page asks to be connected, and that is the app's
            made.listen()
            made.join = self.join if kind.name == "fullshift" else None
            self._remember(open=kind.name)
            self.page.robot = made
            return
        except Left:
            pass
        except (Trouble, ValueError, OSError) as problem:
            self.trouble = str(problem)
        except (Exception, SystemExit) as problem:
            print(traceback.format_exc(), flush=True)
            self.trouble = str(problem) if isinstance(problem, SystemExit) else f"Something went wrong in this program. More is in {data() / 'app.log'}"
        self._close()
        self.aside.add(self.wanted)
        self.wanted = None

    def _close(self):
        """Let go of the robot. Only called when nothing can fall."""
        made, self.page.robot, self.steps, self.getting = self.robot, None, [], None
        if made:
            made.quit()
        self.lock = let_go(self.lock)

    @staticmethod
    def saved(name):
        return (read_json(data() / "app.json") or {}).get(name)

    def _remember(self, **change):
        write_json(data() / "app.json", {**(read_json(data() / "app.json") or {}), **change}, private=True)

    def _keep_awake(self, wanted):
        """While an arm stands out there this computer does not go to sleep by itself, and a Linux one does not shut down either. The tool
        that sees to it ends with this program, however that ends."""
        me = str(os.getpid())
        tools = {"darwin": ["/usr/bin/caffeinate", "-i", "-s", "-w", me],
                 "linux": ["systemd-inhibit", "--what=shutdown:sleep:idle", "--who=Fullshift Station", "--why=A robot arm would fall", "tail", "--pid=" + me, "-f", "/dev/null"]}
        if wanted and self.awake is None and sys.platform in tools:
            self.awake = False
            with contextlib.suppress(OSError):
                self.awake = subprocess.Popen(tools[sys.platform], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif not wanted and self.awake is not None:
            if self.awake:
                self.awake.terminate()
                self.awake.wait()
            self.awake = None

    def leave(self, *_):
        """The computer shuts down, or somebody ended this program from outside. See `_over`."""
        self.leaving = True

    # ------------------------------------------------------------ for the window

    def tell(self, words):
        if self.window:
            self.window.say(words)

    def stop(self):
        if self.robot:
            self.robot.stop()

    def arm(self):
        """How the arm is, in one of the four words of `Window`. Asking for its `state` would count as a page that somebody looks at."""
        robot = self.robot
        if not robot:
            return "moves" if self.moves else "rests"
        if getattr(getattr(robot, "arm", None), "fault", None) and not robot.fresh and robot.broken in (None, "lost"):
            return "lost"  # no Stop reaches it any more, and it may still be on its way
        if robot.front.now:
            return "moves"  # somebody has pressed. An AI still reads what they wrote, and then it goes at once
        return "rests" if robot.front.hangs() else RESTS.get(robot.phase, "moves")  # nobody has to bring one back that lay there before the program began

    # ------------------------------------------------------------ for the page

    def number(self):
        """The number of Fullshift: as the Office said it last, or as it was built in."""
        return brains.people(self.site).get("fullshift") or (read_json(ROOT / "office.json") or {}).get("phone")

    def old(self):
        """The Office of the earlier app on this computer, until somebody says that it is on the website now."""
        there = None if self.saved("moved") or not also("move") else also("move").state()
        return there and dict(there, opened=bool(self.saved("opened")))

    def _offered(self, one):
        """What the page lets somebody choose. At a site only its own robot, and an arm that somebody closed while its cable is in."""
        return self.joined if one.name == "fullshift" else not fullshift.GIVEN or one.name in self.aside

    def state(self):
        self.seen, home = time.monotonic(), not self.wanted and not self.robot
        return dict(on="robot" if self.robot else "setup" if self.getting else "home", choices=[dict(name=one.name, title=one.title, words=one.words, drawn=one.drawn) for one in self.kinds.values() if self._offered(one)],
                    own=any(one.there for one in self.kinds.values()), number=self.number(),
                    chosen=self.wanted and getattr(self.kinds.get(self.wanted), "title", None), site=self.wanted == "fullshift", place=self.saved("place") if self.joined else None,
                    steps=self.steps, moves=self.moves, ask=self.ask, trouble=self.trouble, told=self.told, leaving=self.leaving and self.safe(), silent=self.joined and fullshift.silent, office=office(), move=self.old(),
                    visit=self.join.visit(self.page.server.server_port, 0) if self.join and home and not self.window else None, join=self.join.look() if self.join and home else None)

    def post(self, path, body):
        if path == "answer":
            if self.ask and body.get("id") == self.ask["id"]:
                self.answers.put(body.get("value") or True)
        elif path == "choose":
            if self.wanted or self.robot or body.get("name") not in self.kinds:
                raise Trouble("Another robot is open already.")
            self._remember(open=body["name"])
            self.wanted = body["name"]
        elif path == "other":
            if not self.safe():
                raise Trouble(OUT)
            self._remember(open=None)
            self.other = True
        elif path == "leave":  # somebody at this computer says that this is not its robot
            if not self.safe():
                raise Trouble(OUT)
            self.join.press("leave")
            self._remember(open=None, starts=None)
            autostart.turn(False)
            self.other = True
        elif path == "watch":
            return {"open": self.watch()}
        elif path == "quit":
            if not self.safe():
                raise Trouble(OUT)
            if self._watched() and api.running.watched():
                raise Trouble("Work is being watched in another window of Fullshift. End that and close its window first.")
            self.leaving = True
        else:
            raise FileNotFoundError
        return self.state()

    def watch(self):
        """The older program that watches work through cameras in the browser, with its photos, shifts and records. It runs in here."""
        there, up = server.running(), threading.Event()
        if not there:
            given = dict(home=self.site if (self.site / "station.json").is_file() else None, ready=lambda *_: up.set())
            threading.Thread(target=server.serve, kwargs=given, name="watch", daemon=True).start()
            up.wait(20)
            there = server.running()
        if not there:
            raise Trouble("The cameras' page did not start. Try once more.")
        return server.address(there)


class Front(Page):
    """The robot's page once there is one, and before that the app's own. Everything of the app itself lies under `app`."""

    MINE = {"home.css": "text/css", **dict.fromkeys(("home.js", "foot.js", "join.js", "qrcode.js", "move.js"), "text/javascript")}
    join = property(lambda self: getattr(self.robot, "join", None) or self.app.join)  # who gets it when the browser comes back from Fullshift

    def __init__(self, app, port=0):
        self.app = app
        super().__init__(None, port)

    def get(self, path, data_):
        return self._say(self._get, path, data_)

    def post(self, path, data_):
        return self._say(self._post, path, data_)

    def _say(self, act, path, data_):
        """An answer, with the number wherever it says to call Fullshift."""
        try:
            kind, found = act(path, data_)
        except Trouble as problem:
            raise Trouble(called(str(problem), self.app.number()) if self.app.number() else str(problem)) from None
        if kind == "application/json" and b"all Fullshift" in found and self.app.number():
            found = json.dumps(called(json.loads(found), self.app.number())).encode()
        return kind, found

    def _get(self, path, data_):
        if path == "app":
            return "application/json", json.dumps(self.app.state()).encode()
        if path == "way-in":  # for the icon, see `show`
            return "application/json", json.dumps({"open": self.way_in()}).encode()
        if path in self.MINE:
            return self.MINE[path], (WEB / path).read_bytes()
        own = not self.robot and self.app.getting
        there = own and own.get(path)
        if path == "" and not self.robot and not there:
            return "text/html; charset=utf-8", (WEB / "home.html").read_bytes()
        if not self.robot and not there and path not in robot.FILES:
            raise FileNotFoundError
        kind, found = there or super().get(path, data_)
        if path == "":
            found = found.replace(b"</head>", b'<link rel="stylesheet" href="home.css">\n<script type="module" src="foot.js"></script>\n</head>')
        elif path == "state" and not there:
            found = json.dumps(dict(json.loads(found), app=True, place=self.app.saved("place") if self.app.joined else None)).encode()
        return kind, found

    def _post(self, path, data_):
        first, _, rest = path.partition("/")
        there = self.app if first == "app" else also("move") if first == "move" else None
        if there or path == "join" and self.app.join and not self.robot:
            body = json.loads(data_ or b"{}")
            if not isinstance(body, dict):
                raise Trouble("Expected one JSON object.")
            if there:
                answer = there.post(rest, body)
                if first == "move" and rest in ("open", "done"):  # only a person can say that everything is there. Until then the way back stays
                    self.app._remember(**{"opened" if rest == "open" else "moved": True})
                    answer["move"] = self.app.old()
                return "application/json", json.dumps(answer).encode()
            self.app.join.press(body.get("do"))
            return "application/json", json.dumps(self.app.state()).encode()
        own = self.app.getting
        if not self.robot and own:
            return "application/json", json.dumps(own.post(path, json.loads(data_ or b"{}"))).encode()
        if not self.robot:
            raise FileNotFoundError
        if path in ("start", "first", "show", "batch") and self.app.leaving:  # nobody could stop what begins now
            raise Trouble("I was closed. Please open me again.")
        if path in ("start", "first", "back", "batch") and hasattr(self.robot, "press"):  # it wants to know when somebody pressed
            self.robot.press()
        return super().post(path, data_)


# ---------------------------------------------------------------- starting

def running():
    """The address of the page when the program runs already, or None."""
    url = (read_json(data() / ".here.json") or {}).get("url")
    if not url:
        return None
    try:
        with brains.HERE.open(url + "app", timeout=2) as answer:
            return url if "choices" in json.loads(answer.read(1_000_000)) else None
    except (OSError, ValueError):
        return None


def show(there):
    """The page of the program that runs, in the browser. Its lasting address stays out of the browser's command line, see `Page.way_in`."""
    try:
        with brains.HERE.open(there + "way-in", timeout=5) as answer:
            return server.show(json.loads(answer.read(1000))["open"])
    except (OSError, ValueError, KeyError):
        raise Trouble("Fullshift does not answer. Open it once more.") from None


def launch():
    """The icon. On a Mac an app that still runs is only brought to the front by a second click, so the one that was clicked ends."""
    there = running()
    if not there:
        words = autostart.command()[:-1]  # without --open: this one shows the page
        how = {"creationflags": 0x00000008 | 0x00000200 | 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
        program = subprocess.Popen(words, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}, **how)
        until = time.monotonic() + 120  # the first time a Mac looks through the whole app
        while not there and program.poll() is None and time.monotonic() < until:
            time.sleep(0.2)
            there = running()
        there = there or running()  # it also ends when another one was quicker
    if not there:
        full = shutil.disk_usage(str(Path.home())).free < server.ROOM
        raise Trouble("Fullshift did not start, because this computer's disk is full. Make some room, then open it again." if full
                      else f"Fullshift did not start. This file may say why: {data() / 'app.log'}")
    if not show(there):
        raise Trouble("Fullshift runs, but this computer has no browser to show its page.")


def alone(browser, window):
    """The lock of the one program. None when it runs already: then `browser` shows its page. But a window takes the place of a program without
    one, such as that of an earlier version. It asks it to end, as "Close Fullshift" does. While an arm is out there that one refuses, and its
    page has the Stop and the way back. So that page opens in the browser, and the window waits."""
    shown = False
    while True:
        try:
            return hold(data() / ".app.lock", 2)
        except Trouble:
            there = running()
        if browser and there:
            show(there)
        if not window or window.gone.is_set():
            return None
        try:
            if there:
                brains.HERE.open(urllib.request.Request(there + "app/quit", b"{}"), timeout=5).close()
        except urllib.error.HTTPError:
            shown = shown or show(there)
        except OSError:
            pass  # it is ending already


def serve(browser=False, window=None, background=False):
    """The program behind the page, until nobody needs it. Returns at once when it runs already."""
    data().mkdir(parents=True, exist_ok=True, mode=0o700)
    only = alone(browser, window)
    if not only:
        return
    if not background and autostart.on():  # the app may lie somewhere else since then
        with contextlib.suppress(Trouble, OSError):
            autostart.turn(True)
    app = App(window)
    if background:
        app.background = True
        app.wanted = None  # never auto-select a USB device or a standalone robot
    threading.Thread(target=app.page.server.serve_forever, daemon=True).start()
    write_json(data() / ".here.json", {"url": app.page.url, "pid": os.getpid()}, private=True)
    for name in ("SIGINT", "SIGHUP", "SIGTERM"):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), app.leave)
    if window:
        window.around(app)
    if browser:
        webbrowser.open(app.page.way_in())
    try:
        app.run()
        if not window:
            time.sleep(1.5)  # the page hears that it was the last answer
    finally:
        (data() / ".here.json").unlink(missing_ok=True)
        app.page.server.shutdown()
        let_go(only)


def ask_for_cameras_anew():
    """Without the signature of a paid Apple account a Mac ties the leave to use the cameras to one exact build. It then refuses the next
    build without a question, while its settings still show the app as allowed. So after a change it is told to forget, and asks again."""
    build = f"{sys.executable} {os.stat(sys.executable).st_mtime:.0f}"
    known = read_json(data() / "app.json") or {}
    if known.get("build") != build:
        write_json(data() / "app.json", {**known, "build": build}, private=True)
        subprocess.run(["/usr/bin/tccutil", "reset", "Camera", autostart.NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)


def certificates():
    """A packed Python on a Mac knows no authority of the internet by itself, and then no AI and no Office can be asked."""
    if not ssl.create_default_context().cert_store_stats()["x509_ca"]:
        with contextlib.suppress(ImportError):
            import certifi

            os.environ["SSL_CERT_FILE"] = certifi.where()
            brains.OPENER = urllib.request.build_opener(brains._Stay)  # the one from before trusts nobody, and every AI would seem to be away


def check():
    """Used once after every build: whether the app starts, and whether everything that it needs was packed."""
    import desktop

    desktop.check()  # the older program, which comes with the app
    import cv2
    import mujoco
    import PIL.Image
    import serial

    if sys.platform == "linux":  # what `station.setups` and `station.eyes` load only once a real arm or camera is there
        import i2rt.motor_config_tool.dm_motor_registers
        import i2rt.robots.get_robot
        import pyrealsense2  # noqa: F401
    for one in (ssl.create_default_context(), *(getattr(way, "_context", None) for way in brains.OPENER.handlers)):
        assert one is None or one.cert_store_stats()["x509_ca"], "No authority of the internet is known. No AI could be asked."
    with tempfile.TemporaryDirectory() as folder:
        os.environ["FULLSHIFT_DATA"] = folder
        app = App()
        threading.Thread(target=app.page.server.serve_forever, daemon=True).start()
        for name in ("", "home.js", "foot.js", "ui.js", "app.css", "app"):
            with brains.HERE.open(app.page.url + name, timeout=20) as answer:
                assert answer.read(), f"{name} is empty"
        cell = robot.practice(Path(folder) / "practice")  # the arms' own model and physics
        try:
            draws = f"It draws the arms ({len(cell.eyes.look()['above'])} bytes)."
        except ImportError:  # something was not packed
            raise
        except Exception as problem:  # a build machine without a graphics card, for example
            draws = f"This computer cannot draw the arms: {problem}"
        cell.quit()
        app.page.server.shutdown()
        if importlib.util.find_spec("own_robots"):
            importlib.import_module("own_robots").check()
    print(f"The app is complete: {', '.join(app.kinds)}. OpenCV {cv2.__version__}, MuJoCo {mujoco.__version__}, Pillow {PIL.__version__}, pyserial {serial.__version__}. {draws}")


def main(words):
    os.umask(0o077)  # keys, jobs and pictures are for this account only
    if "--measure" in words:
        return importlib.import_module("own_robots").measure(Path(words[-1]))
    if getattr(sys, "frozen", False) and sys.platform == "linux":  # the browser that opens the page needs its own libraries, not the app's
        os.environ.pop("LD_LIBRARY_PATH", None)
        if os.environ.get("LD_LIBRARY_PATH_ORIG"):
            os.environ["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
    if sys.platform == "linux":
        os.environ.setdefault("MUJOCO_GL", "egl")  # the drawn arms need no window of their own
    certificates()
    if "--check-build" in words:
        log = data() / "app.log"
        try:
            return check()
        except Exception:  # a packed Windows app would stop at a window that nobody on a build machine closes
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(traceback.format_exc(), encoding="utf-8")
            print(traceback.format_exc(), flush=True)
            sys.exit(1)
    if "--install-service" in words:
        from .site_account import install
        camera = words[-1] == "--enable-site-view"
        args = words[:-1] if camera else words
        if args[0] != "--install-service" or len(args) > 2:
            sys.exit("Use --install-service [local key device] [--enable-site-view].")
        try:
            return install(args[1] if len(args) > 1 else "", camera)
        except (Trouble, OSError, subprocess.SubprocessError) as problem:
            sys.exit(str(problem))
    if "--background" in words and (words != ["--serve", "--background"] or sys.platform != "linux"):
        sys.exit("Use --serve --background on the dedicated Linux Station.")
    if "--serve" in words or "--app" in words:
        window = Window(sys.stdout) if "--app" in words else None  # before anything else is printed somewhere else
        data().mkdir(parents=True, exist_ok=True, mode=0o700)
        if getattr(sys, "frozen", False):  # it has no window to print to
            path = data() / "app.log"
            if sys.platform == "darwin":
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    ask_for_cameras_anew()
            sys.stdout = sys.stderr = path.open("w" if path.is_file() and path.stat().st_size > 2_000_000 else "a", encoding="utf-8", buffering=1)
        if "--background" in words:
            return serve(background=True)
        return serve("--open" in words, window)
    try:
        if getattr(sys, "frozen", False) and sys.platform == "linux":
            if not running():  # never under the feet of a program that runs from there
                with contextlib.suppress(Trouble, OSError):  # a full disk, for example: then it runs from where it is
                    there = autostart.settle(data() / "program")
                    if there:
                        return subprocess.Popen([str(there)], start_new_session=True, env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})
            with contextlib.suppress(Trouble, OSError):
                autostart.menu()
        launch()
    except Trouble as trouble:
        import desktop

        desktop.tell(str(trouble), note)
        sys.exit(1)


def note(text):
    with contextlib.suppress(OSError), (data() / "app.log").open("a", encoding="utf-8") as file:
        file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
