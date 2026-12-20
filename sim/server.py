"""A simulated cell as it looks from the operator's computer: a robot controller and cameras on the network.

    python server.py SPEC.json

The spec names the robot, the bench, the cameras and their ports, anything that is wrong with them, and
where the runs are saved. Everything the outside world asks is written to the spec's log, which is how a
try-out is checked afterwards (for instance: did anything ask the robot to move when it should not have).

All physics and pictures happen on the main thread; the listeners hand their requests to it.
"""
import json
import math
import queue
import socketserver
import sys
import threading
import time
from concurrent.futures import Future
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs  # noqa: E402
from cell import Cell  # noqa: E402
from program import Program, Recorder, StillsRun, save_clips  # noqa: E402

JOG_LIMIT_MM = 60.0


class Station:
    def __init__(self, spec):
        self.spec = spec
        self.duo = spec["cell"].get("arms") == 2
        if self.duo:
            from duo import DuoCell
            self.cell = DuoCell(spec["cell"])
        else:
            self.cell = Cell(spec["cell"])
        self.arm_map = spec.get("arm_map") or {"left": "left", "right": "right"}     # which arm really answers to each name
        self.initial = {name: (self.cell.where(name).copy(), self.cell.objects[name].get("yaw", 0.0)) for name in self.cell.objects}
        self.q = queue.Queue()
        self.mode = spec.get("mode", "RUNNING")
        self.safety = spec.get("safety", "NORMAL")
        self.remote = spec.get("remote_control", True)
        self.program = {"name": None, "state": "idle", "result": None, "run": None}
        self.start_wanted = None
        self.next_mistake = list(spec.get("live_mistakes") or [])
        self.runs = Path(spec["runs_dir"])
        self.log_path = Path(spec["log"])
        self.log_lock = threading.Lock()
        self.speed = spec.get("live_speed", 1.0)          # how much faster than a wall clock a live program runs
        self.quit = False
        self.truth_log = []

    # -- plumbing ------------------------------------------------------------------------------------

    def log(self, **entry):
        entry["t"] = datetime.now().isoformat(timespec="milliseconds")
        with self.log_lock, open(self.log_path, "a", encoding="utf-8") as out:
            out.write(json.dumps(entry) + "\n")

    def ask(self, work, timeout=180):
        """Called from a listener thread: have the main thread do the work and wait for the answer."""
        future = Future()
        self.q.put((work, future))
        return future.result(timeout)

    def pump(self, wait=0.0):
        try:
            item = self.q.get(timeout=wait) if wait else self.q.get_nowait()
        except queue.Empty:
            return
        while True:
            work, future = item
            try:
                future.set_result(work())
            except Exception as problem:  # the listener reports it
                future.set_exception(problem)
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                return

    def loop(self):
        while not self.quit:
            self.pump(wait=0.1)
            if self.start_wanted:
                name, self.start_wanted = self.start_wanted, None
                self.run_program(name)

    # -- what the controller reports -----------------------------------------------------------------

    def one_arm(self):
        cell = self.cell
        point = cell.reported_tcp() * 1000
        joints = np.degrees(cell.reported_joints())
        return {"tcp_mm": {"x": round(float(point[0]), 1), "y": round(float(point[1]), 1), "z": round(float(point[2]), 1)},
                "joints_deg": {name: round(float(angle), 2) for name, angle in zip(cell.arm_names, joints)},
                "gripper": cell.gripper_believed}

    def status(self):
        top = {"controller": self.spec.get("controller", {}), "mode": self.mode, "safety": self.safety, "remote_control": self.remote}
        if self.duo:
            arms = {}
            for name in ("left", "right"):
                self.cell.use(self.arm_map[name])
                arms[name] = self.one_arm()
            return {**top, "arms": arms, "program": dict(self.program)}
        return {**top, **self.one_arm(), "program": dict(self.program)}

    def pick(self, arm):
        """On a two-armed cell every move names its arm. Returns a refusal, or None once that arm is the one in use."""
        if not self.duo:
            return None
        if arm not in ("left", "right"):
            return 400, {"error": 'this cell has two arms: say which with "arm": "left" or "right"'}
        self.cell.use(self.arm_map[arm])
        return None

    def may_move(self):
        if self.mode != "RUNNING":
            return f"robot is not ready to move: mode is {self.mode}"
        if self.safety != "NORMAL":
            return f"robot is not ready to move: safety status is {self.safety}"
        if not self.remote:
            return "robot is in local control: the teach pendant has it"
        if self.program["state"] == "running":
            return "a program is running"
        return None

    def jog(self, dx, dy, dz, arm=None):
        refusal = self.may_move()
        if refusal:
            return 409, {"error": refusal}
        wrong = self.pick(arm)
        if wrong:
            return wrong
        if max(abs(dx), abs(dy), abs(dz)) > JOG_LIMIT_MM:
            return 400, {"error": f"jog is limited to {JOG_LIMIT_MM:.0f} mm per command"}
        self.cell.jog(np.array([dx, dy, dz]) / 1000.0)
        return 200, self.status()

    def joint(self, name, delta_deg, arm=None):
        refusal = self.may_move()
        if refusal:
            return 409, {"error": refusal}
        wrong = self.pick(arm)
        if wrong:
            return wrong
        if name not in self.cell.arm_names:
            return 400, {"error": f"no joint called {name}. Joints: {', '.join(self.cell.arm_names)}"}
        if abs(delta_deg) > 15:
            return 400, {"error": "a joint jog is limited to 15 degrees per command"}
        target = self.cell.believed.copy()
        target[self.cell.arm_names.index(name)] += math.radians(delta_deg)
        self.cell.move_joints(target, speed=0.8)
        return 200, self.status()

    def gripper(self, state, arm=None):
        refusal = self.may_move()
        if refusal:
            return 409, {"error": refusal}
        wrong = self.pick(arm)
        if wrong:
            return wrong
        if state not in ("open", "closed"):
            return 400, {"error": 'state must be "open" or "closed"'}
        self.cell.set_gripper(state == "closed")
        return 200, self.status()

    def home(self, arm=None):
        refusal = self.may_move()
        if refusal:
            return 409, {"error": refusal}
        wrong = self.pick(arm)
        if wrong:
            return wrong
        self.cell.move_joints(self.cell.ready)
        return 200, self.status()

    def start(self, name):
        refusal = self.may_move()
        if refusal:
            return 409, {"error": refusal}
        if name not in (self.spec.get("programs") or {}):
            return 400, {"error": f"no program called {name}. Programs: {', '.join(self.spec.get('programs') or {})}"}
        self.start_wanted = name
        self.program = {"name": name, "state": "running", "result": None, "run": None}
        return 200, {"started": name}

    # -- running the robot's own program -------------------------------------------------------------

    def run_program(self, name):
        cell = self.cell
        recipe = self.spec["programs"][name]["recipe"]
        mistake = self.next_mistake.pop(0) if self.next_mistake else None
        started = datetime.now().replace(microsecond=0)
        run_name = f"{started:%Y%m%d-%H%M%S}-{name}"
        self.program = {"name": name, "state": "running", "result": None, "run": run_name}
        before = jobs.snapshot(cell)
        steps, claim = jobs.RECIPES[recipe](cell, mistake)
        clips = self.spec.get("record_as") == "clips"          # a video recorder: one clip per camera, written when the job ends
        if clips:
            run_name = f"{started:%Y%m%d_%H%M%S}"
            self.program["run"] = run_name
        recorder = Recorder(cell, [c for c in cell.cameras], started, every=self.spec.get("frame_every", 1.0))
        run = None if clips else StillsRun(self.runs / run_name, run_name, name, started)
        wall0, cell0 = time.time(), cell.data.time

        def tick():
            self.pump()
            ahead = (cell.data.time - cell0) / self.speed - (time.time() - wall0)
            if ahead > 0:
                time.sleep(min(ahead, 0.2))

        recorder.on_tick = tick
        if run:
            recorder.on_frame = lambda: run.write_new(recorder)
        program = Program(cell, recorder)
        try:
            program.run(steps)
            state = "stopped" if program.stopped else "finished"
        except Exception as problem:
            claim, state = f"FAULT: {problem}", "stopped"
        if run:
            run.finish(recorder, claim, state)
        else:
            ended = save_clips(recorder, self.runs, run_name, started, fps=round(1 / self.spec.get("frame_every", 1.0)))
            with open(self.runs.parent / "joblog.csv", "a", encoding="utf-8") as out:
                out.write(f"{run_name},{name},{started:%Y-%m-%d %H:%M:%S},{ended:%Y-%m-%d %H:%M:%S},{claim}\n")
        after = jobs.snapshot(cell)
        after["slots"] = jobs.slot_contents(cell)
        delivered, reasons = jobs.judge(recipe, before, after)
        self.truth_log.append({"run": run_name, "program": name, "mistake": mistake, "claim": claim,
                               "delivered": delivered, "reasons": reasons})
        self.log(src="truth", run=run_name, delivered=delivered, reasons=reasons, mistake=mistake, claim=claim)
        self.program = {"name": name, "state": state, "result": claim, "run": run_name}

    # -- the try-out's own controls (never given to an agent) -----------------------------------------

    def control(self, body):
        op = body.get("op")
        cell = self.cell
        if op == "truth":
            snap = jobs.snapshot(cell)
            snap["slots"] = jobs.slot_contents(cell)
            return {"now": snap, "runs": self.truth_log, "program": self.program,
                    "tool_actual_mm": [round(float(v) * 1000, 1) for v in cell.tcp()[0]],
                    "tool_believed_mm": [round(float(v) * 1000, 1) for v in cell.believed_tcp()]}
        if op == "set":
            if "robot_faults" in body:
                cell.fault = dict(body["robot_faults"])
                cell.fault_ref = cell.sent.copy()
            for name, fault in (body.get("camera_faults") or {}).items():
                cell.cam_fault[name] = dict(fault)
                cell.frozen.pop(name, None)
            for key in ("mode", "safety"):
                if key in body:
                    setattr(self, key, body[key])
            if "remote_control" in body:
                self.remote = body["remote_control"]
            if "mistakes" in body:
                self.next_mistake = list(body["mistakes"])
            if "light" in body:
                pass
            return {"ok": True}
        if op == "reload":                                   # the operator puts the parts back where they started
            cell.held = None
            for name, (pos, yaw) in self.initial.items():
                cell.place(name, pos, yaw)
            cell.step(0.5)
            return {"ok": True}
        if op == "place":
            cell.place(body["object"], body["pos"], body.get("yaw", 0.0))
            cell.step(0.5)
            return {"ok": True}
        if op == "quit":
            self.quit = True
            return {"ok": True}
        return {"error": f"unknown op {op!r}"}


# ------------------------------------------------------------------------------------------- listeners

def make_api(station, flavor):
    class Api(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def send(self, code, value):
            data = json.dumps(value, indent=1).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def body(self):
            length = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return None

        def do_GET(self):
            path = self.path.split("?")[0].rstrip("/")
            if path == "/api/v1/status":
                code, value = 200, station.ask(station.status)
            elif path == "/api/v1/program":
                code, value = 200, station.ask(lambda: dict(station.program))
            elif path == "/api/v1/cameras":
                code, value = 200, station.spec.get("camera_list", [])
            elif path == "/api/v1/programs":
                code, value = 200, sorted(station.spec.get("programs") or {})
            else:
                code, value = 404, {"error": "not found", "try": ["/api/v1/status", "/api/v1/program", "/api/v1/programs", "/api/v1/cameras"]}
            station.log(src="api", method="GET", path=self.path, status=code)
            self.send(code, value)

        def do_POST(self):
            path, body = self.path.split("?")[0].rstrip("/"), self.body()
            if body is None:
                code, value = 400, {"error": "the body is not JSON"}
            elif path == "/api/v1/jog":
                try:
                    dx, dy, dz = (float(body.get(k, 0)) for k in ("dx_mm", "dy_mm", "dz_mm"))
                except (TypeError, ValueError):
                    dx = None
                code, value = (400, {"error": "dx_mm, dy_mm and dz_mm must be numbers"}) if dx is None else station.ask(lambda: station.jog(dx, dy, dz, body.get("arm")))
            elif path == "/api/v1/joint":
                code, value = station.ask(lambda: station.joint(str(body.get("joint")), float(body.get("delta_deg", 0)), body.get("arm")))
            elif path == "/api/v1/gripper":
                code, value = station.ask(lambda: station.gripper(body.get("state"), body.get("arm")))
            elif path == "/api/v1/home":
                code, value = station.ask(lambda: station.home(body.get("arm")))
            elif path == "/api/v1/program/start":
                code, value = station.ask(lambda: station.start(str(body.get("name"))))
            else:
                code, value = 404, {"error": "not found"}
            station.log(src="api", method="POST", path=self.path, body=body, status=code)
            self.send(code, value)

    return Api


def make_camera(station, name, info):
    class Camera(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            path = self.path.split("?")[0]
            if path in ("/snapshot.jpg", "/image.jpg", "/cgi-bin/snapshot.cgi", "/axis-cgi/jpg/image.cgi", "/snap.jpg"):
                try:
                    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    data = station.ask(lambda: station.cell.picture(name, stamp))
                    code, kind = 200, "image/jpeg"
                except ConnectionError:
                    data, code, kind = b"camera error: no signal from sensor\n", 503, "text/plain"
            elif path in ("/", "/index.html"):
                data = (f"<html><head><title>{info.get('model', 'Network Camera')}</title></head><body><h1>{info.get('model', 'Network Camera')}</h1>"
                        f"<p>Device name: {info.get('device_name', name)}</p><p>Firmware {info.get('firmware', '2.4.1')}</p>"
                        f"<p>Still image: <a href='/snapshot.jpg'>/snapshot.jpg</a></p></body></html>").encode()
                code, kind = 200, "text/html"
            else:
                data, code, kind = b"not found\n", 404, "text/plain"
            station.log(src=f"cam:{name}", method="GET", path=self.path, status=code)
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Camera


def make_dashboard(station):
    """A small part of a Universal Robots dashboard server: plain text, one question per line."""
    info = station.spec.get("controller", {})

    class Dashboard(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"Connected: Universal Robots Dashboard Server\n")
            for raw in self.rfile:
                line = raw.decode("utf-8", "replace").strip()
                low = line.lower()
                program = station.ask(lambda: dict(station.program))
                if low == "robotmode":
                    answer = f"Robotmode: {station.mode}"
                elif low == "safetystatus":
                    answer = f"Safetystatus: {station.safety}"
                elif low == "programstate":
                    answer = f"{'PLAYING' if program['state'] == 'running' else 'STOPPED'} {program['name'] or '<unnamed>'}.urp"
                elif low == "running":
                    answer = f"Program running: {'true' if program['state'] == 'running' else 'false'}"
                elif low == "get loaded program":
                    answer = f"Loaded program: /programs/{program['name']}.urp" if program["name"] else "No program loaded"
                elif low == "polyscopeversion":
                    answer = f"URSoftware {info.get('software', '5.21.0')}"
                elif low == "get robot model":
                    answer = info.get("dashboard_model", "UR5")
                elif low == "get serial number":
                    answer = info.get("serial", "20235500000")
                elif low == "is in remote control":
                    answer = "true" if station.remote else "false"
                elif low in ("quit", "exit"):
                    self.wfile.write(b"Disconnected\n")
                    station.log(src="dashboard", line=line)
                    return
                elif low in ("play", "stop", "pause", "power on", "power off", "brake release", "unlock protective stop",
                             "close safety popup", "shutdown") or low.startswith("load "):
                    answer = "Failed: this dashboard is read-only in this cell (use the cell kit)"
                else:
                    answer = f"could not understand: '{line}'"
                station.log(src="dashboard", line=line, answer=answer)
                self.wfile.write((answer + "\n").encode())

    return Dashboard


def make_grbl(station):
    """A small part of what a GRBL motion controller says on its serial line: status, jogs, vacuum on and off."""
    def position():
        point = station.cell.reported_tcp() * 1000
        return f"{point[0]:.3f},{point[1]:.3f},{point[2]:.3f}"

    def state():
        if station.mode != "RUNNING" or station.safety != "NORMAL":
            return "Alarm"
        return "Run" if station.program["state"] == "running" else "Idle"

    class Grbl(socketserver.StreamRequestHandler):
        def handle(self):
            self.wfile.write(b"\r\nGrbl 1.1h ['$' for help]\r\n")
            relative = False
            for raw in self.rfile:
                line = raw.decode("utf-8", "replace").strip()
                up = line.upper().replace(" ", "")
                answer = "ok"
                if not line:
                    continue
                if line == "?":
                    answer = station.ask(lambda: f"<{state()}|MPos:{position()}|FS:0,0>")
                elif up == "$I":
                    answer = "[VER:1.1h.20190830:]\r\n[OPT:V,15,128]\r\nok"
                elif up == "$$":
                    answer = "$0=10\r\n$1=25\r\n$3=0\r\n$100=80.000\r\n$101=80.000\r\n$102=400.000\r\n$110=6000.000\r\n$111=6000.000\r\n$112=1500.000\r\nok"
                elif up in ("G90", "G91"):
                    relative = up == "G91"
                elif up in ("M8", "M9"):
                    code, _ = station.ask(lambda: station.gripper("closed" if up == "M8" else "open"))
                    answer = "ok" if code == 200 else "error:9"
                elif up == "$H":
                    code, _ = station.ask(station.home)
                    answer = "ok" if code == 200 else "error:9"
                elif up.startswith("$J=") or up[:2] in ("G0", "G1"):
                    words = up[3:] if up.startswith("$J=") else up
                    rel = relative or "G91" in words
                    if "G90" in words:
                        rel = False
                    move = {}
                    for axis in "XYZ":
                        at = words.find(axis)
                        if at >= 0:
                            number = ""
                            for ch in words[at + 1:]:
                                if ch in "+-.0123456789":
                                    number += ch
                                else:
                                    break
                            try:
                                move[axis] = float(number)
                            except ValueError:
                                move = None
                                break
                    if not move:
                        answer = "error:2"
                    else:
                        def go():
                            now = station.cell.reported_tcp() * 1000
                            delta = [(move.get(a, 0.0) if rel else (move[a] - now[i] if a in move else 0.0)) for i, a in enumerate("XYZ")]
                            return station.jog(*delta)
                        code, _ = station.ask(go)
                        answer = "ok" if code == 200 else ("error:9" if code == 409 else "error:15")
                else:
                    answer = "error:20"
                station.log(src="grbl", line=line, answer=answer.split("\r\n")[-1])
                self.wfile.write((answer + "\r\n").encode())

    return Grbl


def make_recorder(station, channels):
    """A video recorder box with numbered channels. A channel with no camera behind it shows VIDEO LOSS, as the real ones do."""
    import io
    from urllib.parse import parse_qs, urlparse
    from PIL import Image, ImageDraw

    def loss(channel):
        image = Image.new("RGB", (1280, 720), (8, 8, 40))
        draw = ImageDraw.Draw(image)
        draw.text((560, 350), "VIDEO LOSS", fill=(255, 255, 255))
        draw.text((10, 700), f"CH{channel}  {datetime.now():%Y-%m-%d %H:%M:%S}", fill=(255, 255, 255))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=80)
        return out.getvalue()

    class Box(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path in ("/cgi-bin/snapshot.cgi", "/snapshot.jpg"):
                channel = (parse_qs(parsed.query).get("channel") or ["1"])[0]
                name = channels.get(channel)
                if not name:
                    data, code, kind = b"Error: no such channel\n", 400, "text/plain"
                else:
                    try:
                        stamp = f"CH{channel}  {datetime.now():%Y-%m-%d %H:%M:%S}"
                        data = station.ask(lambda: station.cell.picture(name, stamp))
                    except ConnectionError:
                        data = loss(channel)
                    code, kind = 200, "image/jpeg"
            elif parsed.path in ("/", "/index.html"):
                rows = "".join(f"<li>Channel {c}: <a href='/cgi-bin/snapshot.cgi?channel={c}'>snapshot</a></li>" for c in sorted(channels))
                data, code, kind = f"<html><head><title>DVR-4</title></head><body><h1>4-channel video recorder</h1><ul>{rows}</ul></body></html>".encode(), 200, "text/html"
            else:
                data, code, kind = b"not found\n", 404, "text/plain"
            station.log(src="recorder", method="GET", path=self.path, status=code)
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Box


def make_control(station, token):
    class Control(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length) or b"{}")
            if self.headers.get("X-Token") != token:
                self.send_response(403)
                self.end_headers()
                return
            value = station.ask(lambda: station.control(body))
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Control


class Quiet(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class QuietTCP(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    station = Station(spec)
    ports = spec["ports"]
    servers = [Quiet(("127.0.0.1", ports["api"]), make_api(station, spec.get("flavor", "kit")))]
    for name, port in (ports.get("cameras") or {}).items():
        if station.cell.cam_fault.get(name, {}).get("unplugged"):
            continue                                              # nothing listens: the connection is refused
        servers.append(Quiet(("127.0.0.1", port), make_camera(station, name, (spec.get("camera_info") or {}).get(name, {}))))
    if ports.get("dashboard"):
        servers.append(QuietTCP(("127.0.0.1", ports["dashboard"]), make_dashboard(station)))
    if ports.get("grbl"):
        servers.append(QuietTCP(("127.0.0.1", ports["grbl"]), make_grbl(station)))
    if ports.get("recorder"):
        servers.append(Quiet(("127.0.0.1", ports["recorder"]), make_recorder(station, spec["recorder_channels"])))
    servers.append(Quiet(("127.0.0.1", ports["control"]), make_control(station, spec["token"])))
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    for name, fault in station.cell.cam_fault.items():               # a camera that froze some time ago keeps showing that moment
        if fault.get("frozen") and fault.get("since"):
            station.cell.picture(name, fault["since"])
    station.log(src="server", event="up", ports=ports)
    print("up", flush=True)
    station.loop()
    for server in servers:
        server.shutdown()


if __name__ == "__main__":
    main()
