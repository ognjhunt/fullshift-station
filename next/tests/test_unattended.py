"""Commissioning, automatic operation and failure containment. No hardware or external APIs."""
import base64
import importlib.util
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from .bench import Bench, api
from station import calibration_feed, checkin, hardware, manufacturer, robot_check, unattended, vendor_report, workcell
from station.facts import Station
from station.files import Trouble, read_json, write_json


class Unattended(Bench):
    def setUp(self):
        super().setUp()
        self.job_id = "FS-123456ABCDEF"
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=self.job_id)
        env.start()
        self.addCleanup(env.stop)
        self.p = dict(id="HW-123456ABCDEF", name="Fixture", views=["main"], driver="vendor", armCount=2)
        self.home = self.station.home
        with self.station.edit() as facts:
            facts["name"] = self.job_id
        hardware.assign(self.station, self.p)
        self.cameras("main")
        self.do("camera.state", role="main", state="on")
        self.path = self.home / "alignment.json"
        write_json(self.path, dict(key=hardware.positions(self.station)["key"], features={"main": {"saved": 1}},
                                   approval={"main": {"by": "Fixture", "at": "test"}}))
        hardware.positions(self.station)["checked"]["main"] = True
        self.original = self.path.read_bytes()
        self.reader = manufacturer.Controller(self.job_id, self.p["id"], folder=self.home)
        self.request = self.home / robot_check.REQUEST
        self.do("hardware.check", id=self.p["id"])
        self.publish()

    def safety(self, **changes):
        return {**dict(setup=self.p["id"], asset="local-only", revision="guard-7", at=time.time(),
                       monitoring=True, holdReady=True, clear=True, idle=True,
                       tests={k: {"detected": True, "held": True} for k in unattended.required(self.p)}),
                **({"cameras": self.devices} if hasattr(self, "devices") else {}),
                **changes}

    def publish(self, **changes):
        self.reader._last = float("-inf")
        self.reader.report(lambda: {**dict(connected=True, simulated=False, fault=False, calibrated=True,
                                            arm_results=[True, True], protection=self.safety()), **changes})

    def report(self):
        return hardware.report(self.station)

    def receive(self, **changes):
        hardware.receive(self.station, {**dict(hardware=self.p, monitoring=False, cycle=0, calibrationAllowed=True),
                                        **changes})

    def enable(self):
        initial = self.report()
        self.assertEqual(initial["unattended"]["state"], "available")
        self.assertTrue(initial["verified"])
        self.p.update(unattended=initial["unattended"]["key"])
        self.publish()
        self.receive()
        hardware.check_reply(self.station)
        self.assertEqual(self.look("hardware")["autoCalibration"], {"state": "checking"})
        self.assertTrue(self.request.exists())

    def claim(self):
        request = dict(id=self.p["id"], tab="one", round=self.look("hardware")["cameraCheck"])
        self.assertTrue(self.do("hardware.calibrationViews", **request)["mine"])
        self.assertFalse(self.do("hardware.calibrationViews", **request)["mine"])
        return request

    def views(self, **changes):
        request = self.claim()
        at = time.time() * 1000
        frames = dict(role="main", device="dev-main", first="first", jpeg="second",
                      save=False, times=[at-2, at-2, at-1, at])
        return self.do("hardware.align", **request, **{**frames, **changes})

    def complete(self):
        self.publish()
        self.assertFalse(self.report()["verified"])
        with patch.object(hardware, "solve", return_value=dict(ok=True, change=.01)):
            self.assertTrue(self.views()["matched"])
        row = self.report()
        self.assertTrue(row["verified"], row)
        self.assertEqual(row["unattended"], {"state": "passed", "key": self.p["unattended"]})
        self.assertEqual(row["armsVerified"], 2)
        for value in ("local-only", "guard-7", "tests", "connection", "token", "Fixture", "features"):
            self.assertNotIn(value, str(row))
        self.assertEqual(self.path.read_bytes(), self.original)

    def held(self, reason):
        row = self.report()
        self.assertFalse(row["verified"])
        self.assertEqual(row["unattended"], dict(state="held", reason=reason))
        self.assertFalse(row.get("calibration"))
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_no_global_switch_or_unverified_qualification(self):
        for bad in (True, 1, False, "yes", {"key": "a"*64}, "a"*63):
            hardware.assign(self.station, dict(self.p, unattended=bad))
            self.assertIsNone(self.look("hardware"))
        hardware.assign(self.station, self.p)
        self.publish(protection=None)
        self.assertNotIn("unattended", self.report())
        self.assertFalse((self.home / unattended.LATCH).exists())

    def test_failure_detection_and_containment_are_independently_required(self):
        for case in unattended.required(self.p):
            for outcome in ("detected", "held", "missing"):
                safety = self.safety()
                if outcome == "missing":
                    del safety["tests"][case]
                else:
                    safety["tests"][case][outcome] = 1  # truthy is not a test result
                self.publish(protection=safety)
                self.assertEqual(self.report()["unattended"]["state"], "unqualified")
        for change in [dict(at=time.time()-15), dict(clear=False), dict(idle=False), dict(monitoring=False),
                       dict(holdReady=False), dict(setup="HW-000000000000"), dict(asset=""), dict(tests=True),
                       dict(command="start")]:
            self.publish(protection=self.safety(**change))
            self.assertEqual(self.report()["unattended"]["state"], "unqualified")
        self.publish()
        hardware.positions(self.station)["checked"].clear()
        self.assertNotIn("unattended", self.report())

    def test_office_scope_fresh_request_both_arms_and_cycles(self):
        self.enable()
        original = read_json(self.request)
        for _ in range(4):
            hardware.check_reply(self.station)
        self.assertEqual(read_json(self.request), original)
        self.assertFalse(self.report()["verified"])
        self.complete()
        self.receive(monitoring=True, until=(time.time()+120)*1000, calibrationAllowed=False)
        self.publish(protection=self.safety(idle=False))
        self.assertTrue(self.report()["verified"])
        self.assertFalse(self.request.exists())
        self.receive(cycle=1)
        self.publish()
        hardware.check_reply(self.station)
        self.assertNotEqual(read_json(self.request)["token"], original["token"])
        self.complete()

    def test_no_cached_or_browser_authorization_and_no_active_shift(self):
        key = self.report()["unattended"]["key"]
        hardware.assign(self.station, dict(self.p, unattended=key))
        api.running.pages.clear()
        self.publish()
        hardware.check_reply(self.station)
        self.assertFalse(self.request.exists())
        self.assertEqual(self.report()["unattended"]["state"], "waiting")
        self.p["unattended"] = key
        self.receive(calibrationAllowed=False)
        hardware.check_reply(self.station)
        self.assertFalse(self.request.exists())
        self.receive()
        hardware.check_reply(self.station)
        self.assertFalse(self.request.exists())
        self.assertEqual(self.report()["unattended"]["state"], "waiting")
        api.running.pages["one"] = time.monotonic()
        self.station.live.clear()
        hardware.check_reply(self.station)
        self.assertTrue(self.request.exists())
        self.publish()
        self.assertFalse(self.report()["verified"])
        self.assertTrue(self.station.memory["auto_check"]["answered"])
        self.assertEqual(self.report()["missing"], ["main"])
        self.station.memory["auto_check"]["started"] -= robot_check.TTL+1
        self.held("timeout")
        self.assertFalse(self.request.exists())

    def test_normal_shift_end_waits_for_the_window_and_controller_without_a_false_hold(self):
        self.enable()
        self.complete()
        self.receive(monitoring=True, until=(time.time()+90)*1000, calibrationAllowed=False)
        self.publish(protection=self.safety(idle=False))
        self.assertTrue(self.report()["verified"])
        self.receive(cycle=1, calibrationAllowed=False)  # Monitoring window still closing.
        self.assertEqual(self.report()["unattended"]["state"], "waiting")
        self.assertFalse(self.request.exists())
        self.receive(cycle=1)
        self.assertEqual(self.report()["unattended"]["state"], "waiting")
        self.assertFalse(self.request.exists())
        self.publish()
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        self.complete()

    def test_equipment_becoming_busy_during_the_check_is_a_hold(self):
        self.enable()
        self.publish(protection=self.safety(idle=False))
        self.held("busy")
        self.publish()
        self.held("busy")

    def test_no_pass_from_ordinary_stream_or_old_reply(self):
        self.enable()
        with patch.object(hardware, "solve", return_value=dict(ok=True, change=.01)):
            self.views()
        vendor_report.publish(self.home, self.p, connected=True, simulated=False, fault=False, calibrated=True,
                              connection=self.reader.connection, arm_results=[True, True], protection=self.safety())
        self.assertFalse(self.report()["verified"])
        vendor_report.publish(self.home, self.p, connected=True, simulated=False, fault=False, calibrated=True,
                              connection=self.reader.connection, arm_results=[True, True], protection=self.safety(),
                              _reply="0"*32)
        self.held("controller")
        self.publish()
        self.held("controller")

    def test_continuous_telemetry_without_a_request_handler_cannot_offer_approval(self):
        self.do("hardware.check", id=self.p["id"])
        vendor_report.publish(self.home, self.p, connected=True, simulated=False, fault=False, calibrated=True,
                              connection=self.reader.connection, arm_results=[True, True], protection=self.safety())
        row = self.report()
        self.assertTrue(row["verified"])  # The normal, supervised path still works.
        self.assertEqual(row["unattended"], dict(state="unqualified", reason="controller"))
        self.publish()
        self.assertEqual(self.report()["unattended"]["state"], "available")

    def test_protection_must_pass_on_the_qualifying_reply_before_offering_approval(self):
        self.do("hardware.check", id=self.p["id"])
        self.publish(protection=self.safety(clear=False))
        self.publish()
        self.assertEqual(self.report()["unattended"], dict(state="unqualified", reason="blocked"))
        self.do("hardware.check", id=self.p["id"])
        self.publish()
        self.assertEqual(self.report()["unattended"]["state"], "available")
        self.publish(protection=self.safety(revision="new-procedure"))
        self.assertEqual(self.report()["unattended"], dict(state="unqualified", reason="changed"))

    def test_adding_a_background_camera_needs_a_matching_qualifying_response(self):
        self.devices = {"main": {"id": "native-C", "size": [640, 480]}}
        self.publish()
        self.assertEqual(self.report()["unattended"], dict(state="unqualified", reason="changed"))
        self.do("hardware.check", id=self.p["id"])
        self.publish()
        self.assertIs(self.report()["unattended"]["background"], True)

    def test_fast_status_cannot_hide_the_request_or_erase_a_failed_reply(self):
        self.enable()
        self.publish()
        self.publish()
        self.assertNotIn("reply_to", read_json(self.home / "robot-status.json"))
        with patch.object(hardware, "solve", return_value=dict(ok=True, change=.1)):
            self.views()
        self.assertTrue(self.report()["verified"])
        self.receive(cycle=1)
        hardware.check_reply(self.station)
        self.publish(protection=self.safety(clear=False))
        self.publish()
        self.held("blocked")
        self.do("hardware.check", id=self.p["id"])
        self.publish(arm_results=[False, True])
        self.publish()
        self.held("controller")

    def test_lost_authorization_and_stale_evidence_cannot_clear_a_hold(self):
        self.enable()
        self.publish()
        self.receive(calibrationAllowed=False)
        self.held("interrupted")
        self.receive()
        self.held("interrupted")
        stale = self.safety(at=time.time()-.25)
        self.do("hardware.check", id=self.p["id"])
        self.publish(protection=stale)
        self.held("protection")

    def test_previous_reply_may_be_live_when_approved_but_cannot_pass_a_new_round(self):
        self.p["unattended"] = self.report()["unattended"]["key"]
        prior = read_json(self.home / "robot-status.json")["reply_to"]
        self.receive()
        hardware.check_reply(self.station)
        self.assertNotEqual(prior, read_json(self.request)["token"])
        self.assertFalse(self.report()["verified"])
        self.complete()

    def test_pass_expires_and_rechecks_automatically_only_off_shift(self):
        self.enable()
        self.complete()
        hardware.positions(self.station)["at"] -= 1900
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        self.complete()
        self.receive(monitoring=True, until=(time.time()+120)*1000, calibrationAllowed=False)
        hardware.positions(self.station)["at"] -= 1900
        self.assertTrue(self.report()["verified"])
        self.assertFalse(self.request.exists())

    def test_return_after_a_completed_check_requires_new_live_views_without_a_manual_retry(self):
        self.enable()
        self.complete()
        api.running.pages.clear()
        self.assertEqual(self.report()["unattended"]["state"], "waiting")
        self.assertFalse(self.request.exists())
        api.running.pages["one"] = time.monotonic()
        hardware.check_reply(self.station)
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        self.complete()

    def test_corrupt_local_record_fails_closed(self):
        self.enable()
        (self.home / unattended.LATCH).write_text("{")
        self.station = api.running.station = Station(self.home)
        self.receive()
        self.held("interrupted")

    def test_state_changes_report_promptly_without_flooding_the_office(self):
        with patch.object(checkin, "check_in") as send:
            self.enable()
            for _ in range(4):
                checkin.report_changes(self.station)
            self.assertEqual(send.call_count, 1)
            self.complete()
            checkin.report_changes(self.station)
            self.assertEqual(send.call_count, 2)
            self.do("camera.state", role="main", state="lost")
            for _ in range(3):
                checkin.report_changes(self.station)
            self.assertEqual(send.call_count, 3)

    def test_view_itself_cannot_show_a_pass_past_the_live_protection_window(self):
        self.enable()
        self.complete()
        self.station.memory["protected_at"] -= workcell.TTL + 1
        self.assertFalse(self.look("hardware")["verified"])
        self.assertTrue(self.report()["verified"])
        self.receive(calibrationAllowed=False)
        self.assertFalse(self.look("hardware")["verified"])
        self.held("interrupted")

    def test_disabled_approval_cannot_accept_a_late_success(self):
        self.enable()
        request = self.claim()
        self.publish()
        self.p.pop("unattended")
        self.receive()
        with self.assertRaises(Trouble):
            self.do("hardware.align", **request, role="main", save=False, first="a", jpeg="b")
        self.assertFalse(self.report()["verified"])
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_fault_survives_restart_and_late_pass_until_explicit_recheck(self):
        self.enable()
        self.publish(arm_results=[True, False])
        self.held("controller")
        self.publish()
        self.held("controller")
        self.station = api.running.station = Station(self.home)
        self.receive()
        self.station.live["main"] = "on"
        self.held("controller")
        self.assertFalse(self.request.exists())
        self.do("hardware.check", id=self.p["id"])
        self.complete()
        self.publish(fault=True)
        self.held("controller")
        self.publish()
        self.receive(cycle=1)
        self.held("controller")

    def test_interruption_is_not_automatic_permission_to_repeat(self):
        self.enable()
        token = read_json(self.request)["token"]
        self.station = api.running.station = Station(self.home)
        self.receive()
        self.held("interrupted")
        self.assertFalse(self.request.exists())
        self.assertFalse(robot_check.take_request(self.home, self.p))
        self.assertNotIn(token, str(self.report()))
        self.publish()
        self.held("interrupted")

    def test_lost_window_during_check_withdraws_the_request_even_if_another_is_open(self):
        self.enable()
        self.claim()
        api.running.pages.update(two=time.monotonic())
        api.running.pages.pop("one")
        self.held("interrupted")
        self.assertFalse(self.request.exists())
        self.assertFalse(robot_check.take_request(self.home, self.p))

    def test_revoking_approval_withdraws_both_unclaimed_requests(self):
        self.enable_native(answer=False)
        self.assertTrue(self.request.exists())
        self.assertTrue((self.home / calibration_feed.REQUEST).exists())
        self.p.pop("unattended")
        self.receive()
        self.assertFalse(self.request.exists())
        self.assertFalse((self.home / calibration_feed.REQUEST).exists())
        self.assertFalse(self.report()["verified"])

    def test_recent_but_replayed_protection_cannot_keep_a_pass(self):
        self.enable()
        old = self.safety(at=time.time()-.25)
        self.complete()
        self.publish(protection=old)
        self.held("protection")

    def test_ordinary_protected_heartbeat_cannot_default_to_real_hardware(self):
        self.enable()
        self.complete()
        with self.assertRaisesRegex(ValueError, "explicit simulation"):
            vendor_report.publish(self.home, self.p, connected=True, fault=False, calibrated=True,
                                  connection=self.reader.connection, arm_results=[True, True],
                                  protection=self.safety())
        self.held("controller")
        self.publish()
        self.held("controller")

    def test_loss_of_protection_stays_held_and_recheck_is_not_a_bypass(self):
        self.enable()
        self.complete()
        self.publish(protection=self.safety(holdReady=False))
        self.held("protection")
        with self.assertRaises(Trouble):
            self.do("hardware.check", id=self.p["id"])
        self.assertFalse(self.request.exists())
        self.publish()
        self.held("protection")
        with self.assertRaises(Trouble):
            self.do("hardware.verify", id=self.p["id"], confirmed=True)
        with self.assertRaises(Trouble):
            self.do("hardware.align", id=self.p["id"], role="main", save=True, by="Name", jpeg="image")

    def test_a_new_asset_or_revision_needs_a_new_approval(self):
        self.enable()
        self.complete()
        self.publish(protection=self.safety(revision="guard-8"))
        self.held("changed")
        self.publish(protection=self.safety(asset="another"))
        with self.assertRaises(Trouble):
            self.do("hardware.check", id=self.p["id"])

    def test_connection_change_during_check(self):
        self.enable()
        self.reader = manufacturer.Controller(self.job_id, self.p["id"], folder=self.home)
        self.publish()
        self.held("changed")

    def test_failed_image_check_cannot_be_overwritten_by_late_image(self):
        self.enable()
        self.publish()
        ticket = self.look("hardware")["cameraCheck"]
        with patch.object(hardware, "solve", return_value=dict(ok=False, change=15)):
            self.assertFalse(self.views()["matched"])
        self.held("camera")
        with self.assertRaises(Trouble):
            self.do("hardware.align", id=self.p["id"], round=ticket, tab="one", role="main",
                    save=False, first="first", jpeg="second")

    def test_repeated_image_and_camera_drop_invalidate_the_result(self):
        self.enable()
        self.publish()
        with self.assertRaises(Trouble):
            self.views(first="second")
        self.held("camera")
        self.do("hardware.check", id=self.p["id"])
        self.complete()
        self.do("camera.state", role="main", state="frozen")
        self.do("camera.state", role="main", state="on")
        self.held("camera")

    def test_camera_replacement_with_same_label_cannot_inherit_approval(self):
        self.enable()
        self.complete()
        self.do("camera.use", cameras=[dict(role="main", device="different", label="Work camera", same=True)])
        self.assertNotIn("main", self.station.live)
        self.assertEqual(self.station.memory["auto_check"], dict(state="held", reason="changed"))
        self.held("changed")

    def test_a_stream_from_a_different_live_device_is_never_compared(self):
        self.enable()
        self.publish()
        with patch.object(hardware, "solve", side_effect=AssertionError), self.assertRaises(Trouble):
            self.views(device="wrong")
        self.held("camera")

    def test_active_monitoring_never_dispatches_a_new_round(self):
        self.p["unattended"] = self.report()["unattended"]["key"]
        self.receive(monitoring=True, until=(time.time()+120)*1000, calibrationAllowed=False)
        self.held("interrupted")
        self.assertFalse(self.request.exists())

    def test_unreachable_office_and_expired_permission(self):
        self.enable()
        self.station.memory["calibration_allowed"] = (time.monotonic()-60, time.time())
        self.held("interrupted")
        with self.assertRaises(Trouble):
            self.do("hardware.check", id=self.p["id"])

    def enable_native(self, answer=True):
        self.devices = {"main": {"id": "native-C", "size": [640, 480]}}
        self.do("hardware.check", id=self.p["id"])
        self.publish()
        self.p["unattended"] = self.report()["unattended"]["key"]
        api.running.pages.clear()
        self.receive()
        hardware.check_reply(self.station)
        self.assertTrue(unattended.background(self.station))
        self.assertNotIn("cameraCheck", self.look("hardware"))
        self.assertFalse(self.do("hardware.calibrationViews", id=self.p["id"], tab="one",
                                 round=read_json(self.request)["token"])["mine"])
        if answer:
            self.publish()

    def start_profile(self, **settings):
        self.p.update(settings)
        hardware.assign(self.station, self.p)
        hardware.positions(self.station)["checked"]["main"] = True
        self.do("hardware.check", id=self.p["id"])

    def check_profile(self, publish):
        initial = self.report()
        self.assertEqual(initial["unattended"]["state"], "available", initial)
        self.p["unattended"] = initial["unattended"]["key"]
        self.receive()
        hardware.check_reply(self.station)
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        publish()
        with patch.object(hardware, "solve", return_value=dict(ok=True, change=.1)):
            self.views()
        row = self.report()
        self.assertEqual(row["unattended"]["state"], "passed", row)
        self.assertEqual(row["calibration"], "controller")
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_dual_yam_reader_requires_both_live_motor_chains_and_their_service_results(self):
        from .test_robot_check import RobotCheck
        self.start_profile(driver="i2rt")
        reader = manufacturer.Controller(self.job_id, self.p["id"], folder=self.home)
        pair = [RobotCheck.yam(), RobotCheck.yam()]

        def publish():
            reader._last = float("-inf")
            reader.tick(pair, results=lambda: [True, True], protection=self.safety)

        publish()
        self.check_profile(publish)
        pair[1].motor_chain.rows[0].error_code = "0x2"
        publish()
        self.held("controller")

    def test_anvil_needs_manufacturer_result_and_the_same_service_session(self):
        status = dict(phase="up", sim=False, homed=True, up_since="2020-01-01T00:00:00Z", t_ns=2,
                      q_rad=[0.0]*6, tcp=[dict(position_m=[0.0]*3, orientation=[0., 0., 0., 1.])])
        layout = dict(arms=[dict(bus="fixture", role="follower",
                                 description=dict(family="openyam", joints=[{}]*6))])

        def read(port, path):
            self.assertEqual(port, 8026)
            status["t_ns"] += 1
            return {"/api/v1/robot": status, "/api/v1/workcell": dict(robot=layout),
                    "/api/v1/zeroing": dict(run=None, polling=False, error=None)}[path]

        with patch.object(hardware, "local", side_effect=read):
            self.start_profile(driver="anvil", armCount=1)
            reader = manufacturer.Controller(self.job_id, self.p["id"], folder=self.home)

            def publish():
                reader.report(lambda: dict(connected=True, simulated=False, fault=False, calibrated=True,
                                           protection=self.safety()))

            self.assertFalse(self.report()["verified"])
            publish()
            self.check_profile(publish)
            status["up_since"] = "2020-01-01T00:01:00Z"
            self.held("changed")

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV for synthetic grid check")
    def test_grid_requires_both_frames_to_match_and_never_replaces_the_reference(self):
        import cv2
        import numpy as np

        def image(shift):
            board = np.full((480, 640), 255, np.uint8)
            for y in range(7):
                for x in range(9):
                    if (x + y) % 2 == 0:
                        left, top = 90 + shift + x*50, 65 + y*50
                        board[top:top+50, left:left+50] = 0
            return base64.b64encode(cv2.imencode(".jpg", board)[1]).decode()

        self.start_profile(alignment="grid")
        self.publish()
        fields = dict(id=self.p["id"], role="main", method="grid")
        self.assertTrue(self.do("hardware.align", **fields, save=True, jpeg=image(0))["saved"])
        self.assertTrue(self.do("hardware.align", **fields, save=False, jpeg=image(1))["matched"])
        self.original = self.path.read_bytes()
        self.enable()
        self.publish()
        self.assertTrue(self.views(first=image(1), jpeg=image(2))["matched"])
        self.assertTrue(self.report()["verified"])
        self.receive(cycle=1)
        hardware.check_reply(self.station)
        self.publish()
        self.assertFalse(self.views(first=image(48), jpeg=image(1))["matched"])
        self.held("camera")

    def test_ur_program_and_review_remain_required_even_when_calibration_passes(self):
        from .test_workcell import PLAN, packet
        self.start_profile(driver="ur5e", armCount=1, workcell=PLAN)
        runner = workcell.Runner(self.job_id, self.p["id"], folder=self.home)
        stamp = iter(range(20))

        def publish(**changes):
            info = dict(PLAN, asset="local-only", model="UR5", phase="ready", at=time.time(),
                        checked=True, simulated=False, protection=self.safety())
            runner.tick(lambda: {**info, **changes},
                        client=SimpleNamespace(receive=lambda: packet(timestamp=next(stamp)+1)))

        publish()
        self.assertEqual(self.report()["unattended"], dict(state="unqualified", reason="program"))
        for phase in ("running", "completed"):
            publish(phase=phase, attempt="mock-1")
        self.do("hardware.reviewTrial", id=self.p["id"], passed=True, by="Fixture", attempt="mock-1",
                session=runner.connection)
        self.check_profile(publish)
        publish(tool="Other")
        self.held("program")

    def test_instrument_needs_matching_current_series_and_a_tested_fault_response(self):
        self.start_profile(movement="instrument", armCount=1)
        self.reader = manufacturer.Controller(self.job_id, self.p["id"], folder=self.home)
        source = dict(setup=self.p["id"], driver="vendor", revision="plan-1",
                      controller="local-only", instrument="gauge")
        link = self.reader.connection
        measured = time.time()
        plan = dict(source, axes={"x": dict(settled=1, error=.5, minimum=2)}, start={"x": 0},
                    goals=[{"x": 5}])
        write_json(self.home / "motion-plan.json", plan)
        step = dict(step=1, connection=link, fault=False, observed=True, settled=True,
                    before=plan["start"], target=plan["goals"][0], after={"x": 5},
                    beforeAt=measured-4, sentAt=measured-3.5, settledAt=measured-2,
                    observedAt=measured-1.8, travel={"x": 5})
        record = dict(source, began=measured-5, simulated=False, connection=link, steps=[step])

        def publish(protection=None):
            self.reader._last = float("-inf")
            self.reader.report(lambda: dict(connected=True, simulated=False, calibrated=True, fault=False,
                                            protection=protection or self.safety(), movement=record))

        safety = self.safety()
        del safety["tests"]["instrument"]
        publish(safety)
        self.assertEqual(self.report()["unattended"], dict(state="unqualified", reason="tests"))
        self.do("hardware.check", id=self.p["id"])
        publish()
        self.check_profile(publish)
        step["travel"]["x"] = -5
        publish()
        self.held("measurement")

    def test_nexarm_needs_manufacturer_source_and_live_bench_without_stopped_check(self):
        bench = dict(arm=dict(connected=True, motion_fault=None, feedback_age_s=.2,
                              pose=dict(x=196, y=-1, z=211, pitch=-2.5, roll=0, claw=-49)),
                     station_check=dict(phase="idle", reserved=False), feedback=dict(connection="c"*32))

        def read(port, path):
            self.assertEqual((port, path), (8737, "/api/status"))
            bench["stamp"] = time.perf_counter()
            bench["feedback"]["measured"] = bench["stamp"]-.2
            return bench

        def publish():
            self.assertTrue(vendor_report.on_check(self.home, self.p, lambda: dict(
                connected=True, calibrated=True, fault=False, simulated=False, connection="c"*32,
                checked_at=time.time(), protection=self.safety())))

        with patch.object(hardware, "local", side_effect=read):
            self.start_profile(driver="nexarm", armCount=1, calibration="manufacturer")
            publish()
            self.check_profile(publish)
            bench["station_check"].update(phase="failed", sample="blocked")
            self.held("controller")

    def observe_native(self, images):
        class Stream:
            changed = threading.Condition()
            closed = threading.Event()
            config = {"overhead": "native-C"}

            def current(self, after):
                return {"overhead": (dict(id=self.config["overhead"], sample_pts_seconds=time.monotonic(),
                                         utc=time.time(), width=640, height=480), images.pop(0))}

        return calibration_feed.on_check(self.home, self.p, connection=self.reader.connection,
                                         video=Stream(), roles={"main": "overhead"}, devices=self.devices)

    def test_native_camera_cannot_silently_change_or_reuse_a_frame(self):
        self.enable_native()
        image = b"\xff\xd8one\xff\xd9"
        self.assertFalse(self.observe_native([image, image]))
        self.held("camera")
        self.assertFalse(unattended.background(self.station))
        self.assertFalse(self.observe_native([]))
        self.do("hardware.check", id=self.p["id"])
        self.devices["main"]["id"] = "new-camera"
        self.assertFalse(self.observe_native([]))
        self.publish()
        self.held("changed")

    def test_window_closed_reply_is_private_and_bound_to_a_single_request(self):
        self.enable_native()
        robot = read_json(self.home / "robot-status.json")
        req = read_json(self.home / calibration_feed.REQUEST)
        self.assertNotEqual(req["ticket"], robot["reply_to"])
        write_json(self.home / calibration_feed.RESULT, dict(id=self.p["id"], ticket="old", at=time.time(),
                   connection=self.reader.connection, changes={"main": .01}))
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        write_json(self.home / calibration_feed.RESULT, dict(id=self.p["id"], ticket=req["ticket"],
                   at=req["at"]-1, connection=self.reader.connection, changes={"main": .01}))
        self.held("camera")
        self.assertFalse(self.observe_native([]))

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "OpenCV for synthetic camera comparisons")
    def test_full_native_comparison_without_window_then_handoff_to_live_views(self):
        import cv2
        import numpy as np
        from station import alignment
        picture = np.random.default_rng(41).integers(0, 256, (480, 640, 3), dtype=np.uint8)
        images = []
        for t in range(3):
            picture[:20, :20] = t * 90
            images.append(cv2.imencode(".jpg", picture)[1].tobytes())
        reference = read_json(self.path)
        reference["features"]["main"] = alignment.features(base64.b64encode(images.pop(0)).decode())
        write_json(self.path, reference)
        self.original = self.path.read_bytes()
        self.enable_native()
        self.assertTrue(self.observe_native(images))
        self.assertFalse(self.observe_native([]))
        row = self.report()
        self.assertTrue(row["verified"], row)
        self.assertEqual(row["unattended"]["state"], "passed")
        self.assertIs(row["unattended"]["background"], True)
        self.assertEqual(row["missing"], ["main"])
        self.assertEqual(row["aligned"], [])
        self.assertTrue(unattended.background(self.station))
        self.assertNotIn("native-C", str(row))
        self.assertEqual(set(read_json(self.home / calibration_feed.RESULT)),
                         {"ticket", "at", "changes", "id", "connection"})
        self.assertFalse(any(self.home.glob("*.jpg")))
        self.assertEqual(self.path.read_bytes(), self.original)
        api.running.pages["one"] = time.monotonic()
        hardware.check_reply(self.station)
        self.assertFalse(unattended.background(self.station))
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        self.complete()
        api.running.pages.clear()
        self.assertEqual(self.report()["unattended"]["state"], "checking")
        self.assertTrue(unattended.background(self.station))
        self.assertTrue((self.home / calibration_feed.REQUEST).exists())
