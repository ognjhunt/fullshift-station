"""Passive commissioning. Input is measured point correspondences to an
independently surveyed reference and a reviewed coverage model. No power,
motion, camera opening or changes to installation clearance here.
"""

import math
from .files import Trouble


def _check(ok, why):
    if not ok:
        raise Trouble(why)


def register(frame, reference, now, tolerance):
    """Metric 3D correspondences, in metres. The last two targets must be
    independent check points. Return R,t mapping camera coordinates into base.
    """
    import numpy as np

    _check(
        0 < tolerance <= 0.02
        and 0 <= now - frame["time"] <= 0.25
        and frame["calibrated"]
        and frame["surface"] == "opaque"
        and frame["visible"],
        "Check the lighting, lens and reference targets.",
    )
    src, dst = (np.asarray(v, dtype=float) for v in (frame["observations"], reference))
    _check(
        len(src) >= 7
        and src.shape == dst.shape == (len(src), 3)
        and np.isfinite([src, dst]).all()
        and (src[:, 2] > 0).all(),
        "A distance measurement is missing.",
    )
    a, b = src[:-2], dst[:-2]
    u, s, v = np.linalg.svd((a - a.mean(0)).T @ (b - b.mean(0)))
    _check(s[-1] > 1e-5 and s[-1] > 0.005 * s[0], "Show the raised reference as well as the table.")
    r = v.T @ u.T
    t = b.mean(0) - r @ a.mean(0)
    residual = np.linalg.norm(src @ r.T + t - dst, axis=1)
    _check(np.linalg.det(r) > 0 and max(residual) < tolerance / 2, "The reference or camera moved. Scan again.")
    return r, t, float(max(residual))


def assign(frames, targets, now, tolerance):
    """Unique marker IDs identify mounts, even if product names repeat."""
    roles, ids = {}, set()
    for f in frames:
        role = f.get("mount")
        _check(
            role in targets and role not in roles and f.get("serial") and f["serial"] not in ids,
            "Check the cameras and mount tags.",
        )
        ids.add(f["serial"])
        roles[role] = (f["serial"], *register(f, targets[role], now, tolerance))
    _check(targets and roles.keys() == targets.keys(), "A camera view is missing.")
    return roles


def unchanged(initial, recent, lever, tolerance):
    """A change in pose is bounded at the furthest working distance."""
    import numpy as np

    if not initial or initial.keys() != recent.keys() or not (0 < lever <= 10 and 0 < tolerance <= 0.02):
        return False
    for key, (serial, r, t, error) in initial.items():
        other, q, u, extra = recent[key]
        bound = np.linalg.norm(u - t) + lever * np.linalg.norm(q - r, ord=2) + error + extra
        if serial != other or not bound < tolerance:
            return False
    return True


def planar(ray, origin, plane_z, bounds, *, fixed, known_empty, uncertainty, tolerance):
    """RGB fallback only for localization on a witnessed, fixed empty plane.
    It never supplies a 3D occupancy map or authorizes a path.
    """
    import numpy as np

    _check(
        fixed
        and known_empty
        and 0 <= uncertainty < tolerance / 2
        and len(bounds) == 2
        and len(ray) == len(origin) == 3
        and all(map(math.isfinite, [*ray, *origin, plane_z]))
        and abs(ray[2]) > 0.25 * np.linalg.norm(ray),
        "A depth view or a verified flat reference is needed.",
    )
    distance = (plane_z - origin[2]) / ray[2]
    point = np.asarray(origin) + distance * np.asarray(ray)
    _check(
        distance > 0 and all(a + uncertainty < x < b - uncertainty for (a, b), x in zip(bounds, point)),
        "That point is outside the verified surface.",
    )
    return point


def swept(frames, obstacles, required, pairs, *, covered, margin, curve_error):
    """Conservative proof for a specified sphere cover. Each row is
    {part: (x,y,z,radius)}. Curve error is an independently derived maximum
    deviation between samples. A missing bound is a refusal, even at rest.
    Pairs lists the non-adjacent bodies requiring self-clearance.
    """
    import numpy as np

    _check(
        covered
        and required
        and len(frames) >= 2
        and obstacles is not None
        and pairs is not None
        and math.isfinite(margin)
        and margin > 0
        and curve_error is not None
        and math.isfinite(curve_error)
        and curve_error >= 0,
        "Have the starting volume and the entire path checked.",
    )
    for row in frames:
        _check(
            row.keys() == set(required)
            and all(len(v) == 4 and v[3] > 0 and all(map(math.isfinite, v)) for v in row.values()),
            "Some of the moving equipment is missing from the check.",
        )
    for lo, hi in obstacles:
        _check(
            len(lo) == len(hi) == 3 and np.isfinite([lo, hi]).all() and np.all(np.less(lo, hi)),
            "Check the obstacle survey.",
        )
    for a, b in zip(frames, frames[1:]):

        def part(k):
            return np.array(a[k][:3]), np.array(b[k][:3]), max(a[k][3], b[k][3]) + curve_error + margin

        for k in required:
            p, q, r = part(k)
            for lo, hi in obstacles:
                # An axis-aligned swept box overestimates a diagonal path.
                if np.all(np.maximum(p, q) + r >= lo) and np.all(np.minimum(p, q) - r <= hi):
                    raise Trouble("Too little clearance around " + k + ".")
        for i, j in pairs:
            p, q, r = part(i)
            u, v, s = part(j)
            x, d = p - u, (q - v) - (p - u)
            time = min(1, max(0, -x @ d / max(d @ d, 1e-18)))
            _check(np.linalg.norm(x + d * time) > r + s, "Moving equipment could touch.")
    return True


def locate_camera(pixels, points, lens, tolerance=0.005):
    """Fit a stationary camera to a surveyed horizontal target. Pixel centres
    must be undistorted and ordered by physical identity. Reserve the final
    two points for independent validation. No inferred occupied volume.
    """
    import cv2
    import numpy as np

    uv = np.asarray(pixels, dtype=np.float64)
    xyz = np.asarray(points, dtype=np.float64)
    k = np.asarray(lens, dtype=np.float64)
    why = "Check the overhead camera and the table marks."
    _check(
        uv.ndim == 2
        and len(uv) >= 8
        and uv.shape == (len(uv), 2)
        and xyz.shape == (len(uv), 3)
        and k.shape == (3, 3)
        and all(np.isfinite(a).all() for a in [uv, xyz, k])
        and np.allclose(k[2], [0, 0, 1])
        and min(k[0, 0], k[1, 1]) > 0
        and np.linalg.det(k) > 0
        and 0 < tolerance <= 0.02
        and np.all(xyz[:, 2] == xyz[0, 2])
        and np.linalg.matrix_rank(xyz[:-2, :2] - xyz[0, :2]) == 2
        and len(np.unique(xyz, axis=0)) == len(xyz),
        why,
    )
    try:
        ok, rot, t = cv2.solvePnP(xyz[:-2], uv[:-2], k, None, flags=cv2.SOLVEPNP_ITERATIVE)
        _check(ok, why)
        axes = cv2.Rodrigues(rot)[0].T
        origin = -axes @ t[:, 0]
        rays = axes @ np.linalg.inv(k)
    except (np.linalg.LinAlgError, cv2.error) as error:
        raise Trouble(why) from error
    _check(0.15 < origin[2] - xyz[0, 2] < 4, why)

    def at(pixel, z):
        ray = rays @ np.array([*pixel, 1.0])
        _check(ray[2] < -0.25 * np.linalg.norm(ray) and z < origin[2], why)
        return origin + ray * ((z - origin[2]) / ray[2])

    error = max(np.linalg.norm(at(p, q[2]) - q) for p, q in zip(uv, xyz))
    _check(math.isfinite(error) and error < tolerance / 2, why)
    return at, error
