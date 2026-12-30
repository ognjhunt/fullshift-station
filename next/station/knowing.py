"""The robot gets to know the place by itself: before its first job, and again when something was moved.

`station.selfsee` does the sums. This is what moves the arms for it, decides whether the answer is good enough, and says
what a person can do when it is not. Nobody has to ask for it. Whoever presses Start has seen that nobody can reach the
arms, and that is all it needs.

Until it knows, it is careful. The hands stay `SAFE` over the lowest place that the setup tells, move slowly, keep far
from each other and from everything that the setup names, and hold nothing. Only where a camera on the hand has measured what
lies below does that hand go down, straight, to `OVER` above it: what is seen near the ground is worth more for places on the
ground. `station.pair` checks every movement as always.
"""

import itertools
import math
import random
import threading
import time
import traceback

from .files import read_json, write_json
from .pair import LEASE, Held

SAFE = 0.15  # metres over the floor of the room as the setup tells it, for the outer half of an arm
APART = 0.12  # between the arms, while nobody knows exactly where the right one stands
OVER = 0.06  # over what a hand camera has seen below the hand, once it has seen it
PLACES, PROOF = (10, 6, 8, 8), 5  # for the sum, each time some more if it is not sure yet, and to prove it
STILL, WORST = 0.02, 0.03  # how far off a still camera may be on the ground, as a rule and at the worst place, in metres
HAND = 0.005  # and a camera on a hand
STEP = 0.025  # radians from one setpoint to the next, 30 a second
PART = {"left": "left_camera", "right": "right_camera"}


class Unsure(ValueError):
    """The robot does not know the place well enough. The message says what a person can do."""


def proven(seen):
    """Whether new places are where they should be: as a rule within `STILL`, and all but one in five within `WORST`, as somebody
    may walk by. How far off the worst of the others is, or None."""
    seen = sorted(seen)
    worst = seen[-1 - max(1, len(seen) // 5)] if len(seen) >= 3 else math.inf
    return worst if worst < WORST and seen[len(seen) // 2] < STILL else None


class Places:
    """Poses with the hands in the air over the place where they will work, each time different ones, and the way there.
    They come from the usual poses of the arm (`bends`), so nothing here knows what kind of arm it is."""

    def __init__(self, gap, reach, chance):
        import numpy as np

        from .yam import Gap

        self.np, self.reach, self.chance, self.arm = np, reach, chance, gap.arm
        self.count, self.sides = len(reach.arms[0]), (0,) if gap.one else (0, 1)
        self.start = [float(x) for x in getattr(gap.arm, "start", None) or (*gap.arm.home, 1.0) * 2]
        self.floor, self.middle = (gap.room or gap.arm.room)[2][0], 0 if gap.one else gap.right[1] / 2
        self.careful = Gap(gap=APART, right=gap.right, turn=gap.turn, gripper=gap.gripper, room=gap.room, blocks=gap.blocks, arm=gap.arm, one=gap.one)
        if not self.careful(self.start):
            self.careful = gap
        m, half = reach.model, 1 + self.count // 2
        outer = [m.joint(f"{side}_joint{n}").bodyid[0] for side in ("left", "right")[: len(self.sides)] for n in range(half, self.count + 1)]
        self.outer = [b for b in range(m.nbody) if b in outer or m.body_parentid[b] in outer]
        self.begin, self.least = [hand[0] for hand in reach.hands(self.start)], self.lowest(self.start)

    def lowest(self, pose):
        """How far over the floor of the room the outer halves of the arms are, by their joints and fingertips."""
        tips = [hand[0][2] for hand in self.reach.hands(pose)[: len(self.sides)]]  # this also puts the model there
        return min(*tips, float(self.reach.data.xpos[self.outer, 2].min())) - self.floor

    def _one(self, k, low, high):
        """A pose with one hand in the air over its half of the place, or None."""
        np, chance, arm = self.np, self.chance, self.arm
        a, b = (np.array(chance.choice(arm.bends), dtype=float) for _ in range(2))
        joints = a + (b - a) * chance.uniform(-0.2, 1.2) + [chance.gauss(0, 0.25) for _ in a]
        if len(a) < self.count:
            joints = np.r_[chance.uniform(-1.1, 1.1), joints]
        elif k:  # both feet on one mount: the usual poses are whole ones of the left arm
            joints = np.array(arm.mirror(joints))
        joints[-1] += chance.uniform(-0.9, 0.9)
        joints = np.clip(joints, *(np.array(self.reach.range[k]).T + [[0.05], [-0.05]]))
        first, pose = k * (self.count + 1), list(self.start)
        pose[first : first + self.count] = [float(x) for x in joints]
        (x, y, z), down, *_ = self.reach.hands(pose)[k]
        y = 2 * self.middle - y if k else y
        good = abs(x - 0.34 - arm.work[0]) < 0.18 and -0.42 < y - arm.work[1] < 0.27 and low <= z - self.floor <= high and down > (25 if low < 0.3 else -30)
        return pose[first : first + self.count + 1] if good else None

    def one(self, low=SAFE + 0.03, high=0.6, tries=4000):
        """A new pose of both arms, or None if there is no such place."""
        found = {k: [] for k in self.sides}
        for _ in range(tries):
            for k in self.sides:
                found[k] += filter(None, [self._one(k, low, high)])
            if all(found.values()):
                pose = list(self.start)
                for k in self.sides:
                    pose[k * (self.count + 1) : (k + 1) * (self.count + 1)] = self.chance.choice(found[k])
                if self.lowest(pose) >= low - 0.03 and self.careful(pose):
                    return pose
        return None

    def way(self, pose, goal):
        """Setpoints from one pose to another, or None if an arm would come too low or too close to something on the way."""
        rows, least = self.reach.timed(pose, [goal], 0.5, 30, STEP), min(self.least, self.lowest(pose))  # at rest the hands nod down a little
        for row in rows:
            low = self.lowest(row)
            if low < SAFE:  # only where the arms come from, and never lower than they were there
                near = all(math.dist(hand[0][:2], begin[:2]) < 0.15 for hand, begin in zip(self.reach.hands(row), self.begin))
                if not near or low < least - 0.01:
                    return None
            if not self.careful(row):
                return None
        return rows


class Knowing:
    """Getting to know the place, for one `station.robot.Robot`."""

    def __init__(self, robot):
        self.robot, self.now, self.last, self.failed = robot, None, None, False  # what the page shows
        if hasattr(robot.eyes, "moved"):
            robot.eyes.still = read_json(robot.home / "place.json") or {}

    def wanted(self):
        """Why the robot has to look around before it can work, or None. Moves nothing, and answers within a second."""
        robot, eyes = self.robot, self.robot.eyes
        if not robot.cell or not hasattr(eyes, "stands"):
            return None  # a practice cell knows its own cameras
        known = robot.cell.get("known")
        if not known:
            return "It has not seen this place yet."
        if known["cameras"] != self.cameras():
            return "It has other cameras than before."
        return eyes.moved()

    def keep(self):
        """How everything looks now, with the arms at rest."""
        write_json(self.robot.home / "place.json", self.robot.eyes.remember())

    def cameras(self):
        return {view: str(one["source"]) for view, one in self.robot.eyes.cameras.items()}

    def begin(self, then):
        """Start, in the robot's lock and with everything else checked. `then` is called when the robot knows the place."""
        self._ready()
        threading.Thread(target=self._go, args=(then,), name="know", daemon=True).start()

    def again(self):
        """The same between two rounds of a batch, for whoever waits for it: None when the robot knows the place again, or
        else one sentence for the person."""
        with self.robot.lock:
            before = self.robot.phase
            self._ready()
        return self._know(before)

    def _ready(self):
        robot = self.robot
        robot.stopped, robot.phase, robot.events, self.last = threading.Event(), "knowing", [], None
        self.now = dict(step=0, steps=PLACES[0] + PROOF)

    def _go(self, then):
        if self._know("ready") is None and self.robot.phase == "ready":
            try:
                then()
            except ValueError as problem:
                self.robot.trouble = str(problem)

    def _know(self, after):
        """Look around, and keep what was found. `after` is the robot's phase from then on, if the arms are not on hold."""
        robot, found, why = self.robot, None, None
        try:
            found = Look(self).run()
        except (Held, Unsure) as problem:
            why = str(problem)
        except Exception:
            print("Getting to know the place failed.\n" + traceback.format_exc(), flush=True)
            why = "Something went wrong in this program. Try again, or call Fullshift."
        if robot.stopped.is_set():
            found, why = None, "It was stopped."
        with robot.lock:
            self.now, robot.phase = None, "held" if robot.pair.fault else "ready"
            if robot.pair.fault:
                return robot.pair.fault
            if found:
                robot.take(found)
                self.keep()
                self.last = found["say"]
            robot.ready()
            self.failed = not found and not robot.stopped.is_set()
            if self.failed:
                robot.trouble = why
            if robot.phase == "ready":
                robot.phase = after
        return why

    def out(self, act, back):
        """One time with the arms out of their start pose: a permit of its own, `act` with the hands, and `back`. While the
        sums are made the arms rest and nothing is under way, so that nothing has to keep pace with them."""
        from . import agent

        robot, pair, name, result, trouble = self.robot, self.robot.pair, f"know-{time.monotonic_ns()}", None, None
        while pair.attempt and not pair.fault:  # a finished one makes way after two seconds
            pair.report()
            time.sleep(0.1)
        robot.through = threading.Event()
        begun = time.monotonic()
        while robot.stopped.is_set() or not pair.start("know", name, LEASE):
            if robot.stopped.is_set() or time.monotonic() - begun > 2:
                raise Unsure(pair.fault or pair.reason or "It was stopped.")
            time.sleep(0.1)  # the sums just before may have kept the loop of the arms waiting
        threading.Thread(target=robot._renew, args=(name,), daemon=True).start()
        try:
            hands = agent.Hands(pair, robot.reach, robot.eyes, name, robot.job, table=robot.table)
            try:
                result = act(hands)
            except Unsure as problem:
                trouble = problem
            back(hands)
            if not pair.done(name):
                raise ValueError("The arms did not reach their start pose.")
        except BaseException:  # the arms must not be left to themselves, whatever went wrong here
            if pair.attempt == name:
                pair.stop(name)
            raise
        finally:
            robot.through.set()
        if trouble:
            raise trouble
        return result


class Look:
    """One time of looking around: the places, the pictures, the sums and their proof."""

    def __init__(self, knowing, chance=None):
        from . import selfsee
        from .yam import Reach

        self.knowing, self.robot, self.now, self.see = knowing, knowing.robot, knowing.now, selfsee
        self.eyes, self.np, gap = self.robot.eyes, selfsee.np, self.robot.apart
        self.chance = chance or random.Random()
        self.places, self.sides = Places(gap, Reach(gap), self.chance), (0,) if gap.one else (0, 1)
        self.grip = [k * (self.places.count + 1) + self.places.count for k in (0, 1)]
        still = {view: self.eyes.newest[view] for view, one in self.eyes.cameras.items() if not one.get("on")}
        self.cameras = {view: selfsee.Camera(picture.shape[1::-1], lens and (lens[0], lens[2], lens[3]), gap.right) for view, (_, picture, _, lens) in still.items()}
        self.model = selfsee.Model(gap, [camera.size for camera in self.cameras.values()] or [(640, 480)])
        self.pairs, self.shots = {view: [] for view in self.cameras}, []  # what `selfsee.find` takes, and pictures of the still cameras
        # The arms come to rest a little late, and so do pictures, those of a network camera by a second or two.
        self.late = 2.0 if any("://" in str(one["source"]) for one in self.eyes.cameras.values()) else 0.2
        self.left = {}  # the still cameras that it could not find, and why
        self.near, self.below = {}, [self.np.zeros((0, 3))]  # what the hand cameras saw, and the points that they measured

    def run(self):
        try:
            if not self.cameras:
                raise Unsure("This robot has no camera that stands still, so it cannot look at its own hands. Call Fullshift.")
            for n, many in enumerate(PLACES, 1):
                self.now["steps"] = max(self.now["steps"], self.now["step"] + many + PROOF)
                self.knowing.out(lambda hands: self._around(hands, many), self._home)
                sure = [view for view in self.cameras if self._find(view)]
                good = self._proof(sure) if len(sure) == len(self.cameras) or sure and n == len(PLACES) else {}
                if len(good) == len(self.cameras):
                    break
            self._leave([view for view in self.cameras if view not in good])
            return self._found(self._foot(), good)
        finally:
            self.model.close()

    def _proof(self, sure):
        """The cameras that also know where the hands are at new places, and how far off. What was seen there counts from then on."""
        before = len(self.pairs[sure[0]])
        self.knowing.out(lambda hands: self._around(hands, PROOF), self._home)
        found = {view: proven(self.see.proof(self.model, self.cameras[view], self.pairs[view][before:])) for view in sure}
        return {view: off for view, off in found.items() if off is not None}

    def _leave(self, lost):
        """Go on without these still cameras, which then only show how things look. One of them has to know where things are."""
        for view in lost:
            self.left[view] = self._why(view)
        if len(lost) == len(self.cameras):
            raise Unsure(self.left[lost[0]] + " Then press Start again.")
        self.cameras = {view: camera for view, camera in self.cameras.items() if view not in lost}

    # ------------------------------------------------------------ moving and looking

    def _shoot(self):
        if self.robot.stopped.wait(self.late):
            raise Unsure("It was stopped.")
        self.eyes.look()
        if self.eyes.old:  # it would take an old picture for one from where the arms are now
            raise Unsure(f"No new picture from the camera {name(self.eyes.old[0])}. Look at its plug, then press Start again.")
        kept = self.eyes.kept
        return next(iter(kept.values()))[4], {view: one[1:4] for view, one in kept.items()}

    def _home(self, hands):
        """Back to the start pose, the same careful way that it goes everywhere, or else as after a job."""
        places, pose = self.places, list(hands.pair.commanded(hands.attempt))
        for step in itertools.chain([None], (places.one() for _ in range(40))):  # straight, or over another place
            first = places.way(pose, step) if step else []
            rest = first is not None and places.way(step or pose, places.start)
            if rest:
                return hands._play(first + rest, listen=False, blind=True)
        hands.home()

    def _around(self, hands, many):
        """To new places in the air. There one hand after the other opens or closes, with a picture before and after."""
        places, now = self.places, lambda: list(hands.pair.commanded(hands.attempt))
        for n in range(many):
            pose, rows = now(), None
            for turn in range(60):  # low and high in turn: that tells the lens from the distance
                goal = places.one(*((SAFE + 0.03, 0.3) if n % 2 else (0.36, 0.65)) if turn < 20 else (), tries=1000)
                rows = goal and places.way(pose, self._as(goal, pose))
                if rows:
                    break
            if not rows:
                raise Unsure("The arms find no room to move in. Look whether something stands too close to them, or call Fullshift.")
            hands._play(rows, listen=False)
            row, before = self._shoot()
            self._measure(row, before)
            pose, rows = now(), self._down(hands)
            if rows:
                hands._play(rows, listen=False)
                row, before = self._shoot()
            for k in self.sides:
                goal = now()
                goal[self.grip[k]] = 0.0 if goal[self.grip[k]] > 0.5 else 1.0
                hands._play(hands.reach.timed(now(), [goal], 0.4, 30, 0.12) + [goal] * 4, listen=False)
                if hands._holds(k):
                    raise Unsure(f"The {('left', 'right')[k]} hand holds something. Take it out, then press Start again.")
                row2, after = self._shoot()
                for view in self.cameras:
                    self.pairs[view].append((k, row, row2, self.see.moved(before[view][0], after[view][0])))
                self.shots.append({view: after[view][0][::4, ::4].copy() for view in self.cameras})
                row, before = row2, after
            if rows:
                hands._play([self._as(one, now()) for one in [*rows[-2::-1], pose]], listen=False)
            self.now["step"] += 1

    def _as(self, goal, pose):
        """This goal with the hands as far open as in the other pose."""
        return [pose[n] if n in self.grip else x for n, x in enumerate(goal)]

    def _measure(self, row, shots):
        """Keep what the hand cameras see and measure."""
        np = self.np
        for view, one in self.eyes.cameras.items():
            _, far, lens = shots[view]
            if one.get("on") and far is not None and lens is not None:
                self.near.setdefault(view, []).append((row, *shots[view]))
                place, axes = self.robot.reach.frame(row, PART[one["on"]])
                self.below.append(place + self._points(far, lens) @ axes.T)

    def _points(self, far, lens):
        """Some of the points that a camera measured: right, down and ahead of it. What is nearer are its own fingers."""
        np, (fx, fy, cx, cy) = self.np, lens
        y, x = (v.ravel() for v in np.mgrid[0 : far.shape[0] : 10, 0 : far.shape[1] : 10])
        d = far[y, x]
        return np.stack([(x - cx) / fx * d, (y - cy) / fy * d, d], axis=1)[(d > 0.17) & (d < 0.7)]

    def _down(self, hands):
        """Setpoints straight down for each hand below which a camera has measured everything, or an empty list."""
        np, pose, seen, goals = self.np, list(hands.pair.commanded(hands.attempt)), self.np.concatenate(self.below), {}
        for k, ((x, y, z), *lean) in enumerate(self.places.reach.hands(pose)[: len(self.sides)]):
            off = seen[:, :2] - [x, y]
            around = np.hypot(*off.T) < 0.1
            quarters = np.bincount((off[around] > 0) @ [1, 2], minlength=4)
            if quarters.min() >= 8 and seen[around, 2].max() + OVER < z - 0.05:
                goals[k] = ((x, y, float(seen[around, 2].max()) + OVER), *lean)
        for some in ([goals] if len(goals) > 1 else []) + [{k: goal} for k, goal in goals.items()]:
            try:
                rows, straight = self.places.reach.path(pose, some, seconds_each_metre=6.0, step=STEP)
            except ValueError:
                continue
            both = [[wide if n in self.grip else x for n, x in enumerate(rows[-1])] for wide in (0.0, 1.0)]  # some fingers get longer as they close
            if straight and all(map(self.places.careful, rows + both)):
                return rows
        return []

    # ------------------------------------------------------------ the sums

    def _find(self, view):
        """Whether this still camera is found, and well enough for the places on the ground where the hands work."""
        np, camera = self.np, self.cameras[view]
        if self.see.find(self.model, camera, self.pairs[view]) < 8:
            return False
        (ahead, left), places = self.robot.reach.arm.work, self.places
        spots = np.array([(x + ahead, 2 * places.middle - y - left if side else y + left, places.floor)
                          for side in self.sides for x in (0.22, 0.34, 0.46) for y in (-0.3, -0.1, 0.1)])
        usual, worst = self.see.doubt(camera, spots, self.chance)
        return usual < STILL and worst < WORST

    def _foot(self):
        """Where the right arm stands and how far it is turned, by the cameras that see both hands, or as it was told."""
        np, told, found = self.np, self.robot.apart, []
        for view, camera in self.cameras.items() if not told.one else ():
            seen = self.see.proof(self.model, camera, [one for one in self.pairs[view] if one[0] == 1])
            if len(seen) < 6:  # it hardly sees that hand
                continue
            if np.median(seen) > 0.05 or np.linalg.norm(camera.foot[:3]) > 0.08 or abs(camera.foot[3]) > math.radians(10):
                raise Unsure("The right arm does not stand where this setup has it. Look at its foot, or call Fullshift.")
            found.append(camera.foot)
        if not found:
            return {}
        *foot, turn = np.mean(found, axis=0)
        return dict(right_foot=[round(float(a + b), 4) for a, b in zip(told.right, foot)], right_turn=round((told.turn + math.degrees(turn) + 180) % 360 - 180, 2))

    def _found(self, foot, proof):
        """What the robot keeps. None takes away what was known before."""
        np, tall = self.np, []
        off = {view: round(1000 * seen) for view, seen in proof.items() if view in self.cameras}
        cameras = {view: dict(measured=None, lens=None) for view in self.left}
        for view, camera in self.cameras.items():
            cameras[view] = dict(measured=np.c_[camera.axes, camera.place].round(5).tolist(), lens=[round(float(x), 4) for x in camera.lens])
        for view, looks in self.near.items():
            looks = [(*self.robot.reach.frame(row, PART[self.eyes.cameras[view]["on"]]), picture, far, lens) for row, picture, far, lens in looks]
            turn, move, before, after = self.see.mount(looks) or (np.eye(3), np.zeros(3), None, None)
            if after and (after > HAND or before < 0.003):
                if before > 2 * HAND:
                    raise Unsure(f"The camera {name(view)} is loose, or something else moves. Look whether it is screwed tight, then press Start again.")
                turn, move, after = np.eye(3), np.zeros(3), before  # it sits about as it was drawn
            if after:  # else nothing lies there that it could look at from several sides, and it stays as it was
                cameras[view] = dict(measured=np.c_[turn, move].round(5).tolist())
            off[view] = after and round(1000 * after)
            if self.eyes.cameras[view]["on"] == "left":  # everything is counted from the left arm
                tall += [(place + (self._points(far, lens) @ turn.T + move) @ axes.T)[:, 2] for place, axes, _, far, lens in looks]
        level = self._level(np.concatenate(tall)) if tall else None
        return dict(foot, cameras=cameras, level=level, known=dict(at=time.time(), off=off, cameras=self.knowing.cameras()),
                    say=" ".join(["The robot knows this place now."] + [f"In the camera {name(view)} it cannot tell where things are. {why}" for view, why in self.left.items()]))

    # ------------------------------------------------------------ the height of the ground

    def _level(self, tall):
        """How high most of the ground is near where the setup says, or None if too little of it was seen."""
        np, told = self.np, self.places.floor
        tall = tall[abs(tall - told) < 0.06]
        if len(tall) < 300:
            return None
        many, edge = np.histogram(tall, np.arange(told - 0.062, told + 0.063, 0.004))
        return round(float(np.median(tall[abs(tall - edge[many.argmax()] - 0.002) < 0.006])), 4)

    # ------------------------------------------------------------ what a person can do

    def _why(self, view):
        """Why a still camera is not good enough, from its pictures alone."""
        np = self.np
        pictures = [one[view] for one in self.shots]
        light, flat = (float(np.median([how(picture) for picture in pictures])) for how in (np.mean, np.std))
        seen = [self.see.middle(seen) is not None for *_, seen in self.pairs[view]]
        if light < 25:
            return f"It is too dark for the camera {name(view)}. Switch on the light."
        if light > 235:
            return f"The light is too bright for the camera {name(view)}. Shade it."
        if flat < 8:
            return f"Something covers the camera {name(view)}. Uncover it."
        if sum(seen) < len(seen) / 2:
            return f"The camera {name(view)} does not see enough of the hands. Turn it to where they work."
        return f"The robot cannot follow its hand well enough in the camera {name(view)}. See that the camera is screwed tight, that nothing hides the hands and that nobody walks through its picture."


def name(view):
    return {"above": "above", "side": "at the side", "wrist": "on the left hand", "wrist2": "on the right hand"}.get(view, f"“{view}”")
