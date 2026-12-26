"""Compare the image of a fixed 9 x 7 square target with the approved view.
The normalized corners stay local. This tests view alignment, not arm accuracy.
"""
import base64
import json
import os
import sys

os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = "6000000"
import cv2
import numpy as np


def corners(jpeg):
    raw = base64.b64decode(jpeg, validate=True)
    if not raw.startswith(b"\xff\xd8") or len(raw) > 2500000:
        raise ValueError
    frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
    if frame is None or frame.size > 6000000:
        raise ValueError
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


def check(request):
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
