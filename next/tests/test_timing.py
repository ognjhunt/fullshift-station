"""Synthetic job program events, no live port, arm or camera."""
import json
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock, patch

from .bench import Bench, JPEG, api
from .test_workcell import JOB, PLAN, packet, xarm
from station import fullshift, hardware, runs, server, timing, workcell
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

    def test_one_fresh_view_request_per_return_to_ready(self):
        self.assertIsNone(self.sample("ready"))
        self.sample("running")
        self.assertNotIn("ready", self.sample("completed"))
        seen = self.sample("ready")
        self.assertGreaterEqual(seen["ready"], seen["spans"][-1]["end"])
        self.assertEqual(self.sample("ready")["ready"], seen["ready"])
        started = self.sample("running", "second")
        self.assertNotIn("ready", started)
        self.assertEqual(started["spans"][-1]["ready"], seen["ready"])
        self.assertEqual(self.sample("completed", "second")["spans"][-1]["ready"], seen["ready"])
        # On disk spans still parse with readers that strictly match keys.
        self.assertNotIn("ready", read_json(self.program.path)["timing"]["spans"][-1])
        self.program.disconnect()
        self.assertIsNone(self.look("timing"))

    def test_a_coalesced_reset_cannot_use_the_previous_tray(self):
        self.ready()
        at = time.time()
        self.sample("running")
        self.sample("completed")
        with patch.object(time, "time", return_value=at + 1):
            self.sample("ready")
            self.sample("running", "second")
            end = self.sample("completed", "second")["spans"][-1]
            number = self.do("run.start", kind="work", tab="one")["run"]
            for role in self.station.cameras():
                for moment in ("before", "after"):
                    # Only the side view was taken before the tray reset.
                    stamp = end["ready"]-100 if (role, moment) == ("side", "before") else end["start"]
                    self.do("run.photo", run=number, when=moment, camera=role, data=JPEG, at=timing.iso(stamp))
            self.do("run.finish", run=number, signal=end["id"])
        self.assertEqual(runs.read(self.station, number)["unseen"], ["side"])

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

    def test_a_return_to_ready_ends_the_photo_window_even_before_the_next_start(self):
        from station import retention
        self.ready()
        with self.station.edit() as facts:
            facts.update(v2_retention=1)
        now = time.time()
        with patch.object(time, "time", return_value=now-2):
            first = self.sample("running")["spans"][0]
        with patch.object(time, "time", return_value=now-1):
            end = self.sample("completed")["spans"][0]["end"]
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=JOB):
            reset = self.sample("ready")["ready"]
            for stage in ("ready", "running", "disconnected"):
                with self.subTest(stage=stage):
                    if stage == "running":
                        self.sample("running", "second")
                    if stage == "disconnected":
                        self.program.disconnect()
                    name = self.do("run.start", kind="work", tab="one")["run"]
                    for role in self.station.cameras():
                        # The two cameras straddle the tray change by one millisecond.
                        for label, stamp in (("before", first["start"]-5), ("during", end-10),
                                             ("after", reset-1 if role == "above" else reset)):
                            self.do("run.photo", run=name, when=label, camera=role,
                                    data=JPEG+(role+label).encode(), at=timing.iso(stamp))
                    self.do("run.finish", run=name, signal=first["id"])
                    row = runs.read(self.station, name)
                    self.assertEqual(row.get("unseen"), ["side"])
                    saved, blocked = row["photos"], row["withheld"]
                    self.assertEqual(len(saved), 5)
                    self.assertEqual([shot["file"] for shot in blocked], ["after-side.jpg"])
                    self.assertEqual(len(runs.pictures(row)), 5)
                    sent, hashes = fullshift._photos(self.station, row)
                    self.assertEqual(len(sent), 5)
                    self.assertNotIn(blocked[0]["sha256"], hashes)
                    here = runs.folder(self.station, name)
                    self.assertEqual((here / blocked[0]["file"]).read_bytes(), JPEG+b"sideafter")
                    runs.edit(self.station, name, lambda v: v.update(v2_until=1))
                    retention.expire(self.station)
                    self.assertFalse(list(here.glob("*.jpg")))
                    self.assertEqual(runs.read(self.station, name)["withheld"], blocked)

    def test_camera_fallback_does_not_upload_the_next_tray_on_a_late_finish(self):
        # While the page is stalled the program can finish and return to ready.
        # The camera recording has no signal ID. It must stay camera-timed.
        self.ready()
        now = int(time.time() * 1000)
        self.program.tick("running", "first", at=(now-2500)/1000, simulated=False)
        self.program.tick("completed", "first", at=(now-1600)/1000, simulated=False)
        self.program.tick("ready", None, at=(now-1000)/1000, simulated=False)
        self.assertEqual(self.look("timing")["ready"], now-1000)
        for phase in ("ready", "running", "disconnected"):
            with self.subTest(phase=phase):
                if phase == "running":
                    self.sample("running", "second")
                if phase == "disconnected":
                    self.program.disconnect()
                name = self.do("run.start", kind="work", tab="one", movement=now-2200)["run"]
                for label, role, offset in (("before", "above", -2700), ("during", "above", -1900),
                                            ("after", "above", -1001), ("during", "side", -1000),
                                            ("after", "side", -900)):
                    self.do("run.photo", run=name, when=label, camera=role, data=JPEG+(role+label).encode(),
                            at=timing.iso(now+offset))
                self.do("run.finish", run=name, ended=timing.iso(now-900), unseen=["above"])
                saved = runs.read(self.station, name)
                self.assertEqual(saved["timing"], {"source": "camera"})
                self.assertEqual(saved["started"], timing.iso(now-2200))
                self.assertEqual(saved["ended"], timing.iso(now-900))
                self.assertCountEqual(saved["unseen"], ["above", "side"])
                self.assertEqual([p["file"] for p in saved["photos"]], ["before-above.jpg", "during-above.jpg", "after-above.jpg"])
                self.assertEqual([p["file"] for p in saved["withheld"]], ["during-side.jpg", "after-side.jpg"])
                uploads, hashes = fullshift._photos(self.station, saved)
                self.assertEqual(len(uploads), 3)
                for photo in saved["withheld"]:
                    self.assertNotIn(photo["sha256"], hashes)
                    self.assertEqual((runs.folder(self.station, name) / photo["file"]).read_bytes(),
                                     JPEG+("side"+photo["when"]).encode())

    def test_new_camera_job_keeps_only_its_own_tray_when_a_signal_drops(self):
        self.ready()
        now = int(time.time()*1000)
        self.program.tick("running", "first", at=(now-2500)/1000, simulated=False)
        self.program.tick("completed", "first", at=(now-2000)/1000, simulated=False)
        self.program.tick("ready", None, at=(now-1500)/1000, simulated=False)
        self.look("timing")
        self.program.disconnect()
        for old_view in (False, True):
            name = self.do("run.start", kind="work", tab="one", movement=now-1100)["run"]
            for role in self.station.cameras():
                for label, offset in (("before", -1500), ("during", -800), ("after", -50)):
                    if old_view and label == "before" and role == "above":
                        offset -= 1
                    self.do("run.photo", run=name, when=label, camera=role, data=JPEG, at=timing.iso(now+offset))
            self.do("run.finish", run=name, ended=timing.iso(now-200))
            saved = runs.read(self.station, name)
            self.assertEqual(saved["timing"], {"source": "camera"})
            self.assertEqual(len(saved["photos"]), 5 if old_view else 6)
            self.assertEqual(saved.get("unseen"), ["above"] if old_view else None)
            self.assertEqual([p["file"] for p in saved.get("withheld", ())], ["before-above.jpg"] if old_view else [])

    def test_camera_start_and_tray_change_in_the_same_second(self):
        from datetime import datetime, timezone
        self.ready()
        base = int(time.time())*1000-1000
        self.program.tick("running", "first", at=(base-1000)/1000, simulated=False)
        self.program.tick("completed", "first", at=base/1000, simulated=False)
        self.program.tick("ready", None, at=(base+100)/1000, simulated=False)
        started = datetime.fromtimestamp((base+500)/1000, timezone.utc)
        with patch.object(runs, "now", return_value=started.isoformat(timespec="seconds")), \
                patch.object(runs, "datetime", wraps=datetime) as clock:
            clock.now.return_value = started
            name = self.do("run.start", kind="work", tab="one")["run"]
        for label, offset in (("before", 200), ("during", 600), ("after", 900)):
            self.do("run.photo", run=name, when=label, camera="above", data=JPEG, at=timing.iso(base+offset))
        self.do("run.finish", run=name, ended=timing.iso(base+800))
        saved = runs.read(self.station, name)
        self.assertEqual(len(saved["photos"]), 3)
        self.assertNotIn("withheld", saved)

    def test_expired_or_reassigned_tray_is_not_a_camera_boundary(self):
        self.ready()
        now = int(time.time()*1000)
        self.program.tick("running", "first", at=(now-2500)/1000, simulated=False)
        self.program.tick("completed", "first", at=(now-1500)/1000, simulated=False)
        self.program.tick("ready", None, at=(now-1000)/1000, simulated=False)
        self.look("timing")
        self.program.disconnect()
        with patch.object(time, "time", return_value=time.time()+timing.TTL+1):
            self.assertEqual(timing.camera_window(self.station, now-2000), (None, None))
        self.station.memory["cycle"] = self.station.memory.get("cycle", 0) + 1
        self.assertEqual(timing.camera_window(self.station, now-2000), (None, None))

    def test_late_in_motion_image_is_never_evidence(self):
        self.ready()
        first = self.sample("running")["spans"][0]
        end = self.sample("completed")["spans"][0]
        name = self.do("run.start", kind="work", tab="one")["run"]
        for label, stamp in (("before", first["start"]-10), ("during", end["end"]+1),
                             ("after", end["end"]+5)):
            self.do("run.photo", run=name, when=label, camera="above", data=JPEG, at=timing.iso(stamp))
        self.do("run.finish", run=name, signal=first["id"])
        row = runs.read(self.station, name)
        self.assertIn("above", row.get("unseen", []))
        self.assertEqual([p["when"] for p in row["photos"]], ["before", "after"])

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

    def test_fast_hint_only_during_a_managed_watch_and_never_a_signal_by_itself(self):
        app = api.running
        self.station.memory["shift_end"] = time.time()+60
        self.assertIsNone(timing.change_hint(self.station))
        self.do("watch.look", tab="one")
        initial = timing.change_hint(self.station)
        self.assertIsNotNone(initial)
        write_json(self.program.path, {"unexpected": "unrelated"})
        self.assertNotEqual(initial, timing.change_hint(self.station))
        self.assertIsNone(self.look("timing"))
        self.station.memory["shift_end"] = time.time()-1
        self.assertIsNone(timing.change_hint(app.station))

    def test_unchanged_hint_skips_the_expensive_check_but_an_edge_wakes_it(self):
        app = api.running
        self.station.memory["shift_end"] = time.time()+60
        self.do("watch.look", tab="one")
        prior = app.mark()
        waits = []
        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 2:
                self.sample("running")
            elif len(waits) > 2:
                self.fail("missed the start")
        with patch.object(app.changed, "wait", wait), patch.object(app, "mark", wraps=app.mark) as calls:
            changed = app.wait(prior, 25)
        self.assertNotEqual(changed, prior)
        self.assertEqual(calls.call_count, 2)
        self.assertEqual(waits, [.1, .1])
        self.assertEqual(app.state(changed)["timing"]["spans"], self.look("timing")["spans"])

    def test_directory_wakeups_are_bounded_and_never_a_signal(self):
        app = api.running
        self.station.memory["shift_end"] = time.time()+60
        self.do("watch.look", tab="one")
        turn = app.turn
        events = Mock()
        events.control.return_value = [SimpleNamespace(flags=0)]
        ops = SimpleNamespace(kqueue=lambda: events, kevent=Mock(), KQ_FILTER_VNODE=1, KQ_EV_ADD=2,
                              KQ_EV_CLEAR=4, KQ_NOTE_WRITE=8, KQ_EV_EOF=16, KQ_EV_ERROR=32)
        files = SimpleNamespace(open=Mock(return_value=17), close=Mock(), O_DIRECTORY=2, O_RDONLY=1)
        with patch.object(server, "os", files), patch.object(server, "select", ops), \
                patch.object(app.done, "wait", return_value=False) as wait, \
                patch.object(app.changed, "notify_all") as notice:
            server._watch_pause(app, 5)
            wait.assert_called_once()
            self.assertGreater(wait.call_args[0][0], 0)
            self.assertEqual(notice.call_count, 250)
            events.close.assert_called_once()
            files.close.assert_called_once_with(17)
        self.assertEqual(app.turn, turn)
        self.assertIsNone(self.look("timing"))

    def test_no_listener_when_idle_or_when_notifications_fail(self):
        app = api.running
        self.station.memory["shift_end"] = time.time()+60
        queue = Mock()
        queue.control.side_effect = OSError("unavailable")
        ops = SimpleNamespace(kqueue=Mock(return_value=queue), kevent=Mock(), KQ_FILTER_VNODE=1,
                              KQ_EV_ADD=2, KQ_EV_CLEAR=4, KQ_NOTE_WRITE=8)
        files = SimpleNamespace(open=Mock(return_value=17), close=Mock(), O_DIRECTORY=2, O_RDONLY=1)
        with patch.object(server, "os", files), patch.object(server, "select", ops), \
                patch.object(app.done, "wait", return_value=False) as wait:
            server._watch_pause(app, 5)
            ops.kqueue.assert_not_called()
            self.do("watch.look", tab="one")
            app.pages.clear()
            server._watch_pause(app, 5)
            ops.kqueue.assert_not_called()
            app.pages["one"] = time.monotonic()
            server._watch_pause(app, 5)
            queue.control.assert_called_once()
            queue.close.assert_called_once()
            files.close.assert_called_once_with(17)
            self.assertEqual(wait.call_count, 3)
            self.assertTrue(all(0 < call[0][0] <= 5 for call in wait.call_args_list))

    def test_a_folder_notice_can_prompt_an_earlier_check_of_the_real_program_file(self):
        if not hasattr(server.select, "kqueue") or not hasattr(os, "O_DIRECTORY"):
            self.skipTest("no directory notifications")
        app = api.running
        self.station.memory["shift_end"] = time.time()+60
        self.do("watch.look", tab="one")
        before = app.mark()
        queue = server.select.kqueue()
        self.addCleanup(queue.close)

        def register_or_listen(changes, count, timeout):
            result = queue.control(changes, count, timeout)
            if changes:
                self.program.tick("running", "one", at=time.time(), simulated=False)
            return result

        listener = SimpleNamespace(control=register_or_listen, close=queue.close)
        with patch.object(server.select, "kqueue", return_value=listener), \
                patch.object(app.changed, "notify_all", side_effect=app.done.set) as notice:
            self.assertTrue(server._watch_pause(app, 2))
            notice.assert_called_once()
        self.assertTrue(queue.closed)
        self.assertNotEqual(before, app.mark())
        self.assertEqual(len(self.look("timing")["spans"]), 1)

    def test_the_page_hears_idle_confirmation_after_a_tray_change(self):
        # A ready tray and its next heartbeat can land in the same
        # three-second window. Both must reach a page following motion.
        app = api.running
        for offset in (0.4, 2.3):
            moment = int(time.time() // 3) * 3 + offset
            self.program.disconnect()
            with patch("time.time", return_value=moment):
                self.sample("running")
                self.sample("completed")
                reset = self.sample("ready")
                before = app.mark()
            changes = []
            for step in range(1, 41):
                with patch("time.time", return_value=moment + step / 10):
                    current = self.sample("ready")
                    self.assertEqual(current["ready"], reset["ready"])
                    after = app.mark()
                    if before != after:
                        changes.append(step)
                    before = after
            self.assertEqual(len(changes), 2)
            self.assertIn(changes[0], range(5, 11))
            self.assertEqual(changes[1] - changes[0], 30)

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
