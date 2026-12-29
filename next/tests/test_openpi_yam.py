"""Offline provider-contract tests. No weights, customer inputs or hardware."""
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from station import intelligence
from station.openpi_yam import LAYOUT, VIEWS, LocalPolicy, OpenPiYamRun

try:
    import cv2
    import numpy as np
except ImportError:
    cv2 = np = None

VERSION = "e" * 64


class Layout(unittest.TestCase):
    def test_wrong_setup_and_wrong_manifest_do_not_call_the_loader(self):
        acquire = MagicMock()
        for driver, arms, version, views in (
            ("i2rt", 1, VERSION, VIEWS), ("vendor", 2, VERSION, VIEWS),
            ("i2rt", 2, "base", VIEWS), ("i2rt", 2, VERSION, {"cam_high"}),
        ):
            runner = SimpleNamespace(profile=dict(driver=driver, armCount=arms))
            with self.assertRaises(ValueError):
                OpenPiYamRun(runner, version=version, acquire=acquire, views=dict.fromkeys(views))
        acquire.assert_not_called()

    def test_lease_must_match_manifest_rate_and_absolute_joint_layout(self):
        for changes in (dict(layout="delta"), dict(hz=50), dict(version="base")):
            lease = MagicMock(**(dict(layout=LAYOUT, hz=20, version=VERSION) | changes))
            with self.assertRaises(ValueError):
                LocalPolicy(lease, VERSION, 20, 5)
            lease.close.assert_called_once()
            lease.infer.assert_not_called()

    @unittest.skipUnless(cv2, "Controller environment with NumPy and OpenCV required")
    def test_yam_inputs_and_14_channel_responses_keep_the_same_handedness(self):
        def frame(n):
            ok, jpg = cv2.imencode(".jpg", np.full((8, 12, 3), (0, 0, n), dtype=np.uint8))
            self.assertTrue(ok)
            return jpg.tobytes()

        lease = MagicMock(layout=LAYOUT, hz=20, version=VERSION)
        model = LocalPolicy(lease, VERSION, 20, 5)
        state = tuple(i / 100 for i in range(14))
        frames = dict(cam_high=frame(50), cam_left_wrist=frame(100), cam_right_wrist=frame(200))
        sample = intelligence.Observation(time.monotonic(), state, frames, "Sweep the table", True)
        actions = np.repeat(np.array([state], dtype=np.float32), 50, axis=0)
        lease.infer.return_value = {"actions": actions}
        prediction = model.predict(sample)
        request = lease.infer.call_args.args[0]
        self.assertEqual(set(request), {"state", "images", "prompt"})
        self.assertEqual(set(request["images"]), VIEWS)
        self.assertEqual(request["prompt"], sample.instruction)
        for key, expected in zip(frames, (50, 100, 200)):
            rgb = request["images"][key]
            self.assertEqual(rgb.shape, (3, 8, 12))
            self.assertEqual(rgb.dtype, np.uint8)
            self.assertAlmostEqual(int(rgb[0, 0, 0]), expected, delta=3)
        np.testing.assert_allclose(request["state"], state)
        rows = intelligence.bounded(prediction.rows, state, [(-1, 1)] * 14, [0.1] * 14, 5)
        self.assertEqual(len(rows), 5)
        np.testing.assert_allclose(rows[0], state)
        self.assertIsNone(prediction.micro_usd)
        for bad in (actions[:, :7], actions[:4], actions.astype(int), None, np.full((6, 14), np.nan)):
            lease.infer.return_value = {"actions": bad}
            with self.assertRaises(ValueError):
                model.predict(sample)
        model.close()
        model.close()
        lease.close.assert_called_once()
        with self.assertRaises(ValueError):
            model.predict(sample)
