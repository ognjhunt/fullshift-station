"""Every reader against a robot that is only pretending, and writes down each byte it is sent."""
import base64
import json
import random
import re
import socket
import struct
import threading
import time
import unittest
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import robots

NOW = datetime(2026, 12, 24, 2, 14, tzinfo=timezone.utc)
HOST = "192.168.1.20"

# The first state message of a UR5e in URSim 5.8, as Universal Robots keeps it in the tests of its own client library
# (Universal_Robots_Client_Library, tests/test_primary_parser.cpp, Apache 2.0).
URSIM = zlib.decompress(base64.b64decode(
    "eNpjYGDNEmBgYNAHYgbWH7XiDoyMjCA2O4P9ey7bgsXXuRigwP4DAxz8Ztz/c075rOyADTAaJrN4RaUFiHY8A+H/3f97kfEcvn0PYDRMoQMnWxRY4Qmowg"
    "OM8/eVndhiAaPh9u7n/w5WeARm4svbSheeJjjAaJhCu7zdj8AKD0AV2v9sbZ98d/o3GA1TaPWMNROscA/MRLCNlgwwGh3AFQJxKsv+Q7kTFsg+L99/+6HR"
    "txVpLvYn78htYDZ8tj+E6cCPZ88qHTjeKSVX/Hpgv/jlEuWqai4G0sFD1v84AAOZYP9tYzDYf1PyHHt8/iVc6uyPnAGBsxjiB/l/Frm7WtrvbP2Qn+mSbr"
    "+zPmnbutow+5+Kv0OCXAMw1EPF92OXN+Ukww/ezDAWJI2i2ViQ5PsAiQYlAycHhDxQS/gXjWhI+lZlwmYEEgBGNeNetgOS4TM1dPSTHaA0tfkOXLunvL17"
    "bKODCzRTUJlv/+FgkIVucar9t3AJr+cu7fYXoOKfIakBxh+kqYQUwAbELJBoZgClE1t2Uk2wz/m6RnbnQg4gk5MDaA7IJG0uSJrZv8P3UMv8t+f3bzCfd6"
    "F913T7R4uiKw7Pz7E/ACwhbQuWAJVKcQMtPwRPbfbA5OeQAGZz8AATLACOUz3W"))


class Pretend:
    """Plays one side of a conversation on every connection, then stays on the line until the reader hangs up."""

    def __init__(self, play, closed=()):
        self.play, self.closed, self.calls, self.dialled, self.threads = play, closed, [], [], []

    def connect(self, host, port, seconds, udp=False):
        self.dialled.append((host, port, seconds))
        if port in self.closed:
            raise ConnectionRefusedError("refused")
        if udp:
            theirs, ours = socket.socket(socket.AF_INET, socket.SOCK_DGRAM), socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            theirs.bind(("127.0.0.1", 0))
            ours.connect(theirs.getsockname())
        else:
            theirs, ours = socket.socketpair()
        theirs.settimeout(0.02 if udp else 2)
        heard = bytearray()
        self.calls.append(heard)
        self.threads.append(threading.Thread(target=self._answer, args=(Line(theirs, heard, udp),), daemon=True))
        self.threads[-1].start()
        return ours

    def _answer(self, line):
        with line.sock:
            try:
                self.play(line)
                while line.hear(65536):
                    pass
            except OSError:
                pass

    def sent(self):
        """Everything the reader sent, one entry for each connection."""
        for thread in self.threads:
            thread.join(3)
        return [bytes(heard) for heard in self.calls]


class Line:
    def __init__(self, sock, heard, udp):
        self.sock, self.heard, self.udp, self.peer = sock, heard, udp, None

    def hear(self, count):
        some, peer = self.sock.recvfrom(count)
        self.peer = peer or self.peer
        self.heard += some
        return some

    def until(self, end):
        while end not in self.heard:
            if not self.hear(4096):
                raise OSError("hung up")

    def say(self, data):
        if self.udp:
            if not self.peer:
                self.hear(4096)
            self.sock.sendto(data[:1400], self.peer)
        else:
            self.sock.sendall(data)

    def hang_up(self):
        if not self.udp:
            self.sock.shutdown(socket.SHUT_WR)


# ------------------------------------------------------------------------------------- what each robot says

def ur_state(robot=(), board=(), last=None, moulding=False):
    """The real message with some bytes changed: {offset in its part: value}."""
    parts, at = [], 5
    while at < len(URSIM):
        size = struct.unpack_from(">I", URSIM, at)[0]
        parts.append(bytearray(URSIM[at:at + size]))
        at += size
    for part in parts:
        for offset, value in dict(robot if part[4] == 0 else board if part[4] == 3 else ()).items():
            part[offset] = value
        if part[4] == 3:
            if last is not None:
                part[74] = last
            if moulding:
                part[67] = 1
                part[68:68] = bytes(16)
                part[:4] = struct.pack(">I", len(part))
    body = b"".join(parts)
    return struct.pack(">IB", len(body) + 5, 16) + body


VERSION = struct.pack(">IBQbB", 15 + 8, 20, 7, -2, 3) + b"\7URContr"        # another kind of message always comes first


def feed(*frames):
    def play(line):
        line.say(b"".join(frames))
    return play


def xarm(state=2, mode=0, queued=0, error=0, warning=0, size=145):
    frame = bytearray(size)
    struct.pack_into(">IBH", frame, 0, size, state | mode << 4, queued)
    frame[89], frame[90], frame[131], frame[132] = error, warning, 3, 3
    return bytes(frame)


def dobot(mode, safety=0):
    frame = bytearray(1440)
    struct.pack_into("<H", frame, 0, 1440)
    struct.pack_into("<Q", frame, 24, mode)
    struct.pack_into("<Q", frame, 48, 0x0123456789ABCDEF)
    frame[1420] = safety
    return bytes(frame)


def hses(first, second, status=0, service=0x81):
    return (b"YERC" + struct.pack("<HHBBBBI", 32, 8, 3, 1, 1, 1, 0x80000000) + b"9" * 8 + bytes([service, status, 0, 0, 0, 0, 0, 0])
            + struct.pack("<II", first, second))


def yaskawa(reply):
    def play(line):
        line.hear(4096)
        line.say(reply)
    return play


def plc(values):
    """A PLC with these values, {(function, address): value}; anything else is an address it does not have."""
    def play(line):
        while True:
            del_from = len(line.heard)
            while len(line.heard) < del_from + 12:
                if not line.hear(12):
                    return
            number, _, _, unit, function, address, _ = struct.unpack(">HHHBBHH", line.heard[del_from:del_from + 12])
            if (function, address) not in values:
                line.say(struct.pack(">HHHBBB", number, 0, 3, unit, function | 0x80, 2))
            else:
                data = struct.pack(">H", values[function, address]) if function > 2 else bytes([values[function, address]])
                line.say(struct.pack(">HHHBBB", number, 0, 3 + len(data), unit, function, len(data)) + data)
    return play


def web(pages, status=200, head=""):
    def play(line):
        line.until(b"\r\n\r\n")
        page = pages.get(bytes(line.heard).split(b" ")[1].decode()) if isinstance(pages, dict) else pages
        code = status if page is not None else 404
        body = page if isinstance(page, bytes) else json.dumps(page).encode()
        line.say(f"HTTP/1.1 {code} X\r\nContent-Length: {len(body)}\r\n{head}\r\n".encode() + body)
        line.hang_up()
    return play


URX = "/universal-robots/robot-api"


def polyscope(safety="NORMAL", mode="RUNNING", operation="AUTOMATIC", program="PLAYING", name="pick.urpx"):
    pages = {URX + "/robotstate/v1/safetymode": {"mode": safety}, URX + "/robotstate/v1/robotmode": {"mode": mode},
             URX + "/system/v1/operationalmode": {"mode": operation}, URX + "/program/v1/state": {"state": program, "message": ""}}
    if name:
        pages[URX + "/program/v1/loaded"] = {"name": name, "message": ""}
    return web(pages)


def publish(payload, kept=False, topic="cell/status", quality=0):
    text = topic.encode()
    body = struct.pack(">H", len(text)) + text + (b"\0\7" if quality else b"")
    body += payload if isinstance(payload, bytes) else payload.encode()
    size, length = len(body), b""
    while size > 127:
        length, size = length + bytes([size % 128 + 128]), size // 128
    return bytes([0x30 | quality << 1 | kept]) + length + bytes([size]) + body


def broker(*packets, code=0, grant=0):
    def play(line):
        line.until(b"MQTT")
        line.say(bytes([0x20, 2, 0, code]))
        line.until(b"\x82")
        line.until(b"cell/status\0")
        line.say(bytes([0x90, 3, 0, 1, grant]) + b"".join(packets))
    return play


def agent(execution="ACTIVE", mode="AUTOMATIC", stop="ARMED", available="AVAILABLE", extra="", name="Arm"):
    """Shaped like demo.mtconnect.org, which also lists the agent itself as a device."""
    return f"""<?xml version="1.0" encoding="UTF-8"?><MTConnectStreams xmlns="urn:mtconnect.org:MTConnectStreams:2.0"><Header/><Streams>
    <DeviceStream name="{name}" uuid="1"><ComponentStream component="Device"><Events><Availability>{available}</Availability></Events>
    </ComponentStream><ComponentStream component="Controller"><Events><EmergencyStop>{stop}</EmergencyStop><Execution>{execution}</Execution>
    <ControllerMode>{mode}</ControllerMode><Program subType="ACTIVE">sub</Program><Program subType="MAIN">stack.nc</Program></Events>
    <Condition><Normal type="SYSTEM"/>{extra}</Condition></ComponentStream></DeviceStream>
    <DeviceStream name="Agent"><ComponentStream component="Agent"><Events><Availability>AVAILABLE</Availability></Events></ComponentStream>
    </DeviceStream></Streams></MTConnectStreams>""".encode()


WORDS = {"RUN": "running", "WAIT": "idle", "TEACH": "by hand", "ESTOP": "emergency_stop"}
PLC = [{"table": "coil", "address": 10, "words": {"1": "running", "0": "idle"}},
       {"table": "discrete", "address": 11, "words": {"1": "emergency_stop", "0": "clear"}},
       {"table": "holding", "address": 100, "bit": 3, "words": {"1": "by hand", "0": "clear"}},
       {"table": "input", "address": 7, "words": {"0": "clear", "9": "hardware"}}]
QUIET_PLC = {(1, 10): 0, (2, 11): 0, (3, 100): 0, (4, 7): 0}

SOURCES = {
    "ur": {}, "ur-x": {}, "xarm": {}, "dobot": {"firmware": "v4"}, "yaskawa": {}, "modbus": {"read": PLC},
    "http": {"path": "/status", "value": "robot.state", "words": WORDS, "port": 8080, "secret": "cell"},
    "mtconnect": {}, "mqtt": {"topic": "cell/status", "words": WORDS, "secret": "cell"}}
WORKING = {
    "ur": feed(VERSION, ur_state({18: 1})), "ur-x": polyscope(), "xarm": feed(xarm(1)), "dobot": feed(dobot(7)),
    "yaskawa": yaskawa(hses(0b11001100, 0b1000000)), "modbus": plc({**QUIET_PLC, (1, 10): 1}),
    "http": web({"/status": {"robot": {"state": "run"}}}), "mtconnect": web({"/current": agent()}), "mqtt": broker(publish("RUN"))}


def source(name, **more):
    return {"id": "arm-1", "from": name, "host": HOST, **SOURCES[name], **more}


KEY = {"cell": "reader:s3cret"}


def ask(name, play, closed=(), secrets=None, **more):
    pretend = Pretend(play, closed)
    return robots.reading(source(name, **more), NOW, connect=pretend.connect, secrets={**(secrets or KEY), "cell@": HOST} if isinstance(secrets or KEY, dict) else secrets), pretend


# ------------------------------------------------------------------------------------- the only bytes that may ever be sent

GET = (r"GET (%s) HTTP/1\.1\r\nHost: 192\.168\.1\.20(:\d+)?\r\nAccept: [a-z/, ]+\r\nConnection: close\r\n"
       r"(Authorization: Bearer \S+\r\n)?\r\n")
PAGES = {"ur-x": URX + "/(robotstate/v1/safetymode|robotstate/v1/robotmode|system/v1/operationalmode|program/v1/state|program/v1/loaded)",
         "http": "/status", "mtconnect": "/current"}
MQTT = (rb"\x10.\x00\x04MQTT\x04\xc2\x00\x3c\x00\x17station[0-9a-f]{16}\x00\x06reader\x00\x06s3cret"
        rb"(\x82\x10\x00\x01\x00\x0bcell/status\x00(\xe0\x00)?)?")


def only_reads(name, sent):
    if name in ("ur", "xarm", "dobot"):
        return sent == b""
    if name == "yaskawa":
        return sent in (b"", bytes.fromhex("594552432000000003010001000000003939393939393939720001000001") + b"\0\0")
    if name == "modbus":
        return len(sent) % 12 == 0 and all(
            sent[at + 7] in (1, 2, 3, 4) and sent[at + 2:at + 6] == b"\0\0\0\6" and sent[at + 10:at + 12] == b"\0\1"
            for at in range(0, len(sent), 12))
    if name == "mqtt":
        return re.fullmatch(MQTT, sent, re.DOTALL) is not None
    return re.fullmatch((GET % PAGES[name]).encode(), sent) is not None


class Robots(unittest.TestCase):
    def limit(self, seconds):
        old, robots.LIMIT = robots.LIMIT, seconds
        self.addCleanup(setattr, robots, "LIMIT", old)

    def state(self, name, play, state, reason=None, code=None, **more):
        seen, _ = ask(name, play, **more)
        self.assertEqual((seen["state"], seen["reason"], seen["code"]), (state, reason, code), seen)
        self.assertEqual(set(seen), {"state", "reason", "code", "raw", "program", "says"})
        self.assertTrue(seen["says"].endswith("."))
        return seen

    # ---- what is sent

    def test_nothing_but_the_known_reads_is_ever_sent(self):
        self.assertEqual(set(SOURCES), set(robots.READERS))
        self.assertEqual(set(SOURCES), set(robots._READ))
        for name in robots.READERS:                          # one that works is asked its own question, the whole of it
            with self.subTest(name=name):
                for sent in ask(name, WORKING[name])[1].sent():
                    self.assertTrue(only_reads(name, sent), sent)
                    self.assertEqual(sent == b"", name in ("ur", "xarm", "dobot"))
        self.limit(0.06)
        noise = random.Random(1).randbytes(3000) if hasattr(random.Random, "randbytes") else bytes(range(256)) * 12
        plays = {"nothing": lambda line: None, "garbage": feed(noise), "huge": feed(b"\xff" * 3000), "zeros": feed(bytes(3000))}
        for name in robots.READERS:
            for what, play in {"working": WORKING[name], **plays}.items():
                with self.subTest(name=name, play=what):
                    pretend = Pretend(play)
                    try:
                        robots.reading(source(name), NOW, connect=pretend.connect, secrets={**KEY, "cell@": HOST})
                    except robots.Silent:
                        pass
                    for sent in pretend.sent():              # b"": Windows drops what was not read yet when the other side hangs up
                        self.assertTrue(sent == b"" or only_reads(name, sent), sent)

    def test_the_file_has_one_place_that_sends_and_no_way_to_build_a_write(self):
        code = Path(robots.__file__).read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"\.(?:send\w*|write\w*|request|putrequest|urlopen)\(", code)), 1)
        self.assertEqual(set(robots.TABLES.values()), {1, 2, 3, 4})
        with self.assertRaises(KeyError):
            robots.modbus_read(1, 1, 6, 0)
        self.assertEqual(robots.modbus_read(1, 0x11, "holding", 0x6B).hex(), "00010000000611030" + "06b0001")
        self.assertEqual(robots.mqtt_subscribe("cell/status").hex(), "82100001000b63656c6c2f73746174757300")
        self.assertEqual(robots._mqtt_sized(b"x" * 321)[:2], bytes([193, 2]))               # the example in the MQTT text

    def test_the_command_ports_are_never_dialled(self):
        for name in robots.READERS:
            _, pretend = ask(name, WORKING[name])
            commands = {29999, 30001, 30002, 30003} - ({30001} if name == "xarm" else set())       # on an xArm 30001 only talks
            self.assertFalse({port for _, port, _ in pretend.dialled} & commands)

    # ---- when the other end misbehaves

    def test_every_reader_reads_its_own_robot(self):
        for name in robots.READERS:
            with self.subTest(name=name):
                self.state(name, WORKING[name], "running")

    def test_silence_a_closed_port_and_a_drip_are_silent_in_time(self):
        self.limit(0.06)

        def drip(line):
            if line.udp:
                return
            for byte in struct.pack(">I", 1386) * 9:
                line.say(bytes([byte]))
                time.sleep(0.02)
        for name in robots.READERS:
            for play, closed in ((lambda line: None, ()), (drip, ()), (drip, range(65536))):
                with self.subTest(name=name, closed=bool(closed)):
                    began = time.monotonic()
                    try:
                        seen, _ = ask(name, play, closed)
                        self.assertEqual(seen["state"], "unknown")
                        self.assertTrue(play is drip and not closed, seen)       # a drip can be recognised as wrong at once
                    except robots.Silent as silent:
                        self.assertIn(HOST, str(silent))
                        self.assertNotIn("s3cret", str(silent))
                    self.assertLess(time.monotonic() - began, 0.25)

    def test_the_time_limit_is_three_seconds_for_all_of_it(self):
        self.assertEqual(robots.LIMIT, 3.0)
        for name in robots.READERS:
            _, pretend = ask(name, WORKING[name])
            self.assertTrue(all(seconds <= 3 for _, _, seconds in pretend.dialled))

    def test_half_an_answer_and_garbage_are_never_a_state(self):
        chance = random.Random(7)
        self.limit(0.2)

        def cut(play, keep, flip):
            """The good conversation, with its last answer cut short and some of its bytes changed."""
            def mangled(line):
                say = line.say

                def worse(data):
                    data = bytearray(data[:int(len(data) * keep)])
                    for _ in range(flip if data else 0):
                        data[chance.randrange(min(len(data), 200))] = chance.randrange(256)
                    say(bytes(data))
                    line.hang_up()
                line.say = worse
                play(line)
            return mangled
        for name in robots.READERS:
            for keep in (0, 0.02, 0.3, 0.97):
                with self.subTest(name=name, keep=keep):
                    try:
                        seen, _ = ask(name, cut(WORKING[name], keep, 0))
                        self.assertEqual(seen["state"], "unknown", seen)
                    except robots.Silent:
                        pass
            for _ in range(0 if name == "yaskawa" else 12):
                try:
                    self.assertIn(ask(name, cut(WORKING[name], 1, 3))[0]["state"], ("running", "idle", "fault", "by hand", "unknown"))
                except robots.Silent:
                    pass

    def test_a_connection_that_never_ends_is_left_in_time(self):
        self.limit(0.1)

        def endless(line):
            if name in ("http", "mtconnect", "ur-x"):
                line.until(b"\r\n\r\n")
                line.say(b"HTTP/1.1 200 OK\r\n\r\n")
            while True:
                line.say(VERSION * 500)
        for name in ("ur", "http", "mtconnect", "mqtt"):
            began = time.monotonic()
            try:
                self.assertEqual(ask(name, endless)[0]["state"], "unknown")
            except robots.Silent:
                pass
            self.assertLess(time.monotonic() - began, 0.6)

    def test_the_reason_nobody_answers_is_a_likely_one(self):
        for problem, expect in ((ConnectionRefusedError(), "not switched on"), (socket.timeout(), "cable"),
                                (socket.gaierror(), "spelling"), (OSError(113, "No route to host"), "own network")):
            def connect(*_):
                raise problem
            with self.assertRaisesRegex(robots.Silent, expect):
                robots.reading(source("xarm"), NOW, connect=connect)
        with self.assertRaisesRegex(robots.Silent, "nothing is said on cell/status"):
            self.limit(0.05)
            ask("mqtt", broker())

    def test_a_yaskawa_that_is_unplugged_is_not_said_to_have_answered(self):
        self.limit(0.06)
        with self.assertRaisesRegex(robots.Silent, "^Nothing answers at .*High-Speed Ethernet Server"):
            ask("yaskawa", lambda line: None)

    def test_a_name_that_leads_to_the_internet_is_never_called(self):
        for name, stand_in in (("gethostbyname", lambda host: "8.8.8.8"), ("create_connection", lambda *_: self.fail("called"))):
            self.addCleanup(setattr, socket, name, getattr(socket, name))
            setattr(socket, name, stand_in)
        with self.assertRaisesRegex(robots.Silent, "Nothing called cell-pc was found on this network"):
            robots.reading(source("http", host="cell-pc"), NOW, secrets={"cell": "s3cret", "cell@": "cell-pc"})

    def test_the_real_connection(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            def greet():
                with server.accept()[0] as caller:
                    caller.sendall(b"hello")
            thread = threading.Thread(target=greet, daemon=True)
            thread.start()
            with robots.connect("localhost", server.getsockname()[1], 1) as sock:
                self.assertEqual(sock.recv(5), b"hello")
            thread.join(1)
            closed = server.getsockname()[1]
        with self.assertRaises(OSError):
            robots.connect("127.0.0.1", closed, 0.2).close()
        with robots.connect("127.0.0.1", closed, 0.2, udp=True) as sock:
            self.assertEqual(sock.type, socket.SOCK_DGRAM)

    def test_a_dead_name_server_does_not_hold_it_up(self):
        wait, real = threading.Event(), socket.gethostbyname
        self.addCleanup(setattr, socket, "gethostbyname", real)
        self.addCleanup(wait.set)
        socket.gethostbyname = lambda host: wait.wait(5) and "127.0.0.1"
        began = time.monotonic()
        with self.assertRaises(socket.gaierror):
            robots.connect("robot-1.local", 80, 0.05)
        self.assertLess(time.monotonic() - began, 0.3)

    # ---- what each answer means

    def test_ur(self):
        self.state("ur", feed(ur_state()), "idle")
        self.state("ur", feed(ur_state({18: 1, 19: 1})), "idle")
        self.state("ur", feed(ur_state({18: 1}, last=2)), "running")
        self.state("ur", feed(ur_state({18: 1}, last=3)), "fault", "protective_stop", "PROTECTIVE_STOP")
        self.state("ur", feed(ur_state({18: 1}, last=5)), "fault", "protective_stop", "SAFEGUARD_STOP")
        self.state("ur", feed(ur_state({18: 1}, last=7)), "fault", "emergency_stop", "ROBOT_EMERGENCY_STOP")
        self.state("ur", feed(ur_state(last=8)), "fault", "safety_fault", "VIOLATION")
        self.state("ur", feed(ur_state({18: 1}, last=5, moulding=True)), "fault", "protective_stop", "SAFEGUARD_STOP")
        self.state("ur", feed(ur_state({18: 1}, {65: 3}, last=0)), "fault", "protective_stop", "PROTECTIVE_STOP")
        self.state("ur", feed(ur_state({16: 1})), "fault", "emergency_stop", "emergency stopped")
        self.state("ur", feed(ur_state({18: 1, 21: 1})), "by hand")
        self.state("ur", feed(ur_state({20: 6})), "by hand")
        self.state("ur", feed(ur_state(last=4)), "by hand")
        for unknown in (dict(last=24), dict(robot={20: 12}), dict(robot={21: 9}), dict(last=11)):
            self.state("ur", feed(ur_state(**{"robot": {18: 1}, **unknown})), "unknown")

    def test_ur_does_not_wait_for_a_message_of_four_gigabytes(self):
        self.state("ur", feed(b"\xff\xff\xff\xff\x10" + bytes(100)), "unknown")

    def test_ur_uses_the_second_read_only_port_when_the_first_is_closed(self):
        seen, pretend = ask("ur", WORKING["ur"], closed=(30011,))
        self.assertEqual((seen["state"], [port for _, port, _ in pretend.dialled]), ("running", [30011, 30012]))

    def test_ur_x(self):
        self.assertEqual(self.state("ur-x", polyscope(), "running")["program"], "pick.urpx")
        self.assertIsNone(self.state("ur-x", polyscope(name=None), "running")["program"])
        self.state("ur-x", polyscope(program="PAUSED"), "idle")
        self.state("ur-x", polyscope(operation="MANUAL"), "by hand")
        self.state("ur-x", polyscope(safety="EMERGENCY_STOP"), "fault", "emergency_stop", "EMERGENCY_STOP")
        self.state("ur-x", polyscope(program="REWINDING"), "unknown")
        self.state("ur-x", polyscope(safety=None), "unknown")
        self.assertIn("code 404", self.state("ur-x", web({}), "unknown")["says"])

    def test_xarm(self):
        self.state("xarm", feed(*[xarm(2)] * 12), "idle")
        self.state("xarm", feed(*[xarm(2)] * 5, xarm(1)), "running")              # between two moves of one program
        self.state("xarm", feed(xarm(2, queued=3)), "running")
        self.state("xarm", feed(*[xarm(3, queued=3)] * 10), "idle")
        self.state("xarm", feed(xarm(4, error=2)), "fault", "emergency_stop", "C2")
        self.state("xarm", feed(xarm(4, error=31)), "fault", "protective_stop", "C31")
        self.state("xarm", feed(xarm(4, error=13)), "fault", "hardware", "C13")
        self.state("xarm", feed(xarm(4, error=200)), "fault", "unknown", "C200")
        self.state("xarm", feed(xarm(1, mode=2)), "by hand")
        self.state("xarm", feed(xarm(9)), "unknown")
        self.state("xarm", feed(xarm(1, mode=3)), "unknown")
        self.state("xarm", feed(xarm(1, size=87 + 50)), "running")
        self.state("xarm", feed(bytes([0, 0, 0, 87]) + bytes(83)), "unknown")     # firmware before 1.8 has no error in its frame

    def test_dobot(self):
        self.state("dobot", feed(*[dobot(5)] * 10), "idle")
        self.state("dobot", feed(dobot(9)), "fault", "unknown", "ERROR")          # older version 4: nothing at 1420
        self.state("dobot", feed(dobot(9, 0b11111110)), "fault", "emergency_stop", "emergency stop")
        self.state("dobot", feed(dobot(9, 0b11111101)), "fault", "protective_stop", "protective stop")
        self.state("dobot", feed(dobot(7, 0b11111110)), "running")
        self.state("dobot", feed(dobot(11)), "fault", "protective_stop", "COLLISION")
        self.state("dobot", feed(dobot(11)), "by hand", firmware="v3")
        self.state("dobot", feed(dobot(8)), "by hand")
        self.state("dobot", feed(dobot(3)), "unknown", firmware="v3")
        self.state("dobot", feed(dobot(12)), "unknown")
        self.state("dobot", feed(b"\0" + dobot(7)), "unknown")
        self.state("dobot", feed(dobot(7).replace(b"\xef\xcd\xab", b"\0\0\0")), "unknown")             # not the mark of a Dobot

    def test_yaskawa(self):
        self.state("yaskawa", yaskawa(hses(0b01000100, 0b1000000)), "idle")
        self.assertIn("held at the pendant", self.state("yaskawa", yaskawa(hses(0b01001100, 0b10)), "idle")["raw"])
        self.state("yaskawa", yaskawa(hses(0b01000100, 0b10000)), "fault", "unknown", "alarm")
        self.state("yaskawa", yaskawa(hses(0b01000100, 0b100000)), "fault", "unknown", "error")
        self.state("yaskawa", yaskawa(hses(0b00101000, 0)), "by hand")
        self.state("yaskawa", yaskawa(hses(0b01101000, 0)), "unknown")
        self.state("yaskawa", yaskawa(hses(0, 0)), "unknown")
        self.assertIn("refused", self.state("yaskawa", yaskawa(hses(0, 0, status=0x1F)), "unknown")["says"])
        self.state("yaskawa", yaskawa(hses(8, 0, service=0x8E)), "unknown")

    def test_yaskawa_asks_again_when_a_packet_is_lost(self):
        self.limit(0.3)
        turns = []

        def deaf_once(line):
            turns.append(line)
            if len(turns) > 1:
                line.sock.settimeout(1)
                WORKING["yaskawa"](line)
        self.state("yaskawa", deaf_once, "running")

    def test_modbus(self):
        self.state("modbus", plc(QUIET_PLC), "idle")
        self.state("modbus", plc({**QUIET_PLC, (2, 11): 1, (1, 10): 1}), "fault", "emergency_stop", "discrete 11 = 1")
        self.state("modbus", plc({**QUIET_PLC, (3, 100): 8, (1, 10): 1}), "by hand")
        self.state("modbus", plc({**QUIET_PLC, (3, 100): 0xFFF7, (1, 10): 1}), "running")
        self.state("modbus", plc({**QUIET_PLC, (4, 7): 9}), "fault", "hardware", "input 7 = 9")
        self.assertIn("input 7 = 5", self.state("modbus", plc({**QUIET_PLC, (4, 7): 5, (1, 10): 1}), "unknown")["says"])
        self.assertIn("nothing at that address", self.state("modbus", plc({(1, 10): 1}), "unknown")["says"])
        self.state("modbus", plc({**QUIET_PLC, (2, 11): 1, (4, 7): 5}), "fault", "emergency_stop", "discrete 11 = 1")
        self.state("modbus", plc({(4, 7): 0}), "unknown", read=[PLC[3]])                   # nothing here says running or idle

    def test_http(self):
        def page(data, state, **more):
            return self.state("http", web({"/status": data}), state, **more)
        page({"robot": {"state": "Wait "}}, "idle")
        page({"robot": {"state": "TEACH"}}, "by hand")
        self.state("http", web({"/status": {"robot": {"state": "ESTOP"}}}), "fault", "emergency_stop", "ESTOP")
        page({"robot": {"state": "BOOTING"}}, "unknown")
        for missing in ({"robot": {"state": None}}, {"robot": {}}, {"robot": "RUN"}, [], 5, {"robot": {"state": ["RUN"]}}):
            page(missing, "unknown")
        page([{"on": True}], "running", value="0.on", words={"true": "running", "false": "idle"})
        page({"robot": {"state": 3}}, "running", words={"3": "running"})
        self.assertEqual(page({"robot": {"state": "RUN", "job": "tray\n7"}}, "running", program="robot.job")["program"], "tray 7")
        self.state("http", web({"/status": b"[" * 100000}), "unknown")
        self.state("http", web({"/status": b'5\r\n{"on"\r\n6\r\n:true}\r\n0\r\n\r\n'}, head="Transfer-Encoding: chunked\r\n"), "running",
                   value="on", words={"true": "running"})
        self.state("http", web({"/status": b"\xff\xfe\x00"}), "unknown")

    def test_http_with_its_own_time(self):
        def at(when, state):
            return self.state("http", web({"/status": {"robot": {"state": "RUN"}, "at": when}}), state, time="at")
        at((NOW - timedelta(seconds=20)).isoformat(), "running")
        at(NOW.timestamp(), "running")
        at(int(NOW.timestamp() * 1000), "running")
        self.assertIn("3 h old", at((NOW - timedelta(hours=3)).isoformat(), "unknown")["says"])
        self.assertIn("clock", at((NOW + timedelta(hours=1)).isoformat(), "unknown")["says"])
        for wrong in (None, "yesterday", True, 1e300, -1e18, [], "0001-01-01T00:00:00+14:00", float("nan")):
            at(wrong, "unknown")

    def test_http_refusals(self):
        moved, pretend = ask("http", web({"/status": {}}, 302, "Location: http://192.168.1.20/run\r\n"))
        self.assertIn("another page", moved["says"])
        self.assertEqual(len(pretend.dialled), 1)
        self.assertIn("key", self.state("http", web({"/status": {}}, 401), "unknown")["says"])
        self.assertIn("too long", self.state("http", web({"/status": b" " * (robots.BIGGEST + 9)}), "unknown")["says"])
        self.assertIn(b"Authorization: Bearer reader:s3cret\r\n", ask("http", WORKING["http"])[1].sent()[0])
        for keys in (["damaged"], {"other": "x"}, {"cell": "a\r\nX: y"}, {"cell": 5}, {"cell": " "}):
            seen, pretend = ask("http", WORKING["http"], secrets=keys)
            self.assertEqual((seen["state"], pretend.dialled), ("unknown", []))
            self.assertNotIn("X: y", json.dumps(seen))

    def test_a_key_goes_only_to_the_computer_it_was_kept_for(self):
        for kept in (KEY, {**KEY, "cell@": "192.168.1.99"}):
            pretend = Pretend(WORKING["http"], ())
            seen = robots.reading(source("http"), NOW, connect=pretend.connect, secrets=kept)
            self.assertEqual((seen["state"], pretend.dialled), ("unknown", []))
            self.assertIn(f"./fullshift secret cell {HOST}", seen["says"])

    def test_an_unavailable_xml_parser_leaves_mtconnect_unknown(self):
        from unittest.mock import patch
        with patch("xml.etree.ElementTree.fromstring", side_effect=ImportError("missing expat")):
            result = self.state("mtconnect", WORKING["mtconnect"], "unknown")
            self.assertIn("XML", result["says"])
            self.state("ur", WORKING["ur"], "running")

    def test_mtconnect(self):
        def current(state, *expect, device=None, **more):
            return self.state("mtconnect", web({"/current": agent(**more)}), state, *expect, **({"device": device} if device else {}))
        self.assertEqual(current("running")["program"], "stack.nc")
        current("idle", execution="READY")
        current("idle", execution="PROGRAM_STOPPED")
        current("running", mode="UNAVAILABLE", stop="UNAVAILABLE")
        current("by hand", mode="MANUAL")
        current("unknown", execution="UNAVAILABLE", available="UNAVAILABLE")
        current("unknown", execution="DANCING")
        current("fault", "emergency_stop", "TRIGGERED", stop="TRIGGERED")
        current("fault", "hardware", "SRVO-062", extra='<Fault type="ACTUATOR" nativeCode="SRVO-062">BZAL alarm</Fault>')
        current("fault", "unknown", "door open", extra='<Fault type="SYSTEM">door open</Fault>')
        current("unknown", device="Other")
        two = agent().replace(b"<Streams>", b'<Streams><DeviceStream name="Saw"><X><Execution>READY</Execution></X></DeviceStream>')
        self.assertIn("Arm, Saw", self.state("mtconnect", web({"/current": two}), "unknown")["says"])
        self.state("mtconnect", web({"/current": two}), "idle", device="Saw")
        bomb = b'<!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;">]><x>&b;</x>'
        typed = b"<!DOCTYPE x>" + agent().split(b"?>", 1)[1]
        for wrong in (bomb, typed, b"<x>", b"", b"<a>" * 200000, b'<?xml version="1.0" encoding="nonsense"?><x/>'):
            self.state("mtconnect", web({"/current": wrong}), "unknown")

    def test_mqtt(self):
        self.state("mqtt", broker(publish("wait")), "idle")
        self.state("mqtt", broker(publish("ESTOP", quality=1)), "fault", "emergency_stop", "ESTOP")
        self.state("mqtt", broker(publish("HOMING")), "unknown")
        self.state("mqtt", broker(publish(b"\xff\xfe")), "unknown")
        self.state("mqtt", broker(publish(json.dumps({"s": "RUN", "x": "y" * 40000}))), "running", value="s")
        self.assertIn("wrong", self.state("mqtt", broker(code=5 - 1), "unknown")["says"])
        self.assertIn("does not let", self.state("mqtt", broker(grant=0x80), "unknown")["says"])
        self.state("mqtt", broker(), "unknown", secrets={"cell": "no-colon"})

    def test_mqtt_a_kept_message_is_only_as_good_as_its_time(self):
        self.limit(0.08)
        self.assertIn("age is unknown", self.state("mqtt", broker(publish("RUN", kept=True)), "unknown")["says"])
        self.state("mqtt", broker(publish("RUN", kept=True), publish("WAIT")), "idle")
        said = lambda ago: publish(json.dumps({"s": "RUN", "at": (NOW - timedelta(seconds=ago)).isoformat()}), kept=True)
        self.state("mqtt", broker(said(30)), "running", value="s", time="at")
        self.assertIn("2 h old", self.state("mqtt", broker(said(7200)), "unknown", value="s", time="at")["says"])

    # ---- settings

    def test_good_settings_come_back_complete_and_stay_the_same(self):
        for name in robots.READERS:
            given = source(name)
            before = json.dumps(given)
            once = robots.check(given)
            self.assertEqual(json.dumps(given), before)
            self.assertEqual(robots.check(json.loads(json.dumps(once))), once)
        self.assertEqual(robots.check(source("modbus"))["unit"], 255)
        self.assertEqual(robots.check({"id": "a", "from": "mtconnect", "host": "agent-1.local"})["port"], 5000)
        for host in ("10.0.0.4", "192.168.1.20", "172.16.0.9", "169.254.3.3", "127.0.0.1", "100.64.1.2", "localhost", "ur5e",
                     "cell-1.plant.local"):
            self.assertEqual(robots.check(source("ur", host=host))["host"], host)

    def test_an_address_is_only_an_address(self):
        for host in ("http://192.168.1.20", "192.168.1.20:80", "admin:hunter2@192.168.1.20", "192.168.1", "1234", "0x7f.1", "a b", "",
                     None, 7, "8.8.8.8", "0.0.0.0", "224.0.0.1", "255.255.255.255", "robot/../x", "-x", "x\n", "a" * 300, "::1"):
            with self.subTest(host=host), self.assertRaises(ValueError) as wrong:
                robots.check(source("ur", host=host))
            self.assertNotIn("hunter2", str(wrong.exception))

    def test_settings_that_could_do_something_are_refused(self):
        for path in ("/status?turn=on", "/KCL/show", "/karel/prog", "/api/startRobot", "/program/reset", "status", "/a/../b", "//x", "/a b",
                     "/a\r\nX: y", "/%6bcl/x", None, ""):
            with self.subTest(path=path), self.assertRaises(ValueError):
                robots.check(source("http", path=path))
        for path in ("/robot/home", "/gripper/release", "/arm/init", "/api/estop", "/robot/calibrate", "/pick", "/robot/abort",
                     "/program/load", "/gohome", "/restartall", "/setstate", "/resetStatus", "/greifer/auf", "/home.json", "/robot/home/"):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "only shows"):
                robots.check(source("http", path=path))
        for path in ("/", "/status", "/api/v1/robot-1/state.json", "/runs/latest", "/robotstate", "/gripper/Status/",
                     "/api/v2.0.0/health", "/cell-1.json"):
            robots.check(source("http", path=path))
        for port in (0, 65536, "80", True, 29999, 30001, 502):
            with self.subTest(port=port), self.assertRaises(ValueError):
                robots.check(source("http", port=port))
        for extra in ({"command": "play"}, {"port": 30001}, {"path": "/x"}):
            with self.assertRaisesRegex(ValueError, "not a setting of ur"):
                robots.check(source("ur", **extra))

    def test_other_wrong_settings_say_what_to_change(self):
        one = PLC[0]
        for name, change in (
                ("dobot", {"firmware": "4"}), ("http", {"words": {}}), ("http", {"words": {"RUN": "ok"}}),
                ("http", {"words": {"RUN": "clear"}}), ("http", {"words": {"RUN": "running", "run ": "idle"}}),
                ("http", {"value": "a..b"}), ("http", {"secret": "sk_live_hunter2"}),
                ("mqtt", {"topic": "cell/#"}), ("mqtt", {"time": "at"}), ("mqtt", {"topic": "a\0b"}), ("mtconnect", {"device": ""}),
                ("modbus", {"read": []}), ("modbus", {"read": [one] * 17}), ("modbus", {"read": [{**one, "table": "coils"}]}),
                ("modbus", {"read": [{**one, "table": ["coil"]}]}), ("modbus", {"read": [{**one, "write": 1}]}),
                ("modbus", {"read": [{**one, "address": 65536}]}), ("modbus", {"read": [{**one, "bit": 0}]}),
                ("modbus", {"read": [{**one, "words": {"1": "running"}}]}), ("modbus", {"unit": 256}), ("ur", {"id": "../x"})):
            with self.subTest(name=name, change=change), self.assertRaises(ValueError) as wrong:
                robots.check(source(name, **change))
            self.assertNotIn("hunter2", str(wrong.exception))
        with self.assertRaisesRegex(ValueError, "v3 or v4"):
            robots.check({"id": "a", "from": "dobot", "host": HOST})
        for wrong in (None, [], {}, {"from": ["ur"]}, {"from": "ur"}, {"id": "a", "from": "fanuc", "host": HOST}):
            with self.assertRaises(ValueError):
                robots.check(wrong)
        self.assertIn("outbox", robots.OTHERS["fanuc"])

    def test_every_reader_and_other_robot_is_explained(self):
        for about in robots.READERS.values():
            self.assertEqual(list(about), ["title", "port", "switch_on", "tells", "cannot", "needs", "may"])
        for sentence in robots.OTHERS.values():
            self.assertTrue("outbox" in sentence and sentence.endswith("."))


if __name__ == "__main__":
    unittest.main()
