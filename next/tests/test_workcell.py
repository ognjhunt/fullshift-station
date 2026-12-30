"""Offline controller fixtures. Never opens a robot, USB device or physical camera."""
import os
import socket
import struct
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
from unittest import skipUnless
from importlib.util import find_spec

from .bench import Bench
from station import hardware, workcell
from station.files import Trouble, read_json, write_json

PLAN = dict(tool="Grip-A", program="Pack-v3", fixture="Tray-2", grams=450, tcp=[0, -2, 51])
JOB = "FS-ABCDEF012345"


def packet(**changes):
    base = dict(timestamp=12., actual_q=[0]*6, tcp_offset=[0, -.002, .051, 0, 0, 0], payload=.45,
                robot_mode=7, safety_status=1, robot_status_bits=1, runtime_state=1)
    return SimpleNamespace(**{**base, **changes})


def xarm(*, age=0, **changes):
    data = dict(robot_axis=6, robot_type=6, data_size=500, state=2, mode=0, motor_enable_status=63,
                error_code=0, warn_code=0, actual_joint_angle=[0]*7, tcp_offset=[0,-2,51,0,0,0],
                tcp_payload=[.45,0,0,0], is_simulation_robot=False, _is_simulation_robot=0)
    return SimpleNamespace(connected=True, report_data=SimpleNamespace(**{**data, **changes}),
                           _arm=SimpleNamespace(_report_type="rich", _last_report_time=time.monotonic()-age))


class Installation(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=JOB)
        env.start()
        self.addCleanup(env.stop)
        self.home = self.station.home
        with self.station.edit() as facts:
            facts["name"] = JOB
        self.p = dict(id="HW-000000000001", name="Fixture", driver="ur5e", views=["main"], workcell=PLAN)
        self.assign()

    def assign(self, **changes):
        self.p.update(changes)
        hardware.assign(self.station, self.p)
        self.runner = workcell.Runner(JOB, self.p["id"], folder=self.home)

    def tick(self, client=None, **changes):
        live = dict(PLAN, asset="Workcell-A", model="UR5", phase="ready", at=time.time(),
                    simulated=False, checked=True, kg=.45)
        self.runner.tick(lambda: {**live, **changes}, client=client or SimpleNamespace(receive=packet))

    def check(self):
        self.do("hardware.check", id=self.p["id"])
        return hardware.report(self.station)

    def test_proof(self):
        self.cameras("main")
        self.station.live["main"] = "on"
        pos = hardware.positions(self.station)
        pos["checked"]["main"] = True
        write_json(self.home / "alignment.json", dict(key=pos["key"], features={"main": {}}))
        self.tick(phase="completed", attempt="old")
        self.assertEqual(self.check()["cell"], "trial")
        self.assertNotIn("attempt", hardware.state(self.station)["cell"])
        def run(attempt, n):
            for i, phase in enumerate(("running", "completed")):
                self.tick(SimpleNamespace(receive=lambda: packet(timestamp=n+i)), phase=phase, attempt=attempt)
            row = self.check()
            self.assertTrue(row["verified"])
            self.assertEqual(row["cell"], "trial")
            self.assertNotIn("asset", str(row))
            self.assertNotIn(attempt, str(row))
            return dict(id=self.p["id"], by="Test Reviewer", attempt=attempt, session=self.runner.connection)
        trial = run("bad-case", 20)
        with self.assertRaises(Trouble):
            self.do("hardware.reviewTrial", passed=True, **dict(trial, session="different"))
        self.do("hardware.reviewTrial", passed=False, **trial)
        with self.assertRaises(Trouble):
            self.do("hardware.reviewTrial", passed=True, **trial)
        trial = run("good-case", 30)
        self.do("hardware.reviewTrial", passed=True, **trial)
        self.assertEqual(self.check()["cell"], "matched")
        self.tick(SimpleNamespace(receive=lambda: packet(timestamp=40)), asset="Other-asset")
        self.assertEqual(self.check()["cell"], "trial")
        self.runner.disconnect()
        self.assertEqual(self.check()["arm"], "offline")

    def test_shared_equipment_interface_and_untrusted_readings(self):
        from station import equipment
        limits = [[-2,2]]*6
        self.tick(gripper={"unit":"mm","value":32}, jointLimits=limits)
        data = equipment.snapshot(self.station)
        self.assertEqual(data["position"],[0]*6)
        self.assertEqual(data["positionUnit"], "rad")
        self.assertEqual(data["gripper"]["value"],32)
        self.assertEqual(data["limits"],limits)
        self.assertEqual(data["controller"]["phase"],"ready")
        self.assertEqual(data["completedActions"],[])
        self.tick(SimpleNamespace(receive=lambda:packet(timestamp=14)),phase="running",attempt="private-order")
        self.tick(SimpleNamespace(receive=lambda:packet(timestamp=15)),phase="completed",attempt="private-order")
        observed = equipment.snapshot(self.station)
        self.assertEqual(len(observed["completedActions"]),1)
        self.assertNotIn("private-order", str(observed))
        self.assertNotIn("Workcell-A", str(observed))
        self.tick(SimpleNamespace(receive=lambda:packet(timestamp=16)), simulated=True)
        data = equipment.snapshot(self.station)
        self.assertEqual(data["faults"],["simulation"])
        self.assertIsNone(data["position"])
        self.assertFalse(data["completedActions"])
        for values in (dict(gripper={"unit":"mm","value":float("nan")}),dict(joints=[0],unit="unspecified"),
                       dict(joints=[1,2],unit="rad",limits=[[4,2],[1,3]])):
            with self.assertRaises(ValueError):
                equipment.measurements(**values)

    def test_ur10e(self):
        self.assign(driver="ur10e")
        with self.assertRaises(ValueError):
            self.tick(model="UR5")
        self.tick(model="UR10e")
        self.assertTrue(self.check()["verified"])
        with self.assertRaises(ValueError):
            self.tick(model="UR10e")  # repeated controller timestamp
        self.assertFalse(self.check()["verified"])

    def test_ur_rejections(self):
        for i, (signal, expected) in enumerate([
                (dict(simulated=True), "sim"), (dict(checked=False), "check"), (dict(phase="failed"), "fault")]):
            self.tick(SimpleNamespace(receive=lambda: packet(timestamp=i)), **signal)
            row = self.check()
            self.assertEqual(row["arm"], expected)
            self.assertFalse(row["verified"])
        self.tick(SimpleNamespace(receive=lambda: packet(timestamp=4, safety_status=3)))
        self.assertEqual(self.check()["arm"], "fault")
        self.tick(SimpleNamespace(receive=lambda: packet(timestamp=5, payload=1)), fixture="Other")
        self.assertEqual(self.check()["cell"], "mismatch")
        self.assertEqual(set(hardware.state(self.station)["cell"]["fields"]), {"fixture", "grams"})
        with self.assertRaises(ValueError):
            self.tick(at=time.time()-10)
        self.assertEqual(self.check()["cell"], "offline")

    def test_xarm_and_old_reports(self):
        self.assign(driver="xarm6")
        # On Windows two consecutive calls can share a clock tick. Model distinct sensor samples explicitly.
        first = xarm(age=.4)
        self.tick(first)
        self.assertTrue(self.check()["verified"])
        with self.assertRaisesRegex(ValueError, "Controller output stopped"):
            self.tick(first)
        self.tick(xarm(age=.2, is_simulation_robot=True, _is_simulation_robot=1))
        self.assertEqual(self.check()["arm"], "sim")
        self.tick(xarm(error_code=1))
        self.assertEqual(self.check()["arm"], "fault")
        for arm in (xarm(age=3), xarm(data_size=245), xarm(robot_type=9), xarm(robot_axis=7), xarm(tcp_payload=[float("nan")]*4)):
            with self.assertRaises(ValueError):
                self.tick(arm)
            self.assertFalse(self.check()["verified"])

    def test_yam_and_nexarm_keep_independent_checks(self):
        for driver in ("i2rt", "nexarm", "anvil"):
            self.assign(driver=driver)
            self.tick(program="Other")
            self.assertEqual(workcell.status(self.station, self.p)["state"], "mismatch")
            self.tick(simulated=True)
            self.assertEqual(workcell.status(self.station, self.p)["state"], "simulation")
            self.tick()
            self.assertEqual(workcell.status(self.station, self.p)["state"], "trial")
            self.assertFalse((self.home / "robot-status.json").exists())
            self.runner.disconnect()

    def test_invalid_plan(self):
        for plan in (None, dict(PLAN, tcp=[0]), dict(PLAN, grams=True), dict(PLAN, program="http://example.com")):
            self.assertFalse(workcell.valid(dict(self.p, workcell=plan)))
        self.assertFalse(workcell.valid(dict(self.p, armCount=2)))

    @skipUnless(find_spec("xarm"), "Install the UFACTORY SDK for the real report decoder")
    def test_ufactory_sdk_decoder(self):
        from xarm.x3.report import ReportDataStructure
        self.assign(driver="xarm6")
        report = ReportDataStructure.create(30002)
        data = bytearray(500)
        struct.pack_into(">IB", data, 0, len(data), 2)
        data[88] = 63
        data[145:147] = bytes([6,6])
        struct.pack_into("<6f", data, 91, 0,-2,51,0,0,0)
        struct.pack_into("<f", data, 115, .45)
        for sim in (0,1):
            data[314] = sim
            report.update(bytes(data))
            arm = xarm(age=.2 if not sim else 0)
            arm.report_data = report
            self.tick(arm)
            status = self.check()
            self.assertEqual(status["arm"], "sim" if sim else "online")
            self.assertEqual(status["cell"], "simulation" if sim else "trial")

    @skipUnless(find_spec("rtde"), "Install Universal Robots RTDE library for the loopback test")
    def test_ur_library_on_loopback(self):
        self._roundtrip("UR5e")

    @skipUnless(find_spec("rtde"), "Install Universal Robots RTDE library for the loopback test")
    def test_ur10e_library_on_loopback(self):
        self.assign(driver="ur10e")
        self._roundtrip("UR10e")

    def _roundtrip(self, reported):
        from rtde.rtde import RTDE
        seen = []
        receive = threading.Event()
        def respond():
            with listener.accept()[0] as peer:
                peer.settimeout(4)
                def send(cmd, content):
                    peer.sendall(struct.pack(">Hc",len(content)+3,cmd)+content)
                while True:
                    head = peer.recv(3, socket.MSG_WAITALL)
                    if not head:
                        return
                    size, cmd = struct.unpack(">Hc",head)
                    body = peer.recv(size-3, socket.MSG_WAITALL) if size > 3 else b""
                    seen.append(cmd)
                    if cmd == b"V":
                        send(cmd, b"\x01")
                    elif cmd == b"v":
                        send(cmd, struct.pack(">IIII", 5, 23, 0, 4))
                    elif cmd == b"O":
                        seen.append(body[8:].decode())
                        send(cmd, b"\x01"+",".join(workcell.UR_OUTPUTS.values()).encode())
                    elif cmd == b"S":
                        send(cmd, b"\x01")
                        receive.wait(5)
                        for i in range(5):
                            try:
                                send(b"U",struct.pack(">B14diiII",1,12+i,*([0]*6),0,-.002,.051,0,0,0,.45,7,1,1,1))
                            except OSError:
                                return
                            time.sleep(.05)
                        return
                    else:
                        return
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen()
            thread = threading.Thread(target=respond,daemon=True)
            thread.start()
            client = RTDE(*listener.getsockname())
            try:
                client.connect()
                workcell.subscribe_ur(client)
                receive.set()
                self.tick(client, model=reported)
                self.assertTrue(self.check()["verified"])
                self.assertEqual(self.check()["cell"],"trial")
            finally:
                client.disconnect()
                thread.join(2)
        self.assertEqual(seen,[b"V",b"v",b"O",",".join(workcell.UR_OUTPUTS),b"S"])
