"""No hardware, credentials or external network required."""

import time
from unittest.mock import MagicMock, patch

from station import production as engine, dream_control as dc
from . import test_execution


class Rented(test_execution.Controlled):
    def prepare_cloud(self):
        self.prepare()
        self.guard, self.client = MagicMock(), MagicMock()
        for name in ("start", "renew", "stop", "protected", "submit", "needs_chunk"):
            getattr(self.guard, name).return_value = True
        self.guard.observe.side_effect = lambda attempt: (
            time.monotonic(),
            [0] * 7,
            {"main": b"\xff\xd8sample\xff\xd9"},
        )
        self.client.get_action.return_value = dict(q_r_chunk=[[0.01] * 7] * 8)
        self.options = dict(
            guard=self.guard,
            key="test-only",
            consent=True,
            checkpoint="example/model-v3",
            prompts={"red": "Sort the red piece.", "blue": "Sort the blue piece."},
            views={"overhead": "main"},
            limits=[(-1, 1)] * 7,
            step=[0.1] * 7,
            hz=20,
            horizon=5,
            max_age=0.6,
            calls=1,
            revision="cell-v2",
            asset="Workcell-A",
            camera="main",
            crop=[0, 0, 1, 1],
            classes=self.engine.profile["classes"],
            tolerance=30,
            margin=30,
        )
        with patch.object(dc, "_open", return_value=self.client) as access:
            for change in [
                dict(consent=False),
                dict(views={"overhead": "wrong"}),
                dict(horizon=11),
                dict(prompts={"red": "test"}),
                dict(calls=0),
            ]:
                with self.assertRaises(ValueError):
                    dc.DreamRun(self.runner, **(self.options | change))
            access.assert_not_called()
            self.cloud = dc.DreamRun(self.runner, **self.options)
            access.assert_called_once_with("test-only", "example/model-v3", 20, 5, 0.6)
        self.addCleanup(self.cloud.close)
        self.engine = self.cloud.engine
        self.cloud.tick()
        self.policy["key"] = self.engine.key
        engine.receive(self.s, {"id": "local"}, {"execution": self.policy})
        self.assertFalse(self.client.set_observation.called)
        self.token = self.do("production.start", tab="main", confirm=True)["token"]
        self.pulse()
        self.pulse()
        self.cloud.tick()

    def test_inference_and_budget(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=1)
        self.assertFalse(self.guard.submit.called)
        self.cloud.tick()
        self.client.reset_episode.assert_called_once_with()
        images, state = self.client.set_observation.call_args.args
        self.assertEqual(set(images), {"video.overhead"})
        self.assertEqual(
            state,
            {
                "prompt": "Sort the red piece.",
                "state.right_arm": [0] * 6,
                "state.right_gripper": [0],
            },
        )
        self.guard.submit.assert_called_once()
        attempt, seq, stamp, hz, rows = self.guard.submit.call_args.args
        self.assertEqual((attempt, seq, hz, len(rows)), (self.engine.active, 0, 20, 5))
        self.cloud.tick()
        self.assertTrue(self.engine.held)
        self.client.get_action.assert_called_once_with()
        self.guard.stop.assert_called_once_with(attempt)

    def test_expired(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=1)
        self.cloud.stamp -= 1
        self.cloud.tick()
        self.assertTrue(self.engine.held)
        self.guard.submit.assert_not_called()

    def test_revoke_inflight(self):
        self.prepare_cloud()
        engine.cancel(self.s, "no longer allowed")
        self.cloud.tick()
        self.guard.submit.assert_not_called()
        self.assertTrue(self.engine.held)

    def test_bad_output(self):
        for bad in [
            None,
            dict(q_r_chunk=[[float("nan")] * 7]),
            dict(q_l_chunk=[], q_r_chunk=[[0] * 7]),
            dict(q_r_chunk=[[0] * 6]),
            dict(q_r_chunk=[[0.5] * 7]),
            dict(q_r_chunk=[[0] * 7], per_key={"lift": []}),
        ]:
            with self.assertRaises(ValueError):
                dc._rows(bad, [0] * 7, [(-1, 1)] * 7, [0.1] * 7, 1)

    def test_completed(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=1)
        self.cloud.tick()
        attempt = self.engine.active
        self.guard.needs_chunk.return_value = False
        self.publish("running", attempt)
        self.cloud.tick()
        self.publish("completed", attempt)
        self.cloud.tick()
        self.pulse()
        self.assertEqual(self.engine.count, 1)
        self.assertFalse(self.engine.held)
        self.assertNotIn("answer", engine.report(self.s))

    def test_cloud_failure_holds(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=1)
        self.guard.submit.return_value = False
        self.cloud.tick()
        self.assertTrue(self.engine.held)
        self.cloud.tick()
        self.guard.submit.assert_called_once()
        self.guard.stop.assert_called_once()
