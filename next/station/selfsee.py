"""The robot finds out by itself where its cameras are. No cards, no clicks, no ruler: its own hand is the marker.

OpenCV does the sums. A hand goes to some places in the air and closes or opens there, so what changes between two pictures
is its fingers. The arm knows where they are, and the camera saw them. Enough of that gives the place of a camera that
stands still, and its lens if it does not tell that itself. An arm often hides a part of its own fingers. So MuJoCo draws
the maker's 3D model as that camera would see it, the middle of what should have changed is compared with the middle of what
did, and the sum is made again, a few times.

That is good to a centimetre or two: enough to find a thing. For the grip the camera on the hand looks from near. Where it
sits comes from the maker's model, and is corrected here if the same marks, seen from several sides, do not come together.

Nothing here moves anything, knows what kind of arm it is or takes the place in front of it for a table. All places are in
metres in the cell, as `station.yam.Reach` counts them.
"""

import copy
import math

import cv2
import numpy as np

ALIKE = 0.45  # how much what changed has to look like the fingers, from 0 to 1
BLUR = 1.5  # how many pixels a hand is seen beside where it is: joints are a little off, and so are pictures. In one 480 high
BEND = 0.04  # how much the lens of an ordinary camera bends its picture, as a rule
FOOT = (0.02, 0.02, 0.01, 0.04)  # how far the right arm stands from where it was told, as a rule: metres, and how far it is turned
LENSES = [330 * 1.1**n for n in range(14)]  # focal lengths to try for a camera that does not tell its own, in a picture 480 high


class Model:
    """The arms by their maker's model: where the fingers are, and what of them a camera would see change."""

    def __init__(self, gap, sizes):
        """`sizes` are those of the pictures it is to be drawn for."""
        import mujoco

        from .yam import Reach

        mine = copy.copy(gap)
        mine.model = m = copy.copy(gap.model)
        self.mujoco, self.model, self.reach, self.screens = mujoco, m, Reach(mine), {}
        m.vis.global_.offwidth, m.vis.global_.offheight = (max(size[k] for size in sizes) for k in (0, 1))
        m.vis.quality.offsamples = 0
        self.shown = mujoco.MjvOption()
        self.shown.sitegroup[:] = 0
        shut, wide = (self._geoms([*gap.arm.home, open_] * 2) for open_ in (0.0, 1.0))
        moves = (np.linalg.norm(shut[0] - wide[0], axis=1) > 0.004) | (np.linalg.norm(shut[1] - wide[1], axis=1) > 0.1)
        there = (m.geom_group < 3) & (m.geom_rgba[:, 3] > 0)
        sides = [np.array([m.body(b).name.startswith(side) for b in m.geom_bodyid]) & there for side in ("left_", "right_")]
        m.geom_group[:] = np.where(sides[0], 0, np.where(sides[1], 1, 5))  # each arm alone, as that is drawn twice as fast
        self.fingers = [np.flatnonzero(moves & side) for side in sides]

    def _geoms(self, row):
        self.reach._place(row)
        self.mujoco.mj_camlight(self.model, self.reach.data)
        return self.reach.data.geom_xpos.copy(), self.reach.data.geom_xmat.copy()

    def middle(self, arm, *rows):
        """The middle of the fingers of one arm, over these poses."""
        return np.mean([self._geoms(row)[0][self.fingers[arm]].mean(axis=0) for row in rows], axis=0)

    def _draw(self, row, camera, arm):
        """1 where this camera would see the fingers of this arm."""
        (w, h), axes, place = camera.size, camera.axes, camera.place
        if camera.size not in self.screens:
            self.screens[camera.size] = self.mujoco.Renderer(self.model, h, w)
            self.screens[camera.size].enable_segmentation_rendering()
        screen, data = self.screens[camera.size], self.reach.data
        self._geoms(row)
        self.shown.geomgroup[:] = [n == arm for n in range(6)]
        screen.update_scene(data, scene_option=self.shown)
        for eye in screen.scene.camera:
            eye.pos, eye.forward, eye.up = place, axes[:, 2], -axes[:, 1]
            eye.frustum_near, eye.frustum_far, eye.frustum_center, eye.frustum_width = 0.02, 10, 0, 0
            eye.frustum_top, eye.frustum_bottom = 0.01 * h / camera.lens[0], -0.01 * h / camera.lens[0]
        found = screen.render()
        return np.isin(found[:, :, 0], self.fingers[arm]) & (found[:, :, 1] == int(self.mujoco.mjtObj.mjOBJ_GEOM))

    def changes(self, camera, arm, before, after):
        """1 where this camera would see something change when the hand of this arm goes from one pose to the other."""
        return self._draw(before, camera, arm) ^ self._draw(after, camera, arm)

    def close(self):
        for screen in self.screens.values():
            screen.close()


class Camera:
    """One that stands still: `size` of its picture, `lens` as (focal length, middle x, middle y, bend) in pixels, its
    `place`, and as the columns of `axes` its right, down and ahead. `right` is where the right arm was told to stand, and `foot`
    how much further it really does as this camera sees it: x, y, z, and the turn to the left."""

    def __init__(self, size, lens=None, right=(0, 0, 0)):
        self.size, self.known = size, lens is not None
        self.lens = np.array([*lens, 0.0] if self.known else [size[1], (size[0] - 1) / 2, (size[1] - 1) / 2, 0.0], dtype=float)
        self.place, self.axes = np.zeros(3), np.eye(3)
        self.right, self.foot = np.array(right, dtype=float), np.zeros(4)

    def of(self, arm):
        """This camera as it stands for that arm, if the arm is taken to stand where it was told."""
        if not arm:
            return self
        seen, turn = copy.copy(self), upright(self.foot[3])
        seen.axes, seen.place = turn.T @ self.axes, turn.T @ (self.place - self.right - self.foot[:3]) + self.right
        return seen

    def matrix(self):
        f, x, y, _ = self.lens
        return np.array([[f, 0, x], [0, f, y], [0, 0, 1.0]])

    def pixels(self, places):
        turn = cv2.Rodrigues(self.axes.T)[0]
        return cv2.projectPoints(np.asarray(places, float), turn, -self.axes.T @ self.place, self.matrix(), np.array([self.lens[3], 0, 0, 0, 0]))[0].reshape(-1, 2)

    def far(self, place):
        return float((np.asarray(place) - self.place) @ self.axes[:, 2])

    def ground(self, x, y, height):
        """The place at this height behind a pixel, or None."""
        way = self.axes @ ray(self.lens, x, y)
        far = (height - self.place[2]) / way[2] if abs(way[2]) > 0.02 else -1
        return self.place + way * far if 0 < far < 10 else None

    def fit(self, arms, places, pixels, rounds=30, told=(0, 0, 0, 0)):
        """Move it to where it sees these places of the left (0) and the right arm (1) at these pixels best, together with the
        right arm's foot, and change its lens if it does not tell that itself. A pixel that is far off has little to say. A
        real lens bends the picture only a little (`BEND`), and an arm stands about where it was `told` (`FOOT`)."""
        turn, move, tall, right = cv2.Rodrigues(self.axes.T)[0].ravel(), -self.axes.T @ self.place, self.size[1] / 480, arms[:, None] == 1
        rule = np.diag((BLUR * tall / np.array([*[1e3] * 6, *FOOT, 1e6, BEND])) ** 2)
        for _ in range(rounds):
            out, sideways = places - self.right, upright(self.foot[3])
            there = np.where(right, out @ sideways.T + self.right + self.foot[:3], places)
            spots, slope = cv2.projectPoints(there, turn, move, self.matrix(), np.array([self.lens[3], 0, 0, 0, 0]))
            off = pixels - spots[:, 0]
            far = np.linalg.norm(off, axis=1)
            say = np.repeat(1 / (1 + (far / max(2 * np.median(far), 3 * tall)) ** 2), 2)[:, None]
            step = slope[:, 3:6].reshape(-1, 2, 3) @ cv2.Rodrigues(turn)[0] * right[..., None]  # what a metre of the foot moves
            around = step @ (out @ (upright(math.pi / 2) @ sideways).T * [1, 1, 0])[..., None]
            slope = np.c_[slope[:, :6], np.concatenate([step, around], axis=2).reshape(-1, 4), slope[:, 6] + slope[:, 7], slope[:, 10]]
            now = np.array([*np.zeros(6), *np.subtract(self.foot, told), 0, self.lens[3]])
            whole, pull = (slope * say).T @ slope + rule, (slope * say).T @ off.ravel() - rule @ now
            some = slice(0, 10 if self.known else 12)
            by = np.zeros(12)
            by[some] = np.linalg.solve(whole[some, some] + np.diag(1e-3 * np.diag(whole)[some] + 1e-9), pull[some])
            by *= min(1, 0.3 / max(abs(by[:6]).max(), 1e-9))
            turn, move, self.foot = turn + by[:3], move + by[3:6], self.foot + by[6:10]
            self.lens[0], self.lens[3] = np.clip(self.lens[0] + by[10], 0.4 * self.size[1], 4 * self.size[1]), np.clip(self.lens[3] + by[11], -0.3, 0.3)
        self._stand(turn, move)

    def _stand(self, turn, move):
        self.axes = cv2.Rodrigues(turn)[0].T
        self.place = -self.axes @ np.ravel(move)


def upright(turn):
    """A turn to the left by so much."""
    return np.array([[math.cos(turn), -math.sin(turn), 0], [math.sin(turn), math.cos(turn), 0], [0, 0, 1]])


def ray(lens, x, y):
    """The way through this pixel: right, down and 1 ahead."""
    f, cx, cy, bend = lens
    return np.array([*cv2.undistortPoints(np.array([[[x, y]]], float), np.array([[f, 0, cx], [0, f, cy], [0, 0, 1.0]]), np.array([bend, 0, 0, 0, 0])).ravel(), 1.0])


def moved(before, after):
    """Where something changed between two pictures: 2 where its colour did, and 1 where it only became darker or brighter. That
    can be a shadow, or grey fingers."""
    a, b = (cv2.GaussianBlur(picture, (0, 0), 1).astype(np.float32) + 20 for picture in (before, after))
    # A cloud, a lamp that flickers or a camera that sets its own brightness changes everything around as well.
    share = np.log(a / b)
    around = cv2.medianBlur(np.clip(128 + 80 * cv2.resize(share, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA), 0, 255).astype(np.uint8), 31)
    share -= (cv2.resize(around, share.shape[1::-1], interpolation=cv2.INTER_LINEAR).astype(np.float32) - 128) / 80
    a = b * np.exp(share)
    small = np.ones((3, 3), np.uint8)
    big = cv2.morphologyEx((np.abs(a - b).max(axis=2) > 28).astype(np.uint8), cv2.MORPH_OPEN, small)
    return big + cv2.morphologyEx(big * (np.ptp(share, axis=2) > 0.13), cv2.MORPH_OPEN, small)


def middle(seen):
    """The middle of what changed, or None if that is too little."""
    coloured = seen == 2
    found = coloured if coloured.sum() > 0.35 * (seen > 0).sum() else seen > 0
    return np.argwhere(found).mean(axis=0)[::-1] if found.sum() > 40 else None


def clusters(seen):
    """The middles of the largest groups of what changed: the fingers, their shadow, somebody who walks by."""
    found = []
    for mask in (seen == 2, seen > 0):
        _, group, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(mask.astype(np.uint8), np.ones((25, 25), np.uint8)))
        found += [middle(seen * (mask & (group == k))) for k in np.argsort(-stats[1:, cv2.CC_STAT_AREA])[:2] + 1]
    return [spot for spot in found if spot is not None]


def slid(should, seen, reach):
    """How far what changed lies beside where it should have, in pixels, or None if nothing up to `reach` away looks like it.
    The whole shape is compared, so that a finger which nobody can make out does not pull the others along."""
    y, x = np.nonzero(should)
    if len(x) < 40:
        return None
    edge, (h, w) = 8, should.shape
    low, high = np.maximum([x.min() - edge, y.min() - edge], 0), np.minimum([x.max() + edge + 1, y.max() + edge + 1], [w, h])
    shape = cv2.GaussianBlur(should[low[1] : high[1], low[0] : high[0]].astype(np.float32), (0, 0), 1.5)
    there = cv2.copyMakeBorder(np.float32([0, 0.6, 1])[seen], reach, reach, reach, reach, cv2.BORDER_CONSTANT, value=0)
    there = cv2.GaussianBlur(there[low[1] : high[1] + 2 * reach, low[0] : high[0] + 2 * reach], (0, 0), 1.5)
    alike = cv2.matchTemplate(there, shape, cv2.TM_CCOEFF_NORMED)
    alike[cv2.matchTemplate(there, np.ones_like(shape), cv2.TM_CCORR) < 0.2 * shape.sum()] = 0  # where nothing changed OpenCV may say anything, also 1
    _, most, _, at = cv2.minMaxLoc(alike)
    return np.subtract(at, reach) if most > ALIKE else None


def find(model, camera, pairs, rounds=4):
    """Where a still camera is, from [(arm, pose, pose, what `moved` between their pictures)], where that arm only opened or
    closed its hand in between. Changes `camera`. Gives how many of them fit in the end, 0 if it is not found."""
    tall = camera.size[1] / 480
    pairs = [one for one in pairs if middle(one[3]) is not None]
    if len(pairs) < 7:
        return 0
    arms = np.array([arm for arm, *_ in pairs])
    places = np.array([model.middle(arm, a, b) for arm, a, b, _ in pairs])
    maybe = [(place, spot) for place, (*_, seen) in zip(places, pairs) for spot in clusters(seen)]
    best = 0, None
    for f in [camera.lens[0]] if camera.known else [f * tall for f in LENSES]:
        camera.lens[0] = f
        good, turn, move, fit = cv2.solvePnPRansac(*(np.array(part) for part in zip(*maybe)), camera.matrix(), None, reprojectionError=16 * tall,
                                                   iterationsCount=1500, flags=cv2.SOLVEPNP_AP3P)
        if good and len(fit) > best[0]:
            best = len(fit), (f, turn, move)
    if best[0] < 6:
        return 0
    camera.lens[0], camera.lens[3], camera.foot = best[1][0], 0, np.zeros(4)
    camera._stand(*best[1][1:])
    keep = np.zeros(0)
    for n in range(rounds):
        goal, miss = np.zeros((len(pairs), 2)), np.full(len(pairs), np.inf)
        for k, (arm, a, b, seen) in enumerate(pairs):
            seen_by = camera.of(arm)
            off = slid(model.changes(seen_by, arm, a, b), seen, int((44 - 10 * n) * tall))
            if off is not None:
                goal[k], miss[k] = seen_by.pixels(places[k : k + 1])[0] + off, np.linalg.norm(off)
        keep = np.isfinite(miss)
        keep &= miss < max(3 * np.median(miss[keep]) if keep.any() else 0, 3 * tall)
        if keep.sum() < 6:
            return 0
        camera.marks = arms[keep], places[keep], goal[keep]
        camera.fit(*camera.marks)
    return int(keep.sum())


def doubt(camera, spots, chance, tries=30, share=0.9):
    """How far off places on the ground may be, in metres, as a rule and at the worst of these `spots`: by how much they move when
    the sum is made again with other choices of the same marks, each `BLUR` pixels beside itself, as no arm and no picture is better."""
    marks = camera.marks
    pixels, moves = camera.pixels(spots), []
    inside = (pixels > 0).all(axis=1) & (pixels < camera.size).all(axis=1) & (camera.place[2] - spots[:, 2] > 0.17 * np.linalg.norm(spots - camera.place, axis=1))
    for _ in range(tries if inside.any() else 0):
        some = [chance.randrange(len(marks[0])) for _ in marks[0]]
        if len(set(some)) < 6:
            continue
        other, (arms, places, goal) = copy.deepcopy(camera), (part[some] for part in marks)
        beside = np.array([[chance.gauss(0, BLUR), chance.gauss(0, BLUR)] for _ in some]) * camera.size[1] / 480
        other.fit(arms, places, goal + beside, 12, [chance.gauss(0, most) for most in FOOT])
        found = [other.ground(*pixel, spot[2]) for pixel, spot in zip(pixels[inside], spots[inside])]
        moves.append([math.inf if place is None else math.dist(place, spot) for place, spot in zip(found, spots[inside])])
    if len(moves) < tries / 2:
        return math.inf, math.inf
    each = np.sort(moves, axis=0)[int(share * len(moves))]  # that many of them are nearer
    return float(each.mean()), float(each.max())


def proof(model, camera, pairs):
    """For pairs that were not in the sum: how far the fingers are from where the camera now says, in metres."""
    found = []
    for arm, a, b, seen in pairs:
        seen_by = camera.of(arm)
        should = model.changes(seen_by, arm, a, b)
        if should.sum() > 40:  # else this camera does not see that place
            off = slid(should, seen, 40)
            found.append(math.inf if off is None else float(np.linalg.norm(off)) * seen_by.far(model.middle(arm, a, b)) / camera.lens[0])
    return found


def mount(looks):
    """How a camera with distances really sits on its hand, from [(place and axes by the maker's model, picture, metres, lens)].

    The same marks, seen from several sides, have to come together at one place each. Gives (turn, move) in the camera's own
    frame, how far apart the marks were before and how far after, in metres, or None where there are too few marks."""
    sift, match, seen, share = cv2.SIFT_create(500, contrastThreshold=0.02), cv2.BFMatcher(), [], []
    for place, axes, picture, far, (fx, fy, cx, cy) in looks:
        keys, marks = sift.detectAndCompute(cv2.cvtColor(picture, cv2.COLOR_RGB2GRAY), None)
        x, y = np.array([key.pt for key in keys]).reshape(-1, 2).T
        d = cv2.medianBlur(far.astype(np.float32), 5)[y.astype(int), x.astype(int)]
        good = (d > 0.17) & (d < 0.8)  # nearer than that are its own fingers
        seen.append((place, axes, np.stack([(x - cx) / fx * d, (y - cy) / fy * d, d], axis=1)[good], marks[good] if marks is not None else None))
    rows = []
    for i, (place, axes, points, marks) in enumerate(seen):
        for place2, axes2, points2, marks2 in seen[i + 1 :]:
            if min(len(points), len(points2)) > 5:
                twins = [one[0] for one in match.knnMatch(marks, marks2, k=2) if len(one) == 2 and one[0].distance < 0.7 * one[1].distance]
                rows += [(axes, place, points[t.queryIdx], axes2, place2, points2[t.trainIdx]) for t in twins]
                share += [1 / max(len(twins), 4)] * len(twins)  # two pictures full of marks say no more than two with some
    if len(rows) < 30:
        return None
    a, p, x, b, q, y = (np.array(part) for part in zip(*rows))
    turn, move, first, share = np.eye(3), np.zeros(3), None, np.sqrt(share)
    cross = lambda v: np.stack([np.zeros(len(v)), -v[:, 2], v[:, 1], v[:, 2], np.zeros(len(v)), -v[:, 0], -v[:, 1], v[:, 0], np.zeros(len(v))], axis=1).reshape(-1, 3, 3)
    for n in range(15):
        u, v = x @ turn.T, y @ turn.T
        off = np.einsum("nij,nj->ni", a, u + move) + p - np.einsum("nij,nj->ni", b, v + move) - q
        size = np.linalg.norm(off, axis=1)
        near = size < max(0.04 * 0.8**n, 0.008)
        if near.sum() < 25:
            return None
        first = first or float(np.median(size[near]))
        say = (share * 2 / 0.004 / (1 + (size / 0.004) ** 2))[near]
        slope = np.concatenate([b @ cross(v) - a @ cross(u), a - b], axis=2)[near] * say[:, None, None]
        # It is not far from where the drawing says: about 5 mm and 2 degrees. That decides what these pictures cannot tell.
        lean, far = cv2.Rodrigues(turn)[0].ravel(), np.diag([1 / 0.035] * 3 + [1 / 0.005] * 3)
        by = np.linalg.lstsq(np.r_[slope.reshape(-1, 6), far], np.r_[(-off[near] * say[:, None]).ravel(), -far @ np.r_[lean, move]], rcond=None)[0]
        turn, move = cv2.Rodrigues(by[:3])[0] @ turn, move + by[3:]
    return turn, move, first, float(np.median(size[near]))
