"""No hardware, credentials or external network required."""

import time
from unittest.mock import MagicMock, patch

from station import (
    deployments,
    equipment,
    jobs,
    ledger,
    production as engine,
    qualification,
    timing,
    dream_control as dc,
)
from station.files import Trouble, read_json, write_json
from . import test_execution
from .bench import Fullshift, JPEG


class Rented(test_execution.Controlled):
    def prepare_policy(self):
        self.prepare()
        self.s.memory.pop("shift_end")
        self.s.memory.pop("execution")
        jobs.save(self.s, {"words": "Sort the red piece"})
        write_json(self.home / qualification.VIEWS, {"features": {k: {"a": 123} for k in self.p["views"]}})
        self.measured = dict(parts={"tool": "Grip-A"}, settings={"mode": "position"}, limits={"speed": 5})
        self.scope = ledger.scope(self.s.facts)
        self.approvals = dict(
            physical="bench-A",
            commercial="license-B",
            sharing="agreement-C",
            by="Offline fixture",
            until=int(time.time()) + 300,
        )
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
            estimate_micro_usd=1300,
            read_setup=lambda: self.measured,
            asset="Workcell-A",
            camera="main",
            crop=[0, 0, 1, 1],
            classes=self.engine.profile["classes"],
            tolerance=30,
            margin=30,
        )

    def profile(self, **changes):
        options = {k: v for k, v in self.options.items() if k not in ("key", "consent")}
        from .field_fixtures import describe
        profile,self.sample = describe(self.runner,dc.DreamRun,options | changes)
        return profile

    def select(self, key, op="select", generation=None):
        if generation is None:
            generation = deployments.summary(self.s)["generation"]
        return self.do("records.select", scope=self.scope, key=key, op=op, generation=generation, by="Offline")

    def prepare_cloud(self):
        self.prepare_policy()
        with patch.object(dc, "_open", return_value=self.client) as access:
            self.select(deployments.register(self.s, self.profile(), **self.approvals))
            self.s.memory["shift_end"] = self.policy["end"] / 1000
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
            access.assert_not_called()
        opener = patch.object(dc, "_open", return_value=self.client)
        self.access = opener.start()
        self.addCleanup(opener.stop)
        self.addCleanup(self.cloud.close)
        self.engine = self.cloud.engine
        # Refresh the simulated controller after fixture setup just as the live runner would.
        self.publish()
        self.cloud.tick()
        self.policy["key"] = self.engine.key
        engine.receive(self.s, {"id": "local"}, {"execution": self.policy})
        self.access.assert_not_called()
        self.assertFalse(self.client.set_observation.called)
        self.token = self.do("production.start", tab="main", confirm=True)["token"]
        self.pulse()
        self.pulse()
        self.publish()  # The live runner samples both drives again before dispatch.
        self.cloud.tick()

    def test_consent_cannot_replace_the_three_approvals(self):
        self.prepare_policy()
        with patch.object(dc, "_open") as access:
            profile = self.profile()
            self.guard.start.assert_not_called()
            for changes in ({"sharing": ""}, {"physical": ""}, {"commercial": ""}, {"until": int(time.time())}):
                with self.assertRaises(Trouble):
                    deployments.register(self.s, profile, **(self.approvals | changes))
            with self.assertRaises(ValueError):
                dc.DreamRun(self.runner, **self.options)
            with self.assertRaises(ValueError):
                dc.DreamRun(self.runner, **(self.options | dict(read_setup=None)))
            key = deployments.register(self.s, profile, **self.approvals)
            with self.assertRaises(Trouble):
                self.do(
                    "records.select",
                    scope=self.scope,
                    key=key,
                    generation=0,
                    op="select",
                    by="Lab",
                    commercial=True,
                )
            with self.assertRaises(ValueError):
                dc.DreamRun(self.runner, **self.options)
            self.select(key)
            for changes in (
                dict(model_version="other"),
                dict(asset="different"),
                dict(step=[0.2] * 7),
                dict(views={"other": "main"}),
                dict(prompts={"red": "Elsewhere", "blue": "Sort"}),
            ):
                with self.assertRaises(ValueError):
                    dc.DreamRun(self.runner, **(self.options | changes))
            self.measured["limits"]["speed"] = 6
            with self.assertRaises(ValueError):
                dc.DreamRun(self.runner, **self.options)
            access.assert_not_called()

    def test_supervised_rollback_invalidates_prior_permit_and_controller(self):
        self.prepare_policy()
        first, second, different = [
            deployments.register(self.s, self.profile(**change), **self.approvals)
            for change in ({}, {"model_version": "v4"}, {"asset": "another-arm"})
        ]
        self.profile()  # restore the approved installation for the first controller
        self.select(first)
        with patch.object(dc, "_open", return_value=self.client):
            old = dc.DreamRun(self.runner, **self.options)
        self.addCleanup(old.close)
        with self.assertRaises(Trouble):
            self.select(second, generation=0)
        with self.assertRaises(Trouble):
            self.select(different)
        self.s.memory["shift_end"] = time.time() + 30
        with self.assertRaises(Trouble):
            self.select(second)
        self.s.memory.pop("shift_end")
        self.s.memory["execution"] = self.policy
        self.select(second)
        self.assertNotIn("execution", self.s.memory)
        self.assertEqual(deployments.summary(self.s)["previous"], first)
        self.select(first, "rollback")
        self.assertEqual(deployments.selected(self.home), (first, 3))
        old.tick()
        self.assertTrue(old.closed)
        self.guard.start.assert_not_called()
        self.client.get_action.assert_not_called()
        record = self.do("records.read")["deployments"]
        self.assertEqual(record["history"][-1]["action"], "rollback")
        for private in ("bench-A", "license-B", "agreement-C", "Offline", "Workcell-A", "test-only"):
            self.assertNotIn(private, str(record))

    def test_approval_lost_on_new_camera_job_or_reference(self):
        self.prepare_policy()
        key = deployments.register(self.s, self.profile(), **self.approvals)
        self.select(key)
        path = self.home / qualification.VIEWS
        original = read_json(path)
        write_json(path, {"features": {"main": {"a": 999}}})
        with self.assertRaises(Trouble):
            deployments.selected(self.home)
        write_json(path, original)
        with self.s.edit() as facts:
            facts["parts"]["camera:main"]["rev"] = 2
        with self.assertRaises(Trouble):
            deployments.selected(self.home)
        replacement = deployments.register(self.s, self.profile(), **self.approvals)
        self.select(replacement)
        with self.s.edit() as facts:
            facts["job"]["rev"] += 1
        self.assertFalse(deployments.summary(self.s)["versions"][replacement]["eligible"])
        with self.assertRaises(Trouble):
            deployments.selected(self.home)

    def test_revoked_while_result_in_flight_keeps_usage_and_rejects_actions(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=2)
        signal = equipment.signal(self.runner, "Workcell-A", self.engine.active)
        self.publish("running", self.engine.active)
        self.assertEqual(read_json(self.runner.path)["timing"]["spans"][-1]["id"], signal)
        deployments.revoke(self.s, self.engine.key, by="Installer")
        self.cloud.tick()
        self.assertTrue(self.cloud.closed)
        self.guard.submit.assert_not_called()
        with ledger.database(self.home) as db:
            meter = ledger.versions(db, self.scope, "inference")
            self.assertEqual(len(meter), 1)
            row = next(iter(meter.values()))
        self.assertEqual(row["signal"], signal)
        self.assertEqual(row["microUsd"], 1300)
        self.assertEqual(row["basis"], "estimated")
        self.assertEqual(row["model"], "example/model-v3")
        self.assertEqual(row["configuration"], self.engine.key)
        for private in ("test-only", "Sort the red piece", "sample", "0.01, 0.01"):
            self.assertNotIn(private, str(row))

    def test_qualified_test_grant_times_work_but_inspection_does_not(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=2)
        self.publish("running", self.engine.active)
        grant = dict(
            link="local",
            hardware=self.p["id"],
            setup=2,
            asset="Workcell-A",
            qualified=True,
            recipe=engine.recipe(self.engine.profile),
        )
        self.s.memory["one_test"] = grant
        self.assertTrue(timing._read(self.s, self.p))
        self.s.memory["inspection"] = grant
        self.assertFalse(timing._read(self.s, self.p))
        self.s.memory.pop("inspection")
        grant["recipe"] = "0" * 64
        self.assertFalse(timing._read(self.s, self.p))

    def test_unreadable_approval_file_blocks_inference_not_operational_history(self):
        self.prepare_policy()
        self.select(deployments.register(self.s, self.profile(), **self.approvals))
        path = self.home / deployments.FILE
        before = read_json(path)
        for invalid in (
            None,
            dict(before, selected=[]),
            dict(before, history=[None]),
            dict(before, versions={before["selected"]: {"binding": None}}),
        ):
            write_json(path, invalid)
            with self.assertRaises(Trouble):
                deployments.selected(self.home)
            with patch.object(dc, "_open") as client, self.assertRaises(Trouble):
                dc.DreamRun(self.runner, **self.options)
            client.assert_not_called()
            self.assertEqual(self.do("records.read")["warnings"]["approvals"], 1)

    def test_reapproval_after_expiry_requires_selection(self):
        self.prepare_policy()
        profile = self.profile()
        key = deployments.register(self.s, profile, **self.approvals)
        self.select(key)
        with patch("station.deployments.time.time", return_value=self.approvals["until"]):
            with self.assertRaises(Trouble):
                deployments.selected(self.home)
            approvals = self.approvals | {"until": self.approvals["until"] + 100}
            self.assertEqual(deployments.register(self.s, profile, **approvals), key)
            with self.assertRaises(Trouble):
                deployments.selected(self.home)

    def test_inference_and_budget(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
        self.assertFalse(self.guard.submit.called)
        self.cloud.tick()
        self.access.assert_called_once_with("test-only", "example/model-v3", 20, 5, 0.6)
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

    def test_releases_provider_on_idle_and_does_not_reset_budget(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
        self.cloud.tick()
        self.guard.needs_chunk.return_value = False
        attempt = self.engine.active
        self.publish("running", attempt)
        self.cloud.tick()
        self.publish("completed", attempt)
        self.cloud.tick()
        self.cloud.disconnecting.result(timeout=2)
        self.client.close.assert_called_once_with()
        self.assertFalse(self.cloud.closed)
        self.assertIsNone(self.engine.active)
        self.cloud.tick()
        self.assertEqual(self.cloud.remaining, 0)
        self.assertIsNone(self.cloud.disconnecting)
        self.access.assert_called_once()
        self.cloud.close()
        self.cloud.worker.shutdown(wait=True)
        self.client.close.assert_called_once_with()

    def test_permission_lost_while_opening_sends_no_sample(self):
        client = MagicMock()
        from station.intelligence import _Session
        session = _Session(lambda: client)
        confirm = MagicMock(side_effect=[True, False])
        self.assertFalse(session.prepare(confirm))
        client.close.assert_called_once()
        client.predict.assert_not_called()
        self.assertIsNone(session.provider)

    def test_expired(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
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

    def test_guarded_attempt_meter_camera_evidence_and_independent_receiver(self):
        """One fake cycle through the real timing, job upload and reporting paths."""
        from station import checkin, fullshift, operations, performance, runs

        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
        self.cloud.tick()
        attempt = self.engine.active
        self.guard.needs_chunk.return_value = False
        receiver = Fullshift(self)
        receiver.setups[2] = {}
        receiver.answer = "not finished"
        there = dict(id="local", key=receiver.token, job=self.s.facts["name"])
        fullshift.link.return_value = there
        fullshift.setup.return_value["sent"]["made_of"] = ["local"]
        with self.s.edit() as facts:
            facts["v2_retention"] = 7
        operations.observe(self.s, there, dict(monitoring=True, until=self.policy["end"]))
        self.do(
            "records.shift",
            scope=self.scope,
            kind="production",
            start=self.policy["start"] - 60000,
            end=self.policy["end"],
        )
        self.s.memory["send_timing"] = "local"
        # A live controller reports all the time. A report of 1.5 seconds ago is not used, and a slow computer gets there.
        self.publish()
        self.cloud.tick()
        run = self.do("run.start", kind="work")["run"]
        self.do(
            "run.photo",
            run=run,
            when="before",
            camera="main",
            data=JPEG + b"before",
            at=timing.iso(int(time.time() * 1000)),
        )
        self.publish("running", attempt)
        self.cloud.tick()
        self.publish("completed", attempt)
        self.cloud.tick()
        self.do(
            "run.photo",
            run=run,
            when="after",
            camera="main",
            data=JPEG + b"after",
            at=timing.iso(int(time.time() * 1000)),
        )
        signal = equipment.signal(self.runner, "Workcell-A", attempt)
        self.do("run.finish", run=run, signal=signal)
        self.assertEqual(self.engine.count, 1)
        self.assertEqual(self.do("records.read")["attempts"][0]["outcome"], "unresolved")
        fullshift._send_job(self.s, there, runs.read(self.s, run))
        data, _ = performance.collect(self.s)
        unit = data["attempts"][0]
        self.assertEqual((unit["outcome"], unit["calls"], unit["meteredMicroUsd"]), ("failed", 1, 1300))
        self.assertEqual(data["usage"][0]["run"], run)
        shift = data["shifts"][0]
        self.assertFalse(shift["mixed"])
        self.assertEqual((shift["failed"], shift["accepted"], shift["calls"]), (1, 0, 1))
        self.assertEqual(shift["configuration"], unit["configuration"])
        self.assertEqual(
            data["configurations"][unit["configuration"]]["intelligence"]["model"], "example/model-v3"
        )
        self.assertEqual(data["totals"]["production"]["shifts"], 0)
        self.assertNotIn("production", receiver.jobs[1])
        self.assertNotIn("test-only", str(data))
        self.assertNotIn("Sort the red piece.", str(data))

        # The receiver can independently revise its conclusion against the same photos.
        # That changes accepted output, never the controller or the call meter.
        receipt = runs.read(self.s, run)
        revised = dict(
            sequence=1,
            number=receipt["sent"]["number"],
            answer="finished",
            because="Reviewed both views of the part.",
            kept=[photo["sha256"] for photo in receipt["photos"]],
        )
        checkin.apply_answers(self.s, there, [revised])
        with patch.object(performance, "time") as clock:
            clock.time.return_value = self.policy["end"] / 1000 + 1
            revised_record = self.do("records.read")
        totals = revised_record["totals"]["production"]
        self.assertEqual((totals["accepted"], totals["failed"], totals["calls"]), (1, 0, 1))
        self.assertEqual(totals["inferenceMicroUsd"], 1300)
        self.assertEqual(revised_record["comparison"][0]["accepted"], 1)
        self.assertEqual(self.engine.count, 1)

    def test_completed(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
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

    def test_cancelled_before_worker_dispatch_sends_no_observation(self):
        from threading import Event

        waiting, release = Event(), Event()
        usage = ledger.usage

        def wait_for_cancel(*args, **kwargs):
            waiting.set()
            if not release.wait(3):
                raise AssertionError("Worker did not receive the fixture cancellation")
            return usage(*args, **kwargs)

        with patch.object(ledger, "usage", side_effect=wait_for_cancel):
            self.prepare_cloud()
            self.assertTrue(waiting.wait(2))
            engine.cancel(self.s, "operator withdrew permission")
            release.set()
            with self.assertRaises(Trouble):
                self.cloud.pending.result(timeout=2)
        self.access.assert_not_called()
        self.client.set_observation.assert_not_called()
        self.client.get_action.assert_not_called()
        self.cloud.tick()
        self.guard.submit.assert_not_called()
        self.assertEqual(self.do("records.read")["unassignedCalls"], 0)
        with ledger.database(self.home) as db:
            self.assertEqual(ledger.latest(db, self.scope, "inference")["status"], "withheld")

    def test_cloud_failure_holds(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        test_execution.field_fixtures.refresh(self.runner,self.sample)
        self.guard.submit.return_value = False
        self.cloud.tick()
        self.assertTrue(self.engine.held)
        self.cloud.tick()
        self.guard.submit.assert_called_once()
        self.guard.stop.assert_called_once()

    def test_target_changed_before_inference_returned(self):
        self.prepare_cloud()
        self.cloud.pending.result(timeout=20)
        self.sample["scene"] = "different placement"
        self.publish("running",self.engine.active)
        self.cloud.tick()
        self.assertTrue(self.engine.held)
        self.guard.submit.assert_not_called()
        self.guard.stop.assert_called_once()
