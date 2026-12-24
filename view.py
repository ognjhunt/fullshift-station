"""Has this camera moved? Compare a picture with the pictures its place was approved from. Nothing to install, no markers.

How it decides:
1. From the approved pictures it picks small landmarks that stay put while the robot works: a bench corner, a screw, tape.
   Anything that moves between those pictures (the arm, the goods) is left out by itself. On a camera carried by the robot
   the things that stay put are the gripper's own fingers and mount, so the same rule checks that camera at any pose.
2. In a new picture it looks for each landmark near where it was. Each match ignores how bright the picture is.
3. It asks one question of the matches: is there a single small shift, turn or zoom that explains most of them? If they
   agree on "no shift" the camera is in place. If they agree on a shift, the view moved, by that much. If they do not agree,
   the honest answer is "cannot tell", never a guess.

A bench that was pushed looks the same as a camera that was knocked. Both make the calibration wrong, so both are "moved".
All distances are given as a share of the picture's width, so one limit suits every camera.
"""
import math
from array import array
from itertools import combinations
from operator import mul

HALF = 5                      # a landmark is 11 x 11 of the small picture's pixels
REACH = 10                    # how far around its old place a landmark is looked for
GRID = 9, 7                   # one or two landmarks from each part of the picture, so one object cannot outvote the room
ENOUGH = 8                    # with fewer landmarks than this in agreement there is no answer
PLAIN = 1.2                   # less contrast than this, in brightness steps out of 255, is noise and not detail
LIKE = 0.70                   # how alike a landmark must look, 1 being the same picture
TOGETHER = 0.8                # matches this close (small pixels) count as agreeing


def smooth(pic):
    """Average neighbours. Sensor noise and JPEG blocks otherwise look like detail."""
    w, h, data = pic.width, pic.height, pic.data
    rows = []
    for y in range(h):
        row = list(data[y * w:(y + 1) * w])
        rows.append([(a + b + b + c) / 4 for a, b, c in zip([row[0]] + row, row, row[1:] + [row[-1]])])
    return [array("f", [(a + b + b + c) / 4 for a, b, c in zip(rows[max(0, y - 1)], rows[y], rows[min(h - 1, y + 1)])])
            for y in range(h)]


def sums(rows):
    """Running totals of brightness and its square, so any square's mean and spread cost four look-ups."""
    w = len(rows[0])
    one, two = [array("d", bytes(8 * (w + 1)))], [array("d", bytes(8 * (w + 1)))]
    for row in rows:
        a = b = 0.0
        above, above2 = one[-1], two[-1]
        line, line2 = array("d", [0.0]), array("d", [0.0])
        for x, value in enumerate(row, 1):
            a += value
            b += value * value
            line.append(above[x] + a)
            line2.append(above2[x] + b)
        one.append(line)
        two.append(line2)
    return one, two


def spread(totals, x, y, half=HALF):
    """Mean and total squared difference from it, for the square around x, y."""
    one, two = totals
    a, b, c, d = y - half, y + half + 1, x - half, x + half + 1
    s = one[b][d] - one[a][d] - one[b][c] + one[a][c]
    s2 = two[b][d] - two[a][d] - two[b][c] + two[a][c]
    n = (2 * half + 1) ** 2
    return s / n, max(0.0, s2 - s * s / n)


def patch(rows, x, y, half=HALF):
    """The square around x, y with its mean taken out and its contrast set to one, or None when it is plain."""
    values = []
    for row in rows[y - half:y + half + 1]:
        values.extend(row[x - half:x + half + 1])
    mean = sum(values) / len(values)
    values = [v - mean for v in values]
    size = math.sqrt(sum(map(mul, values, values)))
    return [v / size for v in values] if size > 1e-6 else None


def find(shape, rows, totals, x, y, reach=REACH, half=HALF):
    """Where the landmark sits now: (how alike, moved right, moved down), finer than one pixel. None when it cannot be placed."""
    h, w = len(rows), len(rows[0])
    side = 2 * half + 1
    lines = [shape[i * side:(i + 1) * side] for i in range(side)]
    best, scores = (-1.0, 0, 0), {}
    for dy in range(max(-reach, half - y), min(reach, h - 1 - half - y) + 1):
        window = rows[y + dy - half:y + dy + half + 1]
        for dx in range(max(-reach, half - x), min(reach, w - 1 - half - x) + 1):
            left = x + dx - half
            _, energy = spread(totals, x + dx, y + dy, half)
            if energy < 1e-6:
                continue
            score = sum([sum(map(mul, line, row[left:left + side])) for line, row in zip(lines, window)]) / math.sqrt(energy)
            scores[dx, dy] = score
            if score > best[0]:
                best = score, dx, dy
    score, dx, dy = best
    if score < 0 or abs(dx) == reach or abs(dy) == reach:    # at the edge of the search: it may lie further out
        return None
    rival = max((s for (i, j), s in scores.items() if abs(i - dx) > 2 or abs(j - dy) > 2), default=-1)
    if rival > score - 0.04:                                 # looks the same in two places: says nothing about where it went
        return None

    def between(a, b, c):
        bend = a - 2 * b + c
        return max(-0.5, min(0.5, 0.5 * (a - c) / bend)) if bend < -1e-9 else 0.0
    return (score, dx + between(scores.get((dx - 1, dy), score), score, scores.get((dx + 1, dy), score)),
            dy + between(scores.get((dx, dy - 1), score), score, scores.get((dx, dy + 1), score)))


def corners(rows, totals):
    """Candidate landmarks: squares with detail in both directions, best first within each part of the picture."""
    h, w = len(rows), len(rows[0])
    cells = {}
    margin = HALF + 2
    for y in range(margin, h - margin, 2):
        for x in range(margin, w - margin, 2):
            if spread(totals, x, y)[1] < 121 * PLAIN ** 2:
                continue
            xx = yy = xy = 0.0
            for j in range(y - HALF, y + HALF + 1, 2):
                up, row, down = rows[j - 1], rows[j], rows[j + 1]
                for i in range(x - HALF, x + HALF + 1, 2):
                    a, b = row[i + 1] - row[i - 1], down[i] - up[i]
                    xx += a * a
                    yy += b * b
                    xy += a * b
            weak = (xx + yy) / 2 - math.sqrt(((xx - yy) / 2) ** 2 + xy * xy)
            if weak > 36 * PLAIN ** 2:
                cells.setdefault((x * GRID[0] // w, y * GRID[1] // h), []).append((weak, x, y))
    return {cell: sorted(found, reverse=True) for cell, found in cells.items()}


def empty(pictures):
    """The view without what moves through it: the middle brightness at each spot over the approved pictures."""
    from picture import Grey
    first = pictures[0]
    if any((p.width, p.height) != (first.width, first.height) for p in pictures):
        raise ValueError("The approved pictures are not all the same size.")
    half = len(pictures) // 2
    middle = [sorted(values)[half] for values in zip(*(p.data for p in pictures))]
    return Grey(first.width, first.height, array("f", middle), first.full)


def landmarks(pictures, per_cell=3, least=None):
    """Choose what to watch from the approved pictures, best taken with the arm in different places. Returns the view
    without the arm, and the landmarks in it that stay put.

    `least` is how many of the pictures must show a landmark where it belongs: three, or all of them when there are fewer. With
    less than that, pictures from before and after a knock are accepted as one view. A camera that rides on the robot needs
    most of them: a thing seen in three pictures out of eight is then the room, seen three times from the same place.
    """
    plate = empty(pictures)
    ready = [(rows, sums(rows)) for rows in map(smooth, pictures)]
    rows = smooth(plate)
    totals, kept = sums(rows), []
    for cell, found in sorted(corners(rows, totals).items()):
        chosen = []
        for _, x, y in found[:24]:
            if len(chosen) == per_cell:
                break
            if any(abs(x - a) < HALF and abs(y - b) < HALF for _, a, b in chosen):
                continue
            shape = patch(rows, x, y)
            if shape is None or not find(shape, rows, totals, x, y):     # not one of a kind even in its own picture
                continue
            seen = [s for s in (find(shape, r, t, x, y, reach=4) for r, t in ready) if s and s[0] >= LIKE]
            still = [s for s in seen if math.hypot(s[1], s[2]) < TOGETHER]
            # The arm may hide a landmark in some of the pictures. One that was seen somewhere else is not a landmark.
            if len(still) < len(seen) or len(still) < (least or min(3, len(pictures))):
                continue
            chosen.append((shape, x, y))
        kept.extend(chosen)
    return plate, [dict(x=x, y=y, shape=[round(v, 4) for v in shape]) for shape, x, y in kept]


def fit(pairs):
    """The one shift, turn and zoom that best explains the pairs (x, y, moved right, moved down)."""
    n = len(pairs)
    mx, my = sum(p[0] for p in pairs) / n, sum(p[1] for p in pairs) / n
    mu, mv = sum(p[0] + p[2] for p in pairs) / n, sum(p[1] + p[3] for p in pairs) / n
    top = side = size = 0.0
    for x, y, dx, dy in pairs:
        a, b, u, v = x - mx, y - my, x + dx - mu, y + dy - mv
        top += a * u + b * v
        side += a * v - b * u
        size += a * a + b * b
    if size < 1e-9:
        return 1.0, 0.0, mu - mx, mv - my
    c, s = top / size, side / size
    return c, s, mu - c * mx + s * my, mv - s * mx - c * my


def apply(model, x, y):
    c, s, tx, ty = model
    return c * x - s * y + tx, s * x + c * y + ty


def agreeing(model, pairs, close=TOGETHER):
    out = []
    for pair in pairs:
        u, v = apply(model, pair[0], pair[1])
        if abs(u - pair[0] - pair[2]) < close and abs(v - pair[1] - pair[3]) < close:
            out.append(pair)
    return out


def explain(pairs):
    """The motion most of the landmarks share, and the ones that share it."""
    best = agreeing((1.0, 0.0, 0.0, 0.0), pairs)
    ordered = sorted(pairs, key=lambda p: (p[0] * 7919 + p[1] * 104729) % 997)      # mixed up, but the same way every time
    tries = [(p,) for p in ordered] + list(combinations(ordered[:26], 2))
    for sample in tries:
        if len(sample) == 2 and (sample[0][0] - sample[1][0]) ** 2 + (sample[0][1] - sample[1][1]) ** 2 < 400:
            continue
        model = fit(sample)
        if not 0.8 < math.hypot(model[0], model[1]) < 1.25:
            continue
        same = agreeing(model, pairs)
        if len(same) > len(best):
            best = same
    if len(best) < 3:
        return None, best
    for _ in range(3):
        model = fit(best)
        again = agreeing(model, pairs)
        if len(again) < 3 or again == best:
            break
        best = again
    return fit(best), best


def far(pic, approved):
    """A large move leaves every landmark outside its search. Lay the whole pictures over each other, shrunk, to see it."""
    from picture import shrink
    by = max(2, pic.width // 40)
    a, b = [], []
    for source, target in ((approved, a), (pic, b)):
        w, h, data = shrink(source.width, source.height, source.data, by)
        target.extend(data[y * w:(y + 1) * w] for y in range(h))
    best, stay = (-1.0, 0, 0), -1.0
    for dy in range(-h // 2, h // 2 + 1):
        for dx in range(-w // 2, w // 2 + 1):
            one, two = [], []
            for y in range(max(0, -dy), min(h, h - dy)):
                one.extend(a[y][max(0, -dx):min(w, w - dx)])
                two.extend(b[y + dy][max(0, dx):min(w, w + dx)])
            n = len(one)
            if n < w * h * 0.3:
                continue
            ma, mb = sum(one) / n, sum(two) / n
            top = sum(map(mul, one, two)) - n * ma * mb
            size = math.sqrt(max(1e-9, sum(map(mul, one, one)) - n * ma * ma) * max(1e-9, sum(map(mul, two, two)) - n * mb * mb))
            if not dx and not dy:
                stay = top / size
            if top / size > best[0]:
                best = top / size, dx, dy
    return best[0], best[0] - stay, best[1] * by, best[2] * by


def light(pic):
    """Brightness, contrast and how crisp the strongest edges are. Those lose their step when a lens goes soft, and keep it when a
    plain box covers half the view. Crispness only means something beside the same camera's own."""
    data, n, w = pic.data, len(pic.data), pic.width
    mean = sum(data) / n
    contrast = math.sqrt(max(0.0, sum(map(mul, data, data)) / n - mean * mean))
    steps = sorted([abs(a - b) for y in range(pic.height) for a, b in zip(data[y * w:], data[y * w + 1:(y + 1) * w])])
    edges = steps[len(steps) * 98 // 100:]
    return dict(bright=round(mean, 1), contrast=round(contrast, 1), crisp=round(sum(edges) / len(edges), 2) if edges else 0.0)


def compare(pic, marks, approved, area=None):
    """The answer is one of
        placed       the landmarks were found and agree; `shift` says how far from the approved place, 0 being exactly there
        blocked      too few of the landmarks can be seen
        blank        one plain colour: dark, covered, or no signal
        cannot tell  and `why` says why
    `shift` is a share of the picture's width at its worst point. How much is too much is for the caller to say.

    `area` is the part of the picture the work happens in, as shares (left, top, right, bottom): the shift is measured there.
    """
    now = light(pic)
    if now["contrast"] < 4:
        return dict(now, answer="blank", shift=None, found=0, marks=len(marks))
    if (pic.width, pic.height) != (approved.width, approved.height):
        return dict(now, answer="cannot tell", why="The picture is a different size or shape from the approved one.",
                    shift=None, found=0, marks=len(marks))
    if len(marks) < ENOUGH:
        return dict(now, answer="cannot tell", why="Too little in this view stays still to compare.", shift=None, found=0,
                    marks=len(marks))
    rows = smooth(pic)
    totals = sums(rows)
    pairs = []
    for mark in marks:
        spot = find(mark["shape"], rows, totals, mark["x"], mark["y"])
        if spot and spot[0] >= LIKE:
            pairs.append((mark["x"], mark["y"], spot[1], spot[2]))
    model, same = explain(pairs) if pairs else (None, [])
    result = dict(now, found=len(pairs), agree=len(same), marks=len(marks), shift=None)
    left, top, right, bottom = area or (0.1, 0.1, 0.9, 0.9)
    if model and len(same) >= max(ENOUGH, 0.25 * len(marks)) and len(same) >= 0.6 * len(pairs):
        spots = [(x * pic.width, y * pic.height) for x in (left, right) for y in (top, bottom)]
        moves = [math.dist(spot, apply(model, *spot)) for spot in spots]
        middle = (left + right) / 2 * pic.width, (top + bottom) / 2 * pic.height
        u, v = apply(model, *middle)
        return dict(result, answer="placed", shift=round(max(moves) / pic.width, 5),
                    right=round((u - middle[0]) / pic.width, 5), down=round((v - middle[1]) / pic.width, 5),
                    turn=round(math.degrees(math.atan2(model[1], model[0])), 2), zoom=round(math.hypot(model[0], model[1]), 4))
    alike, better, dx, dy = far(pic, approved)
    # With less than two thirds of the view left in common, another place can look just as alike.
    if alike > 0.75 and better > 0.15 and 6 <= math.hypot(dx, dy) <= 0.35 * pic.width:
        return dict(result, answer="placed", shift=round(math.hypot(dx, dy) / pic.width, 5), right=round(dx / pic.width, 5),
                    down=round(dy / pic.width, 5), rough=True)
    if len(pairs) < 0.35 * len(marks):
        return dict(result, answer="blocked")
    return dict(result, answer="cannot tell", why="The landmarks in the view do not agree with each other.")
