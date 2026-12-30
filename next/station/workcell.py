"""Read-only handoff from an existing job runner. No device discovery, shell or motion commands."""
import math
import re
import time

from .files import Trouble, read_json, write_json
from .manufacturer import Controller
from .timing import Clock, TTL
from .robot_check import publish_status, take_request

NETWORK = ("ur5e", "ur10e", "xarm6")
SUPPORTED = NETWORK + ("anvil", "i2rt", "nexarm")
LABELS = ("tool", "fixture", "program")
UR_OUTPUTS = {"timestamp": "DOUBLE", "actual_q": "VECTOR6D", "tcp_offset": "VECTOR6D",
              "payload": "DOUBLE", "robot_mode": "INT32", "safety_status": "INT32",
              "robot_status_bits": "UINT32", "runtime_state": "UINT32"}


def label(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 ._+-]{0,79}", value))


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


def vector(value, size):
    return isinstance(value, (list, tuple)) and len(value) == size and all(number(x) for x in value)


def valid(p):
    plan = p.get("workcell")
    if p.get("driver") in NETWORK and (p.get("armCount", 1) != 1 or not plan):
        return False
    if "workcell" not in p:
        return True
    return (p.get("driver") in SUPPORTED and isinstance(plan, dict)
            and set(plan) == {*LABELS, "grams", "tcp"} and all(label(plan[k]) for k in LABELS)
            and type(plan["grams"]) is int and 0 <= plan["grams"] < 2**53 and vector(plan["tcp"], 3))


def subscribe_ur(client):
    """On a dedicated, already connected UR RTDE client, start only the output subscription."""
    version = client.get_controller_version()
    if not version or version[0] != 5 or type(version[1]) is not int or version[1] < 6:
        raise ValueError("Use PolyScope 5.6 or later in the 5.x series with the required outputs.")
    if not client.send_output_setup(list(UR_OUTPUTS), list(UR_OUTPUTS.values()), frequency=5) or not client.send_start():
        raise ValueError("The controller did not start the RTDE output stream.")


def ur_reading(driver, client, model):
    # PolyScope 5 Dashboard 'get robot model' omits the e on some versions.
    if model not in (driver.upper()[:-1], driver[:-1].upper()+"e"):
        raise ValueError("Wrong Universal Robots model.")
    packet = client.receive()
    if (not packet or not number(packet.timestamp) or not vector(packet.actual_q, 6)
            or not vector(packet.tcp_offset, 6) or type(packet.robot_status_bits) is not int
            or any(type(x) is not int for x in (packet.robot_mode, packet.safety_status, packet.runtime_state))):
        raise ValueError("Incomplete RTDE output.")
    fault = (packet.robot_mode != 7 or packet.safety_status not in (1, 2)
             or not packet.robot_status_bits & 1 or packet.runtime_state not in (1, 2))
    return packet.timestamp, packet.payload, [x * 1000 for x in packet.tcp_offset[:3]], fault, False, list(packet.actual_q), "rad"


def xarm_reading(arm, family="xarm6"):
    """SDK 1.18.18 rich reports. Older short frames default simulation to false, so reject them."""
    identity = {"xarm6": 6, "lite6": 9}.get(family)
    if not identity:
        raise ValueError("Unknown UFACTORY family.")
    data = arm.report_data
    stamp = arm._arm._last_report_time
    if (arm.connected is not True or arm._arm._report_type != "rich" or not number(stamp)
            or not 0 <= time.monotonic() - stamp <= 2 or data.data_size < 417
            or data.robot_axis != 6 or data.robot_type != identity or data._is_simulation_robot not in (0, 1)
            or not vector(data.actual_joint_angle, 7) or not vector(data.tcp_offset, 6)
            or not vector(data.tcp_payload, 4)):
        raise ValueError(f"Need a recent {'xArm 6' if identity == 6 else 'Lite 6'} type {identity} rich report with simulation status.")
    fault = (data.state not in (1, 2) or data.mode not in (0, 1, 4, 5, 6, 7)
             or data.error_code != 0 or data.warn_code != 0 or data.motor_enable_status & 63 != 63)
    return stamp, data.tcp_payload[0], data.tcp_offset[:3], fault, data.is_simulation_robot, list(data.actual_joint_angle[:6]), "native"


class Runner(Controller):
    """Import inside the trusted external program. tick reads status, never starts a job."""
    drivers = SUPPORTED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan = read_json(self.folder / "station.json")["equipment"].get("workcell")
        if not self.plan or self.profile["driver"] not in SUPPORTED:
            raise ValueError("Assign a job program check first.")
        self._clock = Clock()
        self._previous = None
        self._running = self._finished = None
        self.path = self.folder / ("robot-status.json" if self.profile["driver"] in NETWORK else "work-status.json")

    def tick(self, inspect, *, client=None):
        """Call from a non-real-time loop. inspect returns the current program and service facts."""
        driver = self.profile["driver"]
        try:
            # For the existing readers, leave the manufacturer request to their own controller.
            current = read_json(self.folder / "station.json")
            if (current.get("name") != self.job or current["equipment"].get("workcell") != self.plan
                    or current["equipment"]["id"] != self.setup or current["equipment"]["driver"] != driver):
                raise ValueError("Assignment changed.")
            # Job transitions can be shorter than the ordinary controller polling interval.
            reply = take_request(self.folder, self.profile) if driver in NETWORK else None
            start = time.time()
            live = inspect()
            phase = live["phase"]
            if (phase not in ("ready", "running", "completed", "failed") or type(live["simulated"]) is not bool
                    or not all(label(live[k]) for k in (*LABELS, "asset"))
                    or not number(live["at"]) or not 0 <= time.time()-live["at"] <= 3):
                raise ValueError("Need a fresh, identified job report.")
            row = dict(id=self.setup, driver=driver, job=self.job, at=start, connection=self.connection,
                       connected=True, sim=live["simulated"], fault=phase == "failed")
            if driver in NETWORK:
                if type(live["checked"]) is not bool:
                    raise ValueError("Supply the actual manufacturer check result.")
                if driver == "xarm6":
                    sample = xarm_reading(client)
                else:
                    sample = ur_reading(driver, client, live["model"])
                stamp, kg, tcp, fault, sim, joints, unit = sample
                if not number(kg) or kg < 0 or not vector(tcp, 3) or type(sim) is not bool:
                    raise ValueError("Missing tool or simulation reading.")
                if self._previous is not None and stamp <= self._previous:
                    raise ValueError("Controller output stopped or restarted. Reconnect the reader.")
                self._previous = stamp
                row.update(sim=row["sim"] or sim, fault=row["fault"] or fault, calibrated=live["checked"])
                if reply:
                    row["reply_to"] = reply
                if "movement" in live:
                    row["movement"] = live["movement"]
                if "protection" in live:
                    row["protection"] = live["protection"]
            else:
                kg, tcp = live["kg"], live["tcp"]
                joints, unit = live.get("joints"), live.get("jointUnit")
            if joints is not None or "gripper" in live or "jointLimits" in live:
                from .equipment import measurements
                row["measurements"] = measurements(joints, unit, live.get("gripper"), live.get("jointLimits"))
            if (not number(kg) or kg < 0 or not vector(tcp, 3) or not 0 <= time.time()-start <= 3
                    or not 0 <= time.time()-live["at"] <= 3):
                raise ValueError("Tool or program readings are incomplete or stale.")
            row["actual"] = {**{k: live[k] for k in LABELS}, "grams": round(kg*1000),
                             "tcp": [round(x, 3) for x in tcp]}
            row.update(asset=live["asset"], phase=phase)
            if "protection" in row:
                row["at"] = time.time()
            attempt = live.get("attempt")
            if phase in ("running", "completed") and not label(attempt):
                raise ValueError("Identify the current attempt.")
            # Only a continuous observed transition, never a replay of 'done' at startup.
            active = self._running
            key = (live["asset"], attempt)
            if (row["sim"] or row["fault"] or row["actual"] != self.plan or row.get("calibrated") is False
                    or start - getattr(self, "_seen", start) > TTL):
                self._running = self._finished = None
            elif phase == "running":
                self._running, self._finished = key, None
            elif phase == "completed" and self._running == key:
                self._running, self._finished = None, key
            elif phase != "completed" or self._finished != key:
                self._running = self._finished = None
            self._seen = start
            if self._finished:
                row["completed"] = attempt
            # Keep transitions in the same atomic status as the checked installation.
            # Timing is optional. It must never establish calibration or hide a fault.
            row["timing"] = None  # Older readers omit this field, even on good observations.
            if phase == "failed" and not attempt and active and active[0] == live["asset"]:
                attempt = active[1]  # A program failure interrupts that session's open job.
            if (not row["sim"] and (not row["fault"] or phase == "failed") and row["actual"] == self.plan
                    and row.get("calibrated") is not False and (phase == "ready" or label(attempt))):
                source = self.job, self.setup, driver, self.connection, live["asset"]
                try:
                    row["timing"] = self._clock.sample(source, phase, attempt, live["at"])
                except ValueError:
                    self._clock = Clock()
            else:
                self._clock = Clock()
            if driver in NETWORK:
                publish_status(self.folder, row)
            else:
                write_json(self.path, row, private=True)
            return True
        except Exception:
            self.disconnect()
            raise

    def disconnect(self):
        self._clock = Clock()
        self._running = self._finished = None
        current = read_json(self.path)
        if isinstance(current, dict) and current.get("connection") == self.connection:
            write_json(self.path, {}, private=True)

    def report(self, inspect):
        raise ValueError("Use Runner.tick to read the assigned program.")


def evaluate(station, p, data):
    if (not isinstance(data, dict) or data.get("job") != station.facts.get("name")
            or data.get("id") != p["id"] or data.get("driver") != p["driver"]
            or not number(data.get("at")) or not 0 <= time.time()-data["at"] <= TTL
            or data.get("connected") is not True or not label(data.get("asset"))
            or not label(data.get("connection"))):
        return {"state": "offline"}
    if data.get("sim") is not False:
        return {"state": "simulation"}
    if data.get("fault") is not False or data.get("phase") not in ("ready", "running", "completed"):
        return {"state": "fault"}
    actual = data.get("actual")
    if not isinstance(actual, dict) or not valid(dict(p, workcell=actual)):
        return {"state": "offline"}
    wrong = [k for k, v in p["workcell"].items() if actual[k] != v]
    if wrong:
        return {"state": "mismatch", "fields": wrong}
    return {"state": "trial", "phase": data["phase"]}


def status(station, p, data=None):
    file = "robot-status.json" if p["driver"] in NETWORK else "work-status.json"
    if data is None:
        data = read_json(station.home / file)
    result = evaluate(station, p, data)
    if result["state"] != "trial":
        return result
    # Bind a local review to the actual device, approved setup and assigned camera layout.
    key = [station.facts["name"], p["id"], p["driver"], data["asset"], p["workcell"], station.views()]
    from . import qualification
    grant = qualification.grant(station)
    if grant and grant.get("hardware")==p["id"]:
        from . import production, fullshift
        profile=(read_json(station.home / production.REPORT) or {}).get("profile") or {}
        if ((grant.get("asset") and grant["asset"] != data["asset"])
            or (grant.get("qualified") and not profile.get("qualification"))
            or grant.get("link") != (fullshift.link(station) or {}).get("id")
            or profile.get("asset")!=data["asset"] or profile.get("hardware")!=p["id"]
            or profile.get("job")!=station.facts["name"] or grant.get("recipe")!=production.recipe(profile)):
            return {"state":"mismatch","fields":["program"]}
        # This indicates a program match only. The first actual output is
        # recorded and scored as part of the unpaid test.
        return dict(result,state="commissioning")
    reviewed = read_json(station.home / "site-trial.json")
    if isinstance(reviewed, dict) and reviewed.get("key") == key and reviewed.get("passed") is True:
        result["state"] = "matched"
    elif data["phase"] == "completed" and label(data.get("completed")):
        if (isinstance(reviewed, dict) and reviewed.get("key") == key
                and reviewed.get("attempt") == data["completed"] and reviewed.get("passed") is False):
            return dict(result, rejected=True)
        result["attempt"] = data["completed"]
        result["session"] = data["connection"]
    return result


def save_review(station, p, body):
    result = status(station, p)
    by = body.get("by")
    if (result.get("state") != "trial" or not result.get("attempt") or body.get("attempt") != result["attempt"]
            or body.get("session") != result["session"] or not isinstance(by, str)
            or not 1 <= len(by.strip()) <= 80 or not by.isprintable() or type(body.get("passed")) is not bool):
        raise Trouble("Check the current trial and enter the reviewer's name.")
    file = "robot-status.json" if p["driver"] in NETWORK else "work-status.json"
    data = read_json(station.home / file)
    if (evaluate(station, p, data)["state"] != "trial" or data.get("connection") != result["session"]
            or data.get("completed") != result["attempt"]):
        raise Trouble("The trial changed. Review it again.")
    key = [station.facts["name"], p["id"], p["driver"], data["asset"], p["workcell"], station.views()]
    row = dict(key=key, by=by.strip(), at=time.time(), passed=body["passed"], attempt=result["attempt"])
    write_json(station.home / "site-trial.json", row, private=True)
    station.note("Physical trial reviewed.", hardware=p["id"], passed=row["passed"], by=row["by"], attempt=row["attempt"])
