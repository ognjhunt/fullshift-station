import hashlib
import hmac
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch

from station import approved, brains, rules, setups, readback, fullshift
from station.files import Trouble, write_json
from tests.test_approved import job, ONE
from tests.test_workcell import xarm


class Assignment(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.r = S(
            home=root,
            job=approved.opened(root),
            practice=True,
            desk=True,
            phase="ready",
            now=None,
            tries=lambda: [],
            batch=S(running=False),
            lock=threading.RLock(),
            qualified_material="c" * 64,
        )
        write_json(root / ".fullshift.json", dict(key="test", job="FS-1", shifts=True))
        brains.tell(root, "two-yams")
        self.agent = dict(name="example", model="m2", kind="act", url="https://unused.invalid")
        write_json(root / brains.FILE, self.agent)
        self.now = 1800000000
        patcher = patch.object(approved.time, "time", lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.header(1)
        self.receive(self.doc(1))

    def test_check_in_announces_managed_jobs_without_changing_legacy_body(self):
        with patch.object(fullshift, "ADDRESS", "https://unused.invalid"), patch.object(
            fullshift.http.client, "HTTPSConnection"
        ) as connect:
            client = connect.return_value
            client.getresponse.return_value.status = 200
            client.getresponse.return_value.read.return_value = b'{"ai":null}'
            for path in ("/robot", "/robot/pictures"):
                fullshift.ask("POST", path, "test", {"phase": "ready"})
                _, _, wire, headers = client.request.call_args.args
                self.assertEqual(json.loads(wire), {"phase": "ready"})
                self.assertEqual(headers.get("X-Fullshift-Protocol"), "2" if path == "/robot" else None)
            self.assertEqual(client.request.call_count, 2)

    def header(self, n, held=False):
        approved.heard(self.r.home, dict(id=ONE, version=n, protocol=2, sequence=n, held=held))

    def doc(self, n, **changes):
        text = "Dropped: stop. Tell the manager." if n == 2 else "Dropped: set it aside. Tell the person here."
        data = dict(
            job=dict(job(version=n), policy=dict(rules=dict(site=[], job=[text]), conflicts=[]), people=["Pat"]),
            sequence=n,
            installation="FS-1",
            site="site-a",
            issued=self.now * 1000,
            expires=self.now * 1000 + 60000,
            material="c" * 64,
            agent=self.agent,
            setup="two-yams",
            protocol=2,
            criteria=dict(
                units=50,
                unit="box",
                windowHours=2,
                shiftHours=4,
                shifts=2,
                independentPercent=96,
                acceptance="Check every item",
                maxHelp=2,
                maxEscapes=0,
                maxRejects=2,
                evidenceRevision="a" * 64,
            ),
        )
        payload = json.dumps({**data, **changes})
        return dict(payload=payload, mac=hmac.new(b"test", payload.encode(), hashlib.sha256).hexdigest())

    def receive(self, packet):
        with patch.object(fullshift, "ask", return_value=(200, packet)):
            approved.take(self.r)

    def test_lost_link_restart_edit_and_pending_boundary(self):
        r = self.r
        self.assertEqual(approved.permit(r)["version"], 1)
        r.job.learn("Inspect the corners")
        r.batch.running = True
        self.receive(self.doc(2))
        self.assertEqual(approved.permit(r, continuing=True)["version"], 1)
        with self.assertRaises(Trouble):
            approved.permit(r)
        r.job = approved.opened(r.home)
        self.assertEqual(approved._have(r)["version"], 1)
        r.batch.running = False
        r.job.write(do="Something else")
        self.receive(self.doc(2))
        self.assertEqual(approved._seen(r.home)["receipt"]["status"], "conflict")
        self.now += 61
        with self.assertRaises(Trouble):
            approved.choose(r, True)
        self.receive(self.doc(2))
        approved.choose(r, True)
        self.assertEqual(r.job.read()["lessons"], ["Inspect the corners"])
        self.assertEqual(approved.permit(r)["version"], 2)
        self.assertEqual(
            rules.choose("Dropped", *[list(map(rules.read, x)) for x in approved.required(r)])[0].do, "stop"
        )
        folder = r.job.home
        self.receive(self.doc(2))
        self.receive(self.doc(1))
        self.assertEqual(r.job.home, folder)
        self.header(2, True)
        with self.assertRaises(Trouble):
            approved.permit(r, continuing=True)

    def test_mismatch_expiry_and_corruption(self):
        for doc in [
            self.doc(2, installation="FS-2"),
            self.doc(2, site="site-b"),
            self.doc(2, job={}),
            self.doc(2, expires=100),
            self.doc(2, agent={}),
            self.doc(2, criteria={}),
            self.doc(2, setup="other"),
            dict(self.doc(2), mac="bad"),
        ]:
            with self.assertRaises(Trouble):
                self.receive(doc)
        with self.assertRaises(Trouble):
            approved.permit(self.r, brains.Movement(None, "model"))
        with self.assertRaises(Trouble):
            self.receive(self.doc(3, job=json.loads(self.doc(1)["payload"])["job"]))
        with patch.object(fullshift, "ask", return_value=(403, {})):
            with self.assertRaises(Trouble):
                approved.take(self.r)
        with self.assertRaises(Trouble):
            approved.permit(self.r)
        self.receive(self.doc(2, material="d" * 64))
        with self.assertRaises(Trouble):
            approved.permit(self.r)
        self.now += 62
        with self.assertRaises(Trouble):
            approved.permit(self.r, continuing=True)

    def test_photo_role_change_and_missing_approval_after_restart(self):
        r = self.r
        photo = r.job.photo("right-1.jpg")
        photo.rename(photo.with_name("wrong-1.jpg"))
        self.assertTrue(approved._changed(r))
        with self.assertRaises(Trouble):
            approved.permit(r)
        (r.home / approved.FILE).unlink()
        r.job = approved.opened(r.home)
        with self.assertRaises(Trouble):
            approved.permit(r)

    def test_same_pending_version_cannot_change_or_erase_a_hold(self):
        r = self.r
        r.batch.running = True
        self.receive(self.doc(2))
        original = approved._seen(r.home)["pending"]
        with self.assertRaises(Trouble):
            self.receive(self.doc(2, agent=dict(self.agent, model="replacement")))
        self.assertEqual(approved._seen(r.home)["pending"], original)
        with self.assertRaises(Trouble):
            approved.permit(r, continuing=True)
        self.header(2, True)
        self.header(2, False)
        self.header(1, False)
        self.assertTrue(approved._seen(r.home)["hold"])
        with self.assertRaises(Trouble):
            approved.permit(r, continuing=True)

    def test_disk_full_during_hold_cannot_keep_a_valid_lease_alive(self):
        import errno

        r = self.r
        original = (r.home / approved.FILE).read_bytes()
        self.addCleanup(approved._unwritten_stops.discard, r.home.resolve())
        reply = dict(job=dict(id=ONE, version=1, sequence=1, protocol=2, held=True))
        with (
            patch.object(fullshift, "ask", return_value=(200, reply)),
            patch("station.files.os.replace", side_effect=OSError(errno.ENOSPC, "full")),
        ):
            self.assertFalse(brains.ask_office(r.home, "running", []))
        self.assertEqual((r.home / approved.FILE).read_bytes(), original)
        self.receive(self.doc(1))
        for continuing in (False, True):
            with self.assertRaisesRegex(Trouble, "disk"):
                approved.permit(r, continuing=continuing)

    def test_checkin_honors_hold_despite_failed_cache_write(self):
        r = self.r
        reply = dict(ai=self.agent, job=dict(id=ONE, version=1, sequence=1, protocol=2, held=True))
        with (
            patch.object(fullshift, "ask", return_value=(200, reply)),
            patch.object(brains, "keep", side_effect=OSError("cache unavailable")),
        ):
            brains.ask_office(r.home, "running", [])
        self.assertTrue(approved._seen(r.home)["hold"])
        with self.assertRaises(Trouble):
            approved.permit(r, continuing=True)

    def test_hold_while_a_renewal_is_in_flight_wins(self):
        def delayed(*args, **kwargs):
            self.header(1, True)
            return 200, self.doc(1)

        with patch.object(fullshift, "ask", side_effect=delayed):
            approved.take(self.r)
        with self.assertRaises(Trouble):
            approved.permit(self.r, continuing=True)

    def test_customer_rules_and_local_looser_rules(self):
        r = self.r
        job = json.loads(self.doc(2)["payload"])["job"]
        ruleset = job["policy"]["rules"]
        ruleset["site"] = ["Missed: stop. Tell the manager."]
        ruleset["job"].append("Slow, 5 minutes: ask. Tell the person here.")
        self.receive(self.doc(2, job=job))
        levels = [
            [rules.read("Missed: go on. Tell nobody.")],
            *[list(map(rules.read, l)) for l in approved.required(r)],
        ]
        watch = rules.Watch(levels, slow=300)
        watch.hands = S(note=lambda **k: None, pair=S(measured=lambda: []), sides=())
        watch.begun -= 301
        watch.look()
        self.assertEqual(watch.open()[0]["word"], "Slow")
        self.assertEqual(watch.open()[0]["found"][0].do, "ask")
        missed = watch.begin("Missed", "Three empty grasps.")
        self.assertEqual((missed["state"], missed["tell"]), ("person", ["manager"]))
        self.assertTrue(watch.stops)

    def test_even_an_authenticated_packet_needs_enforceable_rules(self):
        j = json.loads(self.doc(2)["payload"])["job"]
        for line in (
            "Unobserved: ask.",
            "Dropped: go on. Tell nobody.",
            "Slow: stop. Tell the manager.",
            "Dropped: ask. Tell the person here.",
            "Missed: stop. Tell nobody.",
        ):
            j["policy"]["rules"]["site"] = [line]
            with self.assertRaises(Trouble):
                self.receive(self.doc(2, job=j))
        j["policy"]["rules"]["site"] = []
        j["policy"]["conflicts"] = ["Check the sensor"]
        with self.assertRaises(Trouble):
            self.receive(self.doc(2, job=j))
        self.assertEqual(approved._have(self.r)["version"], 1)
        with self.assertRaises(Trouble):
            approved.permit(self.r)

    def test_interrupted_install_does_not_publish_partial_state(self):
        before = self.r.job.home
        with (
            patch.object(approved.JobFile, "replace", side_effect=OSError("no space")),
            self.assertRaises(OSError),
        ):
            self.receive(self.doc(2))
        self.assertEqual(approved.opened(self.r.home).home, before)
        with self.assertRaises(Trouble):
            approved.permit(self.r)
        self.receive(self.doc(2))
        self.assertEqual(approved.permit(self.r)["version"], 2)


class Readers(unittest.TestCase):
    def reader(self, name, n=6):
        return readback.Reader(name, "serial", [(-3.0, 3.0)] * n, 0.1)

    def test_lite_is_not_xarm(self):
        arm = xarm(robot_type=9)
        self.assertEqual(len(self.reader("lite6").poll(arm, "serial", 1).radians), 6)
        with self.assertRaises(Trouble):
            self.reader("xarm6").poll(arm, "serial", 1)
        with self.assertRaises(Trouble):
            self.reader("lite6").poll(xarm(), "serial", 1)

    def test_xarm_cannot_silently_switch_to_simulation(self):
        r = self.reader("xarm6")
        r.poll(xarm(), "serial", 1)
        with self.assertRaises(Trouble):
            r.poll(xarm(_is_simulation_robot=1, is_simulation_robot=True), "serial", 1.01)
        self.assertTrue(r.stopped)

    def test_piper(self):
        r = self.reader("piper")
        p = S(
            GetArmJointMsgs=lambda: S(
                joint_state=S(**{"joint_" + str(i): 90000 for i in range(1, 7)}), time_stamp=1
            ),
            GetArmGripperMsgs=lambda: S(gripper_state=S(grippers_angle=20000), time_stamp=1),
            GetArmStatus=lambda: S(arm_status=S(err_code=0, arm_status=0), time_stamp=1),
        )
        # Three aggregate timestamps cannot establish receipt of six joints.
        with self.assertRaises(Trouble):
            r.poll(p, "serial", 1)
        self.assertTrue(r.stopped)

    def test_franka_dual_and_so101(self):
        rig = S(
            read_once=lambda: S(
                q=[0] * 7, time=S(to_sec=lambda: 12), robot_mode=S(name="Idle"), current_errors=False
            )
        )
        for _ in range(2):
            self.assertEqual(len(self.reader("fr3", 7).poll(rig, "serial", 1).radians), 7)
        names = (*readback.SO, "gripper")
        so = S(
            config=S(use_degrees=True),
            is_connected=True,
            is_calibrated=True,
            bus=S(motors={k: S(model="sts3215", id=i) for i, k in enumerate(names, 1)}),
            get_observation=lambda: {k + ".pos": 50 for k in names},
        )
        r = self.reader("so101", 5)
        self.assertEqual(r.poll(so, "serial", 1).grip, 0.5)
        with self.assertRaises(Trouble):
            r.poll(so, "other", 1.05)
        so.is_calibrated = False
        with self.assertRaises(Trouble):
            self.reader("so101", 5).poll(so, "serial", 1)
        with self.assertRaises(ValueError):
            setups._yam(None, {})


class AdditionalSDK(unittest.TestCase):
    def test_rich_lite6_report_decoded_by_vendor(self):
        import struct

        try:
            from xarm.x3.report import ReportDataStructure
        except ImportError:
            self.skipTest("Optional UFACTORY Python SDK")
        data = bytearray(500)
        struct.pack_into(">IB", data, 0, len(data), 2)
        data[88] = 63
        data[145:147] = bytes([9, 6])
        arm = xarm()
        arm.report_data = ReportDataStructure.create(30002)
        arm.report_data.update(bytes(data))
        reader = readback.Reader("lite6", "L6", [(-2.0, 2.0)] * 6, 0.1)
        self.assertFalse(reader.poll(arm, "L6", 0).simulation)
        with self.assertRaises(Trouble):
            reader.poll(arm, "L6", 0.02)
        self.assertTrue(reader.stopped)
        with self.assertRaises(Trouble):
            readback.Reader("xarm6", "L6", [(-2.0, 2.0)] * 6, 0.1).poll(arm, "L6", 0)

    def test_disconnected_or_silent_reader_cannot_resurrect(self):
        rig = xarm(robot_type=9)
        for serial, stamp, device in [
            ("wrong", 0.01, rig),
            ("L6", 0.3, rig),
            ("L6", 0.01, None),
            ("L6", 0.01, xarm(robot_type=9, error_code=1)),
        ]:
            reader = readback.Reader("lite6", "L6", [(-3.0, 3.0)] * 6, 0.1)
            reader.poll(rig, "L6", 0)
            with self.assertRaises(Trouble):
                reader.poll(device, serial, stamp)
            with self.assertRaises(Trouble):
                reader.poll(xarm(robot_type=9), "L6", 0.02)
