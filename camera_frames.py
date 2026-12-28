"""Optional OpenCV adapter for exported stills with fixed ArUco DICT_4X4_50 targets.
Call measure() in a trusted local exporter. Never opens a camera or initiates motion.
"""
import argparse
import hashlib
import json
from pathlib import Path


def measure(image):
    import cv2
    if image is None or image.size == 0:
        raise ValueError("No frame")
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50)
    detector = cv2.aruco.ArucoDetector(dictionary)
    corners, ids, _ = detector.detectMarkers(gray)
    points = {}
    if ids is not None:
        for code, found in zip(ids.flatten(), corners):
            for n, (x, y) in enumerate(found.reshape(4, 2)):
                key = f"{code}.{n}"
                if key in points:
                    raise ValueError("Duplicate reference marker")
                points[key] = [float(x), float(y)]
    return dict(points=points, size=[gray.shape[1], gray.shape[0]], light=float(gray.mean()),
                sharpness=float(cv2.Laplacian(gray, cv2.CV_64F).var()),
                digest=hashlib.sha256(gray.tobytes()).hexdigest())


def export(meta, frames, inbox):
    """Join a trusted provider's timestamped metadata and corresponding saved images."""
    import cv2
    import copy
    import contextlib
    import os
    import tempfile
    import uuid
    data = copy.deepcopy(meta)
    if not inbox.is_dir() or inbox.is_symlink():
        raise ValueError("Enroll before exporting camera observations")
    for name, item in data["cameras"].items():
        if item.get("connected") is True:
            if name not in frames or not frames[name].is_file() or frames[name].is_symlink():
                raise ValueError("Missing saved image")
            item.update(measure(cv2.imread(str(frames[name]))))
    dest = inbox / (uuid.uuid4().hex + ".json")
    text = json.dumps(data, allow_nan=False)
    f = tempfile.NamedTemporaryFile("w", dir=inbox, delete=False, encoding="utf8")
    try:
        with f:
            f.write(text)
        os.replace(f.name, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(f.name)
        raise
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path)
    args = parser.parse_args()
    if not args.image.is_file():
        parser.error("Use a saved frame")
    import cv2
    print(json.dumps(measure(cv2.imread(str(args.image))), indent=2))
