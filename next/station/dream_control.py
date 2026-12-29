"""Optional rented policy for a commissioned single-arm controller.

The controller provides observations and an independently guarded, expiring
motion buffer. Only the tick thread can submit a buffer. Inference workers
never have a reference to the driver. No job-page text goes to the provider.
"""

import base64
import re
from . import intelligence

SDK = "1.1.33"


def _open(key, checkpoint, hz, horizon, age):
    import dream

    if dream.__version__ != SDK:
        raise ValueError("Check the approved Dream client version.")
    client = dream.DreamClient(api_key=key)
    try:
        client.policy(
            dict(
                checkpoint=checkpoint,
                strict=True,
                _record=False,
                action_hz=hz,
                execution_horizon=horizon,
                timeout_ms=int(age * 1000),
            )
        )
        return client
    except Exception:
        client.close()
        raise


class DreamProvider:
    """Translate the approved observation and action formats. No driver or verdict interface."""

    def __init__(self, client):
        self.client = client

    def predict(self, sample):
        if sample.first:
            self.client.reset_episode()
        self.client.set_observation(
            {"video." + name: base64.b64encode(img).decode("ascii") for name, img in sample.images.items()},
            {
                "state.right_arm": list(sample.state[:6]),
                "state.right_gripper": [sample.state[6]],
                "prompt": sample.instruction,
            },
            timestamp=sample.captured,
        )
        return intelligence.Prediction(_actions(self.client.get_action()))

    def close(self):
        self.client.close()


def _actions(result):
    if not isinstance(result, dict) or result.get("q_l_chunk") is not None:
        raise ValueError("Wrong policy output.")
    extra = result.get("per_key") or {}
    if not isinstance(extra, dict) or set(extra) - {"action.right_arm", "action.right_gripper"}:
        raise ValueError("Unexpected actuator.")
    return result.get("q_r_chunk")


def _rows(result, initial, limits, step, horizon):
    return intelligence.bounded(_actions(result), initial, limits, step, horizon)


class DreamRun(intelligence.PolicyRun):
    """The managed adapter for one six-axis right arm and gripper."""

    def __init__(self, runner, *, key, checkpoint, model_version=None, describe_only=False, **options):
        if (
            (not describe_only and (not isinstance(key, str) or not key.strip()))
            or not isinstance(checkpoint, str)
            or not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_.:/-]{0,159}", checkpoint)
        ):
            raise ValueError("Check the approved Dream checkpoint and credentials.")
        model = intelligence.Model(
            "Dream Labs", checkpoint, model_version or checkpoint, SDK, ("ur5e", "ur10e", "xarm6", "i2rt")
        )

        def connect():
            return DreamProvider(_open(key, checkpoint, options["hz"], options["horizon"], options["max_age"]))

        super().__init__(runner, model=model, connect=connect, describe_only=describe_only, **options)

    @classmethod
    def describe(cls, runner, **options):
        """Calculate the exact configuration for approval without opening a client or issuing a command."""
        return cls(runner, key=None, consent=False, describe_only=True, **options).engine.profile
