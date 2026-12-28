"""Ask a robot's controller what it is doing. Read only.

A reader either listens to what the controller already sends, or sends the one fixed read request of that protocol. The
bytes are constants or come from one small function that can build nothing but a read, and _Link.ask is the only line that
sends. Settings choose the reader and the address. They never add a command, and robots never get a path or a port from them.

An answer is never made better than it was. A value nobody listed, a message of unknown age or half a packet is "unknown".
Nothing at all raises Silent: a robot that does not answer is not a robot that is idle.
"""
import http.client
import io
import ipaddress
import json
import os
import re
import socket
import struct
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import common
from common import moment, plain_id, spoken, words

LIMIT = 3.0              # seconds for one whole reading, whatever the other end does
FRESH = 90               # seconds after which a reading says nothing about now, as everywhere in Station
BIGGEST = 2 << 20        # bytes; no status is longer, and a wrong address can offer gigabytes
LOOKS = 10               # frames of a five-a-second feed: two seconds


class Silent(Exception):
    """Nothing answered. The text is for a person and names the likely cause."""


class Strange(Exception):
    """Something answered, but not with a state. The text is for a person; without one, the address is probably wrong."""


class _Quiet(OSError):
    """The connection was made and then gave nothing whole."""


# ---------------------------------------------------------------------------------------------- the readers

_SOFTWARE = "This is read from your own software, so it is only as true as what that software writes."
_VALUE = "where the state is in the JSON, with dots, such as robot.state or cells.0.state"
_WORDS = ('what each value means, such as {"RUN": "running", "WAIT": "idle", "TEACH": "by hand", "ESTOP": "emergency_stop"}. '
          "A value that is not listed reads as unknown")
_TIME = "where the JSON says when that was true. Add it whenever you can: without it an old answer looks new"
_PROGRAM = "where the name of the program is, if it is there"
_SECRET = "the name of the key in watch/secrets.json, never the key itself"

READERS = {
    "ur": {
        "title": "Universal Robots (e-Series, UR20, UR30, CB3)", "port": "30011, or 30012 when that is closed",
        "switch_on": "Usually nothing. If it stays closed, look at the robot's own screen under Settings, Security, Services: "
                     "the primary and secondary client interfaces must be enabled there.",
        "tells": "Program running or not, emergency stop, protective and safeguard stop, safety fault, free-drive.",
        "cannot": "Which program it is, and which person cleared a stop.",
        "needs": {}, "may": {}},
    "ur-x": {
        "title": "Universal Robots with PolyScope X", "port": "80",
        "switch_on": "PolyScope X 10.12 or later. On the robot's own screen: Settings, Security, Services, switch HTTP on. "
                     "It is off when the robot is new.",
        "tells": "Program playing or not and its name, emergency and protective stop, safety fault, manual mode.",
        "cannot": "Which person cleared a stop.",
        "needs": {}, "may": {}},
    "xarm": {
        "title": "UFACTORY xArm, Lite 6 and 850", "port": "30001",
        "switch_on": "Nothing. Controller firmware 1.8 or later sends this by itself.",
        "tells": "Moving or still, paused, stopped with its error number, emergency stop, free-drive.",
        "cannot": "Whether a program is running: it only knows whether the arm moves. A program that waits longer than two "
                  "seconds between moves reads as idle, and an arm moved from the vendor's screen reads as running.",
        "needs": {}, "may": {}},
    "dobot": {
        "title": "Dobot CR, CRA, Nova and E6", "port": "30005",
        "switch_on": "Nothing on controller version 4. Version 3 needs 3.5.2 or later.",
        "tells": "Running, paused, alarm, collision (version 4), free-drive and jogging.",
        "cannot": "The number of the alarm. An arm moved by commands from another computer reads as idle when it stands still "
                  "for more than two seconds.",
        "needs": {"firmware": 'v3 or v4, the family of the controller version. The same number means "jogging" in one and '
                              '"collision" in the other, and the feed does not say which it is'},
        "may": {}},
    "yaskawa": {
        "title": "Yaskawa Motoman (DX, FS100, YRC)", "port": "10040 (UDP)",
        "switch_on": "The High-Speed Ethernet Server function. It is an option on some controllers: ask your Yaskawa office.",
        "tells": "Running, held, alarm or error, teach or play mode, servo on.",
        "cannot": "The number of the alarm, and an emergency stop: that may show only as servos off, which reads as idle. Wire "
                  "it to a PLC and read that too if you need it.",
        "needs": {}, "may": {}},
    "modbus": {
        "title": "A PLC, or anything else with a Modbus TCP server", "port": "502",
        "switch_on": "The Modbus TCP server in the PLC, for reading only if it offers that.",
        "tells": "Whatever the PLC keeps in the places you name.",
        "cannot": "Anything the PLC does not know. " + _SOFTWARE,
        "needs": {"read": 'the places to read, such as '
                          '[{"table": "coil", "address": 10, "words": {"1": "running", "0": "idle"}}, '
                          '{"table": "coil", "address": 11, "words": {"1": "emergency_stop", "0": "clear"}}]. The table is coil, '
                          'discrete, holding or input. Addresses count from 0, so 40001 is holding 0. Add "bit" for one bit of '
                          'a status word. "clear" is a value that says nothing by itself'},
        "may": {"unit": "the unit number, when the PLC is behind a gateway"}},
    "http": {
        "title": "Any JSON status page on your network", "port": "80, or the one you give",
        "switch_on": "A page in your own robot software that shows the state as JSON and does nothing else when opened.",
        "tells": "Whatever that page says.",
        "cannot": "Whether the page is old, unless it gives its own time. No https: write to the outbox instead. " + _SOFTWARE,
        "needs": {"path": "the page, such as /status. Its name has to say that it only shows something", "value": _VALUE, "words": _WORDS},
        "may": {"port": "when it is not 80", "time": _TIME, "program": _PROGRAM, "secret": _SECRET}},
    "mtconnect": {
        "title": "A machine or robot behind an MTConnect agent", "port": "5000, or the one you give",
        "switch_on": "The MTConnect agent for that machine.",
        "tells": "Execution, controller mode, emergency stop, faults and the program, as far as the agent has them.",
        "cannot": "What the agent marks UNAVAILABLE.",
        "needs": {}, "may": {"port": "when it is not 5000", "device": "the device's name, when the agent serves several"}},
    "mqtt": {
        "title": "An MQTT topic (version 3.1.1)", "port": "1883, or the one you give",
        "switch_on": "Your robot software or gateway publishes its state to one topic at least once a minute, retained, with the "
                     "time inside the message. Give Station a broker login that may only read.",
        "tells": "Whatever that topic says.",
        "cannot": "The age of a retained message that carries no time: that reads as unknown. No encryption. " + _SOFTWARE,
        "needs": {"topic": "one whole topic, without + or #", "words": _WORDS},
        "may": {"port": "when it is not 1883", "value": _VALUE + ". Leave it out when the whole message is the state",
                "time": _TIME, "program": _PROGRAM, "secret": _SECRET + '. There it is "user:password"'}},
}

_LINE = "add one JSON line to a .jsonl file in Station's outbox folder at every change of state and once a minute"
OTHERS = {
    "fanuc": f"FANUC: let the cell's PLC, or your program that reads the controller's OPC UA server, {_LINE}; opening the "
             "controller's own web pages can run commands, so Station never does.",
    "kuka": f"KUKA: let the cell's PLC, or your program that reads the controller's OPC UA server, {_LINE}.",
    "abb": f"ABB: let the cell's PLC, or your program that signs in to the controller with a user that may only read, {_LINE}.",
    "franka": f"Franka: its control link takes one program at a time, so let your own control program {_LINE}.",
    "kinova": f"Kinova: let your program that already uses the vendor's library {_LINE} with the arm state it reads.",
    "doosan": f"Doosan: let your program that already uses the vendor's library, or the cell's PLC, {_LINE}.",
    "staubli": f"Staubli: let the cell's PLC, or your program that reads the controller's OPC UA server, {_LINE}.",
    "unitree": f"Unitree: let your program that already uses the vendor's library {_LINE}.",
    "servo-arm": "SO-100, SO-101 and other arms on a serial cable: only one program can hold the cable, so let that program "
                 f"{_LINE}.",
    "ros2": f"Anything in ROS 2: let a small node that only subscribes to the driver's status topics {_LINE}.",
    "other": f"Any other robot: let its own software or the cell's PLC {_LINE}, or let Station read that PLC with the modbus "
             "reader.",
}

# Most telling first. "fault" is a stop whose cause the robot did not say.
STOPS = {
    "emergency_stop": "The robot reports an emergency stop",
    "protective_stop": "The robot reports a protective stop",
    "safety_fault": "The robot reports a fault in its safety system",
    "hardware": "The robot reports a fault in its hardware",
    "software": "The robot reports a fault in its program or settings",
    "fault": "The robot reports a fault",
}
STATES = {
    "by hand": "The robot is in hand control: manual mode, teaching or being moved by a person.",
    "running": "The robot reports that it is working.",
    "idle": "No program is running, and the robot reports no stop.",
}
CLEAR = "clear"          # a value that is fine and says nothing by itself


# ---------------------------------------------------------------------------------------------- settings

# GET ought to be harmless and often is not: on many devices opening a page starts, stops or switches something.
ACTS = frozenset("start stop run play pause resume reset restart reboot shutdown set write move jog go power on off toggle "
                 "open close unlock lock enable disable clear ack exec execute command commands cmd invoke trigger delete remove "
                 "home init calibrate release grip pick place drop estop abort cancel kill load connect send do launch "
                 "kcl kcldo karel comet".split())
# No list of words that act is ever whole, and robot software is written in many languages. So a page also has to say it shows.
SHOWS = re.compile(r"(?!(re)?set|clear|toggle|write|change|update|delete|remove)"
                   r".*(stat|health|info|current|latest|telemetry|monitor|overview|summary|report|data|value|metric|diagnos|\.(json|xml)$)")
COMMAND_PORTS = (502, 29999, 30001, 30002, 30003)      # on some robot each of these takes commands


def check(source):
    """The settings of one source, complete and in order, or ValueError saying what to change."""
    if not isinstance(source, dict):
        raise ValueError('Each source is one {...} with "id", "from" and "host".')
    name = source.get("from")
    if isinstance(name, str) and name in OTHERS:
        raise ValueError(OTHERS[name])
    if not isinstance(name, str) or name not in READERS:
        raise ValueError(f'"from" must be one of: {", ".join(READERS)}.')
    reader = READERS[name]
    takes = {**reader["needs"], **reader["may"]}
    unknown = sorted(str(field) for field in set(source) - {"id", "from", "host"} - set(takes))
    if unknown:
        raise ValueError(f'{words(", ".join(unknown), 80)}: not a setting of {name}. '
                         f'It takes id, from, host{"".join(", " + field for field in takes)}.')
    out = {"id": plain_id(source.get("id")), "from": name, "host": _host(source.get("host"))}
    for field in takes:
        if field in source:
            out[field] = _TESTS[field](source[field])
        elif field in reader["needs"]:
            raise ValueError(f'{name} also needs "{field}": {takes[field]}.')
        elif (name, field) in _ASSUMED:
            out[field] = _ASSUMED[name, field]
    if name == "mqtt" and "value" not in out and ("time" in out or "program" in out):
        raise ValueError('"time" and "program" need "value" too, because the message must then be JSON.')
    return out


def _local(address):
    return not (address.is_global or address.is_multicast or address.is_unspecified or address.is_reserved)


def _host(text):
    wrong = ValueError('"host" is only the address, such as 192.168.1.20, or a name on your network. '
                       "Leave out http://, the port, the page and any user name or password.")
    if not isinstance(text, str) or len(text) > 253:
        raise wrong
    if re.fullmatch(r"[0-9.]+", text):
        try:
            address = ipaddress.IPv4Address(text)
        except ValueError:
            raise wrong from None
        if not _local(address):
            raise ValueError(f"{text} is not an address on a local network.")
        return text
    # The last part must begin with a letter: computers read names such as 0x7f.1 or 192.168.1 as addresses.
    end = r"(?:[A-Za-z0-9_-]{0,61}[A-Za-z0-9_])?"
    if not re.fullmatch(rf"(?:[A-Za-z0-9_]{end}\.)*[A-Za-z]{end}", text):
        raise wrong
    return text


def _whole(low, high, what):
    def test(value):
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ValueError(f"{what} is a whole number from {low} to {high}.")
        return value
    return test


def _port(value):
    if _whole(1, 65535, '"port"')(value) in COMMAND_PORTS:
        raise ValueError(f"Port {value} takes commands on some robots, so Station does not open it.")
    return value


def _firmware(value):
    if value not in ("v3", "v4"):
        raise ValueError(f'"firmware" is {READERS["dobot"]["needs"]["firmware"]}.')
    return value


def _path(text):
    if not isinstance(text, str) or not re.fullmatch(r"/[A-Za-z0-9._~/-]{0,199}", text) or ".." in text or "//" in text:
        raise ValueError('"path" is one page such as /status, of letters, digits, dots and dashes. Nothing after a "?" is '
                         "accepted, because on many devices that is a command.")
    acts = {part.lower() for part in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", text)} & ACTS
    if acts:
        raise ValueError(f'"path" has the word {sorted(acts)[0]!r} in it. A page like that may do something when it is opened. '
                         "Give a page that only shows the state.")
    last = text.rstrip("/").rpartition("/")[2].lower()
    if last and not SHOWS.match(last):
        raise ValueError(f'"path": Station would open this page every few seconds, and nothing in {words(last, 40)!r} says that it only '
                         "shows something. Give a page such as /status or /state.json, or let the robot's software write to the outbox.")
    return text


def _dotted(text):
    if not isinstance(text, str) or len(text) > 200 or not text.isprintable() or not all(part.strip() for part in text.split(".")):
        raise ValueError("A place in the JSON is written with dots, such as robot.state or cells.0.state.")
    return text


def _name(text):
    if not isinstance(text, str) or not text.strip() or not text.isprintable() or len(text) > 100:
        raise ValueError(f"{words(text, 40)!r} is not a name Station can use.")
    return text


def _secret(text):
    try:
        return plain_id(text)
    except ValueError:                                     # somebody may have pasted the key itself, so it is not repeated
        raise ValueError('"secret" is ' + _SECRET + ".") from None


def _topic(text):
    if not isinstance(text, str) or not 0 < len(text) <= 200 or not text.isprintable() or "+" in text or "#" in text:
        raise ValueError('"topic" is one whole topic, such as cell-1/robot/state, without + or #.')
    return text


def _table(meanings, also=()):
    """The operator's table of words, ready for comparing."""
    allowed = (*STATES, *STOPS, *also)
    if not isinstance(meanings, dict) or not 0 < len(meanings) <= 200:
        raise ValueError('"words" is a table such as {"RUN": "running", "WAIT": "idle"}.')
    out = {}
    for word, meaning in meanings.items():
        if meaning not in allowed:
            raise ValueError(f'"words": {words(word, 40)} can mean {", ".join(allowed)}, not {words(meaning, 40)!r}.')
        if out.setdefault(_plain(word), meaning) != meaning:
            raise ValueError(f'"words" gives {words(word, 40)} two meanings.')
    return out


def _places(read):
    if not isinstance(read, list) or not 0 < len(read) <= 16:
        raise ValueError(f'"read" is {READERS["modbus"]["needs"]["read"]}.')
    return [_place(place) for place in read]


def _place(place):
    if not isinstance(place, dict) or not {"table", "address", "words"} <= set(place) <= {"table", "address", "words", "bit"}:
        raise ValueError('Each place in "read" has "table", "address" and "words", and "bit" for one bit of a status word.')
    if place["table"] not in tuple(TABLES):
        raise ValueError(f'"table" is one of: {", ".join(TABLES)}.')
    out = {"table": place["table"], "address": _whole(0, 65535, '"address"')(place["address"]),
           "words": _table(place["words"], (CLEAR,))}
    single = out["table"] in ("coil", "discrete")
    if "bit" in place:
        if single:
            raise ValueError(f'A {out["table"]} is one bit already. Leave out "bit".')
        out["bit"], single = _whole(0, 15, '"bit"')(place["bit"]), True
    if single and set(out["words"]) != {"0", "1"}:
        raise ValueError(f'{out["table"]} {out["address"]} is one bit: say what both "0" and "1" mean, "{CLEAR}" for the one that '
                         "says nothing.")
    return out


_TESTS = {"firmware": _firmware, "read": _places, "unit": _whole(0, 255, '"unit"'), "port": _port, "path": _path,
          "value": _dotted, "time": _dotted, "program": _dotted, "words": _table, "topic": _topic, "device": _name, "secret": _secret}
# 255 is what the Modbus guide gives for a device that is not behind a gateway.
_ASSUMED = {("modbus", "unit"): 255, ("http", "port"): 80, ("mtconnect", "port"): 5000, ("mqtt", "port"): 1883}


# ---------------------------------------------------------------------------------------------- the connection

def connect(host, port, seconds, udp=False):
    """An open socket to that address. The name is looked up beside it: a dead name server can hold a lookup for half a minute.
    Some routers answer an unknown name with a page of their own on the internet, and that must never be sent the key."""
    ends = time.monotonic() + seconds
    if not re.fullmatch(r"[0-9.]+", host):
        found = []

        def look():
            try:
                found.append(socket.gethostbyname(host))
            except OSError:
                pass
        looker = threading.Thread(target=look, daemon=True)
        looker.start()
        looker.join(seconds)
        if not found or not _local(ipaddress.IPv4Address(found[0])):
            raise socket.gaierror("no such name on this network")
        host = found[0]
    if not udp:
        return socket.create_connection((host, port), max(0.01, ends - time.monotonic()))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((host, port))
    except OSError:
        sock.close()
        raise
    return sock


class _Link(io.RawIOBase):
    """One connection with one end time, so that a feed that drips, stalls or never closes cannot hold Station up."""

    def __init__(self, sock, ends, udp=False):
        super().__init__()
        self.sock, self.ends, self.udp, self.heard = sock, ends, udp, 0

    def ask(self, request):
        """The only place that sends anything. Every request is a constant or comes from one small function in this file."""
        self.sock.settimeout(max(0.01, self.ends - time.monotonic()))
        try:
            self.sock.sendall(request)
        except OSError:
            raise _Quiet("cut it off at once") from None

    def readable(self):
        return True

    def readinto(self, room):
        left = self.ends - time.monotonic()
        try:
            if left <= 0:
                raise socket.timeout
            self.sock.settimeout(left)
            got = self.sock.recv_into(room)
        except (socket.timeout, TimeoutError):
            if self.udp:                 # nothing was ever connected, so this is the same as no answer at all
                raise
            raise _Quiet("did not finish what it began to say" if self.heard else "said nothing") from None
        except OSError as problem:
            if self.udp:                 # with UDP a closed port shows only now
                raise ConnectionRefusedError from problem
            raise _Quiet("cut it off") from None
        self.heard += got
        return got

    def take(self, count):
        """Exactly this many bytes."""
        out = bytearray()
        while len(out) < count:
            some = self.read(min(count - len(out), 65536))
            if not some:
                raise _Quiet("ended it before saying anything whole")
            out += some
        return bytes(out)

    def makefile(self, *_):              # what http.client asks a socket for
        return io.BufferedReader(self)

    def close(self):
        if not self.closed:
            self.sock.close()
        super().close()


def http_get(host, port, path, key=None):
    """One web request. It can only be a GET."""
    lines = [f"GET {path} HTTP/1.1", f"Host: {host}" if port == 80 else f"Host: {host}:{port}",
             "Accept: application/json, text/xml, application/xml", "Connection: close"]
    if key:
        lines.append(f"Authorization: Bearer {key}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")


def get(host, port, path, seconds, key=None, connect=connect):
    """(status, body) of one page. It never follows a redirect: the page Station opens is the one a person approved."""
    ends = time.monotonic() + seconds
    with _Link(connect(host, port, seconds), ends) as link:
        link.ask(http_get(host, port, path, key))
        try:
            with http.client.HTTPResponse(link, method="GET") as answer:
                answer.begin()
                status, body = answer.status, answer.read(BIGGEST + 1)
        except http.client.RemoteDisconnected:
            raise _Quiet("ended it before saying anything whole") from None
        except http.client.HTTPException:
            raise Strange from None
    if len(body) > BIGGEST:
        raise Strange(f"The answer from {host} is far too long to be a status, so Station did not read it. Check the page.")
    return status, body


def _page(net, port, path):
    status, body = net.get(port, path)
    if status in (401, 403):
        raise Strange(f"{net.host} refuses to show {path}. The key is missing or wrong.")
    if 300 <= status < 400:
        raise Strange(f"{net.host} sends Station on from {path} to another page. Give the address of the final page.")
    if status != 200:
        raise Strange(f"{net.host} has no usable answer at {path} (code {status}). Check the page and the software's version.")
    return body


def _json(text):
    try:
        return common.parse(text)
    except (ValueError, RecursionError):
        raise Strange("What came back is not whole JSON, so Station cannot read a state from it.") from None


# ---------------------------------------------------------------------------------------------- from words to a state

def _result(heard, program=None, says=()):
    """One reading out of everything the robot said: [(what it is about, the value, what that value means)].

    A stop the robot reports comes first. Then a value with no known meaning (None) makes the whole reading unknown, so that
    it can never pass for idle. Then hand control, then running, and idle only when the robot said something that means idle.
    """
    state, reason, code, text = "unknown", None, None, "The robot answered, but nothing in it tells whether it is working."
    meanings = [meaning for _, _, meaning in heard]
    stop = next((stop for stop in STOPS if stop in meanings), None)
    if stop:
        code = words(heard[meanings.index(stop)][1], 60)
        state, reason, text = "fault", "unknown" if stop == "fault" else stop, f"{STOPS[stop]} ({code})."
    elif None in meanings:
        said = "{} {}".format(*heard[meanings.index(None)]).strip()
        text = words(f'The robot answered, but "{said}" does not tell Station what it is doing.')
    else:
        state = next((state for state in STATES if state in meanings), state)
        text = dict(says).get(state) or STATES.get(state, text)
    raw = ", ".join(f"{about} {value}".strip() for about, value, _ in heard)
    return {"state": state, "reason": reason, "code": code, "raw": words(raw), "program": words(program, 100) if program else None,
            "says": text}


def _unknown(says, raw=""):
    return {"state": "unknown", "reason": None, "code": None, "raw": words(raw), "program": None, "says": words(says)}


def _first(net, ports, read, udp=False):
    """The first good answer, each try with an equal share of the time: one closed port or one lost packet is not silence."""
    trouble = None
    for number, port in enumerate(ports, 1):
        try:
            with net.dial(port, number / len(ports), udp) as link:
                return read(link)
        except (OSError, Strange) as problem:
            trouble = trouble if isinstance(trouble, Strange) else problem
    raise trouble


def _watch(link, frame):
    """For a feed that knows moving from still but not a program from none: between two moves of a program the arm stands still
    too, so watch for two seconds before calling it idle."""
    seen = None
    for _ in range(LOOKS):
        try:
            seen = frame(link)
        except OSError:
            if seen is None:
                raise
            break
        if seen["state"] != "idle":
            break
    return seen


# ---------------------------------------------------------------------------------------------- Universal Robots
# docs.universal-robots.com, Primary and Secondary Interfaces. 30011 and 30012 are the read-only ports; 30001, 30002, 30003 and
# 29999 take commands and are never opened.

UR_SAFETY = {
    1: ("NORMAL", CLEAR), 2: ("REDUCED", CLEAR), 3: ("PROTECTIVE_STOP", "protective_stop"), 4: ("RECOVERY", "by hand"),
    5: ("SAFEGUARD_STOP", "protective_stop"), 6: ("SYSTEM_EMERGENCY_STOP", "emergency_stop"),
    7: ("ROBOT_EMERGENCY_STOP", "emergency_stop"), 8: ("VIOLATION", "safety_fault"), 9: ("FAULT", "safety_fault"),
    10: ("VALIDATE_JOINT_ID", "hardware"), 11: ("UNDEFINED_SAFETY_MODE", None),
    12: ("AUTOMATIC_MODE_SAFEGUARD_STOP", "protective_stop"),
    13: ("SYSTEM_THREE_POSITION_ENABLING_STOP", "by hand"),        # the enabling switch is only used in manual mode
    14: ("TP_THREE_POSITION_ENABLING_STOP", "by hand"),
    15: ("IMMI_EMERGENCY_STOP", "emergency_stop"), 16: ("IMMI_SAFEGUARD_STOP", "protective_stop"),
    17: ("PROFISAFE_WAITING_FOR_PARAMETERS", "safety_fault"),
    18: ("PROFISAFE_AUTOMATIC_MODE_SAFEGUARD_STOP", "protective_stop"), 19: ("PROFISAFE_SAFEGUARD_STOP", "protective_stop"),
    20: ("PROFISAFE_EMERGENCY_STOP", "emergency_stop"), 22: ("SAFETY_API_SAFEGUARD_STOP", "protective_stop"),
    23: ("IO_PLANE_STOP", "protective_stop"),
}
# RUNNING here means that the brakes are off and it is ready, not that a program runs.
UR_MODES = {
    0: ("DISCONNECTED", "hardware"), 1: ("CONFIRM_SAFETY", CLEAR), 2: ("BOOTING", CLEAR), 3: ("POWER_OFF", CLEAR),
    4: ("POWER_ON", CLEAR), 5: ("IDLE", CLEAR), 6: ("BACKDRIVE", "by hand"), 7: ("RUNNING", CLEAR), 8: ("UPDATING", CLEAR),
    9: ("POWERING_OFF", CLEAR), 10: ("ARM_BOOTING", CLEAR), 11: ("ARM_UPDATING", CLEAR),
}
UR_CONTROL = {0: ("POSITION", CLEAR), 1: ("TEACH", "by hand"), 2: ("FORCE", CLEAR), 3: ("TORQUE", CLEAR)}


def _ur_parts(link):
    """The two parts that hold the state, out of the next message that has both. Everything else is skipped by its length."""
    while True:
        size, kind = struct.unpack(">IB", link.take(5))
        if not 5 <= size <= BIGGEST:
            raise Strange
        body, parts, at = link.take(size - 5), {}, 0
        while kind == 16 and len(body) - at >= 5:
            length, part = struct.unpack_from(">IB", body, at)
            if not 5 <= length <= len(body) - at:
                raise Strange
            parts[part] = body[at:at + length]
            at += length
        if 0 in parts and 3 in parts:
            if len(parts[0]) < 22 or len(parts[3]) < 68:
                raise Strange
            return parts[0], parts[3]


def _ur(source, now, net):
    robot, board = _first(net, (30011, 30012), _ur_parts)
    emergency, protective, running, paused, mode, control = robot[16:22]
    last = 74 + (16 if board[67] else 0)                  # 16 more bytes when an injection moulding interface is fitted
    safety = board[last] if len(board) > last and board[last] else board[65]        # older software sends only the second
    heard = [("safety", *UR_SAFETY.get(safety, (safety, None))), ("mode", *UR_MODES.get(mode, (mode, None))),
             ("control", *UR_CONTROL.get(control, (control, None))),
             ("program", *(("paused", "idle") if paused else ("running", "running") if running else ("not running", "idle")))]
    if emergency:
        heard.append(("signal", "emergency stopped", "emergency_stop"))
    if protective:
        heard.append(("signal", "protective stopped", "protective_stop"))
    return _result(heard)


# PolyScope X Robot API: robotstate 3.0.0, program 1.0.1, system 2.0.1. The same addresses with PUT are commands; http_get cannot.
URX = "/universal-robots/robot-api"
URX_PAGES = (
    ("safety", "/robotstate/v1/safetymode", "mode", {**dict(UR_SAFETY.values()), "EMERGENCY_STOP": "emergency_stop"}),
    ("mode", "/robotstate/v1/robotmode", "mode", dict(UR_MODES.values())),
    ("operation", "/system/v1/operationalmode", "mode", {"AUTOMATIC": CLEAR, "MANUAL": "by hand"}),
    ("program", "/program/v1/state", "state", {"PLAYING": "running", "PAUSED": "idle", "STOPPED": "idle"}),
)


def _ur_x(source, now, net):
    heard = []
    for about, path, field, meanings in URX_PAGES:
        value = _word(_dig(_json(_page(net, 80, URX + path)), field)) or "missing"
        heard.append((about, value, meanings.get(value)))
    try:                                                   # the name is a nicety; the state does not wait for it
        name = _word(_dig(_json(_page(net, 80, URX + "/program/v1/loaded")), "name"))
    except (OSError, Strange):
        name = None
    return _result(heard, name)


# ---------------------------------------------------------------------------------------------- UFACTORY xArm
# docs.supportarticle.ufactory.cc, "Data description of TCP port" (it counts bytes from 1), and the vendor's Python SDK. 502 takes
# commands.

XARM_STATES = {1: ("moving", "running"), 2: ("ready", "idle"), 3: ("paused", "idle"), 4: ("stopped", "idle"),
               5: ("settings changed", "idle"), 6: ("stopping", "idle")}
XARM_MODES = {0: ("position", CLEAR), 1: ("servo", CLEAR), 2: ("free-drive", "by hand"), 4: ("joint speed", CLEAR),
              5: ("tool speed", CLEAR), 6: ("joint planning", CLEAR), 7: ("tool planning", CLEAR), 11: ("playing a recording", CLEAR)}
# Only where the vendor's list leaves no doubt. Any other error is a fault of unknown cause.
XARM_ERRORS = {**dict.fromkeys((1, 2, 3), "emergency_stop"), **dict.fromkeys((22, 31), "protective_stop"),
               **dict.fromkeys((*range(10, 20), 28, 33, 39, 50, 51, 52, 110, 111), "hardware"),
               **dict.fromkeys((21, 23, 24, 25, 26, 32, 34, 35, 36, 40), "software")}


def _xarm_frame(link):
    size = struct.unpack(">I", link.take(4))[0]
    if not 133 <= size <= 1024:
        raise Strange
    frame = bytes(4) + link.take(size - 4)
    both, queued = struct.unpack_from(">BH", frame, 4)
    state, mode, error, warning = both & 15, both >> 4, frame[89], frame[90]
    if frame[131] > 5 or frame[132] > 5:                   # two settings from 0 to 5: the vendor's own test for a frame out of step
        raise Strange
    heard = [("arm", *XARM_STATES.get(state, (state, None))), ("mode", *XARM_MODES.get(mode, (mode, None)))]
    if error:
        heard.append(("error", f"C{error}", XARM_ERRORS.get(error, "fault")))
    if warning:
        heard.append(("warning", warning, CLEAR))
    if queued and state == 2:
        heard.append(("moves waiting", queued, "running"))
    return _result(heard, says={
        "running": "The arm is moving, though this feed cannot say whether a program or a person moves it.",
        "idle": "The arm stands still and reports no stop, though this feed cannot say whether a program is waiting."})


def _xarm(source, now, net):
    with net.dial(30001) as link:
        return _watch(link, _xarm_frame)


# ---------------------------------------------------------------------------------------------- Dobot
# TCP/IP Remote Control Interface Guide V4.6.6, section 3, and the V3 guide. 1440 bytes, low byte first. 29999 takes commands.

DOBOT_MARK = bytes.fromhex("efcdab8967452301")             # the test value both versions put in every frame
DOBOT_BOTH = {1: ("INIT", "idle"), 2: ("BRAKE_OPEN", "by hand"), 4: ("DISABLED", "idle"), 5: ("ENABLE", "idle"),
              6: ("BACKDRIVE", "by hand"), 7: ("RUNNING", "running"), 9: ("ERROR", "fault"), 10: ("PAUSE", "idle")}
DOBOT_MODES = {"v3": {**DOBOT_BOTH, 8: ("RECORDING", "by hand"), 11: ("JOG", "by hand")},
               "v4": {**DOBOT_BOTH, 3: ("POWEROFF", "idle"), 8: ("SINGLE_MOVE", "by hand"), 11: ("COLLISION", "protective_stop")}}


def _dobot(source, now, net):
    def frame(link):
        data = link.take(1440)
        if data[:2] != b"\xa0\x05" or data[48:56] != DOBOT_MARK:
            raise Strange
        mode = struct.unpack_from("<Q", data, 24)[0]
        heard = [("mode", *DOBOT_MODES[source["firmware"]].get(mode, (mode, None)))]
        # Version 4 says at 1420 which stop it was, 0 meaning active. The byte was empty before, so all zeros means nothing,
        # and it only explains an error the robot has already reported.
        safety = data[1420] if source["firmware"] == "v4" and mode == 9 else 0
        if safety and ~safety & 0b01100001:
            heard.append(("signal", "emergency stop", "emergency_stop"))
        elif safety and ~safety & 0b10:
            heard.append(("signal", "protective stop", "protective_stop"))
        return _result(heard)
    with net.dial(30005) as link:
        return _watch(link, frame)


# ---------------------------------------------------------------------------------------------- Yaskawa
# knowledge.motoman.com, High Speed Ethernet Server: Packet Header, and Controller Status Reading. Command 0x72 with service 1
# reads both status words. 0x82 to 0x8B hold the commands; this constant is the only thing sent.

HSES_STATUS = bytes.fromhex("59455243 2000 0000 03 01 00 01 00000000 3939393939393939 7200 0100 00 01 0000")
HSES_BITS = ((36, "alarm", "fault"), (37, "error", "fault"), (5, "teach mode", "by hand"), (6, "play mode", CLEAR),
             (7, "remote", CLEAR), (0, "step", CLEAR), (1, "one cycle", CLEAR), (2, "auto", CLEAR), (4, "safety speed", CLEAR),
             (38, "servo on", CLEAR), (33, "held at the pendant", CLEAR), (34, "held from outside", CLEAR),
             (35, "held by a command", CLEAR))


def _hses_status(link):
    link.ask(HSES_STATUS)
    reply = link.read(2048)
    if len(reply) < 32 or reply[:4] != b"YERC" or reply[9:12] != b"\x01\x01\x01" or reply[24] != 0x81:
        raise Strange
    if reply[25]:
        raise Strange(f"The controller refused to give its status (code {reply[25]:#04x}). Ask your Yaskawa office about it.")
    if len(reply) < 40 or struct.unpack_from("<HH", reply, 4) != (32, 8):
        raise Strange
    return struct.unpack_from("<Q", reply, 32)[0]          # the first word is bits 0 to 31, the second 32 to 63


def _yaskawa(source, now, net):
    status = _first(net, (10040,) * 3, _hses_status, udp=True)
    on = {bit for bit in range(64) if status >> bit & 1}
    heard = [("", name, meaning) for bit, name, meaning in HSES_BITS if bit in on]
    if len(on & {5, 6}) != 1:                              # exactly one of teach and play, or it is not a status at all
        heard.append(("mode", "neither teach nor play" if not on & {5, 6} else "both teach and play", None))
    working = 3 in on and not on & {33, 34, 35}
    return _result(heard + [("", "running", "running") if working else ("", "not running", "idle")])


# ---------------------------------------------------------------------------------------------- Modbus
# MODBUS Application Protocol V1.1b3 and Messaging on TCP/IP V1.0b.

TABLES = {"coil": 1, "discrete": 2, "holding": 3, "input": 4}         # the four functions that read; this file has no other
MODBUS_REFUSED = {1: "it does not offer that table", 2: "there is nothing at that address", 3: "it does not accept that length",
                  4: "it has a fault of its own", 6: "it is busy", 10: "its gateway is not set up",
                  11: "the unit behind its gateway is silent"}


def modbus_read(number, unit, table, address):
    """One request for one value."""
    return struct.pack(">HHHBBHH", number, 0, 6, unit, TABLES[table], address, 1)


def _modbus(source, now, net):
    heard = []
    with net.dial(502) as link:
        for number, place in enumerate(source["read"], 1):
            where, function = f'{place["table"]} {place["address"]}', TABLES[place["table"]]
            link.ask(modbus_read(number, source["unit"], place["table"], place["address"]))
            echo, protocol, size, _ = struct.unpack(">HHHB", link.take(7))
            if echo != number or protocol != 0 or not 3 <= size <= 254:
                raise Strange
            answer = link.take(size - 1)
            if answer[0] == function | 0x80:
                why = MODBUS_REFUSED.get(answer[1], f"code {answer[1]}")
                raise Strange(f"{net.host} would not read {where}: {why}. Check the list of places to read.")
            wide = 2 if function > 2 else 1
            if answer[0] != function or answer[1] != wide or len(answer) != 2 + wide:
                raise Strange
            value = int.from_bytes(answer[2:], "big")
            if "bit" in place:
                where, value = f'{where} bit {place["bit"]}', value >> place["bit"] & 1
            elif wide == 1:
                value &= 1
            heard.append(("", f"{where} = {value}", place["words"].get(str(value))))
    return _result(heard)


# ---------------------------------------------------------------------------------------------- the operator's own software

def _plain(word):
    return " ".join(str(word).split()).casefold()


def _dig(data, place):
    """The value at robot.state or cells.0.state, or None."""
    for part in place.split("."):
        if isinstance(data, dict):
            data = data.get(part)
        elif isinstance(data, list) and part.isascii() and part.isdigit() and int(part) < len(data):
            data = data[int(part)]
        else:
            return None
    return data


def _word(value):
    """One value as text: true, 3, RUN. None when it is not one value."""
    if isinstance(value, str):
        return value.strip() or None
    return json.dumps(value) if isinstance(value, (bool, int, float)) else None


def _when(value):
    """A written time, or seconds or milliseconds since 1970."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, timezone.utc)
    return moment(value)


def _told(source, said, now, kept=False):
    """What the operator's own software says, through the operator's own table of words."""
    about = source.get("value", "message")
    word = _word(_dig(said, source["value"]) if "value" in source else said)
    heard = [(about, "missing" if word is None else words(word, 60), None if word is None else source["words"].get(_plain(word)))]
    raw = f"{about} {heard[0][1]}"
    if "time" in source:
        try:
            age = (now - _when(_dig(said, source["time"]))).total_seconds()
        except (ValueError, OverflowError, OSError, TypeError):
            return _unknown(f'There is no time Station can read at {source["time"]}, so how old this is cannot be told.', raw)
        if age >= FRESH:
            return _unknown(f"The last word is {spoken(age)} old, so what the robot is doing now is unknown.", raw)
        if age <= -FRESH:
            return _unknown(f"Its time is {spoken(-age)} ahead of this computer's clock, so one of the two clocks is wrong and how "
                            "old this is cannot be told.", raw)
    elif kept:
        return _unknown("The broker kept this message from before and it carries no time, so its age is unknown.", raw)
    return _result(heard, _word(_dig(said, source["program"])) if "program" in source else None)


def _http(source, now, net):
    return _told(source, _json(_page(net, source["port"], source["path"])), now)


# ---------------------------------------------------------------------------------------------- MQTT
# docs.oasis-open.org, MQTT 3.1.1. Station connects, subscribes to one topic and leaves. It has no way to build a PUBLISH.

MQTT_BYE = b"\xe0\x00"
MQTT_REFUSED = {1: "it does not speak MQTT 3.1.1", 2: "it does not accept Station's name", 3: "it is not available",
                4: "the user name or password is wrong",
                5: "the user name or password is wrong, or has no rights there"}


def _mqtt_text(text):
    return struct.pack(">H", len(text.encode())) + text.encode()


def _mqtt_sized(body):
    """A packet's length, seven bits to a byte, and the packet itself."""
    size, length = len(body), bytearray()
    while size > 127:
        length.append(size & 127 | 128)
        size >>= 7
    return bytes(length) + bytes([size]) + body


def mqtt_connect(*login):
    """A clean session with no last will. The name is new every time, because a broker throws out the older of two equal names."""
    flags = 0xC2 if login else 0x02
    return b"\x10" + _mqtt_sized(_mqtt_text("MQTT") + bytes([4, flags, 0, 60]) + _mqtt_text("station" + os.urandom(8).hex())
                                 + b"".join(map(_mqtt_text, login)))


def mqtt_subscribe(topic):
    """One topic, at the lowest quality of service, so that nothing has to be sent back."""
    return b"\x82" + _mqtt_sized(b"\x00\x01" + _mqtt_text(topic) + b"\x00")


def _mqtt_packet(link):
    first, size = link.take(1)[0], 0
    for place in range(4):
        byte = link.take(1)[0]
        size += (byte & 127) << 7 * place
        if byte < 128:
            break
    else:
        raise Strange
    if size > BIGGEST:
        raise Strange
    return first, link.take(size)


def _mqtt_state(source, now, host, link):
    kept = None
    while True:
        try:
            first, body = _mqtt_packet(link)
        except OSError:
            if kept:
                return kept
            raise Silent(f'The broker at {host} answers, but nothing is said on {source["topic"]}. The robot software may have '
                         "stopped, it may not retain its last message, or this login may not read it.") from None
        if first >> 4 == 9 and body[-1:] == b"\x80":
            raise Strange(f'The broker does not let this login read {source["topic"]}.')
        if first >> 4 != 3:
            continue
        end = 2 + int.from_bytes(body[:2], "big")
        payload = body[end + (2 if first & 0b110 else 0):]
        if body[2:end] != source["topic"].encode():
            continue
        try:
            text = payload.decode("utf-8-sig")
        except ValueError:
            raise Strange(f'The message on {source["topic"]} is not text.') from None
        seen = _told(source, _json(text) if "value" in source else text, now, kept=bool(first & 1))
        if not first & 1 or seen["state"] != "unknown":
            return seen
        kept = seen                                        # kept from before and no use by itself: wait for a live one


def _mqtt(source, now, net):
    login = net.key.split(":", 1) if net.key else []
    if len(login) == 1:
        raise Strange('The secret for MQTT must be written as "user:password" in watch/secrets.json.')
    with net.dial(source["port"]) as link:
        link.ask(mqtt_connect(*login))
        first, body = _mqtt_packet(link)
        if first != 0x20 or len(body) != 2:
            raise Strange
        if body[1]:
            raise Strange(f"The broker at {net.host} refused Station: {MQTT_REFUSED.get(body[1], 'code ' + str(body[1]))}.")
        link.ask(mqtt_subscribe(source["topic"]))
        seen = _mqtt_state(source, now, net.host, link)
        try:
            link.ask(MQTT_BYE)
        except OSError:
            pass
        return seen


# ---------------------------------------------------------------------------------------------- MTConnect
# schemas.mtconnect.org, MTConnectStreams 2.0. Its times say when a value last changed, not when it was read: they are not used.

# UNAVAILABLE is allowed for the two that many machines never fill in. Execution decides, and there it is unknown.
MTC = {
    "Availability": {"AVAILABLE": CLEAR},
    "EmergencyStop": {"ARMED": CLEAR, "TRIGGERED": "emergency_stop", "UNAVAILABLE": CLEAR},
    "ControllerMode": {"AUTOMATIC": CLEAR, "FEED_HOLD": CLEAR, "UNAVAILABLE": CLEAR, "MANUAL": "by hand",
                       "MANUAL_DATA_INPUT": "by hand", "SEMI_AUTOMATIC": "by hand", "EDIT": "by hand"},
    "Execution": {"ACTIVE": "running", "WAIT": "running", **dict.fromkeys(
        ("READY", "INTERRUPTED", "FEED_HOLD", "STOPPED", "OPTIONAL_STOP", "PROGRAM_STOPPED", "PROGRAM_COMPLETED"), "idle")},
}
MTC_FAULTS = {"HARDWARE": "hardware", "ACTUATOR": "hardware", "LOGIC_PROGRAM": "software", "MOTION_PROGRAM": "software"}


def _kind(element):
    return element.tag.rsplit("}", 1)[-1]


def _mtconnect(source, now, net):
    body = _page(net, source["port"], "/current")
    if b"<!DOCTYPE" in body or b"<!ENTITY" in body or b"\0" in body:         # never in a real answer; a known way to fill the memory
        raise Strange
    try:
        from xml.etree.ElementTree import ParseError, fromstring
        root = fromstring(body)
    except ImportError:
        raise Strange("This Python cannot load its XML parser. Use a complete Python installation to read MTConnect.") from None
    except (ParseError, ValueError, LookupError):
        raise Strange from None
    devices = {device.get("name", ""): device for device in root.iter()
               if _kind(device) == "DeviceStream" and any(_kind(item) == "Execution" for item in device.iter())}
    if "device" not in source and len(devices) > 1:
        raise Strange(f'This agent serves {", ".join(sorted(devices))}. Say which one is in this cell as "device".')
    device = devices.get(source["device"]) if "device" in source else next(iter(devices.values()), None)
    if device is None:
        raise Strange(f'This agent reports no Execution for {source.get("device", "any device")}, so whether it works is unknown.')
    heard, programs = [], {}
    for item in device.iter():
        kind, value = _kind(item), (item.text or "").strip()
        if kind in MTC:
            heard.append((kind, value, MTC[kind].get(value)))
        elif kind == "Fault":
            heard.append((kind, item.get("nativeCode") or value or item.get("type"), MTC_FAULTS.get(item.get("type"), "fault")))
        elif kind == "Program" and value != "UNAVAILABLE":
            programs[item.get("subType")] = value
    return _result(heard, programs.get("MAIN") or next(iter(programs.values()), None))


# ---------------------------------------------------------------------------------------------- one reading

_READ = {"ur": _ur, "ur-x": _ur_x, "xarm": _xarm, "dobot": _dobot, "yaskawa": _yaskawa, "modbus": _modbus, "http": _http,
         "mtconnect": _mtconnect, "mqtt": _mqtt}


def reading(source, now, connect=connect, get=get, secrets=None):
    """What the robot says it is doing, within LIMIT seconds. Raises Silent when nothing answers.

    state    running, idle, fault, by hand or unknown
    reason   for a fault: protective_stop, emergency_stop, safety_fault, hardware, software or unknown
    code     for a fault: the robot's own name or number for it
    raw      what the robot said, short
    program  its name, when the robot gives it
    says     one plain sentence for a person

    connect(host, port, seconds, udp) and get(host, port, path, seconds, key, connect) are there for tests. secrets is what is in
    watch/secrets.json: {name: text}.
    """
    source = check(source)
    host, began = source["host"], time.monotonic()
    key = secrets.get(source["secret"]) if "secret" in source and isinstance(secrets, dict) else None
    if "secret" in source and not (isinstance(key, str) and key.strip() and key.isascii() and key.isprintable()):
        return _unknown(f'{source["id"]} names a key that is not in watch/secrets.json, or that cannot be sent. Nothing was asked.')
    if key and not common.belongs(secrets, source["secret"], host):
        return _unknown(f'The key of {source["id"]} was not kept for {host}, so nothing was asked. The person types it once more, with where it may go: '
                        f'./fullshift secret {source["secret"]} {host}')

    def dial(port, share=1.0, udp=False):
        ends = began + LIMIT * share
        return _Link(connect(host, port, max(0.01, ends - time.monotonic()), udp), ends, udp)

    def page(port, path):
        return get(host, port, path, max(0.01, began + LIMIT - time.monotonic()), key, connect)

    try:
        return _READ[source["from"]](source, now, SimpleNamespace(host=host, dial=dial, get=page, key=key))
    except Strange as odd:
        return _unknown(str(odd) or f'Something answers at {host}, but not the way {READERS[source["from"]]["title"]} does. '
                                    "Check the address and the kind of robot chosen.")
    except OSError as problem:
        raise Silent(_why(host, READERS[source["from"]], problem)) from None


def _why(host, reader, problem):
    if isinstance(problem, socket.gaierror):
        return f"Nothing called {host} was found on this network. Check the spelling, or give its address in numbers."
    if isinstance(problem, ConnectionRefusedError):
        return (f"{host} is there but refuses this connection. Either it is not switched on there, or a firewall is in the way. "
                f"What must be on: {reader['switch_on']}")
    if isinstance(problem, _Quiet):
        return f"{host} took the call and then {problem}. Its feed may be stuck, or taken by another program."
    if isinstance(problem, (socket.timeout, TimeoutError)):
        return (f"Nothing answers at {host}. Check its power, the network cable, whether its address changed, and the firewall. "
                f"What must be on: {reader['switch_on']}")
    return f"This computer cannot reach {host}. Check this computer's own network first, then the robot's cable and address."
