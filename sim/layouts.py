"""Bench layouts: where the fixtures, the loose objects and the cameras go, scaled to the robot's reach."""
import math

import numpy as np

PALETTE = ["red", "blue", "green", "yellow", "orange", "purple", "pink", "teal", "white", "brown"]


def part_size(R):
    return round(float(np.clip(0.06 * R, 0.024, 0.05)), 4)


def scatter(rng, n, x_range, y_range, gap, tries=2000):
    """n spots at least gap apart inside a rectangle."""
    spots = []
    for _ in range(tries):
        if len(spots) == n:
            break
        p = np.array([rng.uniform(*x_range), rng.uniform(*y_range)])
        if all(np.linalg.norm(p - q) >= gap for q in spots):
            spots.append(p)
    if len(spots) < n:
        raise ValueError("could not fit the objects; fewer or smaller, or a wider area")
    return spots


def tray_and_bin(R, rng, n=5, shapes=("box", "cylinder"), colors=None, bin_alpha=1.0, bin_color="grey"):
    """A tray of loose parts on the robot's left and a bin on its right."""
    s = part_size(R)
    tray = dict(name="tray", kind="tray", center=[0.66 * R, 0.36 * R], size=[0.46 * R, 0.44 * R], color="white")
    bin_ = dict(name="bin", kind="bin", center=[0.66 * R, -0.34 * R], size=[0.34 * R, 0.34 * R], height=round(1.5 * s, 4),
                color=bin_color, alpha=bin_alpha)
    cx, cy = tray["center"]
    sx, sy = tray["size"]
    spots = scatter(rng, n, (cx - sx / 2 + s, cx + sx / 2 - s), (cy - sy / 2 + s, cy + sy / 2 - s), 2.4 * s)
    objects = []
    for i, spot in enumerate(spots):
        shape = shapes[i % len(shapes)]
        color = (colors or PALETTE)[i % len(colors or PALETTE)]
        size = [s, s, s] if shape == "box" else [s, s, round(0.9 * s, 4)]
        objects.append(dict(name=f"part{i + 1}", shape=shape, size=size, color=color,
                            pos=[float(spot[0]), float(spot[1]), 0.008 + size[2] / 2 + 0.002], yaw=float(rng.uniform(0, 90))))
    return dict(fixtures=[tray, bin_], objects=objects, work=[0.66 * R, 0.0],
                area=dict(x=[cx - sx / 2 + s, cx + sx / 2 - s], y=[cy - sy / 2 + s, cy + sy / 2 - s], gap=2.4 * s, lift=0.008))


def loose_cubes(R, rng, n=5, colors=None):
    """Cubes spread over the bench in front of the robot, for stacking."""
    s = part_size(R)
    spots = scatter(rng, n, (0.52 * R, 0.86 * R), (-0.38 * R, 0.38 * R), 2.6 * s)
    objects = [dict(name=f"cube{i + 1}", shape="box", size=[s, s, s], color=(colors or PALETTE)[i % len(colors or PALETTE)],
                    pos=[float(p[0]), float(p[1]), s / 2 + 0.001], yaw=float(rng.uniform(0, 90))) for i, p in enumerate(spots)]
    return dict(fixtures=[], objects=objects, work=[0.66 * R, 0.0],
                area=dict(x=[0.52 * R, 0.86 * R], y=[-0.38 * R, 0.38 * R], gap=2.6 * s, lift=0.0))


def pallet(R, rng, rows=2, cols=3, colors=None):
    """Parts waiting in a nest tray on the left, in rows; a pallet with one marked slot per part on the right."""
    s = part_size(R)
    n = rows * cols
    gap = 2.6 * s
    tray = dict(name="tray", kind="tray", center=[0.66 * R, 0.36 * R], size=[cols * gap + s, rows * gap + s], color="white")
    cx, cy = tray["center"]
    grid = [[cx + (c - (cols - 1) / 2) * gap, cy + (r - (rows - 1) / 2) * gap] for r in range(rows) for c in range(cols)]
    pitch = 2.8 * s
    px, py = 0.66 * R, -0.34 * R
    fixtures = [tray, dict(name="pallet", kind="pad", center=[px, py], size=[cols * pitch + s, rows * pitch + s], color="brown", thick=0.004)]
    for r in range(rows):
        for c in range(cols):
            fixtures.append(dict(name=f"slot{r * cols + c + 1}", kind="pad", color="white", thick=0.0055,
                                 center=[px + (c - (cols - 1) / 2) * pitch, py + (r - (rows - 1) / 2) * pitch], size=[1.7 * s, 1.7 * s]))
    objects = [dict(name=f"part{i + 1}", shape="box", size=[s, s, s], color=(colors or ["yellow"])[i % len(colors or ["yellow"])],
                    pos=[float(p[0]), float(p[1]), 0.008 + s / 2 + 0.002], yaw=0.0) for i, p in enumerate(grid)]
    return dict(fixtures=fixtures, objects=objects, work=[0.66 * R, 0.0],
                area=dict(grid=grid, jitter=0.12 * s, lift=0.008))


def two_bins(R, rng, n=6, colors=("red", "blue")):
    """Mixed parts in the middle; one plain bin per colour, left and right, each with a coloured label plate beside it."""
    s = part_size(R)
    fixtures = []
    for colour, side in zip(colors, (1, -1)):
        fixtures.append(dict(name=f"bin_{colour}", kind="bin", center=[0.66 * R, side * 0.50 * R], size=[0.32 * R, 0.32 * R],
                             height=round(1.5 * s, 4), color="white"))
        fixtures.append(dict(name=f"label_{colour}", kind="pad", center=[0.66 * R, side * 0.73 * R], size=[0.32 * R, 0.07 * R], color=colour))
    spots = scatter(rng, n, (0.48 * R, 0.86 * R), (-0.25 * R, 0.25 * R), 2.5 * s)
    objects = [dict(name=f"part{i + 1}", shape="box", size=[s, s, s], color=colors[i % 2],
                    pos=[float(p[0]), float(p[1]), s / 2 + 0.001], yaw=float(rng.uniform(0, 90))) for i, p in enumerate(spots)]
    return dict(fixtures=fixtures, objects=objects, work=[0.66 * R, 0.0],
                area=dict(x=[0.48 * R, 0.86 * R], y=[-0.25 * R, 0.25 * R], gap=2.5 * s, lift=0.0))


LAYOUTS = {"tray_and_bin": tray_and_bin, "loose_cubes": loose_cubes, "pallet": pallet, "two_bins": two_bins}


def camera(name, role, R, work, res=(1280, 720), fovy=None, effects=None, quality=86):
    """A fixed camera by role: overhead, side (looking across from the robot's right), front, or corner."""
    wx, wy = work
    if role == "overhead":
        pos, target, fov = [wx, wy, 1.25 * R + 0.2], [wx, wy, 0.0], 58
    elif role == "side":
        pos, target, fov = [wx, wy - 1.95 * R, 0.40 * R + 0.05], [wx, wy, 0.10 * R], 50
    elif role == "front":
        pos, target, fov = [wx + 1.75 * R, wy, 0.55 * R + 0.05], [wx - 0.2 * R, wy, 0.08 * R], 52
    elif role == "corner":
        pos, target, fov = [wx + 1.25 * R, wy - 1.35 * R, 1.0 * R + 0.1], [wx, wy, 0.05 * R], 52
    elif role == "low_side":
        pos, target, fov = [wx, wy - 1.7 * R, 0.10 * R + 0.03], [wx, wy, 0.12 * R], 48
    else:
        raise ValueError(f"unknown camera role {role!r}")
    return dict(name=name, role=role, pos=[round(v, 4) for v in pos], target=[round(v, 4) for v in target],
                fovy=fovy or fov, res=list(res), effects=dict(effects or {}), quality=quality)
