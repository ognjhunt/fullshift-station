"""Vision on this three-view bench only. No arm data is visible to this worker.

Use independent positions in *both* fixed views and measure camera shake outside
the raised gripper. All lengths here are image pixels at a 1920-wide reference
resolution. These values cannot establish contact, clearance or travel in mm.
"""
import json
import sys
from pathlib import Path

if __package__:
    from .alignment import decode, nexarm_jaws
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from alignment import decode, nexarm_jaws

import cv2
import numpy as np

cv2.setNumThreads(1)
SIZE = (1920, 1080)


def insist(ok):
    if not ok:
        raise ValueError("unclear view")


def image(data):
    im = decode(data)
    h, w = im.shape
    insist(w >= 960 and abs(w/h - 16/9) < .02 and im.std() > 10)
    return cv2.resize(im, SIZE) if (w, h) != SIZE else im


def spans(line):
    bounds = np.flatnonzero(np.diff(np.r_[0, line, 0]))
    return bounds.reshape(-1, 2)


def side_tip(im):
    # Find the long, dark silhouette with the narrower end facing right. Use the
    # two edges together so a dark background or one loose cable cannot set Z.
    roi = im[120:445, 910:1220]
    black = cv2.morphologyEx((roi < 68).astype('uint8'), cv2.MORPH_CLOSE,
                             np.ones((5, 2), 'uint8'))
    tips = []
    for x in range(70, 295):
        for top, bottom in spans(black[:, x]):
            if not (45 < bottom-top < 86 and 8 < top and bottom < len(roi)-8):
                continue
            mid = (top+bottom)//2
            if (black[mid-12:mid+12, x+5:x+12].mean() > .1 or
                    black[mid-12:mid+12, x-45:x].mean() < .95):
                continue
            edges = []
            for i in range(x-42, x-6):
                col = black[:, i]
                if not col[mid]:
                    continue
                high = np.flatnonzero(~col[:mid].astype(bool))
                low = np.flatnonzero(~col[mid:].astype(bool))
                if high.size and low.size:
                    a, b = high[-1]+1, mid+low[0]
                    if 44 < b-a < 87 and abs((a+b)/2-mid) < 15:
                        edges.append((i-x, (a+b)/2))
            if len(edges) < 28:
                continue
            a, b = np.array(edges).T
            slope, y = np.polyfit(a, b, 1)
            if abs(slope) < .42 and np.median(abs(slope*a+y-b)) < 1.8:
                tips.append((x+910, y+120))
    insist(tips and np.ptp(tips, axis=0).max() < 12)
    return np.median(tips, axis=0)


def camera_shift(a, b, role):
    # Leave out the arm and use stationary details distributed across the image.
    mask = np.full_like(a, 255)
    if role == "above":
        mask[:750, 1140:] = 0
    else:
        mask[:690, 480:1290] = 0
    points = cv2.goodFeaturesToTrack(a, 360, .013, 15, mask=mask)
    insist(points is not None and len(points) >= 22)
    dest, good, err = cv2.calcOpticalFlowPyrLK(a, b, points, None)
    again, back, _ = cv2.calcOpticalFlowPyrLK(b, a, dest, None)
    ok = (good & back).ravel().astype(bool) & (err.ravel() < 20)
    ok &= np.linalg.norm(points-again, axis=2).ravel() < 1.2
    x, y = points[ok, 0], dest[ok, 0]
    insist(len(x) >= 20)
    matrix, kept = cv2.estimateAffinePartial2D(x, y, method=cv2.RANSAC, ransacReprojThreshold=2)
    insist(matrix is not None and np.isfinite(matrix).all())
    group = x[kept.ravel() == 1]
    insist(len(group) >= max(20, len(x)*.55) and cv2.contourArea(cv2.convexHull(group)) > 120000)
    corners = np.float64([[0, 0], [1920, 0], [1920, 1080], [0, 1080]])
    drift = corners @ matrix[:, :2].T + matrix[:, 2] - corners
    insist(np.max(np.abs(drift)) <= 5)
    return matrix


def wrist_gap(frame):
    # A clear gap between the two black jaws. Never use this as an empty-tool sensor.
    widths = []
    for row in frame[475:700:5, 280:1670]:
        spans_here = [(a, b) for a, b in spans(row > 86)
                      if 30 < a < 680 < b < len(row)-30 and b-a <= 1120]
        if len(spans_here) == 1:
            a, b = spans_here[0]
            if np.median(row[a-24:a]) < 65 and np.median(row[b:b+24]) < 65:
                widths.append(b-a)
    if len(widths) >= 30 and np.std(widths) < 50:
        return float(np.median(widths))
    return None


def markers(frames):
    top = nexarm_jaws(frames["above"])
    side = side_tip(frames["side"])
    gap = wrist_gap(frames["robot"])
    return dict(above=[top["x"], top["y"]] if top else None,
                side=side.tolist(), gap=top["gap"] if top else None, wrist=gap)


def observe(photos):
    roles = ("above", "side", "robot")
    insist(isinstance(photos, list) and len(photos) == 2)
    insist(all(set(p) == set(roles) for p in photos))
    insist(len({p[r] for p in photos for r in roles}) == 6)
    a, b = ({r:image(p[r]) for r in roles} for p in photos)
    insist(all(not np.array_equal(a[r], b[r]) for r in roles))
    first, last = markers(a), markers(b)
    diff = {}
    for r in ("above", "side"):
        fix = camera_shift(a[r], b[r], r)
        if first[r] and last[r]:
            drift = np.array(last[r]) - (fix @ [*first[r], 1])
            diff[r] = [round(float(v), 2) for v in drift]
    for r in ("gap", "wrist"):
        if first[r] is not None and last[r] is not None:
            diff[r] = last[r]-first[r]
    return {"pixels": diff, "start": first, "end": last}


if __name__ == "__main__":
    try:
        print(json.dumps(observe(json.load(sys.stdin)), allow_nan=False))
    except (ValueError, KeyError, TypeError, IndexError, cv2.error):
        print('{"error":"unclear"}')
