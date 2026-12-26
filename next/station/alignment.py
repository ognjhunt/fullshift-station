"""Local image registration using the work scene or an explicit checkerboard.
Only camera framing is measured here. No arm commands or pose corrections.
"""
import base64
import json
import os
import sys

os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = "6000000"
os.environ["OPENCV_OPENCL_RUNTIME"] = "disabled"
import cv2
import numpy as np


def decode(jpeg):
    raw = base64.b64decode(jpeg, validate=True)
    if not raw.startswith(b"\xff\xd8") or len(raw) > 2500000:
        raise ValueError
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    if frame is None or frame.size > 6000000:
        raise ValueError
    return frame


def corners(jpeg):
    frame = decode(jpeg)
    h, w = frame.shape
    ok, xy = cv2.findChessboardCornersSB(frame, (8, 6), cv2.CALIB_CB_NORMALIZE_IMAGE)
    if not ok:
        raise ValueError
    return xy.reshape(-1, 2) / [w, h], [w,h]


def lens(samples, size):
    # A planar target of unit squares gives intrinsics in pixels without a physical length scale.
    grid = np.zeros((48, 3), np.float32)
    grid[:, :2] = np.mgrid[0:8, 0:6].T.reshape(-1, 2)
    pixels = [(np.asarray(row) * size).astype(np.float32) for row in samples]
    try:
        rms, matrix, dist, _, _ = cv2.calibrateCamera([grid] * len(samples), pixels, tuple(size), None, None)
    except cv2.error:
        return {"error": "Try different angles and distances for the grid."}
    if not np.isfinite([rms, *matrix.flat, *dist.flat]).all() or rms > 1.5 or not (
            0 < matrix[0, 2] < size[0] and 0 < matrix[1, 2] < size[1]
            and max(matrix[0,0],matrix[1,1]) < 10*max(size)):
        return {"error": "The lens estimate was unstable. Try more grid angles in good light."}
    return {"matrix": matrix.tolist(), "distortion": dist.ravel().tolist(), "rms": round(rms, 3), "size": size}


# Locations and descriptors stay on the installation computer. Station compares
# two independent frames before accepting a new reference, never a frame to itself.
def features(jpeg):
    frame = decode(jpeg)
    h, w = frame.shape
    if min(h, w) < 200:
        raise ValueError
    if w > 960:
        frame = cv2.resize(frame, (960, round(h*960/w)), interpolation=cv2.INTER_AREA)
    keys, desc = cv2.SIFT_create(nfeatures=900, contrastThreshold=.025).detectAndCompute(frame, None)
    if desc is None or len(keys) < 32:
        raise ValueError
    xy = np.float32([k.pt for k in keys[:900]]) / np.float32(frame.shape[::-1])
    # SIFT descriptors are integer-valued, even when OpenCV returns float32.
    return {"size": [w, h], "xy": base64.b64encode(xy.astype("<f4")).decode("ascii"),
            "sift": base64.b64encode(desc[:900].astype(np.uint8)).decode("ascii")}


def unpack(scene):
    xy = np.frombuffer(base64.b64decode(scene["xy"], validate=True), "<f4").reshape(-1, 2)
    desc = np.frombuffer(base64.b64decode(scene["sift"], validate=True), np.uint8).reshape(-1, 128)
    if not 32 <= len(xy) == len(desc) <= 900 or not np.all((0 <= xy) & (xy <= 1)):
        raise ValueError
    return xy, desc.astype(np.float32)


def compare(reference, current):
    if reference["size"] != current["size"]:
        raise ValueError
    a, da = unpack(reference)
    b, db = unpack(current)
    # Distinctive, mutual correspondences prevent repeated shapes from voting
    # multiple times. Fit camera displacement against the stationary background.
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    reverse = {m.queryIdx:m.trainIdx for m in matcher.match(db, da)}
    pairs = [(m.queryIdx, m.trainIdx) for m,n in matcher.knnMatch(da, db, k=2)
             if m.distance < .74*n.distance and reverse.get(m.trainIdx) == m.queryIdx]
    if len(pairs) < 20:
        raise ValueError
    x, y = np.array(pairs).T
    transform, mask = cv2.estimateAffinePartial2D(a[x], b[y], method=cv2.RANSAC,
                                                  ransacReprojThreshold=.006)
    if transform is None or not np.isfinite(transform).all():
        raise ValueError
    inliers = a[x[mask.ravel() == 1]]
    # A few points on the gripper or on a single object cannot prove alignment.
    if (len(inliers) < max(20, .5 * len(pairs), .06 * len(a)) or
            cv2.contourArea(cv2.convexHull(inliers)) < .15 or
            len(set(map(tuple, (inliers*3).astype(int)))) < 5):
        raise ValueError
    corners = np.float64([[0, 0], [1, 0], [0, 1], [1, 1]])
    predicted = corners @ transform[:, :2].T + transform[:, 2]
    delta = np.linalg.norm(predicted - corners, axis=1).max()
    return {"ok": bool(delta <= .015), "change": round(float(delta)*100, 2), "matches": len(inliers)}


def nexarm_jaws(frame):
    """This bench only. Locate the two dark tips around a light gap, never infer depth or clearance."""
    height, width = frame.shape
    if width < 640 or abs(width / height - 16 / 9) > .02:
        return None
    # Look along the raised gripper's full vertical band. A fixed row misses the new overhead mount.
    image = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_LINEAR)
    band = image[60:620, 1260:1450] < 105
    solid = band[:, :-2] & band[:, 1:-1] & band[:, 2:]
    edges = np.where(solid.any(axis=1), solid.argmax(axis=1) + 1260, 1450)
    tips = []
    for group in np.split(np.arange(len(edges)), np.flatnonzero(np.diff(edges < 1410)) + 1):
        if len(group) < 8 or edges[group].min() >= 1410:
            continue
        x = float(np.median(np.sort(edges[group])[:5]))
        if 1280 < x < 1410:
            tips.append((x, float(np.median(group[edges[group] <= x + 3])) + 60))
    pairs = []
    for (x1, y1), (x2, y2) in zip(tips, tips[1:]):
        if not 15 < y2-y1 < 110 or abs(x1-x2) > 30:
            continue
        x, y = round((x1+x2)/2), round((y1+y2)/2)
        gaps, centers = [], []
        for col in image[y-66:y+67, x+20:x+45].T:
            above = np.flatnonzero(col[:66] < 105)
            below = np.flatnonzero(col[67:] < 105)
            if not len(above) or not len(below) or col[66] < 105:
                continue
            a, b = int(above[-1]), int(below[0])+67
            if a < 6 or b+6 >= len(col) or max(col[a-5:a+1].max(), col[b:b+6].max()) >= 105:
                continue
            gaps.append(b-a-1)
            centers.append(y-66+(a+b)/2)
        if len(gaps) < 14:
            continue
        gap, center = np.median(gaps), np.median(centers)
        if (9 < gap < 97 and np.median(np.abs(gaps-gap)) <= 1.6
                and np.median(np.abs(centers-center)) <= 3):
            pairs.append({"x": round(x*width/1920), "y": round(center*height/1080),
                          "gap": round(gap*width/1920), "width": width})
    return pairs[0] if len(pairs) == 1 else None


def scene_check(request):
    try:
        prior = request.get("prior")
        if prior is None:
            if request["first"] == request["jpeg"]:
                return {"error": "The same frame arrived twice. Check the live camera and retry."}
            prior = features(request["first"])
        result = compare(prior, features(request["jpeg"]))
        if request.get("nexarm_above") and result["ok"]:
            result["jaws"] = nexarm_jaws(decode(request["jpeg"]))
        if result["ok"] and request.get("prior") is None:
            result["features"] = prior
        return result
    except (KeyError, TypeError, ValueError, cv2.error):
        return {"error": "Cannot match enough detail across the view. Check lighting, focus, the camera position and the work area, then retry."}


def check(request):
    if request.get("method") == "scene":
        return scene_check(request)
    if "samples" in request:
        return lens(request["samples"], request["size"])
    try:
        xy, size = corners(request["jpeg"])
    except (TypeError, KeyError, ValueError, cv2.error):
        return {"error": "Show the full printed grid with a white border. Make sure it is sharp and well lit."}
    if request.get("prior") is None:
        return {"points": xy.tolist(), "size": size}
    prior = np.asarray(request["prior"])
    # The symmetric pattern has two valid reading directions.
    delta = min(np.max(np.linalg.norm(order-prior, axis=1)) for order in (xy, xy[::-1]))
    return {"ok": bool(delta <= 0.015), "change": round(float(delta)*100, 2)}


if __name__ == "__main__":
    print(json.dumps(check(json.load(sys.stdin))))
