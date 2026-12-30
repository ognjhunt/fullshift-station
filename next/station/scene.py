"""What stands in front of the robot, as a map in three dimensions. Nothing here takes it for a flat table.

The map itself is Open3D's (MIT, `pip install open3d-cpu`; on a Mac or Windows `open3d`): it puts the distances of many
pictures together in cells of one centimetre, each picture taken from a place that is known, and gives the points of all
surfaces. There are two of it. One holds the surfaces as well as they are known. The other holds what is empty, and
takes every distance shorter by all that may be wrong with it. So a cell is one of three:

    solid      a surface was seen in it, or just in front of it
    empty      a camera saw through all of it, with room to spare
    not seen   nobody knows. This counts as solid for every movement

What no camera measures, the map does not have: clear glass lets the camera see what stands behind it, and a mirror shows room
that is not there. Both are taken for empty, until somebody says where they are (`shut`). The axes of a camera are its right, down and ahead as columns, as in `station.eyes`.
"""

import math
import threading

import numpy as np

from .yam import OUTER

CELL = 0.01
OFF, LEAN = 0.005, math.radians(0.5)  # how far a camera may be from where the robot thinks it is, and how far turned
NOISE = 0.013  # metres by which a small distance camera on a hand is wrong one metre away. It grows with the square of that
FAR = 1.0  # metres. What is further away is too blurred to say anything about one centimetre
MOST = 4  # looks that a cell remembers, so that a thing that was taken away is forgotten after about four more
START = 0.10  # metres around the arms in their start pose that somebody has to keep free: no camera can look there first
HELD, LONGEST = 0.05, 0.12  # metres around the middle of the fingertips that a thing in the hand is taken to fill, when nothing tells more, and at most
SPARE = 0.05  # metres more than that around where it was taken or is put down, in which it may be near other things
SAG, NEAR = 0.01, 0.09  # metres that soft arms hang lower or trail behind, and how near to where they grip or arrive fingers may touch things
WRIST = 0.35  # metres from the fingertips in the start pose: what is further away is no part of the hand and its wrist
GRIP = 0.07  # metres around the middle of the fingertips that belong to a grip
CHANGED, BESIDE = 0.025, 0.1  # metres that a surface has to be elsewhere to have been moved, and how much around it is then forgotten
DIP = 0.035  # how far inside of what is not empty a fingertip may be: the map keeps 2 to 3 cm before every surface


def _open3d():
    try:
        import open3d
    except ImportError:
        raise ValueError("The map of the place needs Open3D: pip install open3d-cpu (on a Mac or Windows: open3d).") from None
    open3d.utility.set_verbosity_level(open3d.utility.VerbosityLevel.Error)
    return open3d


class Grid:
    """One of Open3D's maps, with every cell of the room there from the start, not only those near a surface."""

    def __init__(self, o3d, keys, low, shape, skin):
        self.core, self.o3d, self.keys, self.skin = o3d.core, o3d, keys, skin
        self.map = o3d.t.geometry.VoxelBlockGrid(("tsdf", "weight"), (o3d.core.float32,) * 2, ((1,), (1,)), CELL, 8, 2 * len(keys))
        self.map.hashmap().activate(o3d.core.Tensor(keys))
        places, order = self.map.voxel_coordinates_and_flattened_indices()
        self.order = np.empty(shape, np.int32)
        self.order[tuple(np.round((places.numpy() - low) / CELL).astype(int).T)] = order.numpy()
        # From -1 behind a surface over 0 on it to 1 where `skin` cells before it nothing is, and how many looks say so.
        self.value, self.looks = (self.map.attribute(name).reshape((-1,)).numpy() for name in ("tsdf", "weight"))

    def add(self, far, lens, place, axes, near):
        """One more picture, for these blocks of cells."""
        if far.any():
            self.map.integrate(self.core.Tensor(self.keys[near]), self.o3d.t.geometry.Image(self.core.Tensor(np.ascontiguousarray(far, np.float32))),
                               *self.camera(lens, place, axes), 1.0, 20.0, float(self.skin))
        np.minimum(self.looks, MOST, out=self.looks)

    def camera(self, lens, place, axes):
        out = np.eye(4)
        out[:3, :3], out[:3, 3] = axes.T, -axes.T @ place
        return self.core.Tensor(np.array([[lens[0], 0, lens[2]], [0, lens[1], lens[3]], [0, 0, 1.0]])), self.core.Tensor(out)


class Scene:
    """`room` is the inside of the guard, as in `station.yam.Gap`. All places are in the cell's own metres."""

    def __init__(self, room):
        self.o3d, block = _open3d(), 8 * CELL
        first = [math.floor(a / block + 1e-6) for a, _ in room]
        count = [math.ceil(b / block - 1e-6) - a for (_, b), a in zip(room, first)]
        self.low, self.shape = np.array(first, np.float32) * block, tuple(8 * n for n in count)
        self.keys = np.stack(np.meshgrid(*[np.arange(a, a + n) for a, n in zip(first, count)], indexing="ij"), axis=-1).reshape(-1, 3).astype(np.int32)
        self.here, self.air = (Grid(self.o3d, self.keys, self.low, self.shape, skin) for skin in (2, 1))
        self.told, self.solid, self.empty, self.closed = (np.zeros(self.shape, bool) for _ in range(4))
        self.free = tuple(np.zeros(self.shape, np.uint8) for _ in range(4))
        self.within = np.zeros(self.shape, bool)  # inside of what was seen to be solid, and not only at its surface
        self.shots, self.lock = {}, threading.RLock()
        self._sort()

    # ------------------------------------------------------------ looking

    def look(self, view, far, lens, place, axes, own=None, check=False):
        """Add one picture: distances in metres (0 where there are none, None for a camera without), its lens as (fx, fy,
        cx, cy) and perhaps how it bends the picture, and where the camera was. `own` are points of the robot itself, which
        is not a part of the place, and which of them are fingers or something held: only these may have touched something.
        Where nothing was measured nothing is called empty.

        With `check` it is compared with the map first, and what is not as it was is forgotten. That returns how much of the
        picture did not fit, from 0 to 1, and the corners of each part that was forgotten."""
        import cv2

        place, axes = np.asarray(place, np.float32), np.asarray(axes, np.float32)
        with self.lock:
            self.shots[view] = None, lens, place, axes
            if far is None:
                return 0.0, []
            far = cv2.medianBlur(np.asarray(far, np.float32), 5)  # single holes and single wrong points go
            box = lambda n: np.ones((n, n), np.uint8)
            jump = cv2.dilate(far, box(5)) - cv2.erode(np.where(far > 0, far, 99), box(5)) > 0.015 + 0.03 * far + 0.02 * far ** 3  # an edge smears
            sharp = np.where(jump | (far > 90), 0, far)
            if own is not None:  # cables and covers reach a little further than the shapes in the maker's model
                sharp = np.where(self._shows(far, lens, place, axes, self._around(own[0], 0.045)), 0, sharp)
            self.shots[view] = sharp, lens, place, axes
            share, changed = self._differs(sharp, lens, place, axes) if check else (0.0, [])
            for corners in changed:
                self.forget(*corners, keep=None if own is None else own[0])
            way = (self.keys + 0.5) * 8 * CELL - place
            off = np.linalg.norm(way, axis=1)
            corner = math.sqrt(1 + (lens[2] / lens[0]) ** 2 + (lens[3] / lens[1]) ** 2)
            near = np.nonzero((off < FAR) & (way @ axes[:, 2] > off / corner - 0.08))[0]  # the blocks of cells in the picture
            if not len(near):
                return share, changed
            self.here.add(sharp, lens, place, axes, near)
            # What a pixel saw through is only as far as the nearest thing beside it, and less what may be wrong. Beside is
            # half a cell and what the camera may be off, and the nearer that is, the more pixels.
            short, turned = cv2.erode(far, box(11)), LEAN * lens[0]
            for less, wide in ((5, 21), (10, 41), (20, 61)):
                thin = cv2.erode(far, box(wide))
                short = np.where(thin < (OFF + CELL / 2) * lens[0] / max(less - turned, 0.1), thin, short)
            self.air.add(np.maximum(short - OFF - LEAN * short - 3 * NOISE * short ** 2, 0), lens, place, axes, near)
            part = self.keys[near] * 8 - np.round(self.low / CELL).astype(int)
            part = [part, part + 8]
            if own is not None:  # nothing solid can be where the robot itself is: that was a wrong distance
                ghost = self._around(own[0][~own[1]], 0.015) & self.solid
                self.told |= ghost
                self.here.looks[self.here.order[ghost]] = 0
                part.append(np.argwhere(ghost))
            self._sort(np.concatenate(part))
            return share, changed

    def _differs(self, far, lens, place, axes):
        """How much of this picture does not fit the map, and the corners of what must have changed: things that are new there
        or gone. A narrow strip does not count, as every edge looks a little different from elsewhere."""
        import cv2

        step = max(far.shape[1] // 80, 1)
        y, x = np.mgrid[step // 2 : far.shape[0] : step, step // 2 : far.shape[1] : step]
        now, rays = far[y, x], rays_of(lens, x.ravel(), y.ravel()) @ axes.T
        then, up = self._meet(place, rays, 1.4 * FAR)
        then, flat = then.reshape(now.shape), np.abs((up * rays).sum(axis=1)).reshape(now.shape)  # how much of a step along the ray leads away from the surface
        at, inside = self._cells(place + rays * now.reshape(-1, 1))
        inside, new = inside.reshape(now.shape), self.empty[at].reshape(now.shape)
        there = (now > 0) & ((then < FAR) | inside & new & (now < FAR))  # what is gone may leave nothing near behind it
        slack = CHANGED + 2 * NOISE * now ** 2
        nearer = then - now > slack
        off = np.where(nearer, new, (now - np.minimum(then, now)) * flat > slack)
        off = cv2.morphologyEx((there & off).astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8)) > 0
        # Nobody knows how deep a new thing is: what lies behind it, for up to 30 cm, is forgotten too.
        points, behind = ((place + rays * deep.reshape(-1, 1))[off.ravel()] for deep in (np.minimum(now, then), np.minimum(now + 0.3, then)))
        if there.sum() < 100 or not len(points):
            return 0.0, []
        cloud = self.o3d.geometry.PointCloud(self.o3d.utility.Vector3dVector(points.astype(float)))
        groups = np.array(cloud.cluster_dbscan(eps=0.05, min_points=5))
        parts = [np.concatenate([points[groups == n], behind[groups == n]]) for n in range(groups.max() + 1)]
        return float(off.sum() / there.sum()), [(part.min(axis=0) - BESIDE, part.max(axis=0) + BESIDE) for part in parts]

    def _shows(self, far, lens, place, axes, cells):
        """Which pixels show something in these cells."""
        y, x = np.mgrid[0 : far.shape[0], 0 : far.shape[1]].astype(np.float32)
        at, inside = self._cells(place + np.stack([(x - lens[2]) / lens[0] * far, (y - lens[3]) / lens[1] * far, far], axis=-1) @ axes.T)
        return cells[at] & inside & (far > 0)

    def _sort(self, changed=None):
        """Work out what is solid, empty and near, for the part of the map between these cells, or for all of it."""
        a, b = (0, 0, 0) if changed is None else changed.min(axis=0), self.shape if changed is None else changed.max(axis=0)
        wide = tuple(slice(max(p - 8, 0), min(q + 8, n)) for p, q, n in zip(a, b, self.shape))
        part = tuple(slice(max(p - 4, 0), min(q + 4, n)) for p, q, n in zip(a, b, self.shape))
        inner = tuple(slice(p.start - w.start, p.stop - w.start) for p, w in zip(part, wide))
        here, air = self.here.order[wide], self.air.order[wide]
        solid, closed = (self.here.looks[here] > 0) & (self.here.value[here] < 0.5), self.closed[wide]
        empty = (self.air.looks[air] > 0) & (self.air.value[air] > 0.95) & ~solid & ~closed
        told = self.told[wide] & ~solid & ~closed
        self.solid[wide], self.empty[wide] = solid, empty
        beside = empty | told | (self.here.looks[here] > 0) & (self.here.value[here] > 0.95) & ~closed  # or 2 cm in front of a surface that was measured
        self.within[wide] = (self.here.looks[here] > 1.5) & (self.here.value[here] < -0.4) & ~told
        # In cells and squared, how far each cell is from the next one that is not like it. The third is for what a single look
        # may have got wrong: it only knows what was seen to be solid twice. The fourth is for hands at work.
        for free, like in zip(self.free, (empty | told, ~(empty | told), ~(solid & (self.here.looks[here] > 1.5) | closed), beside)):
            free[part] = _apart(like)[inner]

    def tell(self, points, wide):
        """Room that is empty by somebody's word and not by a picture: close around the hands in their start pose. It holds
        until a camera sees something there. Under them is a table as a rule, so it reaches only 2 cm further down than they do."""
        with self.lock:
            mine = self._around(points, wide)
            mine[:, :, : max(math.ceil((np.min(points, axis=0)[2] - 0.02 - self.low[2]) / CELL), 0)] = False
            self.told |= mine
            self._sort(np.argwhere(mine))

    def shut(self, outlines, keep):
        """Close the room in which a pane of glass or a mirror may stand, as no camera measures it. Each outline is (shot of
        `shots`, corners in pixels, (wide, tall)). That is what lies in one of them, less what another picture shows to be
        beside the pane. One picture alone does not tell how far away it is, so then the whole way is closed. Not within `START`
        of the points `keep`."""
        import cv2

        with self.lock:
            cells = np.argwhere(np.ones(self.shape, bool))
            within, beside = np.zeros((2, len(cells)), bool)
            for (far, lens, place, axes), corners, size in outlines:
                inner = np.zeros(size[::-1], np.uint8)
                cv2.fillPoly(inner, [np.round(corners).astype(np.int32)], 1)
                inner = cv2.dilate(inner, np.ones((size[0] // 20 | 1,) * 2, np.uint8)) > 0  # nobody outlines a thing exactly
                right, down, ahead = ((cells * CELL + self.low - place) @ axes).T
                deep = np.maximum(ahead, 1e-3)
                x, y = (np.clip(np.round(v), -1, 1e6).astype(int) for v in (right / deep * lens[0] + lens[2], down / deep * lens[1] + lens[3]))
                shown = np.nonzero((ahead > 0.05) & (x >= 0) & (x < size[0]) & (y >= 0) & (y < size[1]))[0]
                spot = y[shown], x[shown]
                within[shown] |= inner[spot]
                beside[shown] |= ~inner[spot] & (far is None or ahead[shown] < far[spot])
            self.closed |= (within & ~beside).reshape(self.shape) & ~self._around(keep, START)
            self._sort()

    def forget(self, low, high, keep=None):
        """Take back what is known of a part of the room, from one corner to the other, because something there may have moved.
        A person's word (`tell`) stays. Not close to the points `keep`: where an arm is nothing else can be."""
        with self.lock:
            a, b = (np.clip(np.floor((np.asarray(v) - self.low) / CELL).astype(int), 0, self.shape) for v in (low, high))
            part = tuple(slice(p, q + 1) for p, q in zip(a, b))
            gone = np.ones(self.shape, bool) if keep is None else ~self._around(keep, 0.04)
            for grid in (self.here, self.air):
                grid.looks[grid.order[part][gone[part]]] = 0
            self._sort(np.stack([a, b]))

    def _cells(self, points):
        """The cells of these places, and which of the places are inside the room at all."""
        at = np.floor((points - self.low) / CELL + 0.5).astype(np.int32)
        inside = ((at >= 0) & (at < self.shape)).all(axis=-1)
        return tuple(np.moveaxis(np.where(inside[..., None], at, 0), -1, 0)), inside

    def _around(self, points, wide):
        """Every cell within `wide` metres of one of these points."""
        found, n = np.zeros(self.shape, bool), math.ceil(wide / CELL)
        ball = np.stack(np.meshgrid(*[np.arange(-n, n + 1)] * 3, indexing="ij"), axis=-1).reshape(-1, 3)
        ball = ball[(ball ** 2).sum(axis=1) <= (wide / CELL) ** 2]
        at = np.unique(np.round((np.asarray(points) - self.low) / CELL).astype(int), axis=0)
        at = (at[:, None] + ball[None]).reshape(-1, 3)
        found[tuple(at[((at >= 0) & (at < self.shape)).all(axis=1)].T)] = True
        return found

    # ------------------------------------------------------------ is there room

    def tight(self, points, room=0.0, dip=0.0, told=False, beside=False):
        """Which of these places have less than `room` metres of seen, empty room around them. With `dip` they may touch what
        is there, and be so far inside what is not known to be empty. With `told` only what was seen to be solid, and more
        than once, counts. With `beside` they may come 2 cm near to a surface that was measured, and not only as near as the
        map calls empty."""
        empty, other, clear, near = self.free
        at, inside = self._cells(points)
        if dip:
            return ~inside | (other[at] > (dip / CELL) ** 2) | self.within[at] | self.closed[at]
        return ~inside | ((clear if told else near if beside else empty)[at] < (room / CELL + 0.5) ** 2)

    def struck(self, points):
        """Which of these places are inside of something that was seen more than once."""
        at, inside = self._cells(points)
        return inside & self.within[at]

    # ------------------------------------------------------------ what is behind a pixel

    def _meet(self, place, rays, far=3.0):
        """How far along each of these rays the first surface is, in lengths of the ray and not finite where there is none,
        and which way it faces. Open3D can do this too, but keeps this whole program waiting for a third of a second
        meanwhile, and then `station.pair` holds the arms."""
        long, step = np.linalg.norm(rays, axis=1), CELL / 2
        ways = rays / long[:, None]
        along = np.arange(0.03, far, step, dtype=np.float32)
        at, inside = self._cells(place + along[None, :, None] * ways[:, None])
        at = self.here.order[at]
        value, known = self.here.value[at], inside & (self.here.looks[at] > 0)
        cross = known[:, 1:] & known[:, :-1] & (value[:, 1:] <= 0) & (value[:, :-1] > 0)
        hit, first = cross.any(axis=1), np.argmax(cross, axis=1)
        fine = along[first][:, None] + np.arange(-3, 5) * step  # the cells are coarse, so look between them there
        near = self._between(place + fine[..., None] * ways[:, None])
        down = (near[:, 1:] <= 0) & (near[:, :-1] > 0)
        n, k = np.arange(len(rays)), np.argmax(down, axis=1)
        far = np.where(down.any(axis=1), fine[n, k] + step * near[n, k] / np.maximum(near[n, k] - near[n, k + 1], 1e-6), along[first] + step / 2)
        met = place + far[:, None] * ways
        up = np.stack([self._between(met + d) - self._between(met - d) for d in 1.5 * CELL * np.eye(3, dtype=np.float32)], axis=1)
        return np.where(hit, far / long, np.inf), up / np.maximum(np.linalg.norm(up, axis=1), 1e-9)[:, None]

    def _between(self, points):
        """The map's distance to the next surface at any place, from the eight cells around it."""
        where = (points - self.low) / CELL
        base = np.floor(where)
        part, total = where - base, 0
        for corner in np.stack(np.meshgrid((0, 1), (0, 1), (0, 1)), axis=-1).reshape(-1, 3):
            at = tuple(np.moveaxis(np.clip(base + corner, 0, np.array(self.shape) - 1).astype(np.int32), -1, 0))
            total = total + self.here.value[self.here.order[at]] * np.prod(np.where(corner, part, 1 - part), axis=-1)
        return total

    def sees(self, place, points):
        """Which of these points nothing that is known hides from a camera at this place."""
        with self.lock:
            way = points - place
            return self._meet(place, way)[0] > 1 - 0.04 / np.linalg.norm(way, axis=1)

    def where(self, view, x, y):
        """The first surface behind this pixel of the newest look of a camera: {"place", "lean", "way", "sure"} or None.

        `lean` is 0 for a level surface and 90 for a wall, in degrees. `way` is where a leaning one goes down, in degrees to
        the left. `sure` is False when something nearer may stand in the way that no camera has measured."""
        with self.lock:
            if view not in self.shots:
                return None
            own, lens, place, axes = self.shots[view]
            near = np.stack(np.meshgrid(x + np.arange(-2, 3), y + np.arange(-2, 3)), axis=-1).reshape(-1, 2)
            rays = rays_of(lens, near[:, 0], near[:, 1]) @ axes.T
            (far, up), new = self._meet(place, rays), 0
            if own is not None:
                if not (0 <= x < own.shape[1] and 0 <= y < own.shape[0]):
                    return None
                patch = own[max(round(y) - 2, 0) : round(y) + 3, max(round(x) - 2, 0) : round(x) + 3]
                new = float(np.median(patch[patch > 0])) if (patch > 0).sum() > 5 else 0
            there = np.isfinite(far)
            deep = float(np.median(far[there])) if there.sum() > 5 else 0
            if new and abs(new - deep) > 0.02:  # something that is new there, or gone
                deep, there = new, there & False
            if not deep:
                return None
            ray = axes @ rays_of(lens, x, y)
            lean = way = None
            if there.any():
                up = np.median(up[there], axis=0)
                up = up / (np.linalg.norm(up) or 1) * (-1 if up @ ray > 0 else 1)
                lean = round(math.degrees(math.acos(min(max(float(up[2]), -1), 1))))
                way = round(math.degrees(math.atan2(up[1], up[0]))) if lean > 5 else None
            on = np.arange(0.03, deep - 0.05, CELL)
            at, inside = self._cells(place + on[:, None] * ray)
            return dict(place=tuple(float(v) for v in place + ray * deep), lean=lean, way=way, sure=bool(new or (~inside | ~self.empty[at]).sum() * CELL < 0.05))


def rays_of(lens, x, y):
    """The way through these pixels of a camera: right, down and 1 ahead. A fifth number says how its lens bends the picture."""
    x, y = bent = (np.asarray(x) - lens[2]) / lens[0], (np.asarray(y) - lens[3]) / lens[1]
    for _ in range(12 if len(lens) > 4 and lens[4] else 0):
        x, y = (v / (1 + lens[4] * (x * x + y * y)) for v in bent)
    return np.stack([x, y, np.ones_like(x)], axis=-1)


def _apart(inside):
    """The squared distance of each of these cells to the nearest other one, up to 4 cells. 0 for the others."""
    best = np.where(inside, np.uint8(25), np.uint8(0))
    for axis in range(3):
        old = np.moveaxis(best, axis, 0)
        new = old.copy()
        for n in range(1, 5):
            np.minimum(new[n:], old[:-n] + np.uint8(n * n), out=new[n:])
            np.minimum(new[:-n], old[n:] + np.uint8(n * n), out=new[:-n])
        best = np.moveaxis(new, 0, axis)
    return best


HAND = ("_gripper", "_tip_left", "_tip_right", "_camera")


class Skin:
    """The arms' own surface as points, by the maker's model: for the driver's distance check and to leave the robot itself
    out of its pictures. It works for any arm that has such a model."""

    def __init__(self, gap):
        self.gap, self.model, self.data = gap, gap.model, gap.mujoco.MjData(gap.model)
        self.lock, m = threading.Lock(), gap.model
        _open3d().utility.random.seed(0)  # the same points every time
        foot, parts = tuple("_" + part for part in gap.arm.foot), {}
        for g in range(m.ngeom):
            name = m.body(m.geom_bodyid[g]).name
            if (m.geom_contype[g] or m.geom_conaffinity[g]) and name.startswith(("left_", "right_")):
                parts.setdefault(int(m.geom_bodyid[g]), []).append(_shell(_open3d(), gap.mujoco, m, g))
        self.bodies, self.at, foots = [], [], []
        for body, shells in parts.items():
            points, apart = np.concatenate(shells), 0.01 if m.body(body).name.endswith(HAND) else 0.025  # a hand has small corners
            points = points[np.unique(np.round(points / apart).astype(int), axis=0, return_index=True)[1]]
            self.bodies.append(np.full(len(points), body))
            foots.append(np.full(len(points), m.body(body).name.endswith(foot)))
            self.at.append(points)
        self.bodies, self.at, self.foot = (np.concatenate(v) for v in (self.bodies, self.at, foots))
        self.outer = np.array([m.body(b).name.endswith(OUTER) for b in range(m.nbody)])[self.bodies]
        self.hand = np.array([m.body(b).name.endswith(HAND) for b in range(m.nbody)])[self.bodies]
        self.finger = np.array([m.body(b).name.endswith(("_tip_left", "_tip_right")) for b in range(m.nbody)])[self.bodies]
        self.right = np.array([m.body(b).name.startswith("right_") for b in range(m.nbody)])[self.bodies]
        self.sites = [m.site(name).id for name in ("tcp_left", "tcp_right")]
        ball = np.random.default_rng(0).normal(size=(200, 3))
        self.ball = ball / np.linalg.norm(ball, axis=1)[:, None] * np.linspace(0.1, 1, 200)[:, None]
        points = self(list(gap.arm.start), {})[0]  # `OUTER` goes by six joints. With seven it has the elbow in it, which no camera on a hand sees
        near = [np.linalg.norm(points - self.data.site_xpos[site], axis=1) < WRIST for site in self.sites]
        self.outer &= np.where(self.right, near[1], near[0])

    def __call__(self, pose, held={}):
        """All points of both arms in this pose, and which of them are fingers or as far ahead as their tips. For the hands in
        `held` {0 or 1: metres} also what they may hold: a ball so large around the middle of their fingertips."""
        gap, d = self.gap, self.data
        with self.lock:
            for k in (0, 1):
                part = pose[gap.row.arms[k]]
                for place, angle in zip(gap.arms[k], part):
                    d.qpos[place] = angle
                for place, shut, wide in gap.fingers[k]:
                    d.qpos[place] = shut + min(max(part[-1], 0), 1) * (wide - shut)
            gap.mujoco.mj_kinematics(self.model, d)
            points = np.einsum("nij,nj->ni", d.xmat.reshape(-1, 3, 3)[self.bodies], self.at) + d.xpos[self.bodies]
            ends = self.finger.copy()
            for k, site in enumerate(self.sites):
                mine = self.hand & (self.right == bool(k))
                ends[mine] |= (points[mine] - d.site_xpos[site]) @ d.site_xmat[site].reshape(3, 3)[:, 2] > -0.035
            more = [d.site_xpos[self.sites[k]] + self.ball * wide for k, wide in held.items()]
        return np.concatenate([points, *more]), np.append(ends, np.ones(len(self.ball) * len(more), bool))


def _shell(o3d, mujoco, m, g):
    """Points on the surface of one shape, about one for each half centimetre, in the frame of its body."""
    kind, size, types, solid = m.geom_type[g], m.geom_size[g], mujoco.mjtGeom, o3d.geometry.TriangleMesh
    if kind == types.mjGEOM_MESH:
        k = m.geom_dataid[g]
        vert, face = (part[a[k] : a[k] + n[k]] for part, a, n in ((m.mesh_vert, m.mesh_vertadr, m.mesh_vertnum), (m.mesh_face, m.mesh_faceadr, m.mesh_facenum)))
        shape = solid(o3d.utility.Vector3dVector(vert.astype(float)), o3d.utility.Vector3iVector(face))
    elif kind == types.mjGEOM_BOX:
        shape = solid.create_box(*(2 * size)).translate(-size)
    elif kind == types.mjGEOM_CYLINDER:
        shape = solid.create_cylinder(size[0], 2 * size[1])
    else:  # a capsule or a ball
        shape = solid.create_sphere(size[0]).translate([0, 0, size[1] if kind == types.mjGEOM_CAPSULE else 0])
        if kind == types.mjGEOM_CAPSULE:
            shape += solid.create_cylinder(size[0], 2 * size[1]) + solid.create_sphere(size[0]).translate([0, 0, -size[1]])
    points, turned = np.asarray(shape.sample_points_uniformly(int(shape.get_surface_area() / 0.005 ** 2) + 20).points), np.zeros(9)
    mujoco.mju_quat2Mat(turned, m.geom_quat[g])
    return points @ turned.reshape(3, 3).T + m.geom_pos[g]


class Room:
    """The driver's distance check against the map: a hand goes only where a camera has seen that nothing is.

    In place of the ruler: walls, posts and shelves need not be measured. Fingers may touch where they arrive, as they have to hold
    things and to put them down, and be anywhere in what they close on. What a hand holds touches nothing either, but where it was taken and
    where it is let down from above.

    While the arms look around for the first time, hands and wrists keep out of all that is not known to be
    empty, and nothing has to be touched. At work (`known`) a hand may come within 2 cm of a surface that was measured, or it could not pick a thing up, and the
    other parts keep away from what was seen to be solid. So does the inner half of an arm always: it swings behind and above,
    where the cameras on the hands hardly look. For what no camera saw there, the room and the blocks of the setup count."""

    def __init__(self, gap, scene, skin=None):
        self.gap, self.scene, self.skin, self.known = gap, scene, skin or Skin(gap), False
        self.gone = False  # on a way that the arms have gone before
        self.holds = {}  # the hands (0, 1) that hold something, and how many metres it reaches from their tips, or None
        self.ends, self.lands = (), ()  # where hands are to arrive, and those of them that go there straight down
        self.grips = ()  # where hands close or have closed: what is between the fingers there is no obstacle to them
        self.own = ~self.skin.foot & ~(gap.one & self.skin.right)

    def clear(self, pose):
        """Whether an arm may pass here on a way that nobody chose: not even its fingers may touch anything then."""
        return self.gap(pose) and self.worst(pose, passing=True) is None

    def under(self, tips):
        """How far a thing that these fingertips close on reaches from them, by how high they are over what is around it."""
        turn, down = np.linspace(0, 2 * math.pi, 16, endpoint=False), np.arange(0, LONGEST, CELL / 2)
        ring = np.array(tips) + 0.07 * np.stack([np.cos(turn), np.sin(turn), 0 * turn], axis=1)
        at, inside = self.scene._cells(ring[:, None] - down[:, None] * np.array([0, 0, 1.0]))
        solid = self.scene.solid[at] & inside
        deep = down[np.argmax(solid, axis=1)][solid.any(axis=1)]
        return max(float(np.median(deep)) + CELL, 0.02) if len(deep) > 4 else HELD

    def worst(self, pose, share=1.0, passing=False):
        """A place where an arm would touch something, or None. All of this is for what is planned. An arm on its way, or on one
        that it has gone before (`gone`), is only stopped by what it would be inside of: single wrong distances must not hold it."""
        points, ends = self.skin(pose)
        if share < 1 or self.gone:
            points = points[self.own & ~ends]
            bad = self.scene.struck(points)
            return points[bad][0] if bad.any() else None
        ends &= not passing
        wrist = self.skin.outer & ~self.skin.hand & (not self.known)
        for mine, limit in ((self.own & self.skin.hand & ~ends, dict(beside=self.known)), (self.own & ends, dict(dip=DIP) if self.known else {}),
                            (self.own & wrist, dict(room=0.01)), (self.own & ~self.skin.hand & ~wrist, dict(room=0.02, told=True))):
            bad = self.scene.tight(points[mine], **limit)
            off = lambda places, far: np.all([np.linalg.norm(points[mine] - at, axis=1) > far for at in places], axis=0) if places else np.ones(len(bad), bool)
            if "dip" in limit:
                bad = bad & off(self.grips, GRIP) | off((*self.grips, *self.ends), NEAR) & self.scene.tight(points[mine], SAG, beside=True)
            if bad.any():
                return points[mine][bad][0]
        held = self._held(pose)
        return held and held[1]

    def _held(self, pose):
        """What a hand holds would touch something: (the hand, where), or None."""
        for hand, wide in self.holds.items():
            wide = wide or HELD
            points = self.skin(pose, {hand: wide})[0][len(self.own):]
            bad = self.scene.tight(points, SAG, beside=True)
            for at in (*self.grips, *self.lands):
                bad &= np.linalg.norm(points - at, axis=1) > wide + SPARE
            if bad.any():
                return hand, points[bad][0]

    def why(self, pose):
        at = self.worst(pose)
        if at is None:
            return None
        points, _ = self.skin(pose)
        k = int(np.argmin(np.where(self.own, np.linalg.norm(points - at, axis=1), 9)))
        part = f"the {('left', 'right')[int(self.skin.right[k])]} {'hand' if self.skin.hand[k] else 'arm'}"
        there, held = "x %.2f, y %.2f, z %.2f" % tuple(at), self._held(pose)
        if held and held[1] is not None and np.array_equal(held[1], at):
            return f"what the {('left', 'right')[held[0]]} hand holds would touch something at {there}, unless it is lifted higher and let down from straight above"
        cell, inside = self.scene._cells(at[None])
        if inside[0] and self.scene.closed[cell][0]:
            return f"{part} would run into glass or a mirror at {there}"
        if self.scene.tight(at[None], 0.03, told=True)[0]:
            return f"{part} would touch something at {there}"
        return f"{part} would go where no camera has measured yet what is there, at {there}"
