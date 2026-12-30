"""Versioned motion interfaces. A shape match cannot approve a job."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    family: tuple
    joints: tuple
    tools: tuple
    views: tuple
    observation: str
    action: str
    hz: int
    horizon: int

    def check(self, hands):
        count = 1 if hands.reach.one else 2
        if self.joints != (hands.pair.row.joints,) * count or not set(self.views) <= set(hands.eyes.views):
            return "A robot model needs two arms of six joints, a camera above and one on each hand."
        arm = getattr(hands.reach, "arm", None)
        tool = getattr(hands.pair.apart, "gripper", None)
        if getattr(arm, "name", None) not in self.family or tool not in self.tools:
            return "This model is not qualified for the connected arm or gripper."

    def timing(self, client):
        return client.hz == self.hz and client.horizon == self.horizon


def yam(hz, horizon):
    return Policy(
        ("I2RT YAM", "I2RT YAM Box"),
        (6, 6),
        ("linear_4310",),
        ("above", "wrist", "wrist2"),
        "RGB + joint radians and normalized grippers",
        "absolute joint radians and gripper fractions",
        hz,
        horizon,
    )


# These are the capabilities of the current provider codecs. Additional
# codecs can describe another layout without broadening these three.
CONTRACTS = {"act": yam(30, 5), "openpi": yam(30, 30), "dream": yam(20, 40)}
