"""Synthetic job program events, no live port, arm or camera."""
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import patch

from .bench import Bench, api
from .test_workcell import JOB, PLAN, packet, xarm
from station import fullshift, hardware, runs, timing, workcell
from station.files import Trouble, read_json, write_json


class JobTiming(Bench):
    def setUp(self):
        super().setUp()
        self.home = self.station.home
        with self.station.edit() as facts:
            facts["name"] = JOB
        self.kit = dict(id="HW-991122334455", driver="vendor", views=["above", "side"], name="Test")
        self.assign()
        self.program = timing.Program(JOB, self.kit["id"], folder=self.home)

    def assign(self, **changes):
        self.kit.update(changes)
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=JOB):
            hardware.assign(self.station, self.kit)

    def sample(self, phase, attempt="order-17"):
        self.program.tick(phase, attempt, at=time.time(), simulated=False)
        return self.look("timing")

    def test_camera_default_until_a_new_start_and_no_customer_ids_or_replay(self):
        self.assertIsNone(self.look("timing"))
        self.assertIsNone(self.sample("ready"))
        self.assertIsNone(self.sample("completed"))
        start = self.sample("running")
        self.assertEqual(start["spans"], self.sample("running")["spans"])
        self.assertNotIn("order-17", json.dumps(start))
        self.assertNotIn(self.program.connection, json.dumps(start))
        end = self.sample("completed")
        self.assertEqual(end["spans"][0]["start"], start["spans"][0]["start"])
        self.assertFalse(end["spans"][0]["failed"])
        self.assertEqual(end["spans"], self.sample("completed")["spans"])
        self.assertEqual(end["spans"], self.sample("running")["spans"])
        self.sample("running", "order-18")
        stopped = self.sample("failed", "order-18")
        self.assertTrue(stopped["spans"][1]["failed"])
        self.assertEqual(len(stopped["spans"]), 2)
        self.program.disconnect()
        self.assertIsNone(self.look("timing"))

    def test_wrong_end_does_not_finish_another_job_or_overwrite_a_new_connection(self):
        first = self.sample("running")
        self.assertIsNone(self.sample("completed", "else"))
        with self.assertRaises(Trouble):
            timing.finish(self.station, {}, first["spans"][0]["id"])
        old = self.program
        self.program = timing.Program(JOB, self.kit["id"], folder=self.home)
        new = self.sample("running")
        old.disconnect()
        self.assertNotEqual(first["stream"], new["stream"])
        self.assertEqual(new, self.look("timing"))

    def test_start_and_end_match_local_program_times_and_reject_a_late_photo(self):
        self.ready()
        at = time.time()
        with patch.object(time, "time", return_value=at):
            first = self.sample("running")["spans"][0]
        with patch.object(time, "time", return_value=at+1):
            last = self.sample("completed")["spans"][0]
            self.sample("running", "order-18")
            number = self.run_once("work", signal=first["id"], ended="1999-01-01T00:00:00Z")
        saved = runs.read(self.station, number)
        self.assertEqual(saved["started"], timing.iso(first["start"]))
        self.assertEqual(saved["ended"], timing.iso(last["end"]))
        self.assertEqual(saved["timing"], dict(source="robot", id=first["id"]))
        self.assertTrue(saved["unseen"])
        self.assertNotIn("answer", saved)

    def test_invalid_stale_future_reconfigured_and_simulated(self):
        self.sample("running")
        original = read_json(self.program.path)
        for change in [dict(job="different"), dict(id="other"), dict(driver="i2rt"), dict(sim=True),
                       dict(connection="replacement"), dict(timing={"bad": "row"})]:
            write_json(self.program.path, {**original, **change})
            self.assertIsNone(self.look("timing"))
        for change in [dict(seen=1), dict(seen=int((time.time()+5)*1000)),
                       dict(spans=["broken"]), dict(spans=[dict(id="x", start=0)])]:
            write_json(self.program.path, dict(original, timing={**original["timing"], **change}))
            self.assertIsNone(self.look("timing"))
        write_json(self.program.path, original)
        self.assertIsNotNone(self.look("timing"))
        with patch.object(time, "time", return_value=time.time()+timing.TTL+1):
            self.assertIsNone(self.look("timing"))
        with self.assertRaises(ValueError):
            self.program.tick("running", "test", at=time.time(), simulated=True)
        self.assertIsNone(self.look("timing"))
        self.sample("running")
        self.assign(id="HW-889900112233")
        self.assertIsNone(self.look("timing"))
        with self.assertRaises(ValueError):
            self.sample("completed")

    def test_expired_start_is_never_paired_with_a_new_stop(self):
        self.sample("running")
        with patch.object(time, "time", return_value=time.time()+timing.TTL+1):
            self.assertIsNone(self.sample("completed"))
        self.assertIsNone(self.look("timing"))

    def test_every_workcell_driver_records_the_program_not_joint_or_tool_status(self):
        for driver in workcell.SUPPORTED:
            with self.subTest(driver=driver):
                self.assign(driver=driver, workcell=PLAN)
                runner = workcell.Runner(JOB, self.kit["id"], folder=self.home)
                for i, phase in enumerate(("ready", "running", "running", "completed", "running", "failed")):
                    stamp = i + 10
                    # Some Windows clocks repeat within a tick. Model six
                    # distinct recent packets even when the test runs faster.
                    client = (xarm(age=(6-i)/10) if driver == "xarm6" else
                              SimpleNamespace(receive=lambda: packet(timestamp=stamp)))
                    attempt = "match" if i < 4 else "stopped"
                    def read():
                        return dict(PLAN, phase=phase, attempt=attempt, asset="cell", simulated=False,
                                    checked=True, kg=.45, at=time.time(), model=driver.upper()[:-1])
                    runner.tick(read, client=client)
                    sample = self.look("timing")
                    if i == 0:
                        self.assertIsNone(sample)
                    elif i == 1:
                        saved = sample["spans"][0]
                    elif i == 2:
                        self.assertEqual([saved], sample["spans"])
                    elif i == 3:
                        self.assertFalse(sample["spans"][0]["failed"])
                        self.assertEqual(saved["id"], sample["spans"][0]["id"])
                    elif i == 5:
                        self.assertTrue(sample["spans"][1]["failed"])
                        self.assertEqual(2, len(sample["spans"]))
                runner.disconnect()
                self.assertIsNone(self.look("timing"))

    def test_wrong_program_asset_or_simulation_sends_no_signal(self):
        self.assign(driver="anvil", workcell=PLAN)
        runner = workcell.Runner(JOB, self.kit["id"], folder=self.home)
        for change in [dict(simulated=True), dict(program="Other"), dict(fixture="Other")]:
            runner.tick(lambda: {**PLAN, "phase": "running", "asset": "cell", "attempt": "test",
                                 "simulated": False, "kg": .45, "at": time.time(), **change})
            self.assertIsNone(self.look("timing"))
        self.station.memory.update(shift_end=time.time()+60)
        runner.tick(lambda: dict(PLAN, phase="running", asset="unapproved", attempt="test",
                                 simulated=False, kg=.45, at=time.time()))
        self.assertIsNone(self.look("timing"))

    def test_nexarm_reuses_fresh_bench_status_without_pose_or_private_content(self):
        self.assign(driver="nexarm")
        def observe(phase, measured, result=None, **extra):
            data = dict(stamp=measured+.1, arm=dict(connected=True, feedback_age_s=.1),
                        trial=dict(id="run-21", phase=phase, result=result, goal="private description", owner="private key"),
                        feedback=dict(connection="a"*32, measured=measured), **extra)
            hardware.observe_timing(self.station, data)
            return self.look("timing")
        self.assertIsNone(observe("ended", 1))
        start = observe("running", 2)
        self.assertNotIn("private", str(start))
        self.assertNotIn("run-21", str(start))
        self.assertEqual(start, observe("ending", 2))
        closing = observe("ending", 3)["spans"][0]
        self.assertNotIn("end", closing)
        with self.assertRaises(Trouble):
            timing.finish(self.station, {}, closing["id"])
        ended = observe("ended", 4, {"ended": "reported"})["spans"][0]
        self.assertEqual(ended["end"], closing["closing"])
        self.assertFalse(ended["failed"])
        self.assertIsNone(observe("running", 5, station_work=True))
        self.assertIsNone(observe("running", 6, simulated=True))

    def test_reject_nested_simulation_setup_measurements_and_an_unrelated_trial(self):
        self.assign(driver="nexarm")
        for extra in ({"arm": {"connected": True, "sim": True}},
                      {"trial": {"id": "one", "phase": "running", "simulated": True}},
                      {"measuring": True}, {}):
            self.station.memory["private_trial"] = "one" if extra else "other"
            data = {"arm": {"connected": True}, "trial": {"phase": "running", "id": "one"}, **extra}
            timing.bench(self.station, data, "a"*32, 1)
            self.assertIsNone(self.look("timing"))

    def test_disconnect_during_last_photo_keeps_only_a_confirmed_short_lived_receipt(self):
        self.sample("running")
        saved = self.sample("completed")["spans"][0]
        self.program.disconnect()
        self.assertIsNone(self.look("timing"))
        run = {}
        timing.finish(self.station, run, saved["id"])
        self.assertEqual(run["ended"], timing.iso(saved["end"]))
        with patch.object(time, "time", return_value=time.time()+timing.TTL+1):
            with self.assertRaises(Trouble):
                timing.finish(self.station, {}, saved["id"])
        self.station.memory["cycle"] = 1
        with self.assertRaises(Trouble):
            timing.finish(self.station, {}, saved["id"])

    def test_aborted_bench_job_is_not_completed_just_because_wrapup_started(self):
        self.assign(driver="nexarm")
        for index, phase in enumerate(("running", "ending", "ended")):
            timing.bench(self.station, dict(arm=dict(connected=True),
                         trial=dict(id="bench", phase=phase, result=dict(ended="stopped"))), "a"*32, index)
        self.assertTrue(self.look("timing")["spans"][0]["failed"])

    def test_pre_upgrade_reader_needs_an_observed_start_then_its_own_confirmed_finish(self):
        self.assign(driver="i2rt", workcell=PLAN)
        path = self.home / "work-status.json"
        def update(phase, **more):
            row = dict(id=self.kit["id"], job=JOB, driver="i2rt", connected=True, sim=False, fault=False,
                       connection="local", asset="unit", actual=PLAN, at=time.time(), phase=phase)
            write_json(path, {**row, **more})
            return self.look("timing")
        self.assertIsNone(update("completed", completed="old"))
        self.assertIsNotNone(update("running"))
        self.assertIsNone(update("completed"))
        time.sleep(.005)
        start = update("running")["spans"][0]
        ended = update("completed", completed="current")
        self.assertEqual(start["id"], ended["spans"][0]["id"])
        self.assertIn("end", ended["spans"][0])
        self.assertNotIn("current", str(ended))
        self.assertEqual(ended, self.look("timing"))
        self.assertIsNone(update("completed", completed="current", connection="changed"))

    def test_upload_negotiation_freezes_on_retry_and_never_hides_a_failed_stop(self):
        self.ready()
        there = fullshift.link(self.station)
        self.station.memory["send_timing"] = there["id"]
        def attempt():
            name = self.run_once("work")
            return runs.edit(self.station, name, lambda one: one.update(v2_job=JOB))
        one = attempt()
        with patch.object(fullshift, "ask", side_effect=fullshift.Away("offline")) as ask:
            with self.assertRaises(fullshift.Away):
                fullshift._send_job(self.station, there, one)
            first = ask.call_args.args[3]
            self.assertEqual(first["timing"], {"source": "camera"})
            self.station.memory.pop("send_timing")
            with self.assertRaises(fullshift.Away):
                fullshift._send_job(self.station, there, runs.read(self.station, one["run"]))
            self.assertEqual(first, ask.call_args.args[3])
            with self.assertRaises(fullshift.Away):
                fullshift._send_job(self.station, there, attempt())
            self.assertNotIn("timing", ask.call_args.args[3])
            failed = runs.edit(self.station, attempt()["run"],
                               lambda one: one.update(timing=dict(source="stopped", id="a"*64)))
            fullshift._send_job(self.station, there, failed)
            self.assertIn("refused", runs.read(self.station, failed["run"]))
            self.assertEqual(ask.call_count, 3)

    def test_mark_changes_on_both_edges_and_feed_loss(self):
        app = api.running
        before = app.mark()
        self.sample("running")
        active = app.mark()
        self.assertNotEqual(before, active)
        self.sample("completed")
        end = app.mark()
        self.assertNotEqual(end, active)
        self.program.disconnect()
        self.assertNotEqual(app.mark(), end)
