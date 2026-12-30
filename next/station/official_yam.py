"""Optional I2RT endpoint solver for offline planning comparison only.

No device handles, control services or Station setup registration. Use the
manufacturer's linear 4310 model, keep both arm frames and all path validation.
"""

from .yam import Reach, YAM, Unreachable


class OfficialReach(Reach):
    def __init__(self, gap):
        if gap.arm is not YAM or gap.gripper != "linear_4310":
            raise ValueError("This comparison requires the YAM linear 4310 model.")
        from i2rt.robots.kinematics import Kinematics
        from i2rt.robots.utils import ArmType, GripperType, combine_arm_and_gripper_xml

        super().__init__(gap)
        self.gap = gap
        self.solver = Kinematics(combine_arm_and_gripper_xml(ArmType.YAM, GripperType.LINEAR_4310), "grasp_site")
        self.bases = [self.frame(YAM.start, name) for name in ("left_base", "right_base")]

    def _solve(self, pose, arm, place, axes, rounds=120):
        np = self.np
        if arm not in (0, 1) or self.one and arm == 1:
            return None
        p, r = self.bases[arm]
        target = np.eye(4)
        target[:3, :3] = r.T @ axes
        target[:3, 3] = r.T @ (np.asarray(place) - p)
        share = pose[self.row.grippers[arm]]
        if not (
            np.isfinite(target).all()
            and np.allclose(axes.T @ axes, np.eye(3), atol=1e-6)
            and np.linalg.det(axes) > 0
            and 0 <= share <= 1
        ):
            return None
        grip = [lo + share * (hi - lo) for _, lo, hi in self.fingers[arm]]
        seed = np.array([*pose[self.row.turns[arm]], *grip])
        if not np.isfinite(seed).all():
            return None
        ok, q = self.solver.ik(
            target, "grasp_site", init_q=seed, pos_threshold=0.0008, ori_threshold=0.01, max_iters=rounds
        )
        if not ok or q.shape != (8,) or not np.isfinite(q).all() or not np.allclose(q[6:], grip, atol=1e-9):
            return None
        if not all(lo <= x <= hi for x, (lo, hi) in zip(q[:6], self.range[arm])):
            return None
        full = list(pose)
        full[self.row.turns[arm]] = q[:6]
        self._place(full)
        site = self.sites[arm]
        xyz = self.data.site_xpos[site]
        actual = self.data.site_xmat[site].reshape(3, 3)
        angle = np.arccos(np.clip((np.trace(actual.T @ axes) - 1) / 2, -1, 1))
        if np.linalg.norm(xyz - place) > 0.0008 or angle > 0.01:
            return None
        return q[:6].copy()

    def path(self, pose, goals, **options):
        if self.gap(pose) is not True:
            raise Unreachable("Check the start configuration.")
        rows, straight = super().path(pose, goals, **options)
        # Discrete screening only. Continuous clearance still belongs to the
        # reviewed workcell, with separate payload and cable coverage.
        if any(self.gap(row) is not True for row in rows):
            raise Unreachable("A candidate is too close to another part of this cell.")
        return rows, straight
