"""Workplaces for the practice cell that are more than one flat table, and distance cameras with the faults of real ones.

    python -m station.robot --practice --place shelf

Each place says in metres what stands where, seen from the left arm's foot: ahead, to the left and up from the table that
the arm stands on. The robot is told none of it. How large the camera's faults are is written after the makers' data
sheets and public tests of RealSense cameras. Nobody has compared them with a real one here.
"""

import math
from statistics import NormalDist

NEAR, FAR = 0.07, 6.0  # what such a camera measures, in metres. Far away it is only good for knowing that nothing is near
WOOD, STEEL, DARK, PAPER = (0.72, 0.66, 0.56, 1), (0.55, 0.57, 0.6, 1), (0.05, 0.05, 0.055, 1), (0.62, 0.48, 0.33, 1)
FAULTS = {"shiny": 0.45, "black": 0.6, "clear": 0.75}  # how much of what is made of it gives no distance, by a word in its name


class Place:
    """Collects solid things: boxes and rods, each with its middle, its size and how it is turned."""

    def __init__(self, chance, middle=(0.34, -0.12), scale=1.0):
        self.chance, self.middle, self.scale, self.solid, self.spots = chance, middle, scale, [], {}
        self.things, self.goals, self.job = {}, {}, None

    def at(self, x, y):
        """A place of the YAMs' cell in the cell of an arm of another size."""
        return self.middle[0] + (x - 0.34) * self.scale, self.middle[1] + (y + 0.12) * self.scale

    def box(self, name, at, size, colour, *, turn=0, lean=0, plain=False):
        x, y = at[:2] if plain else self.at(*at[:2])
        k = 1 if plain else self.scale
        self.solid.append(dict(name=name, kind="box", at=(x, y, at[2]), size=(size[0] * k, size[1] * k, size[2]), colour=colour, turn=turn, lean=lean))

    def rod(self, name, a, b, thick, colour):
        self.solid.append(dict(name=name, kind="rod", ends=((*self.at(*a[:2]), a[2]), (*self.at(*b[:2]), b[2])), thick=thick, colour=colour))

    def floor(self, x, y, name="table"):
        """The table that the arm stands on, from and to."""
        self.box(name, ((x[0] + x[1]) / 2, (y[0] + y[1]) / 2, -0.02), (x[1] - x[0], y[1] - y[0], 0.04), WOOD, plain=True)

    def spot(self, name, x, y, z, half=(0.1, 0.1)):
        """A place that a job can speak of, with its middle and half its size, for tests: the robot does not get it."""
        self.spots[name] = (*self.at(x, y), z), tuple(v * self.scale for v in half)

    def work(self, words, *things):
        """A job to practise here. Each thing is (its kind, its colour, where it lies, the spot where it belongs)."""
        self.job = words
        for kind, colour, (x, y, z), goal in things:
            self.things[f"{colour} {kind}"] = dict(kind=kind, colour=colour, at=(*self.at(x, y), z), tall=0.08 if kind == "can" else None)
            self.goals[f"{colour} {kind}"] = goal

    def done(self, lies):
        """Which things lie where they belong, from {thing: its place}."""
        found = {}
        for name, goal in self.goals.items():
            (x, y, z), (a, b) = self.spots[goal]
            found[name] = abs(lies[name][0] - x) < a and abs(lies[name][1] - y) < b and z - 0.01 < lies[name][2] < z + 0.1
        return found


def table(p):
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    p.spot("table", 0.34, -0.12, 0, (0.3, 0.5))


def heights(p):
    """The arm stands on one table. Two others of different height stand before it."""
    edge = p.at(0.17, 0)[0]
    p.floor((-0.35, edge), (-1.1, 0.65))
    p.box("low table", (0.45, 0.16, -0.12), (0.5, 0.5, 0.04), PAPER)
    p.box("high table", (0.57, -0.40, 0.08), (0.42, 0.5, 0.04), WOOD)
    p.spot("low table", 0.45, 0.16, -0.10, (0.25, 0.25))
    p.spot("high table", 0.57, -0.40, 0.10, (0.21, 0.25))
    p.work("Two tables stand here, a low one and a high one. Put the red block and the blue can from the low table on the high table.",
           ("block", "red", (0.36, 0.05, -0.10), "high table"), ("can", "blue", (0.40, 0.14, -0.10), "high table"))


def shelf(p):
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    for name, z in (("lower floor", 0.05), ("upper floor", 0.37), ("top", 0.69)):
        p.box(name, (0.56, -0.12, z - 0.009), (0.3, 0.6, 0.018), WOOD)
    for y in (-0.411, 0.171):
        p.box("side" + str(y > 0), (0.56, y, 0.345), (0.3, 0.018, 0.69), PAPER)
    p.box("back", (0.705, -0.12, 0.345), (0.01, 0.6, 0.69), PAPER)
    p.spot("lower floor", 0.56, -0.12, 0.05, (0.14, 0.28))
    p.spot("upper floor", 0.56, -0.12, 0.37, (0.14, 0.28))
    p.work("Put the blue can on the lower floor of the shelf and the red block on the upper floor of the shelf.",
           ("can", "blue", (0.30, 0.02, 0), "lower floor"), ("block", "red", (0.31, -0.22, 0), "upper floor"))


def bins(p):
    """Three bins with thin walls, 15 cm high."""
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    for name, y, colour in (("left bin", 0.12, STEEL), ("middle bin", -0.14, (0.2, 0.35, 0.6, 1)), ("right bin", -0.40, (0.6, 0.2, 0.15, 1))):
        x, a, b = 0.50, 0.24, 0.22
        p.box(name + " bottom", (x, y, 0.004), (a, b, 0.004), colour)
        for n, (dx, dy, sx, sy) in enumerate(((a / 2, 0, 0.004, b), (-a / 2, 0, 0.004, b), (0, b / 2, a, 0.004), (0, -b / 2, a, 0.004))):
            p.box(f"{name} wall {n}", (x + dx, y + dy, 0.075), (sx, sy, 0.15), colour)
        p.spot(name, x, y, 0.006, (a / 2, b / 2))
    p.work("Three bins stand here. Put the red block in the left bin and the blue can in the right bin.",
           ("block", "red", (0.29, -0.05, 0), "left bin"), ("can", "blue", (0.29, -0.30, 0), "right bin"))


def slope(p):
    """A chute that comes down towards the arm at 20 degrees."""
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    p.box("slope", (0.45, -0.05, 0.11), (0.36, 0.3, 0.012), STEEL, lean=-20)
    p.spot("slope", 0.45, -0.05, 0.11 + 0.006 / math.cos(math.radians(20)), (0.18, 0.15))


def machine(p):
    """A closed box with one opening, 34 cm wide and 26 cm high, and a floor inside."""
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    x, y, deep, wide, tall = 0.42, -0.12, 0.32, 0.6, 0.6
    p.box("machine left", (x + 0.01, y + 0.235, tall / 2), (0.02, 0.13, tall), STEEL)
    p.box("machine right", (x + 0.01, y - 0.235, tall / 2), (0.02, 0.13, tall), STEEL)
    p.box("machine front", (x + 0.01, y, 0.47), (0.02, 0.34, 0.26), STEEL)
    p.box("machine sill", (x + 0.01, y, 0.04), (0.02, 0.34, 0.08), STEEL)
    p.box("machine floor", (x + deep / 2, y, 0.07), (deep, wide, 0.02), PAPER)
    p.box("machine back", (x + deep, y, tall / 2), (0.02, wide, tall), STEEL)
    for side in (-1, 1):
        p.box(f"machine side {side}", (x + deep / 2, y + side * wide / 2, tall / 2), (deep, 0.02, tall), STEEL)
    p.box("machine roof", (x + deep / 2, y, tall), (deep, wide, 0.02), STEEL)
    p.spot("machine floor", x + 0.17, y, 0.08, (0.15, 0.28))
    p.spot("table", 0.28, 0.12, 0, (0.13, 0.2))
    p.work("A machine with an opening stands here. Take the green can out of the machine and stand it on the table in front of it, on the left.",
           ("can", "green", (x + 0.09, y, 0.08), "table"))


def post(p):
    """A flat table with a post in the way, and a lamp that hangs over it."""
    p.floor((-0.35, 1.0), (-1.1, 0.65))
    p.rod("post", (0.42, -0.28, 0), (0.42, -0.28, 0.75), 0.03, STEEL)
    p.rod("black lamp arm", (0.62, 0.15, 0.5), (0.42, 0.02, 0.5), 0.02, DARK)
    p.rod("lamp stand", (0.62, 0.15, 0), (0.62, 0.15, 0.5), 0.02, DARK[:3] + (1,))
    p.rod("lamp", (0.42, 0.02, 0.50), (0.42, 0.02, 0.40), 0.12, (0.85, 0.8, 0.3, 1))
    p.spot("left of the post", 0.34, -0.12, 0, (0.12, 0.13))
    p.work("A post stands in the way here. Put the red block, which lies on the right of the post, on the table on the left of the post.",
           ("block", "red", (0.34, -0.42, 0), "left of the post"))


def cart(p):
    """Somebody rolls a cart up to the table: somewhere else and a little turned every time."""
    edge = p.at(0.18, 0)[0]
    p.floor((-0.35, edge), (-1.1, 0.65))
    u = p.chance.uniform
    x, y, turn = 0.49 + u(-0.02, 0.06), -0.12 + u(-0.1, 0.1), u(-9, 9)
    p.box("cart", (x, y, 0.02), (0.44, 0.56, 0.03), STEEL, turn=turn)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    for n, (a, b, wide, long) in enumerate(((0.21, 0, 0.015, 0.56), (0, 0.273, 0.43, 0.015), (0, -0.273, 0.43, 0.015))):
        p.box(f"cart rim {n}", (x + c * a - s * b, y + s * a + c * b, 0.06), (wide, long, 0.05), PAPER, turn=turn)
    p.spot("cart", x, y, 0.035, (0.2, 0.26))


PLACES = {"table": table, "heights": heights, "shelf": shelf, "bins": bins, "slope": slope, "machine": machine, "post": post, "cart": cart}


def odds(p):
    """What a distance camera sees badly: a shiny, a black and a see-through thing on the table before the arm."""
    y = 0.30
    p.box("shiny tin", (0.28, y, 0.04), (0.06, 0.06, 0.08), (0.8, 0.82, 0.85, 1), turn=20)
    p.box("black block", (0.36, y + 0.03, 0.025), (0.05, 0.05, 0.05), DARK)
    p.box("clear box", (0.45, y, 0.03), (0.06, 0.06, 0.06), (0.75, 0.85, 0.95, 0.35))


def make(name, chance, arm):
    """One of `PLACES`, for an arm of this size."""
    small = arm.room[0][1] < 0.6  # it reaches about 35 cm
    place = Place(chance, (0.34 + arm.work[0], -0.12 + arm.work[1]), 0.6 if small else 1.0)
    PLACES[name](place)
    if name == "table":
        odds(place)
    return place


def build(place, mujoco, spec, table=0.0):
    """Put it all into a MuJoCo model. A cart is a part of its own, so that somebody can roll it away."""
    rolling, world = None, spec.worldbody
    for one in place.solid:
        ground = world
        if one["name"].startswith("cart"):
            rolling = ground = rolling or ground.add_body(name="cart", mocap=True)
        if one["kind"] == "rod":
            ground.add_geom(name=one["name"], type=mujoco.mjtGeom.mjGEOM_CYLINDER, size=[one["thick"] / 2, 0, 0], rgba=one["colour"],
                           fromto=[v + (table if k % 3 == 2 else 0) for k, v in enumerate((*one["ends"][0], *one["ends"][1]))])
            continue
        turn, lean, (x, y, z) = math.radians(one["turn"]) / 2, math.radians(one["lean"]) / 2, one["at"]
        c, s, a, b = math.cos(turn), math.sin(turn), math.cos(lean), math.sin(lean)
        ground.add_geom(name=one["name"], type=mujoco.mjtGeom.mjGEOM_BOX, pos=[x, y, z + table], size=[v / 2 for v in one["size"]],
                       quat=[c * a, -s * b, c * b, s * a], rgba=one["colour"], friction=[0.8, 0.01, 0.001])


def faulty(far, made, chance, lens, wide=0.05):
    """What a real camera of this kind would have measured in place of the true distances `far`.

    `made` holds for each pixel how much of it gives no distance, as its material does. `wide` is how far apart its two
    lenses are. Its picture has holes, blotches that grow with the square of the distance, a slow bend of a third of a
    percent, edges that smear and, to one side of near things, a strip that only one of the two lenses sees.
    """
    import cv2
    import numpy as np

    tall, broad = far.shape
    blotch = lambda soft: cv2.GaussianBlur(chance.normal(size=far.shape).astype(np.float32), (0, 0), soft) * soft * 3.5  # about 1 on average
    seen = np.where(far > FAR, FAR * 2, far).astype(np.float32)
    # A block of pixels is compared at a time, so an edge gives something between near and far.
    smear = cv2.GaussianBlur(seen, (0, 0), 1.2)
    jump = cv2.dilate(seen, np.ones((3, 3))) - cv2.erode(seen, np.ones((3, 3))) > 0.03
    seen = np.where(jump, smear, seen)
    seen = seen + seen ** 2 * 0.1 / (lens[0] * wide) * blotch(1.5)
    y, x = np.mgrid[0:tall, 0:broad] / broad
    seen = seen * (1 + 0.003 * np.sin(5 * x + 1) * np.cos(4 * y))
    # What a near thing hides from the other lens, just left of it. It is as wide as the two pictures differ there.
    other = np.arange(broad) - lens[0] * wide / np.maximum(far, NEAR)
    hidden = other > np.minimum.accumulate(other[:, ::-1], axis=1)[:, ::-1] + 1.5
    level = np.array([NormalDist().inv_cdf(v) if v else -9 for v in sorted({0, *FAULTS.values()})])
    holes = (blotch(4) < level[np.searchsorted(sorted({0, *FAULTS.values()}), made)]) | hidden | (chance.random(far.shape) < 0.003)
    return np.where(holes | (seen < NEAR) | (seen > FAR), 0, seen).astype(np.float32)
