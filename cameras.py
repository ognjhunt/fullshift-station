"""The cameras of one cell: take a picture, compare it with the view a person approved, and say what is wrong with it.

Any layout works: fixed cameras, one that rides on the arm, one on a robot that drives, or none at all. Station only looks.
It never aims, sets or restarts a camera, and it says "cannot tell" for whatever a camera cannot show.

A camera that rides on the robot sees the room go by, so its picture is not compared as a whole. Station uses the parts of
the gripper or the bracket that stay put in the picture, or compares only at one named pose, or says that it cannot tell.
"""
import errno
import fnmatch
import hashlib
import heapq
import http.client
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from itertools import combinations
from pathlib import Path, PurePath
from statistics import median
from urllib.parse import quote, urlsplit

import common
import picture
import view
from common import clock, moment, since, spoken, stamp, words
from robots import COMMAND_PORTS

STOP = "Stop the cell the usual way, then "                   # before every instruction to touch something beside the robot
LARGE = 32 << 20             # bytes in one picture. A camera that sends more is set up wrongly
QUICK, SLOW = 8, 15          # seconds to wait for a file or a web address, and for a live camera
MOUNTS = ("fixed", "arm", "moving", "unknown")
SETTINGS = {"mount": "unknown", "late_s": 120, "limit": 0.0075, "needed": True, "robot_steers_by_it": False}
ADDED = ("approved", "marks", "pose", "broken")              # what load() adds and save() leaves out
WAYS = {"file": ("path",), "newest": ("folder", "match"), "url": ("address",), "stream": ("address",), "device": ("device",)}
KINDS = ("camera_missing", "camera_frozen", "camera_dark", "camera_swapped", "camera_moved", "camera_blocked", "camera_blurred",
         "camera_drifting")                                  # the order in which they are worth saying
THERE = 5                                                    # seconds between "I am at that pose" and a picture that still shows it
KEPT, KEPT_BYTES = 6, 64 << 20                               # pictures kept for each camera, beside the last good one
RECORD = 8 << 20                                             # bytes in one camera's record of looks before a new one is begun


class Unseen(Exception):
    """There is no picture. The text says what a person can go and look at."""


class NoFile(Unseen):
    """There is no saved picture at all. Some software keeps them only while the robot works, and clears them away after."""


# ------------------------------------------------------------------------------------------------ settings

def folder(root, *parts):
    return Path(root).joinpath("watch", *parts)


def checked(camera):
    """One camera's settings, complete and in order, or ValueError saying what to write instead."""
    if not isinstance(camera, dict):
        raise ValueError('Each camera is one {...} with "id", "view", "mount" and "picture".')
    one = {**SETTINGS, **{key: value for key, value in camera.items() if key not in ADDED and value is not None}}
    common.plain_id(one.get("id"))
    if re.fullmatch(r"(?i)con|prn|aux|nul|(com|lpt)\d", one["id"]):
        raise ValueError(f"{one['id']} cannot be a folder on Windows. Choose another name.")
    strange = set(one) - set(SETTINGS) - {"id", "view", "model", "picture", "area"}
    if strange:
        raise ValueError(f"{', '.join(sorted(map(str, strange)))} means nothing here.")
    for key in ("view", "model"):
        if key == "view" or key in one:
            if not isinstance(one.get(key), str) or not one[key].strip():
                like = "overhead, side or wrist" if key == "view" else "Logitech C920"
                raise ValueError(f'"{key}" is a few plain words, such as {like}.')
            one[key] = words(one[key], 60)
    if one["mount"] not in MOUNTS:
        raise ValueError('"mount" is fixed, arm (it rides on the arm or gripper), moving (on a mobile base, head or pan-tilt) or unknown.')
    if not _number(one["late_s"], 5, 86400):
        raise ValueError('"late_s" is how many seconds old a picture may be, from 5 to 86400.')
    if not _number(one["limit"], 0.002, 0.2):
        raise ValueError('"limit" is how far the view may move, as a share of the picture\'s width, from 0.002 to 0.2. The usual is 0.0075.')
    if not isinstance(one["needed"], bool) or not isinstance(one["robot_steers_by_it"], bool):
        raise ValueError('"needed" and "robot_steers_by_it" are true or false.')
    if "area" in one:
        area = one["area"]
        if (not isinstance(area, (list, tuple)) or len(area) != 4 or not all(_number(edge, 0, 1) for edge in area)
                or area[0] >= area[2] or area[1] >= area[3]):
            raise ValueError('"area" is where the work happens in the picture: [left, top, right, bottom], each from 0 to 1.')
    one["picture"] = _checked_way(one.get("picture"))
    return one


def _number(value, low, high):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and low <= value <= high


def _checked_way(way):
    if not isinstance(way, dict) or not isinstance(way.get("from"), str) or way["from"] not in WAYS:
        raise ValueError(f'"picture" says where pictures come from: {{"from": one of {", ".join(WAYS)}, ...}}.')
    kind, may = way["from"], {"from", *WAYS[way["from"]]} | ({"secret"} if way["from"] in ("url", "stream") else set())
    if set(way) - may or any(not isinstance(way.get(key), str) or not way[key].strip() or not way[key].isprintable()
                             for key in {*WAYS[kind], *way}):
        raise ValueError(f'A picture from "{kind}" takes: {", ".join(sorted(may - {"from"}))}. Each is text.')
    for key in ("path", "folder"):
        if key in way:
            _checked_path(way[key])
    if kind == "newest" and (way["match"].startswith(("/", "\\")) or re.search(r"\\|\*\*|(^|/)\.\.?(/|$)|:", way["match"])):
        raise ValueError('"match" is what the picture files are called, such as "*.jpg" or "*/overhead/*.jpg".')
    if kind in ("url", "stream"):
        _checked_address(way["address"], ("http", "https", "rtsp") if kind == "stream" else ("http", "https"))
    if kind == "device" and not re.fullmatch(r"(?!-)[\w .,()#&@?{}+/\\-]{1,300}", way["device"]):
        raise ValueError('"device" is the camera as this computer lists it, such as /dev/video0, 0, or USB Camera.')
    if "secret" in way:
        common.plain_id(way["secret"])
    return dict(way)


def _checked_path(text, pure=PurePath):
    path = pure(text)
    if ".." in path.parts or text.startswith("~") or ((path.drive or path.root) and not path.is_absolute()):
        raise ValueError(f"{text}: write the full path, or a path inside the data folder without any '..' in it.")
    if text.startswith(("\\\\", "//")):                       # opening one sends this person's sign-in to that computer
        raise ValueError(f"{text}: give that network folder a drive letter or mount it, and write that path.")


def _checked_address(text, schemes):
    try:
        parts = urlsplit(text)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if not host or parts.scheme not in schemes or re.search(r"""[\s'"\\<>^`{|}]""", text) or not text.isascii():
        raise ValueError(f'"address" is a whole address that starts with {" or ".join(one + "://" for one in schemes)}.')
    if parts.username is not None or re.search(r"(?i)pass|pwd|token|secret|api_?key", parts.query):
        raise ValueError(f'Leave names and passwords out of the address. {keep("NAME", host)} Then write that NAME here as "secret".')
    if port in COMMAND_PORTS:
        raise ValueError(f"Port {port} takes commands on some robots, so Station does not open it.")


def load(root):
    """The cameras of this station, each with "approved" (when its view was accepted, or None) and "marks" (how many landmarks
    can show that it moved, 0 when it cannot tell). [] when there is no file.

    One wrong entry never hides the others: it comes back with "broken", and every look at it says what to put right.
    """
    listed = common.read(folder(root, "cameras.json"), [])
    if not isinstance(listed, list):
        raise ValueError("watch/cameras.json is a list of cameras: [{...}, {...}].")
    out, names = [], set()
    for number, one in enumerate(listed, 1):
        try:
            one = checked(one)
            if one["id"].lower() in names:
                raise ValueError(f"Two cameras are called {one['id']}.")
        except ValueError as problem:
            called = one.get("id") if isinstance(one, dict) else None
            safe = isinstance(called, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,59}", called) and called.lower() not in names
            one = {**SETTINGS, "id": called if safe else f"camera-{number}", "view": "", "picture": {}, "broken": words(problem)}
        names.add(one["id"].lower())
        out.append({**one, **_accepted(root, one)})
    return out


def save(root, cameras):
    """Check every camera and replace the list. Nothing is saved when one of them is wrong."""
    listed = [checked(one) for one in cameras]
    if len({one["id"].lower() for one in listed}) < len(listed):
        raise ValueError("Give every camera a name of its own.")
    plugged = {}
    for one in listed:
        device = one["picture"].get("device")
        if device and plugged.setdefault(device, one["id"]) != one["id"]:
            raise ValueError(
                f"{one['id']} and {plugged[device]} are both {device}, so both would show the same camera. "
                "Two of one make need their long names. On Windows that is the one that starts with @device_pnp_, below each camera in the "
                "list that ffmpeg -list_devices true -f dshow -i dummy prints. On Linux it is the one in /dev/v4l/by-path.")
    common.write(folder(root, "cameras.json"), listed)
    return listed


# ------------------------------------------------------------------------------------------------ taking a picture

_waiting, _turns = {}, {}


def _within(seconds, key, do):
    """A dead network drive can hold a read for ever and nothing can end it. So it waits beside the watch, one for each camera."""
    before = _waiting.get(key)
    if before and before.is_alive():
        raise Unseen("The last look at it has still not come back. Check the drive, network or camera it comes from.")
    out = []

    def go():
        try:
            out.append((do(), None))
        except Exception as problem:
            out.append((None, problem))
    _waiting[key] = thread = threading.Thread(target=go, daemon=True)
    thread.start()
    thread.join(seconds)
    if not out:
        raise Unseen(f"No answer within {seconds} seconds. Check the drive, network or camera it comes from.")
    if out[0][1]:
        raise out[0][1]
    return out[0][0]


def take(camera, root, now, opener=None, run=subprocess.run, system=sys.platform, wait=time.sleep):
    """One fresh picture: {"data": bytes, "taken": when the picture itself was made, or None when nobody can say, "from"}.

    Raises Unseen with one plain sentence about what to look at. It always comes back within about twenty seconds.
    "device" opens the camera itself, and most cameras let only one program in: use it only for one the robot does not use.
    """
    if camera.get("broken"):
        raise Unseen(f"Its settings are not right: {camera['broken']}")
    # The watch looks each minute, and an agent wants a picture the moment a unit ends. A camera serves one of them at a time.
    turn = _turns.setdefault((str(root), camera["id"]), threading.Lock())
    if not turn.acquire(timeout=SLOW + QUICK):
        raise Unseen("Another look at it has still not come back. Check the drive, network or camera it comes from.")
    try:
        return _take(camera, Path(root), now, opener, run, system, wait)
    finally:
        turn.release()


def _take(camera, root, now, opener, run, system, wait):
    way = camera["picture"]
    kind = way["from"]
    refused = controller(root, way["address"]) if "address" in way else None
    if refused:
        raise Unseen(refused)
    if kind == "file":
        data, taken = _within(QUICK, (str(root), camera["id"]), lambda: _steady([root / way["path"]], wait))
    elif kind == "newest":
        data, taken = _within(QUICK, (str(root), camera["id"]), lambda: _steady(_newest(root / way["folder"], way["match"]), wait))
    elif way.get("address", "").startswith("http"):
        login = _login(root, way)
        data, taken = _within(QUICK + 2, (str(root), camera["id"]), lambda: _fetch(root, way["address"], login, opener)), None
    elif kind == "stream":
        login = _login(root, way)
        data, taken = _rtsp(way["address"], login, run), None
    else:
        data, taken = _device(way["device"], run, system), stamp(now)
    return {"data": data, "taken": taken, "from": kind}


def outdated(camera, shot, now):
    """Why a picture that was just fetched does not show how things are now, or None. The robot's software may have saved it long ago."""
    age = since(shot["taken"], now) if shot["taken"] else 0
    return f"Its newest picture is {spoken(age)} old. Nothing newer has been saved." if age > camera["late_s"] else None


def _steady(paths, wait):
    """The first of these files that is a whole picture nobody is still writing: its bytes, and when it was written."""
    if not paths:
        raise NoFile("There is no picture yet with the name its settings give. Is the robot's software saving them, and to that folder?")
    problem = None
    for turn in range(4):
        for path in paths:
            kind = Unseen
            try:
                data, at, whole = _file(path)
            except FileNotFoundError:
                kind = NoFile
                problem = f"There is no file {path.name} where its settings point. Is the robot's software still saving its pictures there?"
            except PermissionError:
                problem = f"This computer does not let Station read {path.name}. Allow this person's account to read that folder."
            except OSError as trouble:
                problem = f"{path.name} could not be read: {trouble.strerror or type(trouble).__name__}. Check the drive or network it is on."
            else:
                if whole or (turn == 3 and data):            # reading it as a picture will say what is wrong with it
                    return data, stamp(datetime.fromtimestamp(at, timezone.utc))
                problem = f"{path.name} is empty or still being written. Is the disk full?"
        if turn < 3:
            wait(0.15)
    raise kind(problem)


def _file(path):
    """(the bytes, when they were written, are they a whole picture that stood still while it was read)."""
    if not stat.S_ISREG(path.stat().st_mode):                # a device or a pipe would never end
        raise Unseen(f"{path.name} is not an ordinary file.")
    with path.open("rb") as file:
        before = os.fstat(file.fileno())
        if before.st_size > LARGE:
            raise Unseen(f"{path.name} is {before.st_size >> 20} MB, too large for one picture. Have it saved as JPEG.")
        # A fixed 32 MiB read reserves that much even for a tiny frame. Detect growth with one extra byte.
        data = file.read(before.st_size + 1)
        if len(data) > before.st_size:
            data += file.read(LARGE + 1 - len(data))
            if len(data) > LARGE:
                raise Unseen(f"{path.name} grew beyond {LARGE >> 20} MB, too large for one picture.")
        after = os.fstat(file.fileno())
    return data, after.st_mtime, (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns) and _ends(data)


def _ends(data):
    """Does the file run to the end its own kind says it has?"""
    if data[:2] == b"\xff\xd8":
        return data.rfind(b"\xff\xd9") > len(data) // 2      # a small picture for previews may end near the start
    if data[:4] == b"\x89PNG":
        return b"IEND" in data[-64:]
    if data[:2] == b"BM":
        return len(data) >= int.from_bytes(data[2:6], "little")
    return bool(data)


def _newest(place, match):
    """The three newest files that fit, newest first. Where a folder's name has a * only the three newest folders are opened, so
    that a year of recordings costs no more than a day of them."""
    places = [place]
    *steps, last = match.split("/")
    try:
        for step in steps:
            places = _latest(places, step, os.DirEntry.is_dir) if re.search(r"[*?\[]", step) else [one / step for one in places]
        return _latest([one for one in places if one.is_dir()] if steps else places, last, os.DirEntry.is_file)
    except (FileNotFoundError, NotADirectoryError):
        raise NoFile("The folder its settings name is not there. Check the drive, and where the robot's software saves its "
                     "pictures.") from None
    except PermissionError:
        raise Unseen("This computer does not let Station open that folder. Allow this person's account to read it.") from None
    except OSError as trouble:
        raise Unseen(f"The folder of its pictures cannot be read: {trouble.strerror or type(trouble).__name__}. "
                     "Check the drive or network it is on.") from None


@contextmanager
def _listing(place):
    """Check each frame relative to the same open folder where the OS supports it."""
    if os.scandir in os.supports_fd and hasattr(os, "O_DIRECTORY"):
        directory = os.open(place, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                stream = os.scandir(directory)
            except OSError as error:
                # Scanning a handle can require a second one. Fall back to
                # the ordinary one-handle scan only when no spare is available.
                if error.errno not in (errno.EMFILE, errno.ENFILE):
                    raise
            else:
                with stream:
                    # entry.path is just a basename when scanning a handle.
                    yield stream, os.path.join(place, "")
                if not os.path.samestat(os.fstat(directory), os.stat(place)):
                    raise Unseen("The picture folder changed while Station was checking it. Try again.")
                return
        finally:
            os.close(directory)

    with os.scandir(place) as entries:
        yield entries, ""


@lru_cache(maxsize=64)
def _matcher(pattern):
    """Cache the compiled wildcard, never the folder listing."""
    match = re.compile(fnmatch.translate(os.path.normcase(pattern))).match
    if os.name == "posix":
        return match
    return lambda name: match(os.path.normcase(name))


def _latest(places, name, wanted):
    matches = _matcher(name)
    found = []
    for place in places:
        with _listing(place) as (entries, prefix):
            for entry in entries:
                if entry.name.startswith(".") or not matches(entry.name):
                    continue
                try:
                    if wanted(entry):
                        choice = (entry.stat().st_mtime, prefix + entry.path)
                        if len(found) < 3:
                            heapq.heappush(found, choice)
                        elif choice > found[0]:
                            heapq.heapreplace(found, choice)
                except FileNotFoundError:                    # cleared away while the list was read
                    continue
    return [Path(path) for _, path in sorted(found, reverse=True)]


def keep(name, host):
    """How a person gives Station the login of a camera, and says that it may go to this camera only."""
    return f'At this computer type: ./fullshift secret {name} {host}  and then the login, written as user:password.'


def _login(root, way):
    if "secret" not in way:
        return None
    name, host = way["secret"], common.host_of(way["address"])
    try:
        kept = common.read(folder(root, "secrets.json"), {}) or {}
        held = kept.get(name)
    except (ValueError, OSError, AttributeError):
        raise Unseen("watch/secrets.json cannot be read, so Station cannot sign in to this camera.") from None
    if not isinstance(held, str) or ":" not in held:
        raise Unseen(f"It needs a name and password. {keep(name, host)}")
    if not common.belongs(kept, name, host):
        raise Unseen(f"The login {name} was not kept for {host}, so it is not sent there. If that is right, {keep(name, host)[0].lower()}{keep(name, host)[1:]}")
    return held.split(":", 1)


class _CloseChallenge(urllib.request.BaseHandler):
    # Authentication needs the headers only. Release the first socket before urllib retries with a login.
    handler_order = 100

    def http_error_401(self, request, answer, code, says, headers):
        answer.close()


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, answer, code, says, headers, address):
        old, new = urlsplit(request.full_url), urlsplit(address)
        if new.hostname != old.hostname or new.scheme not in (old.scheme, "https") or new.port in COMMAND_PORTS:
            answer.close()
            raise Unseen("It sends Station on to another address. If that is right, write the final address in its settings.")
        return super().redirect_request(request, answer, code, says, headers, address)


ROBOT_PICTURES = {(4242, "/current.jpg")}                    # one maker's wrist camera is served from the controller's own address


def _fetch(root, address, login, opener=None, timer=time.monotonic):
    """One picture from a web address: a snapshot, or the first whole picture of a stream of JPEGs. The feed is then closed."""
    parts = urlsplit(address)
    host = parts.hostname
    if opener is None:
        handlers = [urllib.request.ProxyHandler({}), _SameHost()]            # a camera is on site: never through a proxy
        if login:
            keys = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            keys.add_password(None, address, *login)
            handlers += [_CloseChallenge(), urllib.request.HTTPDigestAuthHandler(keys), urllib.request.HTTPBasicAuthHandler(keys)]
        opener = urllib.request.build_opener(*handlers).open
    end = timer() + QUICK
    try:
        asked = urllib.request.Request(address, headers={"User-Agent": "Station", "Accept": "image/*, multipart/*"})
        with opener(asked, timeout=5) as answer:
            kind, data = answer.headers.get_content_type(), bytearray()
            multipart, first = kind.startswith("multipart/"), -1
            while len(data) <= LARGE and timer() < end:
                piece = answer.read1(1 << 16)
                if not piece and multipart:
                    break
                if not piece:
                    if kind.startswith("text/") or data.lstrip()[:1] == b"<":
                        raise Unseen(f"{host} answers with a page and not with a picture. Find the camera's snapshot address in its manual.")
                    return bytes(data)
                previous = len(data)
                data += piece
                if multipart:
                    # A marker may straddle two reads. Search only the new bytes and its possible prefix.
                    if first < 0:
                        first = data.find(b"\xff\xd8\xff", max(0, previous-2))
                    if first >= 0:
                        last = data.find(b"\xff\xd9", max(first, previous-1))
                        if last > 0:
                            return bytes(memoryview(data)[first:last + 2])
    except urllib.error.HTTPError as problem:
        problem.close()
        if problem.code in (401, 403):
            raise Unseen(f"{host} does not accept the name and password." if login else
                         f'{host} wants a name and password. {keep("NAME", host)} Then put "secret": "NAME" in its settings.') from None
        raise Unseen(f"{host} answers, but gives no picture at that address (it says {problem.code}). "
                     "Check the camera's snapshot address.") from None
    except ValueError:                                       # a way of signing in that Python does not know
        raise Unseen(f"{host} asks for a sign-in that Station does not know. Turn on basic or digest sign-in on the camera.") from None
    except (OSError, http.client.HTTPException):
        raise Unseen(f"Nothing answers at {host}. Check whether its address changed. "
                     f"{STOP}check the camera's power and network cable.") from None
    raise Unseen(f"{host} did not send one whole picture in {QUICK} seconds. Check that its address gives JPEG pictures. "
                 f"{STOP}check its network cable.")


def controller(root, address, look_up=False):
    """Why this address is not asked for a picture, or None. It is the robot's own controller: on some, opening a page is a command.

    However it is written, it is seen to be one. `look_up` also asks the network what a name stands for (common.addresses).
    """
    parts = urlsplit(address)
    host = parts.hostname
    if (parts.port, parts.path) in ROBOT_PICTURES:
        return None
    try:
        listed = common.read(folder(root, "sources.json"), [])
    except (ValueError, OSError):
        listed = []
    here = {"localhost", "127.0.0.1", "::1"}                 # this computer itself may well serve a camera
    robots = {place for one in (listed if isinstance(listed, list) else []) if isinstance(one, dict) and one.get("host")
              for place in common.addresses(one["host"], look_up)} - here
    if robots & common.addresses(host, look_up):
        return (f"{host} is the robot's own controller, and Station sends a controller nothing but its own fixed questions. "
                "Use the camera's own address, or have the robot's software save its pictures to a folder.")
    return None


# What ffmpeg says, and what a person can do about it. Its own words are never shown: they can hold the password.
SAYS = (
    (("401 unauthorized", "403 forbidden"), "It does not accept the name and password. Type them again with ./fullshift secret, as user:password."),
    (("404 not found", "404 stream"), "It answers, but has no stream at that address. Check the address in the camera's manual."),
    (("no such file", "no such device", "could not find", "not found", "cannot find"),
     f"This computer does not see that camera. Check its name in the settings. {STOP}check its cable and plug."),
    (("permission denied", "not permitted", "not authorized", "access denied"),
     "This computer does not let Station use the camera. Allow it in the computer's privacy settings, then try again."),
    (("refused", "unreachable", "no route", "timed out", "failed to resolve", "name or service"),
     f"Nothing answers at its address. Check whether that changed. {STOP}check the camera's power and network cable."),
    (("busy", "in use", "could not run graph", "i/o error", "input/output error"),
     "The robot's software is probably using this camera, and it lets only one program in. Have that software save its pictures to a folder, "
     "and point Station there."),
)


# Prefer TCP so a busy network does not lose parts of a picture. One still
# needs a complete key frame, but no estimate of the stream's frame rate.
RTSP_OPTIONS = b"option rtsp_transport tcp\noption fpsprobesize 0\n"


def _ffmpeg(arguments, feed, run):
    tool = picture.ffmpeg()
    if not tool:
        raise Unseen("This needs ffmpeg, which is not on this computer. Install it, or have the robot's software save its pictures "
                     "to a folder.")
    try:
        done = run([tool, "-v", "error", *arguments, "-an", "-frames:v", "1", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "pipe:1"],
                   timeout=SLOW, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                   **({"input": feed} if feed else {"stdin": subprocess.DEVNULL}))
    except subprocess.TimeoutExpired:
        raise Unseen(f"It gave no picture in {SLOW} seconds. Check that no other program is using it. "
                     f"{STOP}check its power and cable.") from None
    except OSError:
        raise Unseen("ffmpeg is on this computer but does not start. Install it again.") from None
    if feed and RTSP_OPTIONS in feed and b"unknown keyword" in done.stderr:      # FFmpeg before 5.0 tries UDP, then TCP
        return _ffmpeg(arguments, feed.replace(RTSP_OPTIONS, b""), run)
    if done.returncode or not done.stdout:
        said = re.sub(r"\S+://\S+", "", done.stderr.decode(errors="replace").lower())
        says = SAYS[:-1] if feed else SAYS                   # only a camera plugged in here can be held by another program
        raise Unseen(next((tell for signs, tell in says if any(sign in said for sign in signs)),
                          f"It gave no picture that ffmpeg could read. Check its settings. {STOP}check its cable."))
    return done.stdout


def _rtsp(address, login, run):
    """The address goes in through ffmpeg's own list of inputs and not on its command line, where every program on this computer
    could read the password. Only whole pictures are read, so a look never lands in a half-built one."""
    if login:
        address = address.replace("://", "://" + ":".join(quote(part, safe="") for part in login) + "@", 1)
    feed = f"ffconcat version 1.0\nfile '{address}'\n".encode() + RTSP_OPTIONS
    # Decode slices of this picture in parallel without queuing later frames
    # for other decoder threads. Leave the JPEG encoder and quality unchanged.
    return _ffmpeg(["-protocol_whitelist", "pipe,rtsp,rtp,tcp,udp", "-safe", "0", "-thread_type:v", "slice",
                    "-skip_frame", "nokey", "-f", "concat", "-i", "pipe:0"], feed, run)


def _device(name, run, system):
    if system.startswith("win"):
        source = ["-f", "dshow", "-i", f"video={name}"]
    elif system == "darwin":
        source = ["-f", "avfoundation", "-framerate", "30", "-i", f"{name}:none"]
    else:
        if not re.fullmatch(r"/dev/(video\d+|v4l/by-(id|path)/[\w.:+-]+)", name):
            raise Unseen("On Linux the camera's name is like /dev/video0. Correct it in its settings.")
        source = ["-f", "v4l2", "-i", name]
    # A webcam's first pictures are dark: it sets its own brightness while it runs.
    return _ffmpeg([*source, "-vf", r"select=gte(n\,10)"], None, run)


# ------------------------------------------------------------------------------------------------ the approved view

BRACKET = (f"{STOP}put patterned tape or a printed marker on a part of the gripper or bracket that this camera always sees and that does "
           "not open or close. Or have the robot's software stop at one named pose in each cycle and report it.")
BENCH = f"{STOP}put patterned tape or a printed marker at two or more corners of the bench, fixed to it and not to anything that moves"


def approve(root, camera_id, pictures, now, by, pose=None):
    """Accept what this camera shows as right. From now on it is compared with these pictures. A person decides this, by name.

    `pictures` are paths or bytes, best four to eight of them. For a fixed camera the arm is in a different place in each. For one
    that rides on the robot they are taken from different places, with the gripper open in some and closed in others; or all at
    one `pose` that the robot's software can report by name.
    Returns {"approval", "marks", "can_see_movement", "hint"}. Earlier approvals are kept.
    """
    camera = next((one for one in load(root) if one["id"] == camera_id), None)
    if not camera or camera.get("broken"):
        raise ValueError(camera["broken"] if camera else f"There is no camera called {words(camera_id, 60)} in the settings.")
    if not common.is_person(by):
        raise ValueError("Accepting a view is a person's decision. Give that person's name.")
    by = words(by, 60)
    if not 1 <= len(pictures) <= 12:
        raise ValueError("Give from one to twelve pictures of this view. Four to eight are best.")
    rides = camera["mount"] != "fixed"
    pose = words(pose, 60) if pose and rides else None

    shown = folder(root, "views", camera_id)
    shown.mkdir(parents=True, exist_ok=True)
    # The number, not the time, says which is the newest: a computer's clock can be put back.
    number = max((int(one.name[:4]) for one in shown.iterdir() if re.match(r"\d{4}-", one.name)), default=0) + 1
    place = shown / f"{number:04d}-{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"
    place.mkdir()
    try:
        return _approve(camera, place, pictures, now, by, pose)
    finally:
        if not (place / "view.json").is_file():              # written last: the approval before this one stays in force
            shutil.rmtree(place, ignore_errors=True)


def _approve(camera, place, pictures, now, by, pose):
    greys, names = [], []
    for count, one in enumerate(pictures, 1):
        try:
            data = bytes(one) if isinstance(one, (bytes, bytearray)) else _file(Path(one))[0]
            greys.append(picture.read(data))
        except (OSError, Unseen, picture.Unreadable) as problem:
            raise ValueError(f"Picture {count} cannot be used: {problem}") from None
        names.append(f"{count}{suffix(data)}")
        (place / names[-1]).write_bytes(data)
        del data                                             # only one large picture at a time

    plate, marks, problem = _marks(camera, greys, pose)
    lights = [view.light(one) for one in greys]
    sharp = [one["crisp"] / max(1, one["contrast"]) for one in lights]
    bright = median(one["bright"] for one in lights)
    hint = ("The view is dark. Switch on the light the cell works in and approve it again." if bright < 40 else
            problem if problem and not marks else
            f"The view looks soft. {STOP}check that the lens is clean and in focus, and approve it again." if median(sharp) < 0.65 else
            problem or (None if len({one.data.tobytes() for one in greys}) >= 4 else
                        "This rests on few pictures. Approve it again with four or more, the arm in a different place in each."))
    picture.write_png(place / "plate.png", plate.width, plate.height,
                      [bytes(max(0, min(255, round(value))) for value in plate.row(y)) for y in range(plate.height)])
    common.write(place / "view.json", {
        "camera": camera["id"], "approved": stamp(now), "by": by, "pose": pose, "mount": camera["mount"], "view": camera["view"],
        "marks": [[mark["x"], mark["y"]] for mark in marks], "pictures": names, "full": list(greys[0].full), "bright": bright,
        "contrast": median(one["contrast"] for one in lights), "soft": round(min(0.55 * median(sharp), 0.65 * min(sharp)), 3)})
    return {"approval": place.name, "marks": len(marks), "can_see_movement": bool(marks), "hint": hint}


def suffix(data):
    return {b"\xff\xd8": ".jpg", b"\x89P": ".png", b"BM": ".bmp", b"P5": ".pgm", b"P6": ".ppm"}.get(bytes(data[:2]), ".picture")


def _marks(camera, greys, pose):
    """The view without the arm, the landmarks that can show movement or [], and why there are none or what would be better."""
    if camera["mount"] == "unknown":
        return view.empty(greys), [], "Say in its settings whether this camera is fixed, on the arm or on a moving part. Then approve it again."
    rides, use, least = camera["mount"] != "fixed", greys, None
    if rides and not pose:
        use = []                                             # only pictures from truly different places say what rides along
        for one in greys:
            if all(_changed(one, other) > 0.25 for other in use):
                use.append(one)
        if len(use) < 4:
            return view.empty(greys), [], ("Take at least four pictures from clearly different places, with the gripper open in some and closed "
                                             "in others. " + BRACKET)
        least = math.ceil(0.75 * len(use))
    plate, marks = view.landmarks(use, least=least)
    if len(marks) < view.ENOUGH:
        return plate, [], BRACKET if rides else (
            "These few pictures do not show enough that stays still. Take four or more in one go, with the arm in a different place in "
            "each and nobody touching the camera between them.") if 1 < len(greys) < 4 else (
            f"This view is too plain to show whether the camera moved. {BENCH}, and approve it again.")
    area = _area(camera, marks, plate, pose)
    seen = [view.compare(one, marks, plate, area) for one in use]
    placed = [one["shift"] for one in seen if one["answer"] == "placed"]
    if 2 * len(placed) <= len(use) or max(placed) > camera["limit"]:
        return plate, [], BRACKET if rides else ("These pictures do not agree with each other: the camera or the bench moved between them, or "
                                                   "something in the view sways. Hold everything but the arm still and take them again.")
    if not rides and len(greys) > 1 and max(_changed(one, greys[0], 12) for one in greys[1:]) < 0.005:
        return plate, marks, "The robot stood still in all of these. Approve it again with the arm in a different place in each picture."
    if len(marks) < 1.5 * view.ENOUGH:
        return plate, marks, BRACKET if rides else (
            f"There is little in this view to go by. For a surer answer: {BENCH}, and approve it again.")
    return plate, marks, None


def _changed(one, other, by=20):
    """The share of two pictures that differs, apart from the light being brighter or darker."""
    if (one.width, one.height) != (other.width, other.height):
        return 1.0
    shift = (sum(one.data) - sum(other.data)) / len(one.data)
    return sum(abs(a - b - shift) > by for a, b in zip(one.data, other.data)) / len(one.data)


def _area(camera, marks, plate, pose):
    """Where the shift is measured. For landmarks on the gripper that is the gripper: they say nothing about the far corners."""
    if camera["mount"] == "fixed" or pose:
        return camera.get("area")
    across, down = [mark["x"] / plate.width for mark in marks], [mark["y"] / plate.height for mark in marks]
    return min(across), min(down), max(across), max(down)


def _newest_view(root, camera_id):
    try:
        places = sorted((one for one in folder(root, "views", camera_id).iterdir() if (one / "view.json").is_file()), reverse=True)
    except FileNotFoundError:
        return None
    return places[0] if places else None


def _accepted(root, camera):
    try:
        place = _newest_view(root, camera["id"])
        held = common.read(place / "view.json") if place else None
        if held and held["mount"] == camera["mount"]:
            return {"approved": held["approved"], "marks": len(held["marks"]), "pose": held["pose"]}
    except (ValueError, KeyError, TypeError, OSError):
        pass                                                 # each look says that it cannot be read
    return {"approved": None, "marks": 0, "pose": None}


def approved(root, camera):
    """The view in force, ready to compare with, or (None, why there is none)."""
    try:
        place = _newest_view(root, camera["id"])
        if not place:
            return None, "Nobody has approved its view yet"
        held = common.read(place / "view.json")
        if held["mount"] != camera["mount"]:
            return None, f"Its view was approved as {held['mount']} and its settings now say {camera['mount']}: approve it again"
        plate = picture.read(place / "plate.png")
        rows = view.smooth(plate)
        marks = [dict(x=x, y=y, shape=view.patch(rows, x, y)) for x, y in held["marks"]]
        if any(mark["shape"] is None for mark in marks):
            raise ValueError
        return dict(held, id=place.name, place=place, plate=plate, marks=marks), None
    except (ValueError, KeyError, TypeError, IndexError, OSError):
        return None, "Its approved view cannot be read: approve it again"


# ------------------------------------------------------------------------------------------------ one look

def look(root, camera, now, robot=None, taker=take):
    """Look once. Returns {"camera","at","picture","age_s","answer","shift","signals"} and adds a line to the record of looks.

    `robot` is what is known of the robot: {"state","fresh","pose"}, any of them missing. One look is one look: how many of them
    it takes before anybody is called is not decided here. Every kind of camera trouble is answered each time: yes, no or None.
    """
    root, name, at = Path(root), camera["id"], stamp(now)
    memory = _memory(root, name)
    robot = robot if robot and robot.get("fresh") is not False else {}
    found, more, data, age, one, fresh = {}, {}, None, None, None, False
    try:
        shot = taker(camera, root, now)
        data = shot["data"]
        one = picture.read(data)
    except Unseen as problem:
        rests = isinstance(problem, NoFile) and robot.get("state") not in (None, "unknown", "running")
        found["camera_missing"] = None if rests else True, f"No picture from the {name} camera. {problem}" + (
            " The robot is not working either, so its software may only have stopped saving." if rests else ""), {}
    except picture.Unreadable as problem:
        found["camera_missing"] = True, f"The {name} camera gives something that is not a whole picture. {problem}", {}
    except (OSError, ValueError, MemoryError) as problem:    # whatever it was, it is not a camera that works
        found["camera_missing"] = True, f"Station could not read the {name} camera ({type(problem).__name__}).", {}
    if one:
        found["camera_missing"] = False, f"The {name} camera gives a picture.", {}
        age = since(shot["taken"], now) if shot["taken"] else None
        age = None if age is None or age < -60 else max(0, round(age))       # ahead of this computer's clock: its age is not known
        held, why = approved(root, camera)
        fresh = _fresh(found, camera, one, shot["from"], age, robot, memory, now)
        if fresh:
            _health(found, camera, one, held)
            more = _where(found, root, camera, one, held, why, robot, memory, now, age or 0)
    for kind in KINDS:
        found.setdefault(kind, (None, f"There is no {'new ' if one else ''}picture from the {name} camera to tell this from.", {}))
    _makers_word(found, memory)

    wrong = [kind for kind in KINDS if found[kind][0]]
    result = {"camera": name, "at": at, "picture": None, "age_s": age, "shift": more.get("shift"), "answer": (
        wrong[0].replace("camera_", "") if wrong else "cannot tell" if found["camera_moved"][0] is None else "in place")}
    if memory.get("behind", {"looks": 0})["looks"] >= 3 and memory["behind"]["age"] > camera["late_s"]:
        result["behind"] = memory["behind"]["age"]
    try:
        if one:
            result["picture"] = _keep(root, name, data, memory, now, good=fresh and not wrong)
    except OSError as problem:
        result["unsaved"] = f"The picture could not be saved: {problem.strerror or type(problem).__name__}. Is the disk full?"
    shown = [path for path in (memory.get("before"), result["picture"]) if path] if wrong else []
    result["signals"] = [_signal(kind, name, *found[kind], shown, memory, now) for kind in KINDS]
    _record(root, name, memory, {
        **{key: result[key] for key in ("at", "answer", "shift", "age_s", "picture")},
        **{key: more[key] for key in ("right", "down") if key in more},
        "on": wrong, "cannot": [kind for kind in KINDS if found[kind][0] is None]}, now)
    return result


def _memory(root, name):
    """What earlier looks left for the next one. What was compared with an earlier approved view is dropped."""
    try:
        held = common.read(folder(root, "looks", name, "memory.json"), {})
        place = _newest_view(root, name)
    except (ValueError, OSError):
        held, place = {}, None                               # it is only a help: the next looks fill it again
    held = held if isinstance(held, dict) else {}
    approval = place.name if place else None
    if held.get("approval") != approval:
        held = {key: held[key] for key in ("off", "same", "still", "behind", "kept", "before") if key in held}
    return {**held, "approval": approval}


def _record(root, name, memory, line, now):
    try:
        path = folder(root, "looks", f"{name}.jsonl")
        if path.is_file() and path.stat().st_size > RECORD:
            os.replace(path, path.with_name(f"{name}.earlier.jsonl"))
        common.append(path, line)
        common.write(folder(root, "looks", name, "memory.json"), memory)
    except OSError:
        pass                                                 # a full disk must not stop the watch from seeing


def _signal(kind, name, on, seen, numbers, evidence, memory, now):
    """One answer as the engine takes it. `last_good` is the last time this was looked for and was not so."""
    clear = memory.setdefault("off", {})
    if on is False:
        clear[kind] = stamp(now)
    good = numbers.pop("good", None) or clear.get(kind)
    if good and moment(good) > now:                          # the clock was put back: that moment says nothing any more
        good = None
    return {"kind": kind, "part": name, "on": on, "seen": seen, "at": stamp(now), "last_good": good, "evidence": evidence if on else [],
            "numbers": numbers}


def _fresh(found, camera, one, source, age, robot, memory, now):
    """Is this a new picture, or an old one once more? Only a new one says anything about how things are now."""
    name, limit = camera["id"], camera["late_s"]
    same, this = memory.get("same") or {}, hashlib.sha256(one.data.tobytes()).hexdigest()[:24]
    behind = _behind(same.get("is") not in (None, this), age, memory)
    if same.get("is") != this or since(same["since"], now) < 0:              # another picture, or the clock was put back
        # What it shows was so at the last look that saw another one. It may have stuck a second after that.
        same = memory["same"] = {"is": this, "since": stamp(now), "alive": same.get("seen") or stamp(now)}
    same["seen"] = stamp(now)
    stuck = since(same["since"], now)
    working = None if robot.get("state") in (None, "unknown") else robot["state"] == "running"
    numbers = {"age_s": age, "same_s": round(stuck), "robot_working": working}
    late, still = age is not None and age > limit and behind < 3, _still(one, memory, now)
    if not late and stuck < limit:
        found["camera_frozen"] = False, f"The {name} camera's picture is fresh.", numbers
        if still < limit or view.light(one)["bright"] < 12:
            return True
        # While the robot works more than that moves in front of a camera. While it rests a very still picture may be a live one.
        found["camera_frozen"] = working or None, (
            f"For {spoken(still)} only one small part of the {name} camera's picture has changed, as when a clock runs on over a picture "
            "that is stuck."), dict(numbers, same_s=round(still), **({"good": memory["still"]["since"]} if working else {}))
        return not working
    if not late and view.light(one)["contrast"] < 4:
        found["camera_frozen"] = None, f"The {name} camera shows one plain colour, which looks the same whether it is stuck or not.", numbers
        return True
    seen = (f"The newest picture from the {name} camera is {spoken(age)} old. Nothing newer has been saved." if late else
            f"The {name} camera has given exactly the same picture for {spoken(stuck)}. A live camera never does.")
    if behind > 1:
        found["camera_frozen"] = None, seen + " But it is another one than at the last look, so its clock may be wrong.", numbers
    elif working is False and source in ("file", "newest"):
        found["camera_frozen"] = None, seen + " The robot is not working either, so its software may only have stopped saving.", numbers
    else:
        good = stamp(now - timedelta(seconds=age)) if late else same.get("alive") or same["since"]
        found["camera_frozen"] = True, seen + (" The robot says it is working." if working else ""), dict(numbers, good=good)
    return False


def _behind(other, age, memory):
    """In how many looks in a row there was another picture, and each was as old as the ones before. Software that has stopped does not
    do that: the clock of the computer that saves them is behind."""
    before = memory.pop("behind", None)
    if other and age and age > 60:
        steady = before and abs(age - before["age"]) < 45
        memory["behind"] = {"age": before["age"] if steady else age, "looks": before["looks"] + 1 if steady else 1}
    return memory.get("behind", {"looks": 0})["looks"]


def _still(one, memory, now):
    """For how many seconds nothing has changed but one small part of the picture, a sixteenth of it at most."""
    wide, high = math.ceil(one.width / 16), math.ceil(one.height / 9)
    parts = [zlib.crc32(b"".join(one.row(y, left, min(left + wide, one.width)).tobytes() for y in range(top, min(top + high, one.height))))
             for top in range(0, one.height, high) for left in range(0, one.width, wide)]
    still = memory.get("still") or {"parts": [], "changed": []}
    changed = sorted({*still["changed"], *(at for at, (a, b) in enumerate(zip(still["parts"], parts)) if a != b)})
    if len(still["parts"]) != len(parts) or len(changed) > len(parts) // 16 or since(still["since"], now) < 0:
        still, changed = {"parts": parts, "since": stamp(now)}, []
    memory["still"] = dict(still, changed=changed)
    return since(still["since"], now)


def _health(found, camera, one, held):
    """Dark or soft: what can be told without knowing where the camera should be."""
    name, light = camera["id"], view.light(one)
    numbers = {key: light[key] for key in ("bright", "contrast", "crisp")}
    blank = light["contrast"] < 4
    # One lit window keeps the contrast up in a dark hall. The middle of all the brightnesses does not see it.
    dim = light["bright"] < 12 or (held and light["bright"] < 0.35 * held["bright"] and (
        light["contrast"] < 0.5 * held["contrast"] or median(one.data) < 0.2 * median(held["plate"].data)))
    dark = blank or bool(dim)
    found["camera_dark"] = dark, (
        f"The {name} camera shows one plain colour, as when it is covered or gets no signal." if blank and light["bright"] > 60 else
        f"The {name} camera sees almost nothing but dark." if dark else f"The {name} camera has light."), numbers
    if dark or not held:
        found["camera_blurred"] = None, f"Station cannot tell whether the {name} camera's picture is soft: " + (
            "it is too dark." if dark else "there is no approved view to compare with."), numbers
    else:
        soft = light["crisp"] / max(1, light["contrast"]) < held["soft"]
        found["camera_blurred"] = soft, f"The {name} camera's picture " + ("has gone soft." if soft else "is sharp enough."), numbers


def _where(found, root, camera, one, held, why, robot, memory, now, age=0):
    """Is the camera where it was approved? Answers moved, swapped, blocked and drifting, and returns what was measured."""
    name, limit = camera["id"], camera["limit"]

    def unsure(seen, *kinds):
        for kind in kinds or ("camera_moved", "camera_swapped", "camera_blocked", "camera_drifting"):
            found[kind] = None, seen, {}
    if not held:
        unsure(f"{why}, so Station cannot tell whether the {name} camera has moved.")
        return {}
    if view.light(one)["contrast"] < 4:
        unsure(f"The {name} camera shows too little to tell where it points.")
        return {}
    pose, plate = held["pose"], held["plate"]
    anywhere = camera["mount"] != "fixed" and not pose
    if pose and str(robot.get("pose")).strip().lower() != pose.lower():
        unsure(f"The {name} camera rides on the robot and is compared only at {pose}. The robot "
               + (f"is at {words(robot['pose'], 60)}." if robot.get("pose") else "has not said that it is there."))
        return {}
    if pose and robot.get("posed"):
        # A robot at rest stays where it is. One that works says once that it is there, and is gone again seconds later.
        first, last = (now - timedelta(seconds=age) - moment(at) for at in robot["posed"])
        if first.total_seconds() < -THERE or robot.get("state") == "running" and last.total_seconds() > THERE:
            unsure(f"The {name} camera is compared only at {pose}, and its picture was not made while the robot was there.")
            return {}
    if (one.width, one.height) != (plate.width, plate.height):
        unsure(f"The {name} camera's picture has another size than the approved one.")
        found["camera_moved"] = True, (
            f"The {name} camera's picture is now {one.full[0]} by {one.full[1]} and was approved at {held['full'][0]} by {held['full'][1]}. "
            "Its settings changed, or another camera is in its place."), {"wide": one.full[0], "high": one.full[1]}
        return {}

    result = (view.compare(one, held["marks"], plate, _area(camera, held["marks"], plate, pose)) if held["marks"] else
              {"answer": "cannot tell", "why": "Nothing in its approved view can show whether it moved."})
    answer, shift = result["answer"], result.get("shift")
    if anywhere and result.get("rough"):                     # the whole picture says nothing here: only the gripper's own parts do
        answer, shift = "cannot tell", None
        result = {"answer": answer, "why": "The parts of the robot it usually sees are not where it can find them."}
    numbers = {key: result[key] for key in ("shift", "right", "down", "turn", "zoom", "found", "marks") if result.get(key) is not None}
    numbers["limit"] = limit
    if anywhere and answer == "placed":
        memory["hidden"] = {"longest": max((memory.get("hidden") or {}).get("looks", 0), (memory.get("hidden") or {}).get("longest", 0))}
    if answer == "placed" and shift <= limit:
        memory.pop("away", None)
        found["camera_moved"] = False, f"The {name} camera is where it was approved.", numbers
        found["camera_swapped"] = False, f"The {name} camera shows its own view.", {}
        found["camera_blocked"] = False, f"Nothing is in front of the {name} camera.", {}
        if anywhere:
            unsure(f"The gripper's own movement hides a slow change at the {name} camera.", "camera_drifting")
        else:
            found["camera_drifting"] = _creeping(name, shift, limit, memory, now)
        return numbers

    other = _whose(root, camera, one)
    if other:
        unsure(f"The {name} camera shows the approved view of the {other} camera.")
        found["camera_swapped"] = True, (
            f"The {name} camera shows the approved view of the {other} camera. Their plugs or names were probably exchanged."), {}
        return {}
    unsure(f"The {name} camera is not in place, so a slow change cannot be told.", "camera_drifting")
    found["camera_swapped"] = False, f"The {name} camera does not show another camera's view.", {}
    share = f"{'about ' if result.get('rough') else ''}{(shift or 0) * 100:.1f}% of the picture's width"
    if answer == "placed" and anywhere:
        sure, looks = _stays_away(result, limit, one, memory, now)
        unsure(f"The gripper may only be open or closed differently from when the {name} camera was approved.", "camera_blocked")
        found["camera_moved"] = (True if sure else None), (
            f"The parts of the gripper that the {name} camera sees are {share} from their approved place"
            + (f", the same in {looks} looks while the robot moved. The camera has probably turned in its bracket, or the gripper was changed."
               if sure else ". An open or closed gripper looks the same, so the next looks will tell.")), numbers
    elif answer == "placed":
        found["camera_moved"] = True, (
            f"The {name} camera's view is {share} from where it was approved, and {limit * 100:.2g}% is the limit."), numbers
        found["camera_blocked"] = False, f"Nothing is in front of the {name} camera.", {}
    elif answer == "blocked" and not anywhere and not found["camera_dark"][0]:
        unsure(f"Too much of the {name} camera's view is covered to tell whether it moved.", "camera_moved")
        found["camera_blocked"] = True, (
            f"Something covers most of what the {name} camera should see, or it now points somewhere else."), numbers
    else:
        rides = f"The {name} camera rides on the robot. " if anywhere else ""
        unsure(f"{rides}Station cannot tell whether the {name} camera has moved. " + (result.get("why") or "The gripper's own parts are hidden."),
               "camera_moved", "camera_blocked")
        lost = anywhere and _never_seen(one, memory, now)
        if lost:
            found["camera_moved"] = True, (
                f"The gripper's own parts have not been seen in the last {lost['looks']} different pictures from the {name} camera, over "
                f"{spoken(since(lost['since'], now))}. It has turned far, it is covered, or the gripper was changed."), numbers
        elif not anywhere and answer == "cannot tell" and result.get("found"):
            found["camera_moved"] = (*found["camera_moved"][:2], {"elsewhere": True})                      # what it sees has changed its place
    return numbers


def _whose(root, camera, one):
    """The other camera whose approved view this is, if any. One that rides on the robot is known by the parts of the gripper it sees."""
    try:
        listed = load(root)
    except (ValueError, OSError):                            # somebody is changing the settings just now
        return None
    for other in listed:
        # Two grippers of one make look the same, so what two cameras that ride on robots see tells nobody whose plug is whose.
        if other["id"] == camera["id"] or not other["marks"] or camera["mount"] != "fixed" and other["mount"] != "fixed":
            continue
        held, _ = approved(root, other)
        if held and (one.width, one.height) == (held["plate"].width, held["plate"].height):
            seen = view.compare(one, held["marks"], held["plate"], _area(other, held["marks"], held["plate"], held["pose"]))
            if seen["answer"] == "placed" and seen["shift"] <= 2 * other["limit"] and (other["mount"] == "fixed" or not seen.get("rough")):
                return other["id"]
    return None


def _another_scene(one, before):
    """What this picture shows, very coarsely, when it is not what was there before. The same scene again adds nothing: the robot only
    stood still."""
    scene = [round(value) for value in picture.shrink(one.width, one.height, one.data, max(1, one.width // 16))[2]]
    lighter = (sum(scene) - sum(before)) / len(scene) if len(before) == len(scene) else 0
    return scene if len(before) != len(scene) or sum(abs(a - b - lighter) for a, b in zip(scene, before)) / len(scene) > 6 else None


def _never_seen(one, memory, now):
    """What is carried hides the gripper's own parts, but not in every picture. A camera that turned far never sees them again. So it takes
    twenty different scenes in a row without them, over a quarter of an hour, and three times as many as there ever were before."""
    hidden = memory.get("hidden") or {}
    if not hidden.get("since") or since(hidden["since"], now) < 0:
        hidden = {"since": stamp(now), "looks": 0, "scene": [], "longest": hidden.get("longest", 0)}
    scene = _another_scene(one, hidden["scene"])
    if scene:
        hidden.update(looks=hidden["looks"] + 1, scene=scene)
    memory["hidden"] = hidden
    return hidden if hidden["looks"] >= max(20, 3 * hidden["longest"]) and since(hidden["since"], now) >= 900 else None


def _stays_away(result, limit, one, memory, now):
    """(is it sure, looks so far). An open gripper is back in place within a cycle; a camera that turned never is. So it takes ten
    looks at different scenes over a quarter of an hour, all with the same shift and none in place."""
    away = memory.get("away") or {}
    if (not away or since(away["since"], now) < 0
            or math.hypot(result["right"] - away["right"], result["down"] - away["down"]) > 2 * limit):
        away = {"since": stamp(now), "looks": 0, "right": result["right"], "down": result["down"], "scene": []}
    scene = _another_scene(one, away["scene"])
    if scene:
        away.update(looks=away["looks"] + 1, scene=scene)
    memory["away"] = away
    return away["looks"] >= 10 and since(away["since"], now) >= 900, away["looks"]


def _creeping(name, shift, limit, memory, now):
    """A mount that works loose moves a little further every hour. Found from the middle value of each hour over the last day."""
    hour = int(now.timestamp() // 3600)
    this, shifts = memory.get("hour") or [hour, []]
    if this != hour and shifts:
        memory["hours"] = [one for one in memory.get("hours", []) if one[0] < this][-47:] + [[this, round(median(shifts), 5)]]
        shifts = []
    memory["hour"] = [hour, (shifts + [shift])[-60:]]
    hours = [one for one in memory.get("hours", []) if hour - 24 <= one[0] < hour]
    first, last, pace, on = 0, 0, 0, False
    if len(hours) >= 6:
        first, last = median(one[1] for one in hours[:3]), median(one[1] for one in hours[-3:])
        pace = _pace(hours)[0]
        # Still growing now, and not only once: a lamp switched on at dusk makes one step and then stays.
        steady = all(_pace(part)[1] >= 0.7 for part in (hours, hours[-6:]))
        on = steady and last - first > 0.1 * limit and (last > limit / 2 or last + 24 * pace > limit)
    numbers = {"hours": len(hours), "from": first, "to": last, "a_day": round(24 * pace, 5), "limit": limit}
    if on:
        left, took = (limit - last) / pace, hours[-1][0] - hours[0][0]
        soon = f" and passes its limit of {limit * 100:.2g}% in about {max(1, round(left))} h" if left < 48 else ""
        return True, (f"The {name} camera has crept from {first * 100:.2f}% to {last * 100:.2f}% of its picture's width in {took} h{soon}. "
                      "Its mount is probably loose."), numbers
    return False, f"The {name} camera shows no slow movement so far.", numbers


def _pace(hours):
    """(the middle of all slopes, the share of pairs that went up). One odd hour changes neither."""
    pairs = [(b[1] - a[1], b[0] - a[0]) for at, a in enumerate(hours) for b in hours[at + 1:]]
    return median(up / over for up, over in pairs), sum(up > 0 for up, _ in pairs) / len(pairs)


def _keep(root, name, data, memory, now, good):
    """Save this picture, and let go of the oldest. The last good one stays until there is a newer good one. A picture that has
    not changed is not saved again: a camera stuck all night would push out every picture of how it began."""
    if memory["same"].get("path") and (root / memory["same"]["path"]).is_file():
        return memory["same"]["path"]
    place = folder(root, "looks", name)
    place.mkdir(parents=True, exist_ok=True)
    called = f"{now.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}{suffix(data)}"
    _replace(place / called, lambda path: path.write_bytes(data))
    path = memory["same"]["path"] = f"watch/looks/{name}/{called}"
    _replace(place / f"latest{suffix(data)}", lambda new: _same_file(place / called, new))
    if good:
        memory["before"] = path
        _replace(place / f"before{suffix(data)}", lambda new: _same_file(place / called, new))
    kept, room = [], KEPT_BYTES
    for one in [path] + [each for each in memory.get("kept", []) if each != path][:KEPT - 1]:
        file = root / one
        room -= file.stat().st_size if file.is_file() else 0
        if one == path or (room >= 0 and file.is_file()):
            kept.append(one)
    memory["kept"] = kept
    stay = {Path(one).name for one in kept + [memory.get("before") or ""]}
    for file in place.iterdir():
        stale = file.stem in ("latest", "before") and (file.stem == "latest" or good) and file.suffix != suffix(data)
        if stale or (re.match(r"\d{8}T\d{6}Z\.", file.name) and file.name not in stay):
            try:
                file.unlink()
            except OSError:                                  # somebody has it open: the next look clears it away
                continue
    return path


def _replace(path, make):
    part = path.with_name(path.name + ".part")
    if part.exists():
        part.unlink()                                        # it may still be another name for a picture that is kept
    make(part)
    os.replace(part, path)


def _same_file(old, new):
    try:
        os.link(old, new)
    except OSError:                                          # some disks cannot give a file two names
        new.write_bytes(old.read_bytes())


def _makers_word(found, memory):
    """A robot maker's own measurement that was over its limit stands until it measures again or a person approves the view again."""
    said = memory.get("measured")
    if said and said["on"]:
        found["camera_moved"] = True, said["seen"], dict(said["numbers"])


def measured(root, camera, now, value, limit, unit, by):
    """Take in an alignment number that the robot's own software or its maker's check worked out, and keep who said it."""
    unit, by = words(unit, 20), words(by, 60)
    if not _number(value, -1e9, 1e9) or not _number(limit, 1e-9, 1e9) or not unit or not by:
        raise ValueError("A measurement is a number, its limit, the unit and who measured it.")
    root, name, on = Path(root), camera["id"], abs(value) > limit
    memory = _memory(root, name)
    seen = (f"{by} measured the {name} camera {value:g} {unit} off. Its own limit is {limit:g} {unit}." if on else
            f"{by} measured the {name} camera {value:g} {unit} off, within its own limit of {limit:g} {unit}.")
    numbers = {"value": value, "limit": limit, "unit": unit, "by": by}
    memory["measured"] = {"on": on, "seen": seen, "numbers": numbers, "at": stamp(now)}
    signal = _signal("camera_moved", name, on, seen, dict(numbers), [], memory, now)
    line = {"at": stamp(now), "answer": "moved" if on else "in place", "shift": None, "age_s": None, "picture": None,
            "on": ["camera_moved"] if on else [], "cannot": [], "measured": numbers}
    _record(root, name, memory, line, now)
    return {"camera": name, **line, "signals": [signal]}


def evidence(root, camera, incident, now):
    """[(what it is, the picture's path)] for somebody who looks into an incident: the approved view, before, and now.

    An agent may read these, and its maker is a company outside. So only pictures that Station itself put away are ever given,
    whatever path a changed file in the watch folder names.
    """
    if str(incident.get("kind")).startswith("camera_") and incident.get("part") not in (None, camera["id"]):
        return []
    root, name, out = Path(root), camera["id"], []
    memory, held = _memory(root, name), approved(root, camera)[0]
    if held and incident.get("part") == name:
        out.append((f"{name}, the approved view", held["place"] / held["pictures"][0]))
    kept = sorted({*memory.get("kept", []), memory.get("before")} - {None})
    good, opened = incident.get("last_good"), moment(incident.get("since") or incident.get("opened") or now)
    times = {one: datetime.strptime(Path(one).stem, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc) for one in kept}
    earlier = [one for one in kept if (times[one] <= moment(good) if good else times[one] < opened)]
    for one in dict.fromkeys(earlier[-1:] + kept[-1:]):
        out.append((f"{name}, {'before' if one in earlier else 'after'}, at {clock(times[one])}", root / one))
    return [(label, path) for label, path in out if _a_kept_picture(root, path)]


def _a_kept_picture(root, path):
    try:
        real = path.resolve(strict=True)
        if not any(folder(root, part).resolve() in real.parents for part in ("views", "looks")):
            return False
        with real.open("rb") as file:
            return suffix(file.read(2)) != ".picture"
    except OSError:
        return False


# ------------------------------------------------------------------------------------------------ any layout

# What a job may need to be shown, and what else can prove it when no camera can.
NEEDS = {
    "count": ("how many there are", "a counter, a scan of each item, or the weight of the full box"),
    "place": ("where each one lies", "a fixture or sensor that only answers when it is in its place"),
    "height": ("whether it is stacked, inserted or level", "a height sensor or light beam, or a person who checks it"),
    "contact": ("what the gripper touches", "the gripper's own force or width reading, saved by the robot's software"),
    "close-up": ("the label, code, seal or print", "the scanner's own record of the code"),
    "colour": ("its colour", "the order system's record of the item, from a scan"),
    "let go": ("that the gripper is empty and clear", "the gripper's own width and force reading once the arm is back at rest"),
    "whole area": ("anything left over anywhere in the area", "the site's own list of what was there"),
    "weight": ("what it weighs", "a scale that writes down its own reading"),
}
# For each kind of view: what it shows, and what it shows only under a condition.
ONCE_CLEAR = "the label faces it and the picture is sharp enough to read"
FACING = "the robot was facing it at that moment"
IN_LINE = "nothing stands behind anything else"
BACK = "it looks back at the finished work before the unit ends"
SHOWS = {
    "overhead": (("count", "place", "colour", "let go", "whole area"), {"close-up": ONCE_CLEAR}),
    "side": (("height", "contact", "colour", "let go"), {
        "count": IN_LINE, "place": "left and right are enough, not near and far", "close-up": ONCE_CLEAR, "whole area": IN_LINE}),
    "wrist": (("contact", "close-up", "colour"), dict.fromkeys(("count", "place", "height", "let go"), BACK)),
    "head": ((), dict.fromkeys(("count", "place", "height", "contact", "colour", "let go", "close-up"), FACING)),
    "bin": (("colour", "let go"), {
        "count": "nothing lies on top of anything else", "place": "being in the bin is what counts", "close-up": ONCE_CLEAR}),
    "door": ((), {}),
    "other": ((), dict.fromkeys((need for need in NEEDS if need != "weight"), "somebody looks at its picture and finds that it does")),
}
CALLED = (("wrist", "wrist hand gripper tool"), ("head", "head chest torso body"), ("overhead", "overhead top above ceiling high"),
          ("bin", "bin box tote inside tray shelf carton"), ("door", "door gate entrance"), ("side", "side front back rear left right low"))


def kind_of_view(camera):
    if camera.get("mount") in ("arm", "moving"):
        return "wrist" if camera["mount"] == "arm" else "head"
    said = set(re.findall(r"[a-z]+", str(camera.get("view")).lower()))
    return next((kind for kind, names in CALLED if said & set(names.split())), "other")


def _known(needs):
    needs = list(dict.fromkeys(needs))
    strange = [str(need) for need in needs if need not in NEEDS]
    if strange:
        raise ValueError(f"{', '.join(strange)}: say what has to be shown with these words: {', '.join(NEEDS)}.")
    return needs


def shows(cameras, needs):
    """For each need: {"need", "cameras": who shows it, "partly": [{"camera","if"}], "otherwise": what else could prove it, or None}."""
    out = []
    for need in _known(needs):
        tell, proof = NEEDS[need]
        here = [(one["id"], *SHOWS[kind_of_view(one)]) for one in cameras if not one.get("broken")]
        full = [name for name, sure, _ in here if need in sure]
        partly = [{"camera": name, "if": some[need]} for name, sure, some in here if need in some]
        out.append({"need": need, "cameras": full, "partly": partly, "otherwise": None if full else (
            f"No camera here {'can always show' if partly else 'can show'} {tell}. It can be proven by {proof}, or by a person who signs for it. "
            f"Without one of those Station cannot know {tell}, and says so.")})
    return out


def recommend(needs, have=(), records=()):
    """The smallest set of views for a job, chosen by the failure each can show.

    `have` are this station's cameras. `records` are its saved answers for this job: a layout is proven once a rehearsal was
    delivered with exactly these views, and is a suggestion until then.
    Returns {"views": [{"view","needed","why","have"}], "add_first", "try_first": [sentences], "otherwise": [sentences], "proven", "says"}.
    """
    here, needs = shows(have, needs), _known(needs)
    if _caught(have, records):
        return {"views": [{"view": one["view"], "needed": True, "why": "Part of the setup used in rehearsal.", "have": one["id"]}
                          for one in have if one.get("needed", True)],
                "add_first": None, "try_first": [], "proven": True,
                "otherwise": [one["otherwise"] for one in here if not one["cameras"] and not one["partly"]],
                "says": "Proven here: with these views a rehearsal was delivered. Keep them as they are."}
    seen = [need for need in needs if need != "weight"]
    owned = {}
    for one in have:
        if not one.get("broken"):
            owned.setdefault(kind_of_view(one), one["id"])
    choices = list(dict.fromkeys(["overhead", "side", "wrist", *owned]))
    sets = [chosen for size in range(len(choices) + 1) for chosen in combinations(choices, size)
            if all(any(need in SHOWS[kind][0] for kind in chosen) for need in seen)]
    best = min(sets, key=lambda chosen: (sum(kind not in owned for kind in chosen), len(chosen)))
    tell = lambda some: " and ".join(filter(None, [", ".join(NEEDS[need][0] for need in some[:-1]), NEEDS[some[-1]][0]]))
    views, told = [], set()
    for kind in best:
        new = [need for need in seen if need in SHOWS[kind][0] and need not in told]
        told.update(new)
        views.append({"view": kind, "needed": True, "why": f"It shows {tell(new)}.", "have": owned.get(kind)})
    spare = {kind: [need for need in seen if need in SHOWS[kind][0]] for kind in choices if kind not in best}
    kind = max(spare, key=lambda one: (len(spare[one]), one in owned), default=None)
    if kind and spare[kind]:
        views.append({"view": kind, "needed": False, "why": f"A second look at {tell(spare[kind])}, for when the first is covered.",
                      "have": owned.get(kind)})
    unseen = [one["need"] for one in here if not one["cameras"]]
    first = max((one for one in views if one["needed"] and not one["have"]), default=None,
                key=lambda one: sum(need in SHOWS[one["view"]][0] for need in unseen))
    tries = [f"The {part['camera']} camera shows {NEEDS[one['need']][0]} if {part['if']}."
             for one in here if not one["cameras"] for part in one["partly"]]
    if tries:
        tries.append("If the rehearsal shows the whole job clearly, no camera has to be added.")
    return {"views": views, "add_first": first, "try_first": tries, "proven": False,
            "otherwise": [one["otherwise"] for one in here if one["need"] == "weight" or not (one["cameras"] or have)],
            "says": "A suggestion. It is proven when a rehearsal is delivered with these views."}


def _caught(have, records):
    """Did the newest rehearsal come out right, seen with exactly the cameras this job relies on?"""
    mine = {frozenset(str(one[key]).lower() for one in have if one.get("needed", True)) for key in ("id", "view")}
    newest = {}
    for one in sorted(records, key=lambda one: str(one.get("recorded_utc") or "")):
        newest[one.get("kind")] = one
    good = {"rehearsal": "delivered"}
    return bool(have) and all(
        kind in newest and newest[kind].get("verdict") == verdict
        and frozenset(str(shot.get("view")).lower() for shot in newest[kind].get("pictures") or []) in mine for kind, verdict in good.items())


def watchable(cameras):
    """What the watch can and cannot notice with each camera, as load() gives them: [{"camera","can","cannot"}]."""
    out = []
    for one in cameras:
        name, always = one["id"], "gives no picture, is stuck on an old one, or is dark"
        if one.get("broken"):
            can, cannot = "Nothing until its settings are put right.", one["broken"]
        elif not one.get("approved"):
            can, cannot = f"That it {always}.", "Whether it moved, is covered or went soft, until a person approves its view."
        elif not one.get("marks"):
            can, cannot = f"That it {always}, or went soft.", "Whether it moved. " + (
                "Say in its settings how it is mounted." if one["mount"] == "unknown" else
                BRACKET if one["mount"] != "fixed" else f"Its view is too plain. {BENCH}, and approve it again.")
        elif one["mount"] == "fixed":
            can = f"That it {always}, went soft, is covered, shows another camera's view, was knocked out of place, or is slowly creeping."
            cannot = f"Whether the camera moved or the bench did, or a shift under {one['limit'] * 100:.2g}% of the picture's width."
        elif one.get("pose"):
            can = f"That it {always}, or went soft; and at {one['pose']}, that it moved in its bracket or is covered."
            cannot = f"Whether it moved while the robot is anywhere but at {one['pose']}, or does not report it."
        else:
            can = f"That it {always}, or went soft; and after a quarter of an hour of work, that it turned in its bracket."
            cannot = "At once: an open gripper looks the same as a camera that turned. Nor whether something covers it."
        out.append({"camera": name, "can": can, "cannot": cannot})
    return out
