"""The front of the robot's page: one sentence and one press.

`station.robot` and `station.desk` move the arms, and this moves nothing. It takes the sentence, lets the AI fill in the rest
(`station.fill`) and then presses the same Start that has always been there, once, for the person who pressed. It keeps an
earlier job with its lessons aside when somebody writes another one, and says in plain words what goes on (`station.plain`).
"""

import difflib
import re
import threading
import time
import zipfile

from . import brains, fill, plain
from .files import Trouble, read_json, write_json
from .jobfile import MOST, _parts

FILE = ".filled.json"  # for which sentence the AI filled in what, and what that cost
ASIDE, KEPT = "jobs", 40  # earlier jobs, each as the file that travels to other robots
ALIKE = 0.5  # sentences that share this much are the same job said better. Its lessons and photos stay
IDLE = 30 * 60  # seconds without a movement, after which somebody looks again before the next one
PAGE = 10  # seconds since the page last asked: who pressed Start and left does not want it any more
LOOK = "Look first that nobody is near, then tick it and press Start."


class Front:
    def __init__(self, robot):
        self.robot, self.home, self.now = robot, robot.home, False  # `now`: somebody pressed Start, and the AI still reads the sentence
        self.trouble = self.reader = self.looked = None
        self.desk = hasattr(robot, "ais")  # somebody's own arm, with their own account at an AI
        self.tried = ("", "")  # what the last press was for, and the newest try before it: only what came after that is news

    # ------------------------------------------------------------ the sentence

    def words(self, do, other=False):
        """Somebody wrote what it should do. `other` when they said themselves that it is something else than before."""
        do = re.sub(r"(?m)^#+\s*", "", str(do or "").replace("\r", "")).strip()  # as `JobFile.write` keeps it
        if not do or len(do) > MOST["do"]:
            raise Trouble(f"Keep this to {MOST['do']} characters." if do else "Say first what it should do.")
        with self.robot.lock:
            self._still()
            job = self.robot.job.read()
            if do != job["do"]:
                again = self._earlier(do)
                if other or again or _alike(do, job["do"]) < ALIKE:
                    self._aside(job)
                    self._empty()
                    if again:
                        self.robot.job.unpack(again.read_bytes())
                        again.unlink()
                    else:
                        self.robot.job.write(do=do)
                    job = None
                else:  # what the AI had filled in belonged to the other sentence. What a person wrote stays until the AI has read both
                    self.robot.job.write(do=do, **{key: "" for key, text in self._wrote().items() if text == job[key]})
                self.trouble = None
            self._read(job)

    def _read(self, before):
        """Let the AI read a new sentence, once, and without holding anybody up."""
        job, brain = self.robot.job.read(), self.robot.fixed or self._brain()
        if self._known().get("do") == job["do"] or job["right"] and (not before or before["do"] == job["do"]) or not fill.can(brain):
            return
        reader = self.reader = threading.Thread(target=self._fill, args=(brain, job["do"], before if before and before["do"] != job["do"] else None),
                                                name="reader", daemon=True)
        reader.start()

    def _fill(self, brain, do, before):
        begun, row = time.monotonic(), dict(do=do, wrote={}, usd=None)
        try:
            found, tokens = fill.fill(brain, do, before, self.robot.over)
            row["usd"] = brains.cost(brains.price(self.home), {"tokens": list(tokens[:2]), "cached": (*tokens, 0)[2]}, time.monotonic() - begun)
        except fill.NoSheet as problem:
            print(f"The AI did not fill in the job ({problem}).", flush=True)
            return  # it may be asked again at the next Start
        with self.robot.lock:
            job, old = self.robot.job.read(), self._wrote()
            if job["do"] != do:  # somebody wrote on
                return
            # A person's own words count more than the AI's, unless they were for another sentence.
            # One round is written down only where a robot works in rounds. Elsewhere an AI would take it for the whole job.
            parts = found if self.robot.batch.rounds else {key: text for key, text in found.items() if key not in ("round", "over")}
            row["wrote"] = {key: text for key, text in parts.items() if text and (job[key] in ("", "New job") or before or job[key] == old.get(key))}
            if self.robot.phase == "ready":
                self.robot.job.write(**row["wrote"])
                write_json(self.home / FILE, row, private=True)

    # ------------------------------------------------------------ Start

    def start(self, do=None, other=False, clear=False, on=False):
        """The one press. A person has looked, once in each session, and everything after that is for the program to do. `on` goes on
        with the row of rounds that had stopped."""
        robot = self.robot
        with robot.lock:
            self._still()
            if do is None and not robot.job.read()["do"]:
                raise Trouble("Say first what it should do.")
            if robot.phase != "ready":
                raise Trouble(robot.trouble or "It is not ready yet.")
            if not self.clear() and clear is not True:
                raise Trouble(LOOK)
            self.words(robot.job.read()["do"] if do is None else do, other)
            self.trouble, self.now, stopped = None, True, threading.Event()
            robot.stopped = stopped  # what Stop sets on every robot
        if self.reader and self.reader.is_alive():
            threading.Thread(target=self._after, args=(self.reader, stopped), name="start", daemon=True).start()
        else:
            self._go(stopped, on)

    def _after(self, reader, stopped):
        """Start as soon as the AI has read the sentence, or without that when it takes too long."""
        until = time.monotonic() + fill.WAIT
        while reader.is_alive() and time.monotonic() < until and not stopped.is_set():
            time.sleep(0.05)
        gone = time.monotonic() - getattr(self.robot, "seen", time.monotonic()) > PAGE
        if gone or stopped.is_set() or self.robot.over.is_set():
            self.trouble, self.now = "The page was closed, so nothing has started." if gone else None, False
            return
        try:
            self._go(stopped)
        except (Trouble, ValueError, OSError) as problem:
            self.trouble = str(problem)

    def _go(self, stopped, on=False):
        """Without the lock: arms that have to be connected again take some seconds, and the page and its Stop go on meanwhile.
        Whether this is one try or a row of rounds until nothing is left is for the program to know (`station.batch`)."""
        tried, batch = (self.robot.job.read()["do"], max((f.name for f in (self.home / "tries").glob("*-*-*")), default="")), self.robot.batch
        try:
            if on or not batch.missing():
                batch.start(on)
            else:
                self.robot.start()
            self.looked, self.tried = time.monotonic(), tried
            if stopped.is_set():  # in the very moment in which it started
                self.robot.stop()
        finally:
            self.now = False

    def clear(self):
        """Whether somebody has looked in this session."""
        return self.looked is not None and time.monotonic() - self.looked < IDLE

    def _still(self):
        if self.now or self.robot.phase not in ("ready", "held", "hands"):
            raise Trouble("Wait until it has finished.")

    # ------------------------------------------------------------ earlier jobs

    def _aside(self, job):
        """Keep it as a file that `Open a job file` takes, too."""
        if not job["do"]:
            return
        folder = self.home / ASIDE
        folder.mkdir(exist_ok=True)
        (folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{time.monotonic_ns() % 10**6:06d}.zip").write_bytes(self.robot.job.pack())
        for old in sorted(folder.glob("*.zip"))[:-KEPT]:
            old.unlink()

    def _empty(self):
        job = self.robot.job
        for name in job.photos():
            job.photo(name).unlink()
        job.path.unlink(missing_ok=True)

    def _earlier(self, do):
        """The file of a job that was done here before in the same words."""
        for path in sorted((self.home / ASIDE).glob("*.zip"), reverse=True):
            try:
                with zipfile.ZipFile(path) as pack:
                    if _plain(_parts(pack.read("job.md").decode("utf-8"))["do"]) == _plain(do):
                        return path
            except (KeyError, ValueError, OSError, zipfile.BadZipFile):
                continue

    # ------------------------------------------------------------ for the page

    def state(self, tries, job):
        """What the front shows. No price and no name of an AI."""
        robot, row = self.robot, tries[-1] if tries else {}
        if robot.phase not in ("ready", "held", "hands") and self.looked is not None:
            self.looked = time.monotonic()
        over = None
        if row and self.tried[0] == job["do"] and row["id"] > self.tried[1] and robot.phase == "ready" and not self.now and not row.get("batch"):
            over = plain.over(row, self.desk, robot.events)
        wrote, why = self._wrote(), None  # None: what the robot itself says. An empty text: nothing
        if row and robot.phase == "held" and robot.trouble and robot.trouble == row.get("note"):
            why = plain.over(row, self.desk)["words"]
        line = plain.line(robot.events) if robot.phase == "running" else "Reading what you wrote" if self.reader and self.reader.is_alive() else "Getting ready"
        return dict(clear=self.clear(), reading=self.now, line=line, over=over,
                    trouble=self.trouble, why=why, filled=bool(wrote.get("right")) and wrote["right"] == job["right"], usd=self._known().get("usd") if self.desk else None)

    def _known(self):
        try:
            return read_json(self.home / FILE) or {}
        except (OSError, ValueError):
            return {}

    def _wrote(self):
        """What the AI filled in, for the sentence that is here now."""
        return self._known().get("wrote") or {}

    def _brain(self):
        try:
            return brains.current(self.home)
        except (Trouble, OSError, ValueError):
            return None


def _plain(text):
    return " ".join(re.findall(r"\w+", str(text).lower()))


def _alike(one, other):
    return difflib.SequenceMatcher(None, _plain(one).split(), _plain(other).split(), autojunk=False).ratio()
