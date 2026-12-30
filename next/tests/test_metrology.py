"""Reproducible held-out measurements. Truth stays with the scene generator
and scorer. This is point-correspondence noise, not an image benchmark."""

import json
import math
import time
import unittest
from station.metrology import assign, planar, swept, unchanged, Trouble

try:
    import numpy as np
except ImportError:
    raise unittest.SkipTest("Needs numpy")

TOLERANCE = 0.005
REFERENCE = np.array(
    [
        [0, 0, 0],
        [0.24, 0, 0],
        [0, 0.2, 0],
        [0.15, 0.15, 0.08],
        [0.08, 0.06, 0.13],
        [0.11, 0.13, 0.12],
        [0.14, 0.03, 0.055],
    ]
)
ROLES = ("overhead", "wrist-left", "wrist-right", "side")
PARTS = ("elbow", "bracket", "cable", "tool", "payload", "other hand")


def trial(seed, fail):
    rng = np.random.default_rng(seed)
    truth, frames, known = {}, {}, {}
    values = []
    for n, role in enumerate(ROLES):
        angle = rng.uniform(-math.pi, math.pi)
        c, s = math.cos(angle), math.sin(angle)
        r = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
        t = rng.uniform(-0.1, 0.1, 3) - [0, 0, rng.uniform(0.35, 1.25)]
        known[role] = REFERENCE + [0, 0, rng.uniform(-0.05, 0.2)]
        sensor = (known[role] - t) @ r + rng.normal(0, 0.000045, REFERENCE.shape)
        serial = "id" + str(n)
        truth[role] = (serial, r, t)
        frames[n] = dict(
            serial=serial,
            product="identical USB camera",
            mount=role,
            observations=sensor,
            time=1.0,
            surface="opaque",
            visible=True,
            calibrated=True,
        )
    if fail == "depth":
        frames[0]["observations"][1, 2] = float("nan")
    if fail == "moved":
        frames[2]["observations"][-1, 0] += 0.01
    if fail == "swap tag":
        frames[1]["mount"] = ROLES[0]
    if fail == "replay":
        frames[2]["time"] = 0.5
    if fail == "lens":
        frames[3]["observations"][:, 0] *= 1.12
    if fail == "glare":
        frames[0]["visible"] = False
    if fail == "transparent":
        frames[2]["surface"] = "clear"
    result = assign([frames[i] for i in rng.permutation(4)], known, 1.1, TOLERANCE)
    for key, (serial, q, u, err) in result.items():
        identity, r, t = truth[key]
        if serial != identity:
            raise AssertionError(key)
        values.append(
            [1000 * np.linalg.norm(u - t), math.degrees(math.acos(np.clip((np.trace(q.T @ r) - 1) / 2, -1, 1)))]
        )
    again = {**result}
    serial, r, t, m = result["overhead"]
    again["overhead"] = (serial, r, t + [0.01, 0, 0], m)
    assert not unchanged(result, again, 0.9, TOLERANCE)
    return values


class Study(unittest.TestCase):
    def test_holdout(self):
        errors, blocked = [], 0
        for seed in range(38001, 38481):
            bad = [None] * 3 + ["glare", "lens", "transparent", "replay", "depth", "moved", "swap tag"]
            fault = bad[seed % len(bad)]
            try:
                errors.extend(trial(seed, fault))
                self.assertIsNone(fault, seed)
            except Trouble:
                self.assertIsNotNone(fault, seed)
                blocked += 1
        self.assertEqual(len(errors), 576)
        score = np.percentile(errors, [50, 95, 100], axis=0)
        self.assertLess(score[-1, 0], TOLERANCE * 1000)
        self.assertLess(score[-1, 1], 0.2)
        print(
            json.dumps(
                dict(
                    cases=480,
                    blocked=blocked,
                    calibrated=len(errors) // 4,
                    views=len(errors),
                    mm_degrees_p50_p95_max=score.tolist(),
                )
            )
        )

    def test_coverage(self):
        times = []
        for i in range(480):
            a = {k: (0, 0.1 * n, 0.3, 0.02) for n, k in enumerate(PARTS)}
            b = {k: (0.4, *v[1:]) for k, v in a.items()}
            x = np.random.default_rng(1100 + i).uniform(0.08, 0.32)
            y = ((i // 4) % 6) * 0.1
            obstacles = [([x, y - 0.02, 0.28], [x + 0.01, y + 0.02, 0.32])] if i % 4 == 0 else []
            if i % 4 == 1:
                b["payload"], b["other hand"] = b["other hand"], b["payload"]
            before = time.perf_counter()
            try:
                swept(
                    [a, b],
                    obstacles,
                    PARTS,
                    [("payload", "other hand")],
                    covered=i % 4 != 2,
                    margin=0.005,
                    curve_error=0.002,
                )
                self.assertEqual(i % 4, 3)
            except Trouble:
                self.assertNotEqual(i % 4, 3)
            times.append((time.perf_counter() - before) * 1000)
        print(json.dumps(dict(sweeps=480, blocked=360, clear=120, planning_ms_p95=float(np.percentile(times, 95)))))

    def test_flat_fallback(self):
        for fixed, empty in [(True, True), (False, True), (True, False)]:

            def locate():
                return planar(
                    [0, 0, -1],
                    [0.1, 0.2, 1],
                    0.3,
                    [[0, 0.3], [0, 0.4]],
                    fixed=fixed,
                    known_empty=empty,
                    uncertainty=0.001,
                    tolerance=TOLERANCE,
                )

            if fixed and empty:
                self.assertAlmostEqual(locate()[2], 0.3)
            else:
                self.assertRaises(Trouble, locate)


class Overhead(unittest.TestCase):
    def test_rgb_registration_against_independent_marker_and_stock(self):
        try:
            import cv2
        except ImportError:
            self.skipTest("OpenCV for pixel correspondences")
        from station.metrology import locate_camera

        # Known top face on a fixture. No depth input or access to its pose.
        marks = np.float64(
            [[x, y, 0] for x in (-0.25, 0.25) for y in (-0.42, -0.13, 0.13, 0.42)] + [[0.01, -0.45, 0], [0.01, 0.45, 0]]
        )
        errors = []
        for seed in range(12001, 12193):
            rng = np.random.default_rng(seed)
            lens = np.float64([[rng.uniform(530, 590), 0, 318], [0, rng.uniform(510, 630), 245], [0, 0, 1]])
            rotation = np.float64([np.pi + rng.uniform(-0.21, 0.21), rng.uniform(-0.1, 0.1), rng.uniform(-0.1, 0.1)])
            position = np.float64([*rng.uniform(-0.04, 0.04, 2), rng.uniform(1.45, 1.9)])
            stock = rng.uniform(-0.17, 0.17, 3)
            stock[2] = 0.04
            uv = cv2.projectPoints(np.vstack([marks, stock]), rotation, position, lens, None)[0][:, 0]
            uv += rng.normal(0, 0.075, uv.shape)
            at, error = locate_camera(uv[:-1], marks, lens, 0.008)
            errors.append(float(np.linalg.norm(at(uv[-1], 0.04) - stock) * 1000))
            uv[-2, 1] += 10
            with self.assertRaises(Trouble):
                locate_camera(uv[:-1], marks, lens, 0.008)
        print(
            json.dumps(
                dict(valid=len(errors), blocked=len(errors), stock_mm=np.percentile(errors, [50, 95, 100]).tolist())
            )
        )
        self.assertLess(max(errors), 4)
