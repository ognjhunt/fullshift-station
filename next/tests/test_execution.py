"""Exercise both sides of the controller protocol with instrumented equipment."""

from unittest.mock import patch
from types import SimpleNamespace
import time
from . import field_fixtures, test_workcell as fixtures
from station import production as engine, hardware
from station.files import Trouble, read_json, write_json


class Controlled(fixtures.Installation):
    def setUp(self):
        super().setUp()
        self.calls = []
        self.sample = None
        self.seq = 100
        self.s = self.station

    def publish(self, phase="ready", attempt=None):
        self.seq += 1
        self.tick(
            SimpleNamespace(receive=lambda: fixtures.packet(timestamp=self.seq)),
            phase=phase,
            attempt=attempt,
        )
        if getattr(self,"sample",None):
            field_fixtures.refresh(self.runner,self.sample,phase,attempt)

    def prepare(self, single=False):
        if single:
            with self.s.edit() as facts:
                facts["job"] = {"title": "Stack cubes", "finished": "One tower"}
        roles = self.p["views"]
        self.cameras(*roles)
        self.s.live.update(dict.fromkeys(roles, "on"))
        pos = hardware.positions(self.s)
        pos["checked"].update(dict.fromkeys(roles, True))
        write_json(self.home / "alignment.json", dict(key=pos["key"], features={r: {} for r in roles}))
        if not single:
            self.publish("running", "trial")
            self.publish("completed", "trial")
            self.check()
            self.do(
                "hardware.reviewTrial",
                passed=True,
                id=self.p["id"],
                by="Lab",
                attempt="trial",
                session=self.runner.connection,
            )
        self.publish()
        self.check()
        self.permitted = True

        def capture(*args):
            self.calls.append(args)
            return True

        self.publish()
        hardware.report(self.s)
        if not getattr(self,"sample",None):
            self.sample = field_fixtures.commission(self.runner)
        self.engine = engine.Executor(
            self.runner,
            asset="Workcell-A",
            revision="v2",
            camera=roles[0],
            crop=[0, 0, 1, 1],
            classes={"idle": [0, 0, 0], "red": [240, 10, 2], "blue": [2, 10, 240]},
            margin=30,
            tolerance=30,
            protected=lambda: self.permitted,
            start=capture,
            renew=capture,
            stop=capture,
        )
        self.engine.tick()
        if single:
            self.assertIsNone(engine.report(self.s))
            self.assertFalse((self.home / "site-trial.json").exists())
            grant = dict(link="local", hardware=self.p["id"], setup=2, asset="Workcell-A",
                         recipe=engine.recipe(self.engine.profile))
            self.s.memory["one_test"] = grant
            with patch.object(engine.fullshift, "link", return_value={"id": "local"}):
                self.assertEqual(engine.report(self.s)["state"], "ready")
                self.assertEqual(engine.fullshift.step(self.s), "watch")
                self.assertFalse(self.calls)
                grant["asset"] = "Other"
                self.assertIsNone(engine.report(self.s))
                grant["asset"] = "Workcell-A"
                grant["recipe"] = "0" * 64
                self.assertIsNone(engine.report(self.s))
                grant["recipe"] = engine.recipe(self.engine.profile)
        else:
            self.assertEqual(engine.report(self.s)["state"], "ready")
        self.s.memory["watch"] = dict(tab="main", last=time.time())
        now = int(time.time() * 1000)
        self.s.memory["shift_end"] = (now + 120000) / 1000
        self.policy = dict(
            start=now - 1,
            end=now + 120000,
            key=self.engine.key,
            hardware=self.p["id"],
            asset="Workcell-A",
            setup=2,
        )
        engine.receive(self.s, {"id": "local"}, {"execution": self.policy})
        for obj, method, result in [
            (engine.fullshift, "link", {"id": "local"}),
            (engine.fullshift, "setup", {"sent": {"ready": True, "number": 2}}),
            (engine.runs, "watched", {"tab": "main"}),
        ]:
            fix = patch.object(obj, method, return_value=result)
            fix.start()
            self.addCleanup(fix.stop)

    def start(self):
        self.prepare()
        self.token = self.do("production.start", tab="main", confirm=True)["token"]

    def pulse(self, color=(240, 10, 2)):
        self.do(
            "production.pulse", tab="main", token=self.token, ready=True, pixels=list(color) * 256
        )
        # The simulated inspector, like a real reader, takes another sample
        # after the UI has processed the request and before a possible start.
        if not self.engine.active:
            field_fixtures.refresh(self.runner, self.sample)

    def test_one_test_without_staged_examples(self):
        self.prepare(single=True)
        self.assertFalse(self.calls)
        self.token = self.do("production.start", tab="main", confirm=True)["token"]
        self.pulse()
        self.assertFalse((self.home / "site-trial.json").exists())

    def test_cycle(self):
        self.start()
        self.pulse((100, 110, 104))
        self.pulse()
        self.assertFalse(self.calls)
        self.pulse()
        self.engine.tick()
        self.assertEqual(self.calls[0][0], "red")
        nonce = self.engine.active
        self.publish("running", nonce)
        self.engine.tick()
        self.publish("completed", nonce)
        self.engine.tick()
        self.assertEqual(self.engine.count, 1)
        self.pulse()
        self.assertFalse(read_json(self.home / engine.COMMAND))
        self.assertEqual(len(self.calls), 2)
        self.assertNotIn("answer", engine.report(self.s))

    def test_stop_and_loss_of_permission(self):
        self.start()
        self.pulse()
        self.pulse()
        self.engine.tick()
        nonce = self.engine.active
        engine.receive(self.s, {"id": "local"}, {})
        engine.guard(self.s)
        self.engine.tick()
        self.assertTrue(self.engine.held)
        self.assertEqual(self.calls[-1], (nonce,))
        with self.assertRaises(Trouble):
            self.pulse()

    def test_interlock_loss(self):
        self.start()
        self.pulse()
        self.pulse()
        self.permitted = False
        self.engine.tick()
        self.assertFalse(self.calls)
        self.assertTrue(self.engine.held)

    def test_no_stale_or_unwatched(self):
        self.start()
        self.s.memory["watch"]["hidden"] = ["main"]
        with self.assertRaises(Trouble):
            self.pulse()
        self.assertFalse(self.calls)
        self.assertNotIn("production", self.s.memory)
        self.s.memory["execution"]["at"] -= 15
        self.assertFalse(engine.state(self.s)["allowed"])

    def test_reassignment_after_a_pulse_blocks_dispatch(self):
        self.start()
        self.pulse()
        self.pulse()
        with self.s.edit() as facts:
            facts["equipment"]["views"] = ["side"]
        self.engine.tick()
        self.assertTrue(self.engine.held)
        self.assertEqual(self.engine.field.issue, "identity")
        self.assertFalse(self.calls)

    def test_missing_drive_power_latches_and_withdraws_the_permit(self):
        self.start()
        self.pulse()
        self.pulse()
        self.engine.tick()
        attempt = self.engine.active
        self.sample["drives"][0]["powered"] = None
        self.publish("running",attempt)
        self.engine.tick()
        self.assertTrue(self.engine.held)
        self.assertEqual(self.calls[-1],(attempt,))
        self.sample["drives"][0]["powered"] = True
        self.publish()
        self.engine.tick()
        self.assertTrue((self.home/"cycle.pending").exists())
        self.assertEqual(engine.stopped(self.s)["inspection"],"power")
        self.assertEqual(len(self.calls),2)
