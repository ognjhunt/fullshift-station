"""What the robot knows of what stands around it: it looks around by itself, asks the AI once what the places are called,
and looks again before every later job, from the few places that showed the most.

    around = Around(gap, reach, eyes)     `eyes.shot(view)` says what a camera measured and where it was
    around.know(hands, brain, job)        before a job, with an attempt running and both hands empty
    around.words                          for the AI: every place by name, with its middle, size, height and slope
    around.where(view, x, y)              what is behind a pixel

From the first look on, the driver's own distance check (`station.yam.Gap`) also asks the map: the arms go nowhere that no
camera has seen to be empty. One thing somebody has to see to, because no camera can at the start: nothing may be within
`START` of the arms when they rest in their start pose.
"""

import math
import threading
import time

import numpy as np

from . import regions
from .explore import Explorer
from .pair import Moved
from .scene import CELL, START, Room, Scene

LOOKS, SECONDS = 40, 240  # the most for one time of looking around. After 30 looks hardly anything new came in any of eight places with four arms
BESIDE = 0.15  # metres around a place that the AI named, which are looked at more closely
ODD, OFTEN = 0.2, 6  # whole pictures of one camera that did not fit the map after the two that fitted worst, or so many looks with a part that did not:
# what was moved is looked at anew and fits from then on. A camera that sits elsewhere, or somebody who goes on moving, never fits
HELD = 0.09  # metres around the fingertips of a hand that holds something: that is not a part of the place


WAYS = """The hands only go where a camera has seen that nothing is in the way. If a move is refused because something is there or \
nobody has looked there yet, go round it, or first look there with the camera on a hand, from a place that is free. \
If looking there changes nothing, what is there cannot be measured, as with black, shiny or clear things: keep away from it. \
Go into a shelf, a machine or a bin the way it is open, and come out the same way.
"""


class Around:
    def __init__(self, gap, reach, eyes, on=None):
        """`on` says which camera sits on which hand: {0: "wrist", 1: "wrist2"}."""
        self.gap, self.reach, self.eyes = gap, reach, eyes
        self.scene = Scene(gap.room)
        self.room, self.on, self.known, self.album = Room(gap, self.scene), on or {}, False, []
        self.explorer, self.places, self.spots, self.shown = None, {}, {}, []
        self.posts, self.changed, self.odd, self.panes = [], [], {}, {}  # `panes` are {name: what `Scene.shut` takes}

    # ------------------------------------------------------------ looking

    def see(self, pose, holding=(), pictures=None):
        """Put the newest look of every camera on the map. `holding` are the hands (0, 1) that hold something. With `pictures`
        the robot is getting to know the place: these are kept, and what is not as it was is forgotten."""
        own = self.room.skin(pose, dict.fromkeys(holding, HELD))
        for view in self.eyes.views:
            shot = self.eyes.shot(view)
            if shot is not None:  # where a camera that stands still is, is known to 2 or 3 cm. That is enough to find things, and not for the map
                share, changed = self.scene.look(view, shot[0] if view in self.on.values() else None, *shot[1:], own=own, check=bool(pictures))
                if pictures:
                    self._compare(view, share, changed)
                    self.album.append((pictures[view], self.scene.shots[view], self.explorer.here if view in self.on.values() else None))

    def _compare(self, view, share, changed):
        self.changed += changed
        odd = self.odd.setdefault(view, [])
        odd += [share] if changed else []
        if sum(sorted(odd)[:-2]) > ODD or len(odd) >= OFTEN:
            raise Moved(f"{self._named(view)} sees things in other places each time it looks. Check that it sits tight and that nothing "
                        "moves in front of the robot. Then start again.")

    def _named(self, view):
        hand = next((hand for hand, one in self.on.items() if one == view), None)
        return f'The camera "{view}"' if hand is None else f"The camera on the {('left', 'right')[hand]} hand"

    @staticmethod
    def _size(picture):
        """How many pixels a picture is high and wide."""
        import cv2

        return cv2.imdecode(np.frombuffer(picture, np.uint8), 0).shape

    def pictures(self, most=4, own=False):
        """The few pictures for the AI, or with `own` only of the cameras on the hands, that together show the most of the surfaces: [(JPEG, where its camera was, where the arms were)]."""
        solid, chosen, shown = np.argwhere(self.scene.solid)[::11], [], set()
        points, shows = solid * CELL + self.scene.low, []
        album = [one for one in self.album if one[2] is not None or not own]
        for picture, shot, _ in album:
            _, lens, place, axes = shot
            right, down, ahead = np.maximum((points - place) @ axes, [-9, -9, 1e-3]).T
            tall, wide = self._size(picture)
            x, y = right / ahead * lens[0] + lens[2], down / ahead * lens[1] + lens[3]
            there = (ahead > 0.1) & (ahead < 1.8) & (x > 0) & (x < wide) & (y > 0) & (y < tall)
            there[there] = self.scene.sees(place, points[there])
            shows.append({tuple(v) for v in solid[there] // 5})
        for _ in range(min(most, len(shows))):
            best = max(range(len(shows)), key=lambda n: len(shows[n] - shown))
            if len(shows[best] - shown) < 15:
                break
            chosen.append(album[best])
            shown |= shows[best]
        return chosen

    # ------------------------------------------------------------ looking around

    def know(self, hands, brain=None, job="", say=lambda words: None, stopped=None, looks=LOOKS, seconds=SECONDS):
        """Look around until nothing more comes of it, let the AI name the places, look at these more closely, and go back to
        the start pose. After the first time it only looks whether everything is where it was, and more closely where it is not.
        Returns how many looks it took, or raises `Moved` when the map cannot be trusted."""
        first, stopped, pose = not self.known, stopped or threading.Event(), list(hands.pair.commanded(hands.attempt))
        say("I am getting to know this place." if first else "I am looking whether everything is where it was.")
        self.known = self.room.known = False  # careful again, also where the hands have worked before
        self.album, self.changed, self.odd = [], [], {}
        if first:
            for hand in (0,) if self.gap.one else (0, 1):
                self.scene.tell(self.room.skin(pose)[0][self.room.skin.outer & (self.room.skin.right == bool(hand))], START)
            self.explorer = Explorer(self.room, self.reach, self.on)
            self.explorer.been, self.explorer.links = [pose], [[]]
        self.left, trust = [looks, time.monotonic() + seconds], None
        try:
            self._look(hands)
            if first:
                self._ask(brain, job, stopped, self.pictures())  # glass first: no camera would keep the arms out of it
                pose = self._explore(hands, pose, stopped, None, looks // 3 if hasattr(brain, "_ask") else 0)
                self.posts = list(dict.fromkeys(n for *_, n in self.pictures(own=True) if n))
            else:
                pose = self._again(hands, pose, stopped)
                self.explorer.hope[:] = 1
                pose = self._explore(hands, pose, stopped, self.changed, 0) if self.changed else pose
            if first or any([self._lost(name) for name in self.places]):
                close = self._name(brain, job, stopped)
                pose = self._explore(hands, pose, stopped, close or None, 0)
                for name, (spot, can_move) in self.spots.items():
                    self._call(name, spot, can_move)
        except Moved as problem:
            trust, pose = problem, list(hands.pair.commanded(hands.attempt))
        self._go(hands, pose, [self.explorer.been[n] for n in self.explorer.way(self.explorer.here, 0)], True)  # back to the start pose
        self.explorer.here = 0
        hands.trail.clear()  # nobody has to go back this way
        if trust:  # start with an empty map next time
            fresh = Scene(self.gap.room)
            self.scene = self.room.scene = fresh
            raise trust
        self.known = self.room.known = not (first and stopped.is_set())
        return looks - self.left[0]

    def _again(self, hands, pose, stopped):
        """Look from the few places that showed the most the first time. Where the way there is no longer free, something was put there."""
        for post in self.posts:
            for n in self.explorer.way(self.explorer.here, post):
                if stopped.is_set():
                    return pose
                goal = self.explorer.been[n]
                blocked = self.explorer.blocked(pose, goal, self.changed)
                if blocked is not None:
                    self.changed.append(self._box(blocked))
                    self.scene.forget(*self.changed[-1], keep=self.room.skin(pose)[0])
                    break
                pose, self.explorer.here = self._go(hands, pose, [goal], True), n
            else:
                self._look(hands)
                self.left[0] -= 1
        return pose

    def _explore(self, hands, pose, stopped, only, spare):
        """Look around while that shows something new, or only between these corners, and leave some looks for later."""
        while self.left[0] > spare and time.monotonic() < self.left[1] and not stopped.is_set():
            found = self.explorer.next(pose, only=only)
            if not found:
                break
            pose = self._go(hands, self._go(hands, pose, found[0][:-1], True), found[0][-1:])
            self._look(hands)
            self.left[0] -= 1
        return pose

    def _look(self, hands):
        pictures = self.eyes.look()
        self.see(hands.pair.measured(), pictures=pictures)

    def _go(self, hands, pose, way, gone=False):
        """Move through these poses, one after the other. Returns the last one. With `gone` the arms have been this way."""
        for goal in way:
            hands._play(self.explorer.rows(pose, goal), listen=False, gone=gone)
            pose = goal
        return pose

    def _box(self, place, one=None):
        """The corners of the room around a place: large enough for a bin, or for a place that was moved."""
        half = np.abs(one["axes"][:, :2]) @ (np.array(one["size"]) / 2) + BESIDE if one else np.array([BESIDE, BESIDE])
        return np.array(place) - [*half[:2], 0.15], np.array(place) + [*half[:2], 0.2]

    # ------------------------------------------------------------ names

    def _name(self, brain, job, stopped):
        """Let the AI name what the pictures show. Returns the corners of what it pointed at. Without an AI that can, or one
        that does not answer, the robot goes on without names: `where` tells the AI every place all the same."""
        self.places, self.spots, chosen = {name: one for name, one in self.places.items() if not self._lost(name)}, {}, self.pictures()
        named = self._ask(brain, job, stopped, chosen)
        self.shown = chosen or self.shown
        for one in named:
            jpeg, self.scene.shots["picture"], _ = chosen[one["picture"]]
            tall, wide = self._size(jpeg)
            spot = self.scene.where("picture", one["point"][0] * wide, one["point"][1] * tall)
            if spot and one["name"] not in self.places:
                self.spots[one["name"]] = spot["place"], one["can_move"]
        return [self._box(place) for place, _ in self.spots.values()]

    def _ask(self, brain, job, stopped, chosen):
        """What the AI says of these pictures. Where it sees glass or a mirror is closed at once, by all pictures that it has said that of."""
        try:
            named, clear, _ = regions.ask(brain, job, [picture for picture, *_ in chosen], stopped) if hasattr(brain, "_ask") and chosen else ([], {}, 0)
        except (OSError, ValueError) as problem:
            print(f"The AI named no places: {problem}", flush=True)
            named, clear = [], {}
        for name, outlines in clear.items():
            sizes = [self._size(chosen[n][0])[::-1] for n, _ in outlines]
            self.panes.setdefault(name, []).extend((chosen[n][1], np.array(corners) * size, size) for (n, corners), size in zip(outlines, sizes))
        self.scene.closed[:] = False
        for outlines in self.panes.values():
            self.scene.shut(outlines, self.room.skin(self.explorer.been[0])[0])
        return named

    def _call(self, name, spot, can_move):
        """Give the surface at this place a name. Where the AI pointed a little beside it, the nearest one counts."""
        for off in ((0, 0), (0.05, 0), (-0.05, 0), (0, 0.05), (0, -0.05)):
            flat = regions.surface(self.scene, np.add(spot, (*off, 0)))
            if flat and flat["lean"] < 60:
                self.places[name] = dict(flat, can_move=can_move)
                return

    def _lost(self, name):
        """After a new look: where a place that can be moved is now. True if it is not to be found any more."""
        old = self.places[name]
        if not old["can_move"]:
            return False
        tries = [np.array(old["place"]) + old["axes"][:, :2] @ [a, b] for a in np.linspace(-BESIDE, BESIDE, 5) for b in np.linspace(-BESIDE, BESIDE, 5)]
        for place in sorted(tries, key=lambda at: float(np.linalg.norm(at - old["place"]))):
            new = regions.surface(self.scene, place)
            if new and all(abs(a - b) < 0.25 * a + 0.02 for a, b in zip(old["size"], new["size"])) and abs(new["place"][2] - old["place"][2]) < 0.03:
                self.places[name] = dict(new, can_move=True, moved=round(math.dist(new["place"], old["place"]), 3))
                return False
        return True

    def picture(self, n):
        """One of the pictures with the names on it, for a person to look at."""
        jpeg, shot, _ = self.shown[n]
        return regions.draw(jpeg, shot, self.places)

    def rename(self, name, new):
        """A person's word on a name. Without a new one the place loses its name."""
        if name in self.places:
            self.places = {(new.strip()[:40] or None) if known == name else known: one for known, one in self.places.items()}
            self.places.pop(None, None)

    def state(self):
        """For the page: the names and how many pictures show them."""
        return dict(places=[regions.words(name, one) for name, one in self.places.items()], names=list(self.places), pictures=len(self.shown))

    # ------------------------------------------------------------ what the AI is told

    @property
    def words(self):
        lines = [regions.words(name, one) for name, one in self.places.items()]
        return "\nWhat stands here, as the robot measured it itself:\n" + "".join(f"- {line}\n" for line in lines) + WAYS

    def where(self, view, x, y):
        """The answer of the tool `where` for one pixel, in words."""
        found = self.scene.where(view, x, y)
        if not found:
            return None
        said = "x %.3f, y %.3f, z %.3f" % found["place"]
        if found["lean"] is not None:
            said += ", level" if found["lean"] <= 8 else ", a wall or the side of a thing" if found["lean"] > 65 else f", leans {found['lean']} degrees, down towards turn {found['way']}"
        for name, one in self.places.items():
            right, ahead, off = one["axes"].T @ (np.array(found["place"]) - one["place"])
            if abs(right) < one["size"][0] / 2 and abs(ahead) < one["size"][1] / 2 and -0.015 < off < 0.3:
                said += f", {'on' if off < 0.015 else f'{off * 100:.0f} cm over'} the {name}"
                break
        return said + ("" if found["sure"] else " (about: look with a hand's camera before you grip there)")
