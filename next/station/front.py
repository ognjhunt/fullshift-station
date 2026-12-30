"""The front of the robot's page: one press, and where there is no job yet a few words before it.

`station.robot` and `station.desk` move the arms, and this moves nothing. It takes what a person said, lets the AI make a clear job
of it (`station.fill`) and then presses the same Start that has always been there, once, for the person who pressed. It keeps an
earlier job with its lessons aside when somebody wants another one, and says in plain words what goes on (`station.plain`).
"""

import difflib
import re
import threading
import time
import zipfile

from . import brains, fill, plain
from .files import Trouble, read_json, write_json
from .jobfile import LESSON, MOST, _parts

FILE = ".filled.json"  # for which job the AI was asked already, and what that cost
ASIDE, KEPT = "jobs", 40  # earlier jobs, each as the file that travels to other robots
ALIKE = 0.5  # without an AI: words that share this much with the job are the same job said better
IDLE = 30 * 60  # seconds without a movement, after which somebody looks again before the next one
PAGE = 10  # seconds since the page last asked: who pressed Start and left does not want it any more
SLEPT = 5  # seconds that the clock on the wall may jump against the computer's own: more means that the computer slept
ASLEEP = "The computer slept, so I have not started."
LOOK = "Look first that nobody is near, then press Start."
SAY = "Say first what I should do."


def ahead():
    """How far the clock on the wall is ahead of the computer's own, which stands still while the computer sleeps."""
    return time.time() - time.monotonic()


class Front:
    def __init__(self, robot):
        self.robot, self.home, self.now = robot, robot.home, False  # `now`: somebody pressed Start, and nothing works yet
        self.trouble = self.looked = self.usd = None
        self.reads = self.unmoved = False  # the AI reads what a person said; and somebody stopped before anything had moved
        self.pressed = ahead()  # at the last press
        self.desk = hasattr(robot, "ais")  # somebody's own arm, with their own account at an AI
        self.tried = ("", "")  # what the last press was for, and the newest try before it: only what came after that is news

    # ------------------------------------------------------------ Start

    def start(self, said=None, clear=False, differently=False, on=False):
        """The one press. `said` is what a person has just written, or nothing for the job that is there. `differently`: they said
        themselves that it is about this job. A person has looked that nobody is near, and everything after that is for the program to do.
        `on` goes on with the row of rounds that had stopped (`station.batch`)."""
        robot, said = self.robot, re.sub(r"(?m)^#+\s*", "", str(said or "").replace("\r", "")).strip()  # as `JobFile.write` keeps it
        with robot.lock:
            self._still()
            job = robot.job.read()
            if not said and not job["do"]:
                raise Trouble(SAY)
            if len(said) > MOST["do"]:
                raise Trouble(f"Keep this to {MOST['do']} characters.")
            hangs = self.hangs()
            if robot.phase != "ready" and not hangs:
                raise Trouble(robot.trouble or "I am not ready yet.")
            if not self.clear() and clear is not True:
                raise Trouble(LOOK)
            self.trouble, self.unmoved, self.now, self.pressed, stopped = None, False, True, ahead(), threading.Event()
            robot.stopped = stopped  # what Stop sets on every robot
            said = "" if said == job["do"] else said
            again = said and self._earlier(said)
            if said and (again or not job["do"]):  # words that were a job before bring that one back, and the first words of all are never lost
                self._another(said, again)
                job, said = robot.job.read(), ""
            ask = self._ask(job, said)
        if ask or hangs:
            threading.Thread(target=self._first, args=(ask, job, said, differently, hangs, stopped), name="start", daemon=True).start()
        else:
            if said:
                self._without(said, differently)
            try:
                self._go(stopped, on)
            except Trouble as problem:  # the page may have drawn "Getting ready" meanwhile, and the button that would show the words is gone then
                self.trouble = str(problem)
                raise

    def _first(self, brain, job, said, differently, hangs, stopped):
        """What comes before the job itself: the AI reads, or an arm that hangs gets up."""
        robot = self.robot
        try:
            if brain and not stopped.is_set():
                self.reads, found, until = True, [], time.monotonic() + fill.WAIT
                reader = threading.Thread(target=lambda: found.append(self._read(brain, job, said, stopped)), name="reader", daemon=True)
                reader.start()
                while reader.is_alive() and time.monotonic() < until and not stopped.is_set():  # nobody waits longer for it, whatever it does
                    reader.join(0.05)
                self.reads = False
                with robot.lock:  # after a Stop too: what somebody wrote is never lost, or the next press would do the job before it
                    self._take(None if stopped.is_set() or not found else found[0], job, said, differently)
            if hangs and not stopped.is_set():
                robot.back(True)
                stopped = robot.stopped  # that has one of its own
                while robot.phase == "back":
                    time.sleep(0.05)
                with robot.lock:  # when it is back, it is "held" until it has read whether the arm rests
                    if robot.phase != "ready":
                        return
            gone = time.monotonic() - getattr(robot, "seen", time.monotonic()) > PAGE
            slept = ahead() - self.pressed > SLEPT  # whoever pressed has shut the lid since, and may have gone
            if gone or slept or stopped.is_set() or robot.over.is_set():
                self.trouble = ASLEEP if slept else "You had closed this page, so I have not started." if gone else None
                self.unmoved = not self.trouble and not hangs
                return
            self._go(stopped)
        except (Exception, SystemExit) as problem:  # SystemExit: the packed app was moved or replaced, and a piece of it is not where it was
            self.trouble = plain.raw(problem)
        finally:
            self.now = self.reads = False

    def _go(self, stopped, on=False):
        """Without the lock: arms that have to be connected again take some seconds, and the page and its Stop go on meanwhile.
        Whether this is one try or a row of rounds until nothing is left is for the program to know (`station.batch`)."""
        tried, batch = (self.robot.job.read()["do"], max((f.name for f in (self.home / "tries").glob("*-*-*")), default="")), self.robot.batch
        try:
            # A fast Yes / Next press can arrive during the controller's
            # two-second completion report. Keep this press cancellable.
            pair = getattr(self.robot, "pair", None)
            until = time.monotonic() + 5
            while pair and getattr(pair, "finished", None) and not pair.fault:
                if stopped.wait(.05) or self.robot.over.is_set():
                    self.unmoved = True
                    return
                if time.monotonic() >= until:
                    raise Trouble("Wait until the last round has ended, then press Start.")
                pair.report()
            if stopped.is_set():
                self.unmoved = True
                return
            if on or not batch.missing():
                batch.start(on)
            else:
                self.robot.start()
            self.looked, self.tried = time.monotonic(), tried
            if stopped.is_set():  # in the very moment in which it started
                self.robot.stop()
        except (Exception, SystemExit) as problem:
            raise Trouble(plain.raw(problem)) from None
        finally:
            self.now = False

    def clear(self):
        """Whether somebody has looked in this session."""
        return self.looked is not None and time.monotonic() - self.looked < IDLE

    def _still(self):
        if self.now or self.robot.phase not in ("ready", "held", "hands"):
            raise Trouble("Wait until it has finished.")

    def hangs(self):
        """An arm on a desk that is not at rest when the program starts, as after it was switched off. Nobody has stopped it, so the
        press on Start brings it back first."""
        return self.desk and self.robot.phase == "held" and not self.robot.arm.fault and getattr(self.robot, "fresh", False)

    # ------------------------------------------------------------ what a person said

    def _ask(self, job, said):
        """The AI, if there is something for it to read, or None."""
        brain = self.robot.fixed or self._brain()
        new = said or not job["right"] and not job["says"] and self._known().get("do") != job["do"]
        return brain if new and fill.can(brain) else None

    def _read(self, brain, job, said, stopped):
        """What the AI makes of it, or None. A job that is there already is only given to it when somebody says something about it."""
        begun = time.monotonic()
        try:
            found, tokens = fill.fill(brain, said or job["do"], job if said else None, stopped)
        except fill.NoSheet as problem:
            print(f"The AI did not read the job ({problem}).", flush=True)
            return None
        self.usd = brains.cost(brains.price(self.home), {"tokens": list(tokens[:2]), "cached": (*tokens, 0)[2]}, time.monotonic() - begun)
        return found

    def _take(self, found, job, said, differently):
        """Make the job what the AI understood. Without an answer the words alone have to do."""
        if self.robot.job.read()["do"] != job["do"]:
            return
        if said and not (found and found["means"]):
            return self._without(said, differently)
        if not found:
            return
        means = found.pop("means", None)
        do = found.pop("do", "")
        if not self.robot.batch.rounds:  # one round is written down only where a robot works in rounds. Elsewhere an AI would take it for the whole job
            found.update(round="", over="")
        if means == "better":
            return self._better(said)
        if means == "another":
            self._another(said, None)
        elif means == "differently":  # the job as it was comes back with its own words
            self._aside(job)
            self.robot.job.write(do=do, **{key: "" for key in fill.MOST})
        else:  # a person's own words count more than the AI's
            found = {key: text for key, text in found.items() if job[key] in ("", "New job")}
        self.robot.job.write(**{key: text for key, text in found.items() if text})
        write_json(self.home / FILE, dict(do=self.robot.job.read()["do"], usd=self.usd), private=True)

    def _without(self, said, differently):
        """The AI said nothing. Words that are much like the job are the job said anew, what else a person says about it is a lesson, and
        everything else another job."""
        with self.robot.lock:
            if _alike(said, self.robot.job.read()["do"]) >= ALIKE:
                self._aside(self.robot.job.read())
                self.robot.job.write(do=said, **{key: "" for key in fill.MOST})
            elif differently:
                self._better(said)
            else:
                self._another(said, None)

    def _better(self, said):
        self.robot.job.learn(" ".join(said.split())[:LESSON])

    def _another(self, said, earlier):
        """Another job. The one before goes aside with its lessons and photos, and an earlier one comes back with its own."""
        self._aside(self.robot.job.read())
        self._empty()
        if earlier:
            self.robot.job.unpack(earlier.read_bytes())
            earlier.unlink()
        else:
            self.robot.job.write(do=said)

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
        """What the front shows. No price and no name of an AI, but on somebody's own desk."""
        robot, row, end = self.robot, tries[-1] if tries else {}, None
        if robot.phase not in ("ready", "held", "hands") and self.looked is not None:
            self.looked = time.monotonic()
        newest = row and self.tried[0] == job["do"] and row["id"] > self.tried[1] and not row.get("batch")
        if newest and not self.now:
            end = plain.over(row, self.desk, robot.events, row.get("cause"))
            if end["how"] == "stopped" and not end["words"]:  # it is back, and the next press is the usual one
                end = None
        seconds = time.time() - robot.now["at"] if robot.now else 0
        works, rules = robot.phase == "running", robot.desk  # what goes wrong by the rules of the site (`station.rules`). An arm on a desk has none
        aside = [row["id"] for row in robot.batch.aside]  # that the batch tells itself
        watch, fresh, waits = rules and rules.watch, [row for row in rules.fresh() if row["id"] not in aside] if rules else [], rules and rules.waits()
        now = watch.open() if works and watch else []
        return dict(clear=self.clear(), reading=self.now, trouble=self.trouble, unmoved=self.unmoved, hangs=self.hangs(),
                    seen=self._seen() if self.desk and robot.phase == "held" else None,
                    line=plain.line(robot.events, seconds) if works else "Reading what you wrote" if self.reads else "Getting ready",
                    left=plain.left(robot.events, seconds) if works else "",
                    wrong=robot.hide(plain.wrong(now[0])) if now else None, news=[plain.wrong(row) for row in fresh[-3:]], waits=plain.matters(waits) if waits and robot.phase == "ready" else None,
                    held=self._held() if robot.phase == "held" else None,
                    over=end if robot.phase == "ready" else None, usd=self._known().get("usd") if self.desk else None)

    def _held(self):
        """Who stopped it: "person", or "program" for everything else."""
        robot = self.robot
        if self.desk:
            return "person" if robot.stopped.is_set() and not robot.cause and not self._seen() else "program"
        return "person" if "pressed Stop" in str(robot.pair and robot.pair.fault) else "program"

    def _seen(self):
        """What the AI that watches along saw when it stopped the arm, as long as the arm is still where that was."""
        along = self.robot.along
        return along.ended if along and along.ended and self.robot.trouble == along.ended else None

    def _known(self):
        try:
            return read_json(self.home / FILE) or {}
        except (OSError, ValueError):
            return {}

    def _brain(self):
        try:
            return brains.current(self.home)
        except (Trouble, OSError, ValueError):
            return None


def _plain(text):
    return " ".join(re.findall(r"\w+", str(text).lower()))


def _alike(one, other):
    return difflib.SequenceMatcher(None, _plain(one).split(), _plain(other).split(), autojunk=False).ratio()
