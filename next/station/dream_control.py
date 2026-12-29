"""Optional rented policy for a commissioned arm or coordinated I2RT pair.

The controller provides observations and an independently guarded, expiring
motion buffer. Only the tick thread can submit a buffer. Inference workers
never have a reference to the driver. No job-page text goes to the provider.
"""

import base64
import re
from . import intelligence, workcell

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

    def __init__(self, client, arms=1):
        if type(arms) is not int or arms not in (1, 2):
            raise ValueError("Wrong arm count.")
        self.client, self.arms = client, arms

    def predict(self, sample):
        if not workcell.vector(sample.state, 7 * self.arms):
            raise ValueError("Observation does not match the approved station.")
        if sample.first:
            self.client.reset_episode()
        state = {"prompt": sample.instruction}
        sides = ("left", "right") if self.arms == 2 else ("right",)
        for i, side in enumerate(sides):
            start = 7 * i
            state["state." + side + "_arm"] = list(sample.state[start:start + 6])
            state["state." + side + "_gripper"] = [sample.state[start + 6]]
        self.client.set_observation(
            {"video." + name: base64.b64encode(img).decode("ascii") for name, img in sample.images.items()},
            state,
            timestamp=sample.captured,
        )
        return intelligence.Prediction(_actions(self.client.get_action(), self.arms))

    def close(self):
        self.client.close()


def _actions(result, arms=1):
    if not isinstance(result, dict) or arms not in (1, 2):
        raise ValueError("Wrong policy output.")
    allowed = {"action.right_arm", "action.right_gripper"}
    if arms == 2:
        allowed.update({"action.left_arm", "action.left_gripper"})
    extra = result.get("per_key") or {}
    if not isinstance(extra, dict) or set(extra) - allowed:
        raise ValueError("Unexpected actuator.")
    left, right = result.get("q_l_chunk"), result.get("q_r_chunk")
    if arms == 1:
        if left is not None:
            raise ValueError("Wrong policy output.")
        return right
    # Both sides are one atomic prediction. Never shorten a mismatched pair or
    # fill a missing joint. The commissioned guard takes left then right.
    chunks = [a.tolist() if hasattr(a, "tolist") else a for a in (left, right)]
    if (
        not all(isinstance(c, (tuple, list)) and 0 < len(c) <= 256 for c in chunks)
        or len(chunks[0]) != len(chunks[1])
        or not all(workcell.vector(row, 7) for c in chunks for row in c)
    ):
        raise ValueError("The two arms require synchronized complete predictions.")
    return [tuple(a) + tuple(b) for a, b in zip(*chunks)]


def _rows(result, initial, limits, step, horizon):
    return intelligence.bounded(_actions(result), initial, limits, step, horizon)


class DreamRun(intelligence.PolicyRun):
    """One guarded adapter, one policy connection and one meter per commissioned station."""

    def __init__(self, runner, *, key, checkpoint, model_version=None, describe_only=False, **options):
        if (
            (not describe_only and (not isinstance(key, str) or not key.strip()))
            or not isinstance(checkpoint, str)
            or not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_.:/-]{0,159}", checkpoint)
        ):
            raise ValueError("Check the approved Dream checkpoint and credentials.")
        arms = runner.profile.get("armCount", 1)
        model = intelligence.Model(
            "Dream Labs", checkpoint, model_version or checkpoint, SDK, ("ur5e", "ur10e", "xarm6", "i2rt"), ("i2rt",)
        )

        def connect():
            return DreamProvider(_open(key, checkpoint, options["hz"], options["horizon"], options["max_age"]), arms)

        super().__init__(runner, model=model, connect=connect, describe_only=describe_only, **options)

    @classmethod
    def describe(cls, runner, **options):
        """Calculate the exact configuration for approval without opening a client or issuing a command."""
        return cls(runner, key=None, consent=False, describe_only=True, **options).engine.profile
