"""What the cameras saw just before and after the arms stopped, for whoever has to find out why.

Only once the site has said yes to it, which Fullshift's Office tells with its answers. From then on this keeps the
last half minute of a try in memory: one picture a second from each camera, and five times a second where the arms
are. When the arms have stopped, a few of the pictures go into the folder of the try, and to the Office when it asks.
Nothing of this moves or stops an arm, and nothing waits for it.

A camera on a hand looks into the box. One that stands still may see more of the room, so somebody clicks two corners
once (`inside` in cell.json, as parts of its picture), and only what lies between them is kept and sent. Without the
corners nothing of that camera is.
"""

import base64
import io
import re
import threading
import time
from collections import deque

from .eyes import part
from .files import Trouble, read_lines, write_json

WHEN = (0, -1, 2, -20, -5)  # seconds from the stop, the most telling ones first
LAST = 30  # seconds in memory
AFTER = 2.5  # and how long after the stop its last picture is there
MOST, ALL, LARGE = 18, 25, 90_000  # pictures in one call and of one stop, and bytes of one
STEPS = 10  # of the arms' AI before the stop: only which tool it was
STOP = re.compile(r"(\d{8}-\d{6}-[0-9a-f]{4})(-b\d{1,3})?")


class Past:
    def __init__(self, robot):
        self.robot, self.lock, self.busy = robot, threading.Lock(), threading.Lock()
        self.agreed = False  # the site has said yes
        self.pictures, self.poses = deque(), deque()
        self.saving, self.sent = {}, set()  # the stops that are being written down, and what the Office has got or refused

    # ------------------------------------------------------------ the last half minute

    def run(self):
        """Not for simulated arms: nobody looks into their stops, and their cameras cost a lot of time."""
        if not self.robot.practice:
            threading.Thread(target=self._watch, name="past", daemon=True).start()

    def _watch(self):
        looked = 0
        while not self.robot.over.wait(0.2):
            if not self.agreed or self.robot.phase not in ("running", "held", "back"):
                with self.lock:  # what people do at the table between two tries is nobody's business
                    self.pictures.clear()
                    self.poses.clear()
                continue
            now, pose, shots = time.time(), self._pose(), {}
            if time.monotonic() - looked >= 1:
                looked = time.monotonic()
                shots = {view: self._peek(view) for view in self._open()}
            with self.lock:
                self.poses.append((now, *pose))
                if shots:
                    self.pictures.append((now, shots))
                for kept in (self.pictures, self.poses):
                    while kept and now - kept[0][0] > LAST:
                        kept.popleft()

    def _pose(self):
        """Where the arms are, where they were told to be, and their heat. An arm that does not answer is no news here."""
        try:
            pair = self.robot.pair
            with pair.lock:
                here = [round(x, 4) for arm in pair.arms for x in arm.read()]
                there = [round(x, 4) for x in pair.target]
            return here, there, self.robot._heat() or None
        except Exception:
            return None, None, None

    def _peek(self, view):
        try:
            return self.robot.eyes.peek(view)
        except Exception:  # a camera that gives none
            return None

    def _open(self):
        """The cameras that may be shown: those on a hand, and those with their corners."""
        cameras = getattr(self.robot.eyes, "cameras", {})
        return [view for view in self.robot.eyes.views if cameras.get(view, {}).get("on") or cameras.get(view, {}).get("inside")]

    def _cut(self, view, data):
        """What of a picture may be shown, small enough, or None."""
        from PIL import Image

        inside = self.robot.eyes.cameras[view].get("inside")
        with Image.open(io.BytesIO(data)) as whole:
            picture = whole.convert("RGB")
        if inside:
            wide, tall = picture.size
            picture = picture.crop((round(inside[0] * wide), round(inside[1] * tall), round(inside[2] * wide), round(inside[3] * tall)))
        elif not self.robot.eyes.cameras[view].get("on"):
            return None
        picture.thumbnail((1600, 1600))  # larger ones the Office does not read, and an AI costs more for them
        for quality, half in ((70, 1), (50, 1), (30, 1), (30, 2)):
            out = io.BytesIO()
            picture.reduce(half).save(out, "JPEG", quality=quality)
            if out.tell() <= LARGE:
                return out.getvalue()
        return None

    # ------------------------------------------------------------ a stop

    def stopped(self, stop):
        """Called at once when the arms have stopped. The rest happens beside it."""
        if self.agreed and not self.robot.practice:
            done = self.saving[stop["id"]] = threading.Event()
            threading.Thread(target=self._keep, args=(dict(stop), done), name="past-stop", daemon=True).start()

    def _keep(self, stop, done):
        try:
            self.robot.over.wait(max(stop["at"] + AFTER - time.time(), 0))
            with self.lock:
                pictures, poses = list(self.pictures), list(self.poses)
            folder, rows, taken = self._folder(stop["id"]), [], []
            views = self._open()[:MOST]
            for second in WHEN[: MOST // max(len(views), 1)]:
                if pictures:  # of a short try the next best ones
                    taken.append(pictures.pop(min(range(len(pictures)), key=lambda k: abs(pictures[k][0] - stop["at"] - second))))
            for at, shots in sorted(taken, key=lambda one: one[0]):
                for view in views:
                    picture = shots.get(view) and self._cut(view, shots[view])
                    if picture:
                        rows.append(dict(camera=view, seconds=round(at - stop["at"], 1), file=f"{view}{at - stop['at']:+.1f}.jpg"))
                        folder.mkdir(parents=True, exist_ok=True)
                        (folder / rows[-1]["file"]).write_bytes(picture)
            readings = [dict(seconds=round(at - stop["at"], 1), here=here, there=there, heat=heat) for at, here, there, heat in poses]
            folder.mkdir(parents=True, exist_ok=True)
            write_json(folder / "past.json", dict(stop=stop, pictures=rows, readings=readings), private=True)
        except Exception as problem:  # a full disk, or a picture that nobody can read
            print(f"The pictures of this stop could not be kept ({type(problem).__name__}).", flush=True)
        finally:
            done.set()
            self.saving.pop(stop["id"], None)

    def _folder(self, name):
        found = STOP.fullmatch(name)
        return self.robot.home / "tries" / found[1] / ("stop" + (found[2] or ""))

    # ------------------------------------------------------------ the Office

    def asked(self, reply):
        """What an answer of the Office says about pictures. Without the word the site has not said yes."""
        stop, look = reply.get("pictures"), reply.get("look")
        self.agreed = isinstance(stop, str)
        if not self.agreed:
            return
        if STOP.fullmatch(stop):
            self._send("stop", stop, 0, lambda: self._past(stop))
        now = next((one for one in reversed(self.robot.bell.stops) if "over" not in one and one["code"] not in ("ai-lost", "waits")), None)
        if type(look) is int and now:
            self._send("now", now["id"], look, lambda: self._now(now))

    def _send(self, part, stop, count, make):
        """In its own thread: a slow line must not keep the robot from checking in. A failed call is asked for again."""
        if (part, stop, count) in self.sent or not self.busy.acquire(blocking=False):
            return

        def go():
            from . import fullshift

            try:
                there = fullshift.link(self.robot)
                body = {"stop": stop, "part": part, **make()}
                if there and self.agreed:
                    fullshift.ask("POST", "/robot/pictures", there["key"], body, timeout=30)
                    self.sent.add((part, stop, count))  # also when the Office refused it: it will not want it more the next time
            except Exception as problem:
                print(f"The pictures of a stop could not be sent ({type(problem).__name__}).", flush=True)
            finally:
                self.busy.release()
        threading.Thread(target=go, name="past-send", daemon=True).start()

    def _past(self, stop):
        """The pictures that were kept of a stop, and which tools the arms' AI used last. None of its words."""
        wait = self.saving.get(stop)
        if wait:
            wait.wait(12)  # the Office waits for twenty
        folder = self._folder(stop)
        kept = [(path, re.fullmatch(r"([a-z][a-z0-9]{0,15})([+-]\d+\.\d)", path.stem)) for path in sorted(folder.glob("*.jpg"))]
        steps = [one for one in read_lines(folder.parent / "steps.jsonl") if one.get("kind") == "call"][-STEPS:]
        return dict(pictures=[_picture(found[1], float(found[2]), path.read_bytes()) for path, found in kept if found][:MOST],
                    steps=[_step(one) for one in steps])

    def _now(self, stop):
        views = self._open()[: ALL - MOST]
        taken = {view: self._peek(view) for view in views}
        seconds = round(time.time() - stop["at"], 1)
        cut = {view: self._cut(view, data) for view, data in taken.items() if data}
        return dict(pictures=[_picture(view, seconds, data) for view, data in cut.items() if data])

    # ------------------------------------------------------------ the page

    def uncut(self):
        """The cameras that stand still and of which nobody has said yet what may be shown."""
        cameras = getattr(self.robot.eyes, "cameras", {})
        return [view for view in self.robot.eyes.views if self.agreed and not cameras[view].get("on") and not cameras[view].get("inside")]

    def cut(self, view, corners):
        """Somebody at the robot clicked two opposite corners of the inside of the box, as parts of the picture."""
        robot = self.robot
        with robot.lock:
            if robot.phase != "ready" or not robot.cell or view not in robot.eyes.views or robot.eyes.cameras[view].get("on"):
                raise Trouble("This cannot be changed now.")
            try:
                (a, b), (c, d) = ((float(x) for x in corner) for corner in corners)
            except (TypeError, ValueError):
                raise Trouble("Click two corners in the picture.") from None
            box = [round(x, 4) for x in (min(a, c), min(b, d), max(a, c), max(b, d))]
            if not part(box):
                raise Trouble("Click two corners that are further apart.")
            robot.eyes.cameras[view]["inside"] = box
            robot._keep({"cameras": {view: {"inside": box}}})


def _picture(view, seconds, data):
    return dict(camera=view, seconds=seconds, jpeg=base64.b64encode(data).decode())


def _step(event):
    """One call as numbers and names of ours: never what was said in it."""
    given = event.get("given") if isinstance(event.get("given"), dict) else {}
    moves = given.get("steps") if isinstance(given.get("steps"), list) else []
    arms = [side for side in ("left", "right") if any(isinstance(one, dict) and side in one for one in moves)]
    return dict(n=event.get("n"), tool=str(event.get("tool"))[:20], **(dict(moves=len(moves), arms=arms) if moves else {}))
