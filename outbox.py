"""The one file any robot software can write: outbox/<writer>.jsonl. One JSON object per line, one file per writer.

    {"at":"2026-12-24T09:00:00Z","event":"start","attempt":"r17","order":"A-1042"}
    {"at":"2026-12-24T09:00:41Z","event":"end","attempt":"r17","claim":"done"}

Lines are only ever added. A corrected fact is a new line, never an edited one. What is in here is what the robot's software
says about itself: a claim of "done" is a claim, and never counts as delivered. Station only reads these files. Fields it
does not know stay where they are and go nowhere. HOW holds ready-made writers for the usual kinds of robot software.
"""
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from zlib import crc32

import common
from common import moment, stamp, words
from kinds import KINDS

BLOCK = 4 << 20               # the most that is read from one file at a time, so that a runaway file cannot fill the memory
HEAD = 256                    # the first bytes of a file tell whether it is still the same file
TAIL = 4096                   # and the last ones that were read tell whether anything before them was changed
STATES = ("running", "idle", "fault", "by hand")
CLAIMS = ("done", "failed", "stopped")
EVENTS = {                    # what each line must say, and what it may say
    "start": (("attempt",), ("order",)),
    "end": (("attempt",), ("claim", "order")),
    "state": (("state",), ("reason", "code", "pose")),
    "help": (("on",), ("where",)),
    "change": (("what", "to"), ("from",)),
    "measure": (("name", "value"), ("limit", "unit", "camera")),
    "problem": ((), ("kind", "seen")),
    "alive": ((), ()),
}


def when(value):
    """A time from outside, as Station writes times. Seconds or milliseconds since 1970 are fine too."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 1e9 <= value < 1e13:
        return stamp(datetime.fromtimestamp(value / 1000 if value >= 1e11 else value, timezone.utc))
    if isinstance(value, str):                               # Python before 3.11 does not know +0200, which many tools write
        value = re.sub(r"([T ]\d\d:.*[+-]\d\d)(\d\d)$", r"\1:\2", value.strip())
    at = moment(value)
    if at.year < 2020:
        raise ValueError("that clock has not been set")
    return stamp(at)


def name(value):
    """The name of an attempt or an order, exactly as given. It is matched with other records, so it is never shortened."""
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not value.isprintable() or not value.strip() or value != value.strip() or len(value) > 200:
        raise ValueError("use a name of up to 200 plain characters, never used twice")
    return value


def _text(value):
    if not isinstance(value, (str, int, float)) or isinstance(value, bool) or not words(value):
        raise ValueError("expected some words")
    return words(value)


def _one_of(*allowed):
    def check(value):
        if not isinstance(value, str) or value.strip().lower() not in allowed:
            raise ValueError("use one of: " + ", ".join(allowed))
        return value.strip().lower()
    return check


def _yes(value):
    if value not in (True, False):
        raise ValueError("use true or false")
    return bool(value)


def _number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError("expected a number")
    return value


def _pose(value):
    """The name of the pose, or the joint positions as a short list of numbers."""
    return [_number(one) for one in value] if isinstance(value, list) and 0 < len(value) <= 32 else _text(value)


FIELDS = {"at": when, "attempt": name, "order": name, "claim": _one_of(*CLAIMS), "state": _one_of(*STATES), "reason": _text,
          "code": _text, "pose": _pose, "on": _yes, "where": _one_of("remote", "at the robot"),
          "what": _one_of("policy", "software", "program", "tool", "robot", "camera"), "from": _text, "to": _text,
          "name": _text, "value": _number, "limit": _number, "unit": _text, "camera": _text, "kind": _text, "seen": _text}


def tidy(given):
    """One line as Station understands it, and what had to be left out. Raises ValueError when the line cannot be used.

    "at" is None when the line has no usable time: whoever reads it then writes down their own clock's time, and says so.
    """
    if not isinstance(given, dict):
        raise ValueError("a line is one JSON object in { }")
    if "specversion" in given and isinstance(given.get("data"), dict):          # a CloudEvents envelope around it
        given = {"at": given.get("time"), "event": str(given.get("type")).rpartition(".")[2], **given["data"]}
    event = given.get("event")
    if not isinstance(event, str) or event not in EVENTS:
        raise ValueError('"event" must be one of: ' + ", ".join(EVENTS))
    must, may = EVENTS[event]
    out, left = {"at": None, "event": event}, []
    for field in ("at",) + must + may:
        try:
            if given.get(field) is not None:
                out[field] = FIELDS[field](given[field])
            elif field in must:
                raise ValueError(f"{event} needs it")
        except (ValueError, OverflowError, OSError) as problem:                 # OSError: a time Windows cannot hold
            if field in must:
                raise ValueError(f'"{field}": {problem}') from None
            left.append(f'"{field}" was left out: {problem}')
    if event == "problem":                                   # trouble is never dropped because its name is one we do not know
        kind = out.get("kind")
        if not kind and "seen" not in out:
            raise ValueError('a problem needs "kind" or "seen"')
        out.setdefault("seen", KINDS[kind]["title"] if kind in KINDS else f"The robot's software reports: {kind}")
        out["kind"] = kind if kind in KINDS else "other"
    return out, left


def new_lines(path, mine):
    """The whole lines added to a file since last time, and what is odd about it. `mine` is this file's memory.

    A line still being written waits for the next look. mine["top"] says whether these lines begin at the top of the file.
    """
    notes = []
    with Path(path).open("rb") as file:
        size = os.fstat(file.fileno()).st_size
        head = file.read(HEAD)
        length, mark = mine.get("head", (0, 0))
        if size < mine.get("offset", 0) or crc32(head[:length]) != mark:
            notes.append("The file was cut short or replaced. Reading it again from the top.")
            mine.clear()
        elif "tail" in mine and _tail(file, mine["offset"]) != mine["tail"]:
            mine.clear()                                     # written anew, as a table is where a line gets its end later. Nothing is lost
        offset = mine.get("offset", 0)
        file.seek(offset)
        block = file.read(BLOCK)
        end = block.rfind(b"\n") + 1
        if not end and len(block) == BLOCK:
            notes.append("There is no line end in the last 4 MB, so they were passed over. Each event must be a line of its own.")
            end = BLOCK
        tail = _tail(file, offset + end)
    rest = size - offset - end if len(block) < BLOCK else 0
    if rest and rest == mine.get("rest"):                    # not growing: nobody is still writing it
        notes.append("The last line has no line end, so it has not been read. End every line with a line end.")
    lines = block[:end].split(b"\n")[:-1]
    if any(map(_wide, lines[:1])) and not mine.get("wide"):
        mine["wide"] = True
        notes.append("The file is written as UTF-16, as older PowerShell does with >>. It could be read, but write it as UTF-8.")
    offset += end
    keep = min(offset, HEAD, len(head))
    mine.update(offset=offset, head=[keep, crc32(head[:keep])], tail=tail, top=offset == end, rest=rest)
    return [_plain(line) for line in lines], notes


def _tail(file, offset):
    start = max(0, offset - TAIL)
    file.seek(start)
    return crc32(file.read(offset - start))


def _wide(line):
    """Is this UTF-16? There, every second byte of plain text is zero. After a power cut there can be a run of zeros in any file."""
    body = line.strip(b"\0")
    return body[1::2].count(0) > len(body) / 3


def _plain(line):
    """One line as text. A line end in UTF-16 is two bytes, so its second half sits at the front of the next line."""
    if _wide(line):
        text = (line[1:] if line[:1] == b"\0" else line).decode("utf-16-le", "replace")
    else:
        line = line.strip(b"\0")
        try:
            text = line.decode("utf-8")
        except UnicodeDecodeError:
            text = line.decode("cp1252", "replace")          # what Windows programs write when nobody told them otherwise
    return text.lstrip("\ufeff")


def writer(file):
    """How a writer is named everywhere else, from the name of its file."""
    return "outbox/" + words(Path(file).stem, 60)


def read(root, memory):
    """Every new event from every writer, each with "by" naming the writer, and what was wrong as [{"part", "seen"}].

    `memory` is a plain dict that the caller keeps between calls. It holds one entry for each file. A line that cannot be
    read is counted and quoted, never guessed at.
    """
    events, problems = [], []
    folder = Path(root) / "outbox"
    if not folder.is_dir():
        return [], []
    try:
        files = sorted(path for path in folder.glob("*.jsonl") if path.is_file())    # not a pipe: that would hold us for ever
    except OSError as problem:
        return [], [{"part": "outbox", "seen": f"The outbox folder cannot be read: {words(problem.strerror or problem, 100)}."}]
    for gone in set(memory) - {path.name for path in files}:
        del memory[gone]
    for path in files:
        mine, by = memory.setdefault(path.name, {}), writer(path.name)
        try:
            found, notes = one_file(path, mine)
        except OSError as problem:                           # locked for a moment by a copy or a virus scanner, or no rights
            mine["failed"] = mine.get("failed", 0) + 1
            if mine["failed"] == 3:
                problems.append({"part": by, "seen": f"The file cannot be opened: {words(problem.strerror or problem, 100)}."})
            continue
        mine["failed"] = 0
        events += [{**event, "by": by} for event in found]
        problems += [{"part": by, "seen": note} for note in notes]
    return events, problems


def one_file(path, mine):
    """The new events in one file, and what was odd about it. `mine` is this file's memory."""
    (lines, notes), events, bad = new_lines(path, mine), [], []
    for line in lines:
        if not line.strip():
            continue
        try:
            event, left = tidy(common.parse(line))
        except (ValueError, RecursionError) as problem:
            bad.append(f'"{words(line, 80)}" ({words(problem, 120)})')
            mine["bad"] = mine.get("bad", 0) + 1             # in a row: a writer that is wrong every time, not one slip
            continue
        mine["bad"] = 0
        notes += left
        events.append(event)
    if bad:
        notes.append(f"{len(bad)} line{'s' if len(bad) > 1 else ''} could not be read. The first: {bad[0]}")
    return events, list(dict.fromkeys(notes))


def say(root, writer, event, now=None):
    """Add one line from Python. It is checked first, so that a mistake is found here and not at night."""
    line, left = tidy({"at": stamp(now or common.utcnow()), **event})
    if left:
        raise ValueError("; ".join(left))
    common.append(Path(root) / "outbox" / (common.plain_id(writer) + ".jsonl"), line)
    return line


# ------------------------------------------------------------------------------------------------ writers, ready to paste

_PYTHON = '''import json
from datetime import datetime, timezone

OUTBOX = "OUTBOX_FILE"


def tell(event, **more):
    line = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "event": event, **more}
    try:
        with open(OUTBOX, "ab") as out:
            out.write((json.dumps(line) + "\\n").encode())
    except OSError as problem:                 # a full disk must never stop the robot's own program
        print("Station's outbox:", problem)
'''

HOW = {
    "python": "# Python. Put this in the program that runs the robot and call tell() where things happen.\n" + _PYTHON + '''

# tell("start", attempt="r17", order="A-1042")    a new attempt begins. Never use a name twice, not even tomorrow.
# tell("end", attempt="r17", claim="done")        or claim="failed", or claim="stopped"
# tell("state", state="fault", code="C153A0")     running, idle, fault or by hand, each time it changes
# tell("help", on=True, where="remote")           and tell("help", on=False) when the person is done
# tell("change", what="policy", to="v42")         a new policy, software, program, tool, robot or camera
# tell("measure", name="policy answer", value=310, limit=250, unit="ms")
# tell("alive")                                   every 30 seconds, from the loop that does the work and not from a thread beside it
''',
    "cpp": '''// C++11 or later. Call it where things happen, for example:
//   tell(R"("event":"start","attempt":"r17","order":"A-1042")");
//   tell(R"("event":"end","attempt":"r17","claim":"done")");
//   tell(R"("event":"state","state":"fault","code":"C153A0")");
//   tell(R"("event":"alive")");      every 30 seconds, from the loop that does the work
#include <ctime>
#include <fstream>
#include <string>

void tell(const std::string& rest) {
  char at[32];
  const std::time_t now = std::time(nullptr);
  std::strftime(at, sizeof at, "%Y-%m-%dT%H:%M:%SZ", std::gmtime(&now));
  std::ofstream("OUTBOX_FILE", std::ios::app | std::ios::binary) << "{\\"at\\":\\"" + std::string(at) + "\\"," + rest + "}\\n";
}
''',
    "shell": '''# Any Unix shell.
tell() { printf '{"at":"%s",%s}\\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >> 'OUTBOX_FILE'; }

# tell '"event":"start","attempt":"r17","order":"A-1042"'
# tell '"event":"end","attempt":"r17","claim":"done"'
# tell '"event":"alive"'                       every 30 seconds
''',
    "powershell": '''# Windows PowerShell 5.1 or later. Do not use >> for this: it writes a kind of text that few programs can read.
function Tell($Line) {
    $Line["at"] = [DateTime]::UtcNow.ToString("s") + "Z"
    [IO.File]::AppendAllText('OUTBOX_FILE', ($Line | ConvertTo-Json -Compress) + "`n")
}

# Tell @{ event = "start"; attempt = "r17"; order = "A-1042" }
# Tell @{ event = "end"; attempt = "r17"; claim = "done" }
# Tell @{ event = "alive" }                    every 30 seconds
''',
    "plc": '''// A gateway that already reads the PLC, here Node-RED. Nothing is written to the PLC.
// 1. An input node that reads one bit: true while the cell is in a cycle.
// 2. A function node with the code below.
// 3. A "write file" node: file name OUTBOX_FILE, action "append to file", "add newline to each payload" ticked.
const was = context.get("was");
context.set("was", msg.payload);
if (was === undefined || was === msg.payload) return null;     // the first look only learns how things are
if (msg.payload) context.set("attempt", "cycle-" + new Date().toISOString().replace(/[:.]/g, "-"));
if (!context.get("attempt")) return null;
msg.payload = JSON.stringify({at: new Date().toISOString(), event: msg.payload ? "start" : "end", attempt: context.get("attempt")});
return msg;
// In the same way a fault bit becomes {"event":"state","state":"fault"}, and an inject node set to repeat every
// 30 seconds sends {"at":...,"event":"alive"}. In Ignition, a gateway tag change script does the same with
// system.file.writeFile(r"OUTBOX_FILE", system.util.jsonEncode(line) + "\\n", True)
''',
    "ros2": '''# ROS 2, any version with rclpy. Run it beside the robot. It only listens to one action and sends nothing to the robot.
# Set ACTION to the action whose goals are your attempts. "ros2 action list" shows them.
import rclpy
from action_msgs.msg import GoalStatusArray
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
''' + _PYTHON + '''

ACTION = "/stack_cubes"
OVER = {4: "done", 5: "stopped", 6: "failed"}


class Station(Node):
    def __init__(self):
        super().__init__("station_outbox")
        self.open = set()
        kept = QoSProfile(depth=10, durability=DurabilityPolicy.TRANSIENT_LOCAL, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(GoalStatusArray, ACTION + "/_action/status", self.heard, kept)
        self.create_timer(30.0, lambda: tell("alive"))

    def heard(self, message):
        for goal in message.status_list:
            name = bytes(goal.goal_info.goal_id.uuid).hex()
            if goal.status in (1, 2) and name not in self.open:
                self.open.add(name)
                tell("start", attempt=name)
            elif goal.status in OVER and name in self.open:
                self.open.remove(name)
                tell("end", attempt=name, claim=OVER[goal.status])


if __name__ == "__main__":
    rclpy.init()
    rclpy.spin(Station())
''',
}


def how(kind, root, writer="robot"):
    """One of the writers above with the full path of its file filled in, ready to paste. Makes the outbox folder if need be."""
    if kind not in HOW:
        raise ValueError("Choose one of: " + ", ".join(HOW))
    file = Path(root).resolve() / "outbox" / (common.plain_id(writer) + ".jsonl")
    file.parent.mkdir(parents=True, exist_ok=True)
    quote = {"shell": "'\\''", "powershell": "''"}.get(kind, "'")
    return HOW[kind].replace("OUTBOX_FILE", file.as_posix().replace("'", quote))         # forward slashes work on Windows too
