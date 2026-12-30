"""Connect this computer to its robot at Fullshift, without a code that anybody types.

The computer makes a key for itself and asks Fullshift's Office to be let in. It gets two words and an address that is good
once, for ten minutes, and its page shows both: the words to read, the address as a picture for a phone. Whoever is signed in
there by a private link says yes: on that phone, in the browser on this same computer, or staff who hear the two words on the
phone. From then on the key is this computer's pass. It is on no page, in no picture and in no download, and the Office keeps
only a fingerprint of it.

Nobody is asked before a person wants it. Nothing here depends on this computer's clock. Nothing here moves an arm.
"""

import os
import platform
import re
import secrets
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import fullshift
from .files import Trouble, hold, let_go, read_json, write_json

EVERY = 3  # seconds between two questions
LOOKED = 60  # so long somebody has been at the page. After that a used-up picture is not replaced
WHOSE = ".whose.json"  # the job that everything in a robot's folder belongs to
CLOCK = 300  # seconds that this computer's clock may be wrong before the page says so


class Join:
    """One computer that wants to be let in.

    `folder` keeps its key while it asks. `linked()` gives the connection that it has, or None. `taken(key, answer)` takes
    over what Fullshift says about its robot, and `gone()` forgets it. `watched()` says whether somebody is at the page.
    """

    def __init__(self, folder, linked, taken, gone, on=False, changed=lambda: None, watched=None):
        self.path, self.linked, self.taken, self.gone, self.changed = Path(folder) / ".join.json", linked, taken, gone, changed
        self.watched = watched or (lambda: time.monotonic() - self.seen < LOOKED)
        self.on, self.wake, self.lock = on or self.path.is_file(), threading.Event(), threading.RLock()
        self.code = self.words = self.why = self.note = self.where = self.receipt = None
        self.number = lambda: None  # whom to call without a phone that can scan
        self.until, self.seen, self.quietly = time.monotonic() + LOOKED, time.monotonic(), None  # nobody is at the page yet

    # ------------------------------------------------------------ for the page

    def look(self):
        """What the page shows, or None when this computer is connected and somebody has seen where."""
        self.seen = time.monotonic()
        with self.lock:
            if self.linked():
                return dict(where=self.where) if self.where is not None else None
            if not self.on:
                return dict(off=True) if fullshift.GIVEN else None
            there = time.monotonic() < self.until
            return dict(words=there and self.words or None, code=there and self.code or None, office=origin(), number=self.number(), why=self.why, note=self.note)

    def press(self, what):
        if what == "start":
            self.on = True
        elif what == "right":
            self.where = None
        elif what == "leave" and self.linked():
            self.leave()
        self.changed()
        self.wake.set()

    def visit(self, port, wait=8):
        """Where the browser goes first, once: is the private link of a visit open in it, then nobody has to press anything."""
        if self.quietly is not None or self.linked() or not self.on:
            return None
        until = time.monotonic() + wait
        while not self.code and not self.why and time.monotonic() < until:
            time.sleep(0.05)
        self.quietly = time.monotonic() if self.code else None
        return self.code and f"{origin()}/join/{self.code}/{port}"

    def receive(self, receipt):
        """The browser on this computer comes back from Fullshift's page. Only Fullshift can tell whether this receipt is good.
        Gives True after the way of `visit`, where the browser still has to be shown the page of this program."""
        # Who comes back is shown the address of this page, which nobody else may know. So only right after it was sent there.
        quietly, self.quietly = self.quietly and time.monotonic() - self.quietly < LOOKED, False
        if re.fullmatch(r"[\w-]{43}", receipt, re.ASCII):
            self.receipt, self.note = receipt, None
        elif not quietly:
            self.note = "Your private link is not open in this browser. Open it here first, or use your phone."
        self.changed()
        self.wake.set()
        return bool(quietly)

    # ------------------------------------------------------------ with the Office

    def listen(self, over):
        """Ask every few seconds until somebody has said yes, for as long as somebody is there to say it."""
        while not over.is_set():
            if self.on and not self.linked():
                if time.monotonic() < self.until or self.watched():
                    self.ask()
                elif self.code:
                    self.code = self.words = None
                    self.changed()
            self.wake.wait(EVERY)
            self.wake.clear()

    def ask(self):
        """One question. After a lost answer the next one says the same again."""
        before = self.code, self.why
        try:
            self.why = self._ask()
        except fullshift.Away as problem:
            self.why = (f"This computer thinks that it is {time.strftime('%B %d, %Y')}. Set its date and time. Then it goes on by itself."
                        if problem.clock else "No answer from Fullshift. Check this computer's internet. Then it goes on by itself.")
        except fullshift.Trouble as problem:
            self.why = str(problem)
        except OSError:
            self.why = "This computer cannot save anything. Check its disk."
        if before != (self.code, self.why) or self.linked():
            self.changed()

    def _ask(self):
        key, receipt = self._key(), self.receipt
        status, answer = fullshift.ask("POST", "/join", key, {"name": platform.node()[:60], **({"receipt": receipt} if receipt else {})}, timeout=8)
        with self.lock:
            if self.linked():
                return None
            if status == 401:  # this key was good once and is not any more
                self._forget()
                return None
            if answer.get("connected") is True and re.fullmatch("[0-9a-f]{64}", str(answer.get("id"))):
                self.where = str(answer.get("where") or "")[:200]
                self.taken(key, answer)
                self._forget()
                return None
            if not re.fullmatch(r"[a-z]{2,12} [a-z]{2,12}", str(answer.get("words"))) or not re.fullmatch(r"[\w-]{22}", str(answer.get("code")), re.ASCII):
                raise fullshift.Away("another answer")
            if self.code != answer["code"]:
                self.code, self.words, self.receipt, self.note = answer["code"], answer["words"], None, None
            self.until = time.monotonic() + min(max(float(answer.get("left") or 0), 0), 600)
            off = time.time() - float(answer.get("now") or time.time())
        return f"This computer's clock is wrong by {_long(abs(off))}. Set it, or its records get wrong times." if abs(off) > CLOCK else None

    def _key(self):
        saved = read_json(self.path) or {}
        if saved.get("office") == fullshift.ADDRESS and re.fullmatch(r"[\w-]{43}", str(saved.get("key")), re.ASCII):
            return saved["key"]
        key = secrets.token_urlsafe(32)
        write_json(self.path, {"key": key, "office": fullshift.ADDRESS}, private=True)
        return key

    def _forget(self):
        self.code = self.words = self.receipt = self.note = None
        self.until = 0.0
        self.path.unlink(missing_ok=True)

    def leave(self):
        """Somebody at this computer says that this is not its robot."""
        try:
            fullshift.ask("POST", "/leave", self.linked()["key"], {}, timeout=8)
        except fullshift.Away:
            raise fullshift.Trouble("No answer from Fullshift, so nothing was changed. Try again in a moment.") from None
        self.where = None
        self.gone()


def origin():
    """The address of the Office's pages."""
    office = urlsplit(fullshift.ADDRESS)
    return f"{office.scheme}://{office.netloc}"


def _long(seconds):
    for size, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= 2 * size:
            return f"{seconds / size:.0f} {name}"


def whose(folder):
    """The job that lies in this folder, or None. An earlier version only wrote it as the name of the station."""
    kept, name = read_json(Path(folder) / WHOSE) or {}, (read_json(Path(folder) / "station.json") or {}).get("name")
    return kept.get("job") or (name if re.fullmatch("FS-[A-F0-9]{12}", str(name)) else None)


def _begin_with_nothing(folder, job):
    """The robot of another job was here before. Its job, lessons, photos, tries, runs and sizes go into a folder of their own, for
    this account only. No program opens that folder, so nothing in it is ever shown to the next site or sent to it."""
    from . import api

    folder, before = Path(folder), whose(folder)
    if before not in (None, job):
        try:
            if api.running and not api.running.done.is_set():
                raise Trouble
            alone = hold(folder / ".robot.lock", 0)
        except Trouble:
            raise Trouble("The robot of before is still open on this computer. Bring its arm back. Then this goes on by itself.") from None
        try:
            there = folder.parent / "before" / f"{time.strftime('%Y-%m-%d %H%M%S')} {before}"
            there.parent.mkdir(exist_ok=True, mode=0o700)
            there.mkdir(mode=0o700)
            # What says whose it is goes last. After a power cut in the middle the rest follows.
            for one in sorted(folder.iterdir(), key=lambda one: ("station.json", WHOSE).index(one.name) if one.name in ("station.json", WHOSE) else -1):
                if one.name not in (".join.json", ".robot.lock"):
                    one.rename(there / one.name)
        finally:
            let_go(alone)
    write_json(folder / WHOSE, {"job": job}, private=True)


def of_robot(folder, changed=lambda: None):
    """For the folder of `station.robot`: its key, which setup it is and its AI are files there."""
    from . import brains

    place = SimpleNamespace(home=Path(folder))

    def taken(key, answer):
        if whose(folder) not in (None, answer.get("job")):  # this program has that folder open
            raise Trouble("This program belongs to another robot. Close it, and start it with a new folder.")
        write_json(place.home / WHOSE, {"job": answer.get("job")}, private=True)
        fullshift.keep(place, key, answer)
        brains.tell(folder, answer.get("setup"))
    return Join(folder, lambda: fullshift.link(place), taken, lambda: brains.forget(folder), changed=changed)


def of_app(folder):
    """For the app, where the folder of the robot is also the station of the program that watches. So one yes connects both."""
    from . import brains, place
    from .facts import Station

    folder, it = Path(folder), of_robot(folder)

    def taken(key, answer):
        _begin_with_nothing(folder, str(answer.get("job")))
        name = os.environ["FULLSHIFT_MANAGED_JOB"] = str(answer.get("job"))
        if not (folder / "station.json").is_file():
            place.make(name, folder)
        _begin(Station(folder), key, answer)
        brains.tell(folder, answer.get("setup"))
    it.taken = taken
    return it


def _begin(station, key, answer):
    from . import jobs

    if not station.job():
        jobs.save(station, {"words": "Complete one job", "title": answer.get("title"), "proof": answer.get("criteria"),
                            "reject": "Any part of the agreed result is missing, held or damaged."})
    fullshift.begin(station, key, answer)


def of_station(app):
    """For the program whose stations are folders. The robot's one is named after its job."""
    from . import place

    linked = lambda: app.station and fullshift.link(app.station)

    def taken(key, answer):
        os.environ["FULLSHIFT_MANAGED_JOB"] = name = str(answer.get("job"))
        home = next((one["path"] for one in place.known() if one["name"] == name), None) or place.make(name)
        _begin(app.open(home), key, answer)
        place.remember(home)
    return Join(place.app_home(), linked, taken, lambda: write_json(fullshift._file(app.station), {}, private=True), on=True,
                changed=app.touch, watched=app.watched)


def resume(home):
    """Which robot this computer belongs to since it was connected. The rest of Station reads it here."""
    there = home and fullshift.link(SimpleNamespace(home=Path(home)))
    if there and there.get("job"):
        os.environ["FULLSHIFT_MANAGED_JOB"] = there["job"]


# What a browser gets that comes back from Fullshift's page. It learns nothing about the page that it belongs to.
BACK = (b"<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Fullshift Station</title>"
        b"<main style='font:500 20px/1.5 system-ui;max-width:26em;margin:16vh auto;padding:20px'><h1>Back at this computer.</h1>"
        b"<p>Go on in the window of Fullshift Station. You can close this one.</p></main></html>")
