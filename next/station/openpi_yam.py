"""Local pi05_yam policy interface for a qualified pair of I2RT YAM arms.

The trusted controller owns the loaded policy, including its normalization
statistics, current weights and exact camera preprocessing. No remote addresses,
credentials, weights or commands are accepted from a page or from Office.
Reference layout: RoboColosseum/robocolosseum-finetune-yam, configs/openpi/yam.py.
"""

import re

from . import intelligence
from .workcell import vector

VIEWS = frozenset(("cam_high", "cam_left_wrist", "cam_right_wrist"))
LAYOUT = "pi05_yam.absolute-joints.v1"


class LocalPolicy:
    """One active attempt. The integration releases the compute lease on close."""

    def __init__(self, lease, version, hz, horizon):
        self.lease = lease
        self.horizon = horizon
        try:
            if (
                lease.version != version
                or lease.layout != LAYOUT
                or lease.hz != hz
                or not callable(lease.infer)
                or not callable(lease.close)
            ):
                raise ValueError("Check the loaded YAM model, action space and sample rate.")
        except Exception:
            self.close()
            raise

    def predict(self, sample):
        # Inference dependencies belong only to the provisioned controller.
        import cv2
        import numpy as np

        if self.lease is None or set(sample.images) != VIEWS or not vector(sample.state, 14):
            raise ValueError("Expected synchronized left and right YAM state and all three images.")
        views = {}
        for key, data in sample.images.items():
            image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
            if image is None:
                raise ValueError("Unreadable YAM observation.")
            # openpi AlohaInputs expects uint8 RGB in channels-first order.
            views[key] = np.ascontiguousarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB).transpose(2, 0, 1))
        result = self.lease.infer(dict(images=views, state=np.array(sample.state, dtype=np.float32),
                                       prompt=sample.instruction))
        actions = result.get("actions") if isinstance(result, dict) else None
        if (
            not isinstance(actions, np.ndarray)
            or actions.dtype.kind != "f"
            or actions.ndim != 2
            or actions.shape[1] != 14
            or not self.horizon <= actions.shape[0] <= 256
            or not np.isfinite(actions).all()
        ):
            raise ValueError("Expected a finite 14-channel YAM action sequence.")
        # The common worker still enforces freshness, bounds, approval and
        # a single atomic guarded submission. No action is executed here.
        return intelligence.Prediction(actions.tolist())

    def close(self):
        lease, self.lease = self.lease, None
        if lease is not None:
            lease.close()


class OpenPiYamRun(intelligence.PolicyRun):
    """Bind a pre-provisioned local openpi policy to the normal approval process.

    version is the exact deployment manifest digest (weights, statistics, config,
    SDK revision, physical units and view preprocessing), verified by the trusted
    integration. The loader may never choose a default or fall back to base weights.
    """

    def __init__(self, runner, *, version, acquire, describe_only=False, **options):
        if (
            runner.profile.get("armCount") != 2 or runner.profile.get("driver") != "i2rt"
            or not isinstance(version, str) or not re.fullmatch("[a-f0-9]{64}", version)
            or (not describe_only and not callable(acquire))
            or set(options.get("views") or {}) != VIEWS
        ):
            raise ValueError("Use a qualified pair of I2RT arms, three views and the pinned YAM manifest.")
        model = intelligence.Model("Fullshift", "pi05_yam", version, LAYOUT, ("i2rt",), ("i2rt",))

        def connect():
            return LocalPolicy(acquire(version), version, options["hz"], options["horizon"])

        super().__init__(runner, model=model, connect=connect, describe_only=describe_only, **options)

    @classmethod
    def describe(cls, runner, **options):
        return cls(runner, acquire=None, consent=False, describe_only=True, **options).engine.profile
