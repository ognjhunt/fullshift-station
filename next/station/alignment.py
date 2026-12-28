"""Local image registration using the work scene or an explicit checkerboard.
Only camera framing is measured here. No arm commands or pose corrections.
"""
import base64
from functools import lru_cache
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


def corners(jpeg, frame_of=decode):
    frame = frame_of(jpeg)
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
def features(jpeg, frame_of=decode):
    frame = frame_of(jpeg)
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


def registration(reference, current):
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
    good = mask.ravel() == 1
    inliers = a[x[good]]
    # A few points on the gripper or on a single object cannot prove alignment.
    if (len(inliers) < max(20, .5 * len(pairs), .06 * len(a)) or
            cv2.contourArea(cv2.convexHull(inliers)) < .15):
        raise ValueError
    corners = np.float64([[0, 0], [1, 0], [0, 1], [1, 1]])
    predicted = corners @ transform[:, :2].T + transform[:, 2]
    return inliers, b[y[good]], predicted - corners, len(pairs)


def compare(reference, current):
    inliers, _, shifts, _ = registration(reference, current)
    if len(set(map(tuple, (inliers*3).astype(int)))) < 5:
        raise ValueError
    delta = np.linalg.norm(shifts, axis=1).max()
    return {"ok": bool(delta <= .015), "change": round(float(delta)*100, 2), "matches": len(inliers)}


def guided_points(reference, frame, offset):
    """Use the initial fit to resolve similar-looking details on the other side.

    Only use these points to test coverage. They never vote for the transform
    that predicted their locations. Both directions must select the same point.
    """
    a, da = unpack(reference)
    b, db = unpack(frame)
    distance = np.linalg.norm((a+offset)[:, None, :] - b[None, :, :], axis=2)
    nearby = (distance < .03).astype(np.uint8)
    matcher = cv2.BFMatcher(cv2.NORM_L2)

    def distinctive(src, dst, mask):
        return {(m.queryIdx, m.trainIdx) for pair in matcher.knnMatch(src, dst, k=2, mask=mask)
                if pair for m in pair[:1] if m.distance < 180
                and (len(pair) == 1 or m.distance < .74 * pair[1].distance)}

    forward = distinctive(da, db, nearby)
    reverse = distinctive(db, da, nearby.T.copy())
    pairs = [(i,j) for i,j in forward if (j,i) in reverse and distance[i,j] < .009]
    if not pairs:
        raise ValueError
    i,j = np.array(pairs).T
    return a[i], b[j]


def wrist_offset(reference, frame):
    """Estimate image translation only. Do not fit away zoom, roll or perspective."""
    a, b, shifts, total = registration(reference, frame)
    offset = np.median(b-a, axis=0)
    # Require support on both sides of the gripper and across its height.
    # The centre 60% of the original image must still be inside the live view.
    overlap = float(np.prod(1 - np.abs(offset)))
    residual = np.linalg.norm(shifts-offset, axis=1).max()
    if (len(a) < .65 * total or np.any(np.abs(offset) > .20) or overlap < .80
            or residual > .015 or np.percentile(np.linalg.norm(b-offset-a, axis=1), 90) > .009):
        raise ValueError
    def covered(points):
        return (np.count_nonzero(points[:, 0] < .4) >= 5 and np.count_nonzero(points[:, 0] > .6) >= 5
                and np.ptp(points[:, 1]) >= .32 and cv2.contourArea(cv2.convexHull(points)) >= .18)
    if not (covered(a) and covered(b)):
        x, y = guided_points(reference, frame, offset)
        if not (covered(x) and covered(y)):
            raise ValueError
    return offset, residual, overlap


def register_wrist(reference, first, current):
    """Two independent measurements against the original, never the last correction."""
    if not compare(first, current)["ok"]:
        raise ValueError
    start, r1, o1 = wrist_offset(reference, first)
    end, r2, o2 = wrist_offset(reference, current)
    if np.linalg.norm(start-end) > .004 or min(np.linalg.norm(start), np.linalg.norm(end)) <= .015:
        raise ValueError
    # Add this correction to live points to compare them in the reference frame.
    dx, dy = -(start+end)/2 * reference["size"]
    return {"x": round(float(dx)), "y": round(float(dy)), "overlap": int(100*min(o1,o2)),
            "residual": round(float(max(r1,r2))*100, 2)}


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
    # The tool housing can join one fingertip in projection as the wrist levels.
    # Check multiple cuts through the same outline and reject competing pairs.
    candidates = {}
    for cut in (1410, 1400, 1390, 1380, 1370, 1360):
        pairs = _jaw_pairs(image, width, height, edges, cut)
        if len(pairs)>1:
            return None
        for pair in pairs:
            key = tuple(pair.values())
            candidates[key] = (pair, candidates.get(key,(None,0))[1]+1)
    supported = [pair for pair, count in candidates.values() if count >= 2]
    return supported[0] if len(supported)==1 else None


def _jaw_pairs(image, width, height, edges, cut):
    tips = []
    for group in np.split(np.arange(len(edges)), np.flatnonzero(np.diff(edges < cut)) + 1):
        if len(group) < 8 or edges[group].min() >= cut:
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
    return pairs


def scene_check(request, frame_of=decode):
    try:
        prior = request.get("prior")
        if prior is None:
            if request["first"] == request["jpeg"]:
                return {"error": "The same frame arrived twice. Check the live camera and retry."}
            prior = features(request["first"], frame_of)
        current = features(request["jpeg"], frame_of)
        recover = request.get("wrist_recheck") and request.get("prior") is not None
        try:
            result = compare(prior, current)
        except ValueError:
            if not recover:
                raise
            result = {"ok": False, "change": None}
        if recover and not result["ok"]:
            if request["first"] == request["jpeg"]:
                return {"error": "The same frame arrived twice. Check the live camera and retry."}
            try:
                result["correction"] = register_wrist(prior, features(request["first"], frame_of), current)
                result["ok"] = True
            except ValueError:
                if result["change"] is None:
                    raise
        if request.get("nexarm_above") and result["ok"]:
            result["jaws"] = nexarm_jaws(frame_of(request["jpeg"]))
        if result["ok"] and request.get("prior") is None:
            result["features"] = prior
        return result
    except (KeyError, TypeError, ValueError, cv2.error):
        return {"error": "Cannot match enough detail across the view. Check lighting, focus, the camera position and the work area, then retry."}


def check(request, frame_of=decode):
    if request.get("pair"):
        # A later good image cannot erase an earlier mismatch. The bounded
        # wrist algorithm itself already compares both frames when correcting.
        if not request.get("first") or request["first"] == request.get("jpeg"):
            return {"error": "Two different live images are required."}
        # Decode each frame once for resolution, features and any jaw check.
        # Keep both independent checks. Nothing is shared with the next request.
        frame_of = lru_cache(maxsize=2)(frame_of)
        if "size" in request:
            try:
                if any(list(frame_of(request[k]).shape[::-1]) != request["size"] for k in ("first", "jpeg")):
                    return {"error": "The camera resolution changed."}
            except (TypeError, ValueError, cv2.error):
                return {"error": "Check the two work camera images."}
        request = dict(request, pair=False)
        current = check(request, frame_of)
        if current.get("ok") and not current.get("correction"):
            first = check(dict(request, jpeg=request["first"], wrist_recheck=False), frame_of)
            if not first.get("ok"):
                return first
        return current
    if request.get("method") == "scene":
        return scene_check(request, frame_of)
    if "samples" in request:
        return lens(request["samples"], request["size"])
    try:
        xy, size = corners(request["jpeg"], frame_of)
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
