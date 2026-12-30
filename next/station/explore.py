"""The arms look around by themselves until they know what stands in front of them.

Every movement goes only through room that a camera has already seen empty, so the first ones are small. The next look is
the one that should show the most of what is still unknown, for the time it takes to get there. Nothing here knows which
arm it is or what the place looks like: joints are tried at random, and the maker's model and the map say what comes of it.
"""

import math

import numpy as np

from .scene import CELL

RAYS, AHEAD = (8, 6), np.arange(0.08, 0.85, 0.035, dtype=np.float32)
TRIES, ENDS, WAYS = 700, 250, 25  # poses to think about for each look, and how many of the best are tried for room and for a way there
ENOUGH = 0.0012  # of the cube of how far the arm reaches, up to 80 cm. A look that would show less new room than this is not worth its time
COARSE = 5  # cells: a cube in which it is remembered how often a look showed less than it should have
AGAIN = 12  # times that new poses are thought up before a hand stays where it is. Of a large arm that knows little yet only one time in three brings one
PACE = 0.04  # radians from one setpoint to the next, 30 a second
STEP = 0.05  # radians between two places on a way that are checked


class Explorer:
    """`room` is the check against the map, `reach` plans, `eyes` are {arm: name of the camera on its hand}."""

    def __init__(self, room, reach, eyes, size=(640, 480), seed=0):
        self.room, self.scene, self.gap, self.reach, self.eyes = room, room.scene, room.gap, reach, eyes
        self.gap.map = room  # from now on every check of the distance asks the map too
        self.chance, self.row, self.size = np.random.default_rng(seed), reach.row, size
        # A little inside of what each joint may do, as a sum that ends just outside of it is refused by `station.pair`.
        self.ranges = [np.clip(np.array(reach.range[arm]), -math.pi, math.pi) + [0.002, -0.002] for arm in (0, 1)]
        self.enough = {}
        self.worth = {arm: self._worth(arm) for arm in eyes}
        self.been, self.links, self.here = [], [], 0  # where the arms were, and from where they came there
        self.hope, self.hoped = np.ones([n // COARSE + 1 for n in self.scene.shape], np.float32), []

    def next(self, pose, only=None):
        """The best next look: (the poses to go through, how many litres it should show) or None. Both hands go at once. Where
        the straight way is not known to be free, a hand first goes back to where it was before. With `only` nothing counts but
        what lies between these pairs of corners."""
        if not self.been:
            self.been, self.links = [list(pose)], [[]]
        for last in self.hoped:  # what would be new there now is what that look should have shown and did not
            self.hope[tuple(np.unique(self._gain(*last, rays=(32, 24))[1] // COARSE, axis=1))] *= 0.2
        self.close, self.hoped = self._close(only), []
        here, goal, shown = self.here, list(pose), 0.0
        for arm, view in self.eyes.items():
            found = next(filter(None, (self._best(arm, view, pose, goal, here, near=bool(shown)) for _ in range(AGAIN))), None)
            if found:
                there, gain, camera, begin = found
                goal, shown = there, shown + gain * 1000
                self.hoped.append((arm, view, *camera))
                if begin != here:
                    here = begin
                    break
        if not shown:
            return None
        way = [self.been[n] for n in self.way(self.here, here)]
        self.went(goal, here)
        return way + [goal], shown

    def went(self, goal, begin=None):
        """Remember a way that the arms go now, from where they are or from an earlier place."""
        begin = self.here if begin is None else begin
        self.been.append(list(goal))
        self.links.append([begin])
        self.links[begin].append(len(self.been) - 1)
        self.here = len(self.been) - 1

    def way(self, a, b):
        """The places to go through from one where the arms have been to another, as numbers: as they went before, but straight
        wherever that is known to be free."""
        line, short, at = self.steps(a, b), [], a
        while line:
            far = next((k for k in range(len(line) - 1, 0, -1) if self.free(self.been[at], self.been[line[k]])), 0)
            at, line = line[far], line[far + 1 :]
            short.append(at)
        return short

    def steps(self, a, b):
        """The same, only by ways that they have gone."""
        came, line = {a: None}, [a]
        for at in line:
            for n in self.links[at]:
                if n not in came:
                    came[n] = at
                    line.append(n)
        way = []
        while b != a:
            way, b = [b, *way], came[b]
        return way

    def _best(self, arm, view, pose, goal, here, near=False):
        """The look of one hand that shows the most for its time, among new random ones, while the other hand goes to `goal`."""
        joints, part = self._tries(arm, pose), self.row.turns[arm]
        cameras = self._cameras(arm, pose, joints)
        gain, ways = self._gain(arm, view, *cameras)[0], 0
        far = np.abs(joints - np.array(pose[part])).max(axis=1)
        for k in np.argsort(-gain / (1.5 + far))[:ENDS]:
            if gain[k] < self.enough[arm] or ways >= WAYS:
                break
            there = list(goal)
            there[part] = map(float, joints[k])
            if self.room.worst(there) is not None:  # before the way there, which takes longer
                continue
            ways += 1
            if self.free(pose, there):
                return there, gain[k], [one[k : k + 1] for one in cameras], here
            if near:
                continue
            for n in sorted(range(len(self.been)), key=lambda n: np.abs(np.array(self.been[n][part]) - joints[k]).max())[:3]:
                there = list(self.been[n])
                there[part] = map(float, joints[k])
                if n != here and self.free(self.been[n], there):
                    return there, gain[k], [one[k : k + 1] for one in cameras], n
        return None

    def free(self, a, b):
        """Whether the straight way between two poses is known to be empty: first here and there, then every setpoint of it."""
        rows = self.rows(a, b)
        some = rows[:: -max(1, len(rows) // max(1, math.ceil(max(abs(x - y) for x, y in zip(a, b)) / STEP)))]
        return all(self.gap(row) for row in some) and all(self.gap(row) for row in rows)

    def blocked(self, a, b, changed):
        """Where an arm would touch something on a way that it has gone before, or None. In what has `changed`, between these
        pairs of corners, also where nobody has looked again yet."""
        for row in self.rows(a, b):
            points = self.room.skin(row)[0][self.room.own]
            at, inside = self.scene._cells(points)
            new = np.any([((points > low) & (points < high)).all(axis=1) for low, high in changed], axis=0) if changed else False
            bad = inside & (self.scene.solid[at] | new & ~self.scene.empty[at] & ~self.scene.told[at])
            if bad.any():
                return points[bad][0]

    def rows(self, a, b):
        """The setpoints of the straight way between two poses."""
        return self.reach.timed(a, [b], 0.4, 30, PACE)

    def _tries(self, arm, pose):
        now, (low, high) = np.array(pose[self.row.turns[arm]]), self.ranges[arm].T
        near = now + self.chance.normal(size=(TRIES, len(now))) * self.chance.choice((0.1, 0.3, 0.7), size=(TRIES, 1))
        anywhere, one = self.chance.uniform(low, high, (TRIES // 2, len(now))), self.reach.arm
        bends = np.array([one.mirror(b) if one.tilts and arm else b for b in one.bends])  # as this arm usually works, more or less
        anywhere[::2, -bends.shape[1]:] = bends[self.chance.integers(len(bends), size=len(anywhere[::2]))] + self.chance.normal(0, 0.5, anywhere[::2, -bends.shape[1]:].shape)
        tries = np.clip(np.concatenate([near, anywhere]), low, high)
        if one.still is not None:
            tries[:, one.still] = now[one.still]
        return tries

    def _cameras(self, arm, pose, joints):
        """Where the camera of this hand is for each of these joints, and how it is turned."""
        body, full, found = ("left_camera", "right_camera")[arm], list(pose), []
        for one in joints:
            full[self.row.turns[arm]] = map(float, one)
            found.append(self.reach.frame(full, body))
        return tuple(np.array(part, np.float32) for part in zip(*found))

    def _gain(self, arm, view, places, axes, rays=RAYS):
        """How much unknown room a camera would show from each of these places, in cubic metres, and which cells. Where cameras
        got no distance the last times, they probably get none now either."""
        scene, (fx, fy, cx, cy) = self.scene, self.scene.shots[view][1]
        x, y = np.meshgrid(*((np.arange(n) + 0.5) * size / n for n, size in zip(rays, self.size)))
        size = AHEAD ** 2 * (AHEAD[1] - AHEAD[0]) * (self.size[0] / rays[0] / fx) * (self.size[1] / rays[1] / fy)
        rays = np.stack([(x - cx) / fx, (y - cy) / fy, np.ones_like(x)], axis=-1).reshape(-1, 3).astype(np.float32)
        points = places[:, None, None] + np.einsum("nij,rj->nri", axes, rays)[:, :, None] * AHEAD[None, None, :, None]
        cells, inside = scene._cells(points)
        at = np.ravel_multi_index(cells, scene.shape)
        solid = scene.solid.reshape(-1)[at]
        unknown = inside & ~solid & ~scene.empty.reshape(-1)[at]
        seen = np.logical_and.accumulate(inside & ~solid, axis=-1) & unknown
        seen &= np.cumsum(seen, axis=-1, dtype=np.uint8) <= 8  # 30 cm of nothing known: something will stand there
        worth = seen * self.worth[arm].reshape(-1)[at] * (self.hope * self.close)[tuple(part // COARSE for part in cells)]
        return (worth @ size).sum(axis=1), np.stack([part[seen] for part in cells])

    def _close(self, only):
        """The work is where things stand, not in the middle of the air: what is within 15 cm of a surface, or 30 cm over it, counts four times."""
        if only is not None:
            part = np.zeros(self.hope.shape, np.float32)
            for low, high in only:
                a, b = (np.clip(((np.asarray(v) - self.scene.low) / CELL / COARSE).astype(int), 0, self.hope.shape) for v in (low, high))
                part[tuple(slice(p, q + 1) for p, q in zip(a, b))] = 1
            return part
        solid = np.zeros(self.hope.shape, bool)
        solid[tuple(np.unique(np.argwhere(self.scene.solid) // COARSE, axis=0).T)] = True
        for axis in range(3):
            part = np.moveaxis(solid, axis, 0)
            old = part.copy()
            for way in range(1, 7 if axis == 2 else 4):  # higher up is the hand itself while its fingers work low
                part[way:] |= old[:-way]
                if way < 4:
                    part[:-way] |= old[way:]
        return np.where(solid, 1.0, 0.25).astype(np.float32)

    def _worth(self, arm):
        """What it is worth to know a cell: nothing where this hand never gets, and little behind its foot."""
        scene, foot = self.scene, self.reach.model.body(("left_base", "right_base")[arm])
        full, out = [0.0] * self.row.size, []
        for one in self.chance.uniform(*self.ranges[arm].T, (300, self.row.joints)):
            full[self.row.turns[arm]] = map(float, one)
            out.append(self.reach.hands(full)[arm][0])
        far = np.percentile(np.linalg.norm(np.array(out) - foot.pos, axis=1), 97) + 0.05
        self.enough[arm] = ENOUGH * min(far, 0.8) ** 3
        away = [np.arange(n, dtype=np.float32) * CELL + low - at for n, low, at in zip(scene.shape, scene.low, foot.pos)]
        x, y, z = away[0][:, None, None], away[1][None, :, None], away[2][None, None, :]
        turn = 0 if self.reach.arm.tilts else 2 * math.atan2(foot.quat[3], foot.quat[0])
        ahead = x * math.cos(turn) + y * math.sin(turn) > 0.3 * np.hypot(x, y)  # 70 degrees to each side
        return np.where(x * x + y * y + z * z < far * far, np.where(ahead, 1.0, 0.1), 0).astype(np.float32)
