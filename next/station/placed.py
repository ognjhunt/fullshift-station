"""Before every try: do the cameras still see, and do they still stand where they were measured?

Nobody has to measure anything for this. The arms rest, so it is known where everything ought to be:

    the table    a camera that measures distance sees a flat table. By where this camera is said to be, on the wall or on a hand,
                 that table has a height and a slope. Both are compared with what this same camera found on its first day, so
                 that its own error does not count, and roughly with the height that was written down
    the picture  a camera that stands still sees the same edges at the same places as on its first day. What lies elsewhere, the
                 light and the arms are outvoted (`station.health.compare`)

What it cannot see: a camera on a hand that has only turned a little about the upright line, a table without any mark on it that is seen
by a camera without distances, and a camera that was measured wrong from the beginning by less than `ROUGH`.
Tried with simulated arms and drawn pictures only (`tests/test_placed_drawn.py`).
"""

import contextlib
import math
import statistics
import time

from .pair import EYES

OFF = 0.015  # metres. The same limit as when a camera is measured (`station.eyes.learn`)
FINDS = 0.025  # metres that a camera above may be off when it only has to find things for a hand that has a camera of its own
LITTLE = 0.012  # metres. From here on it is said, and the work goes on
ROUGH = 0.04, 0.05  # metres, or this part of the distance: so far off the written height stops the work also on the first day
SLOPE = 2.0  # degrees for a camera that stands still. One on a hand sees less of the table and hangs on a soft arm: the work stops at twice as much
THROUGH, DEEP = 0.1, 0.12  # the part of the table that a camera on a hand may see up to 12 cm below it. What is deeper is the floor beside a small table
ALIKE = 0.04  # radians by which the joints of a folded arm may differ and it still looks the same
FOOT = 0.13  # metres around the foot of an arm that belong to it
SLOW = 0.35  # seconds between two pictures from which on a camera is said to be slow
PALE = 15  # percent of white by which black may turn grey. In 48 ordinary tries under other light it was 1 at most
WIDE = 0.4  # the part of the picture over which the unchanged edges have to be spread. One tray that was pushed is less
STANDS = "Look whether it was pushed or its screw is loose, and put it back. If it is right as it is, it has to be measured again: call Fullshift."


def look(robot, kept, pictures, accept=False):
    """[(what is wrong, what to do, whether no try may start)], and what each camera found of the table, to be kept.

    `kept` is that of the first day, {view: [stood, height, slope ahead, slope to the left]}, and `pictures` is the folder with its pictures.
    With `accept` a person has said that it is right as it is now, so that this is the first day."""
    import numpy as np

    from . import health  # which needs this file too

    eyes, found, slow = robot.eyes, [], []
    if not hasattr(eyes, "newest"):  # the practice robot draws its pictures and cannot lose a camera
        return found, kept
    before, came, until = dict(eyes.newest), {}, time.monotonic() + 1
    while len(came) < len(eyes.views) and time.monotonic() < until:  # one new picture of each
        for view, shot in dict(eyes.newest).items():
            if shot[0] != before[view][0]:
                came.setdefault(view, shot[0])
        time.sleep(0.005)
    dead = [view for view in eyes.views if view not in came]
    if dead:
        return [(f"The camera {' and the one '.join(EYES.get(view, view) for view in dead)} gives no picture", "Push its plug in firmly, at both ends, and try again.", True)], kept
    shown = eyes.look()
    for view in eyes.views:
        if came[view] - before[view][0] > SLOW and _quick(robot.health, view):
            slow.append((view, "sends only few pictures", "Push its plug in firmly, at both ends.", False))
        until = time.monotonic() + 1.5  # a camera on the network may send a still scene twice, and never for so long
        while np.array_equal(before[view][1], eyes.kept[view][1]) and before[view][1].std() > 1 and time.monotonic() < until:
            time.sleep(0.05)
            eyes.look()
        name, shot = f"The camera {EYES.get(view, view)}", eyes.kept[view]
        why = _sees(name, shot, before[view], bool(eyes.cameras[view].get("on")))
        if why:
            found.append((*why, True))
    if found:
        return found, kept
    tables, new, found = {}, {}, slow
    for view in eyes.views:
        stood = f"{health._stood(eyes, view)} {eyes.table:.3f}"  # another height that was written down is another first day
        old = kept.get(view)
        old = old if old and old[0] == stood else None
        seen = table(eyes, view, robot.reach, robot.apart.room, old[2:] if old else (0, 0)) if eyes.tells(view) else None
        if seen:
            high, slope, far = seen
            new[view] = old or [stood, high, *slope]
            tables[view] = high, _turn(slope, (0, 0)), high - old[1] if old else None, _turn(slope, old[2:]) if old else None, far, SLOPE * (1 + bool(eyes.cameras[view].get("on")))
        elif old:
            new[view] = old
            depth = eyes.kept[view][2]
            if not eyes.cameras[view].get("on") and depth is not None and (depth > 0.05).mean() > 0.5:
                found.append((view, "has moved: there is no table where it should see one", STANDS, True))
    found += _tables(tables)
    if not accept:  # what is wrong from the beginning is not what the next days are compared with
        new = {view: one for view, one in new.items() if view in kept or not any(stop and name in (view, None) for name, *_, stop in found)}
    told = {view for view, *_ in found}
    for view, picture in shown.items():
        path = pictures / f"{view}.jpg"
        if view in told or eyes.cameras[view].get("on") or not path.is_file() or robot.health.kept.get("stood", {}).get(view) != health._stood(eyes, view):
            continue
        with contextlib.suppress(ImportError):  # without OpenCV no picture is compared
            first = path.read_bytes()
            if _picture(robot.health, view, picture, first, health):  # one more look: a floor that trembles is no camera that was moved
                found += _picture(robot.health, view, eyes.look()[view], first, health)
    eyes.level = {**kept, **new}
    return [(f"The camera {EYES.get(view, view)} {what}" if view else what, do, stop) for view, what, do, stop in found], eyes.level


def _quick(mine, view):
    """Whether this camera usually sends more than four pictures a second. Some never do, and that is no news."""
    usual = [row["n"][f"{view}.rate"] for row in mine.rows if f"{view}.rate" in row.get("n", {})]
    return bool(usual) and statistics.median(usual) > 4


def _sees(name, shot, before, on_hand):
    """Whether this camera sends pictures at all, and whether there is anything in them."""
    import numpy as np

    at, picture = shot[:2]
    if before and before[0] != at and before[1].shape == picture.shape and np.array_equal(before[1], picture) and picture.std() > 1:
        return f"{name} sends the same picture again and again", "Pull its plug, push it in again and wait ten seconds."
    if on_hand:
        return None  # in the start pose it may look at a dark wall
    if np.percentile(picture, 98) < 30:
        return f"{name} sees only black", "Switch on the light, and look whether something hangs in front of its lens."
    if (picture.min(axis=2) > 250).mean() > 0.5:
        return f"{name} sees mostly plain white: it is too bright", "Keep the sun or the lamp off the table."
    return None


# ---------------------------------------------------------------- by the table

def table(eyes, view, reach, room, level=(0.0, 0.0)):
    """What this camera takes for the table, by where it is said to be: (metres above the written height, (slope ahead, slope to the
    left), metres away). None when it sees too little of a table. `level` is the slope to be expected: another one has to explain far more of
    the picture, or a plane through the table and the top of a box would be taken for it."""
    from .eyes import ON

    import numpy as np

    _, picture, depth, lens, pose = eyes.kept[view]
    one = eyes.cameras[view]
    if depth is None or lens is None or not one.get("on") and eyes._shape(view) != 4:
        return None
    y, x = np.mgrid[4 : depth.shape[0] : 8, 4 : depth.shape[1] : 8].reshape(2, -1)
    far = depth[y, x]
    good = (far > 0.05) & (far < 3)
    x, y, far = x[good], y[good], far[good]
    fx, fy, cx, cy = lens
    points = np.stack([(x - cx) / fx * far, (y - cy) / fy * far, far], axis=1)
    if one.get("on"):
        place, axes = reach.frame(pose, ON[one["on"]])
    else:
        matrix = np.array(one["measured"], dtype=float)
        place, axes = matrix[:, 3], matrix[:, :3]
    points = points @ np.asarray(axes).T + place - [0, 0, eyes.table]
    inside = (abs(points[:, 2]) < 0.3) & np.all([(points[:, k] > room[k][0]) & (points[:, k] < room[k][1]) for k in (0, 1)], axis=0)
    points, far = points[inside], far[inside]
    if len(points) < 60:
        return None
    chance, best, near = np.random.default_rng(0), None, 0.004 + 0.01 * far
    for _ in range(150):
        a, b, c = points[chance.choice(len(points), 3, replace=False)]
        up = np.cross(b - a, c - a)
        size = np.linalg.norm(up)
        if size < 1e-5 or abs(up[2]) < 0.7 * size:
            continue
        on = abs((points - a) @ (up / size)) < near
        if best is None or on.sum() > best.sum():
            best = on
    high = points[:, 2] - points[:, :2] @ level
    steps = np.arange(-0.3, 0.3, 0.004)
    flat = max((abs(high - step) < near for step in steps), key=np.count_nonzero)
    if best is None or best.sum() < 1.4 * flat.sum():
        best = flat
    if best.sum() < max(60, 0.3 * len(points)):
        return None
    for _ in range(6):  # a table that leans a little is found from the part of it that seemed level
        flat = points[best]
        middle = flat.mean(axis=0)
        slope = np.linalg.lstsq(flat[:, :2] - middle[:2], flat[:, 2] - middle[2], rcond=None)[0]
        on = abs(points[:, 2] - middle[2] - (points[:, :2] - middle[:2]) @ slope) < near
        if on.sum() <= best.sum():
            break
        best = on
    return float(middle[2]), (float(slope[0]), float(slope[1])), float(np.median(far[best]))


def odd(eyes, reach, gap):
    """In the middle of a try, in words: a camera that stands still and sees nothing or was turned since Start, and the cameras on hands that
    see through the table, by where their arm says that they are. A thing on the table is nearer than the table and never further away, so
    whatever lies there does not count."""
    from .eyes import ON

    import numpy as np

    odd = []
    if not hasattr(eyes, "newest"):
        return odd
    for view in eyes.views:
        _, picture, depth, lens, pose = eyes.kept[view]
        side, name = eyes.cameras[view].get("on"), f"The camera {EYES.get(view, view)}"
        if not side:
            why, level = _sees(name, eyes.kept[view], None, False), getattr(eyes, "level", {}).get(view)
            seen = level and not why and table(eyes, view, reach, gap.room, level[2:])
            if why:
                odd.append(f"{why[0]}. {why[1]}")
            elif seen and _turn(seen[1], level[2:]) > 1.5 * SLOPE:
                odd.append(f"{name} was moved in the middle of this try: it is turned by {_turn(seen[1], level[2:]):.0f} degrees. Places from it are wrong. End this try. {STANDS}")
        if not side or depth is None or lens is None:
            continue
        place, axes = reach.frame(pose, ON[side])
        y, x = np.mgrid[4 : depth.shape[0] : 8, 4 : depth.shape[1] : 8].reshape(2, -1)
        rays = np.stack([(x - lens[2]) / lens[0], (y - lens[3]) / lens[1], np.ones(len(x))], axis=1) @ np.asarray(axes).T
        down, seen = rays[:, 2] < -0.1, depth[y, x]
        far = np.where(down, (eyes.table - place[2]) / np.where(down, rays[:, 2], 1), 0)
        on = place[:2] + rays[:, :2] * far[:, None]
        table_ = down & (far > 0.05) & (far < 1.5) & (seen > 0.05) & (seen < 3) & np.all([(on[:, k] > gap.room[k][0]) & (on[:, k] < gap.room[k][1]) for k in (0, 1)], axis=0)
        below = -rays[:, 2] * (seen - far)
        through = (seen > 1.05 * far + 0.015)[table_]
        if table_.sum() >= 100 and ((through & (below[table_] < DEEP)).mean() > THROUGH or axes[2][2] < -0.8 and through.mean() > 0.6):
            seen = table(eyes, view, reach, gap.room)
            if seen and -0.1 < seen[0] < 0 and _turn(seen[1], (0, 0)) < 2 * SLOPE:
                odd.append(f"By the camera {EYES.get(view, view)} the table is {-seen[0] * 100:.0f} cm lower than was written down. Its height has to be measured again: call Fullshift.")
            else:
                odd.append(f"The camera {EYES.get(view, view)} does not fit its arm: it is loose, or the cables of the two arms or cameras are swapped. "
                           "Places from it are wrong. End this try, look at them, and call Fullshift if they are right.")
    return odd


def _turn(a, b):
    return math.degrees(math.atan(math.dist(a, b)))


def _tables(tables):
    """What these heights and slopes mean. Something flat that lies on the table is higher than it, and never lower or aslant."""
    off = {}
    for view, (high, slope, change, turned, far, most) in tables.items():
        rough = max(ROUGH[0], ROUGH[1] * far)
        if turned is not None and change is not None and (turned > SLOPE or change < -max(OFF, 0.015 * far)):
            off[view] = change, turned
        elif change is None and (high < -rough or slope > 3 * SLOPE):
            off[view] = high, slope
    if len(tables) > 1 and all(high > max(ROUGH[0], ROUGH[1] * far) and change is None for high, _, change, _, far, _ in tables.values()):
        high = min(seen[0] for seen in tables.values())
        return [(None, f"All cameras see the table {high * 100:.0f} cm higher than was written down", "If nothing covers it, its height was measured wrong: call Fullshift before you go on.", False)]
    if len(off) > 1 and len(off) == len(tables) and max(high for high, _ in off.values()) - min(high for high, _ in off.values()) < OFF and all(turned < SLOPE for _, turned in off.values()):
        low = -sum(high for high, _ in off.values()) / len(off)
        return [(None, f"The table is {low * 100:.0f} cm lower than it was measured", "If it was changed, its height has to be written down again: call Fullshift.", True)]
    return [(view, f"has moved: it is turned by {turned:.0f} degrees" if turned > SLOPE else f"has moved: by its place the table would be {-high * 100:.0f} cm lower", STANDS,
             high < -2 * OFF or not SLOPE < turned <= tables[view][-1])
            for view, (high, turned) in off.items()]


# ---------------------------------------------------------------- by the picture

def _picture(mine, view, now, first, health):
    lifted = {side: path.read_bytes() for side in health.SIDES for path in [mine.pictures / f"{view}-{side}.jpg"] if path.is_file()}
    pose = mine.robot.eyes.kept[view][4]
    seen = health.compare(now, first, lifted, arms(mine.robot, view, pose))
    if not seen:
        return [(view, "sends pictures of another size than on the day it was measured", "Pull its plug and push it in again. If that does not help, call Fullshift.", True)]
    same = health.compare(first, first)
    if seen["veil"] > same["veil"] + PALE:
        return [(view, "sees everything pale, as through dust, grease or fog", "Wipe its lens with a soft dry cloth. If it is fogged, wait until it has cleared.", False)]
    shift = seen["shifts"].get("")
    if shift is None and same["spread"] >= WIDE:
        return [(view, "shows another picture than on its first day", "Look whether it was pushed, and put it back. If only the things on the table are others, that is all right.", False)]
    if shift is None or seen["spread"] < WIDE:
        return []
    far, alike, eyes = mine._millimetres(view, shift), _as_then(mine.robot, view, pose), mine.robot.eyes
    near = any(one.get("on") and eyes.tells(name) for name, one in eyes.cameras.items())  # then a hand looks again from close by before it grips
    little, most = (LITTLE, FINDS if near else OFF) if alike else (FINDS, ROUGH[0])  # arms that lie differently throw other shadows
    if far is not None and far > little * 1000:
        return [(view, f"has moved: it sees the table {far:.0f} mm beside where it was", STANDS, far > most * 1000)]
    if far is not None:
        return _feet(mine, view, now, first, health) if alike else []
    if math.hypot(*shift) > 0.05 * seen["wide"]:
        return [(view, "has moved: it shows everything beside where it was", "Look whether it was pushed, and put it back.", False)]
    return []


def _as_then(robot, view, pose):
    """Whether the arms lie as they lay in this camera's first picture. A person folds them a little differently every time."""
    lay = robot.health.kept.get("lay", {}).get(view)
    return bool(lay) and len(lay) == len(pose) and all(abs(a - b) < ALIKE for k, (a, b) in enumerate(zip(lay, pose)) if (k + 1) % (len(pose) // 2))  # not the grippers


def arms(robot, view, pose):
    """A function that tells which points of this camera's picture show an arm, now or in its first picture, when the arms do not lie as they
    lay then. Else None: then they are as good a mark as any other. None also where nobody knows where the camera stands."""
    import numpy as np

    eyes, lay = robot.eyes, robot.health.kept.get("lay", {}).get(view)
    if _as_then(robot, view, pose) or not lay or not hasattr(eyes, "newest") or eyes._shape(view) not in (3, 4):
        return None
    boxes = []
    for one in (pose, lay):
        parts, wide = robot.apart.corners(one), eyes.kept[view][1].shape[1]
        if eyes._shape(view) == 4:
            matrix, (fx, fy, cx, cy) = np.array(eyes.cameras[view]["measured"], dtype=float), eyes.kept[view][3]
            seen = (parts - matrix[:, 3]) @ matrix[:, :3]
            at = seen[..., :2] / np.maximum(seen[..., 2:], 0.05) * (fx, fy) + (cx, cy)
            room = 0.015 * wide
        else:  # it only knows the table: what stands higher is seen a little further out
            seen = np.concatenate([parts[..., :2], np.ones((*parts.shape[:2], 1))], axis=2) @ np.linalg.inv(np.array(eyes.cameras[view]["measured"], dtype=float)).T
            at, room = seen[..., :2] / seen[..., 2:], 0.06 * wide
        boxes.append(np.concatenate([at.min(axis=1) - room, at.max(axis=1) + room], axis=1))
    low, high = np.split(np.concatenate(boxes), 2, axis=1)
    return lambda points: ((points[:, None] > low) & (points[:, None] < high)).all(axis=2).any(axis=1)


def _feet(mine, view, now, first, health):
    """The camera stands where it stood. Do the feet of the arms too? What is around them has to be where it was."""
    import cv2
    import numpy as np

    robot, eyes = mine.robot, mine.robot.eyes
    a, b = (cv2.imdecode(np.frombuffer(one, np.uint8), cv2.IMREAD_GRAYSCALE) for one in (first, now))
    points = cv2.goodFeaturesToTrack(health._even(cv2, np, a), 600, 0.008, 5, mask=(health._spread(cv2, np, a)[1] > 3).astype(np.uint8))
    if points is None:
        return []
    there, found = health._track(cv2, np, health._even(cv2, np, a), health._even(cv2, np, b), points), []
    places = np.array([eyes.spot(view, *at) or (9, 9, 9) for at in points[:, 0]])
    for side, foot in zip(health.SIDES[: 1 if robot.reach.one else 2], ((0, 0), robot.right)):
        shift = health._agree(cv2, np, points, there, np.hypot(places[:, 0] - foot[0], places[:, 1] - foot[1]) < FOOT)[0]
        far = shift and mine._millimetres(view, shift)
        if far and far > OFF * 1000:
            found.append((None, f"The {side} arm has moved: the camera {EYES.get(view, view)} sees its foot {far:.0f} mm beside where it was",
                          "Look whether the robot or its table was pushed, and put it back. If it is right as it is, it has to be measured again: call Fullshift.", False))
    if len(found) == 2:
        found = [(None, found[0][1].replace("The left arm has", "Both arms have").replace("its foot", "their feet"), *found[0][2:])]
    return found
