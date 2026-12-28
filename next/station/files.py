"""Small safe file helpers. A power cut or a second program must never leave half a file behind."""
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

PICTURES = {".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff", ".png": b"\x89PNG\r\n\x1a\n", ".webp": b"RIFF"}


class Trouble(ValueError):
    """Something the person can act on. The message is shown to them as it is."""


def now():
    """The time here, with its offset, to the second."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def utc():
    return datetime.now(timezone.utc)


def when(text):
    """A saved time as an aware datetime, or None. A trailing Z is read on every Python."""
    try:
        text = str(text).strip()
        value = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text)
        value = value.astimezone()
        return value if len(text) > 10 and value.year >= 1900 else None      # an older one is from a damaged file. 1970 is "since ever" here
    except (TypeError, ValueError, OverflowError, OSError):         # the last two for a year that this computer cannot count to
        return None


def replace(source, target):
    """os.replace, tried again for a moment on Windows, where a reader or a virus scanner can hold the old file."""
    for wait in (0.02, 0.05, 0.1, 0.2, 0.4, None):
        try:
            return os.replace(source, target)
        except PermissionError:
            if wait is None or sys.platform != "win32":
                raise
            time.sleep(wait)


def write_bytes(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=str(path.parent), prefix=".new-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        replace(name, str(path))
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


def write_json(path, value, private=False):
    write_bytes(path, (json.dumps(value, indent=1, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
    if not private:                                # mkstemp makes private files; ordinary station files are ordinary files
        try:
            os.chmod(str(path), 0o644)
        except OSError:
            pass


def _whole(text):
    if len(text) > 300:                            # Python before 3.11 would stand still for minutes over a number with a million digits
        raise ValueError("no number is that long")
    return int(text)


def _never(text):
    raise ValueError(f"{text} is not JSON")        # Python reads and writes NaN and Infinity; a browser refuses the whole page's state for one of them


_reader = threading.local()


def load(text):
    """json.loads for a file that may come from anywhere: whatever is wrong with it is a ValueError."""
    try:
        if not isinstance(text, str):
            return json.loads(text, parse_int=_whole, parse_constant=_never)
        # A history scan reads many small records. Reuse the strict parser
        # in this thread only, with the same bounds on numbers and nesting.
        if not hasattr(_reader, "decode"):
            _reader.decode = json.JSONDecoder(parse_int=_whole, parse_constant=_never).decode
        return _reader.decode(text)
    except RecursionError:
        raise ValueError("nested too deeply") from None


def _finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise OverflowError
    return value


_browser_json = json.JSONEncoder(allow_nan=False, ensure_ascii=False)


def check_page(value):
    """A value assembled in memory must survive both JSON and UTF-8 encoding."""
    _browser_json.encode(value).encode("utf-8")


def load_for_page(data):
    """Check a saved run without serializing the entire history on first open."""
    text = data.removeprefix(b"\xef\xbb\xbf").decode("utf-8")
    # Strict UTF-8 rules out lone surrogates except in JSON escapes. Fall
    # back to encoding for these and for unusually deep records. Counting
    # opening brackets overestimates nesting, including brackets in strings.
    if "\\ud" not in text and "\\uD" not in text and text.count("[") + text.count("{") < 128:
        try:
            if not hasattr(_reader, "page"):
                _reader.page = json.JSONDecoder(parse_int=_whole, parse_float=_finite, parse_constant=_never).decode
            return _reader.page(text)
        except (OverflowError, RecursionError):
            # A later duplicate key can replace a float that overflowed.
            pass
    value = load(text)
    check_page(value)
    return value


class Revision(NamedTuple):
    stamp: tuple
    digest: bytes
    settled: bool


def metadata(info):
    # On Windows a path can report creation time as ctime while the open
    # handle reports the last metadata change. Use a consistent identity
    # for the two lookups. A Windows timestamp never proves unchanged bytes.
    changed = info.st_ctime_ns
    if sys.platform == "win32":
        changed = getattr(info, "st_birthtime_ns", changed)
    return info.st_dev, info.st_ino, info.st_mtime_ns, changed, info.st_size


def changed_bytes(path, previous=None, *, stamp=None):
    """Return a new revision and the bytes to decode, or None for unchanged contents."""
    if stamp is None:
        stamp = metadata(os.stat(path))
    if previous and previous.settled and previous.stamp == stamp:
        return previous, None
    with open(path, "rb", buffering=0) as file:
        # The path may have been atomically replaced since the initial check.
        # Cache the identity of the bytes we actually got. If the open file is
        # already gone again, a transient view cannot qualify the new setup.
        opened = metadata(os.fstat(file.fileno()))
        revision, data = snapshot(file, opened)
    if not opened[1] or opened[:2] != stamp[:2]:
        # Some volumes lack file IDs. Check the actual bytes at the current
        # path when the two identities cannot establish that they agree.
        with open(path, "rb", buffering=0) as current:
            if data != current.read(len(data) + 1):
                raise OSError("The file changed while Station was reading it.")
    return revision, None if previous and previous.digest == revision.digest else data


def snapshot(file, stamp):
    """Remember whether the clock had already moved on *before* reading these bytes."""
    _, file_id, _, changed_ns, _ = stamp
    # Even a nanosecond field can repeat within one kernel tick. Windows may
    # report creation time, and some volumes have very coarse clocks.
    settled = bool(os.name == "posix" and file_id and changed_ns % 1_000_000
                   and changed_ns < time.time_ns() - 1_000_000_000)
    if isinstance(file, int):
        # The index already has a descriptor and a size. Always check
        # for EOF, even if the first read returned the reported size.
        data = read_bytes(file, stamp[4])
    else:
        data = file.read()
    return Revision(stamp, hashlib.sha256(data).digest(), settled), data


def read_bytes(fd, size):
    """The last known size is only a hint. A short read need not be the end of a file."""
    data = os.read(fd, min(65536, size + 1))
    if data and (rest := os.read(fd, 4096)):
        with open(fd, "rb", buffering=0, closefd=False) as tail:
            data = b"".join((data, rest, tail.read()))
    return data


def read_json(path, otherwise=None, *, require_read=False):
    """Return the fallback for bad JSON. Writers can require a successful disk read before acting on that result."""
    try:
        with open(os.fspath(path), "rb") as file:
            return load(file.read().decode("utf-8-sig"))
    except OSError:
        if require_read:
            raise
        return otherwise
    except ValueError:
        return otherwise


def add_line(path, value):
    """One JSON object on a line of its own. Appending keeps everything that was there."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(value, ensure_ascii=False, allow_nan=False) + "\n"
    cut_short = False
    try:
        with path.open("rb") as file:
            file.seek(-1, os.SEEK_END)
            cut_short = file.read(1) != b"\n"      # a power cut in the middle of the last line
    except OSError:
        pass
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(("\n" if cut_short else "") + data)


def _backwards(file):
    """Read complete lines from the end, even across UTF-8, CRLF or long-line boundaries."""
    at, tail = file.seek(0, os.SEEK_END), []
    while at:
        size = min(8192, at)
        at -= size
        file.seek(at)
        lines = re.split(br"[\r\n]", file.read(size))
        if len(lines) > 1:
            yield lines[-1] + b"".join(reversed(tail))
            yield from reversed(lines[1:-1])
            tail.clear()
        tail.append(lines[0])
    if tail:
        yield b"".join(reversed(tail))


def read_lines(path, last=None):
    """The objects of a .jsonl file, oldest first, skipping a damaged line."""
    def records(lines):
        for line in lines:
            try:
                value = load(line)
            except ValueError:
                continue
            if isinstance(value, dict):
                yield value

    try:
        if last and last > 0:
            out = []
            with Path(path).open("rb") as file:
                for value in records(line.decode("utf-8", errors="replace") for line in _backwards(file)):
                    out.append(value)
                    if len(out) == last:
                        break
            return out[::-1]
        with Path(path).open(encoding="utf-8", errors="replace") as file:
            out = list(records(file))
        return out[-last:] if last else out
    except OSError:
        return []


_threads = {}
_guard = threading.Lock()


@contextmanager
def lock(folder, seconds=10.0):
    """One writer at a time for a station folder, across threads and across programs."""
    folder = Path(folder).resolve()
    with _guard:
        mine = _threads.setdefault(str(folder), [threading.RLock(), 0, None])
    if not mine[0].acquire(timeout=seconds):
        raise Trouble("Station is busy with something else. Try again in a moment.")
    try:
        if mine[1] == 0:
            mine[2] = hold(folder / ".station.lock", seconds)
        mine[1] += 1
        try:
            yield
        finally:
            mine[1] -= 1
            if mine[1] == 0:
                let_go(mine[2])
                mine[2] = None
    finally:
        mine[0].release()


def hold(path, seconds):
    """Keep this file for one program, until let_go() or the end of the program."""
    until = time.monotonic() + seconds
    file = path.open("a+b")
    while True:
        try:
            if sys.platform == "win32":
                import msvcrt
                file.seek(0)
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return file
        except OSError:
            if time.monotonic() > until:
                file.close()
                raise Trouble("Another program is writing to this station. Try again in a moment.")
            time.sleep(0.03)


def let_go(file):
    if file is None:
        return
    try:
        if sys.platform == "win32":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    file.close()


def slug(text, otherwise="station"):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")[:48].strip("-") or otherwise


def fresh(path):
    """The path itself, or the same name with -2, -3 … when it is taken."""
    path = Path(path)
    choice, count = path, 1
    while choice.exists():
        count += 1
        choice = path.with_name(f"{path.stem}-{count}{path.suffix}")
    return choice


def inside(folder, name):
    """A path inside the folder, whatever `name` says. Refuses anything that would step out of it."""
    folder = Path(folder).resolve()
    if not name or "\x00" in str(name):
        raise Trouble("That file is not part of this station.")
    path = (folder / str(name)).resolve()
    if path == folder or folder not in path.parents:
        raise Trouble("That file is not part of this station.")
    return path


def picture_in(folder, name):
    """The picture of that name inside this folder, or None. A folder from elsewhere can name whatever it likes."""
    try:
        path = inside(folder, name)
        with path.open("rb") as file:
            return path if is_picture(file.read(12)) else None
    except (Trouble, OSError, RuntimeError):       # the last one is a link that leads to itself
        return None


def is_picture(data, suffix=None):
    """The kind of picture these bytes are, from the bytes themselves: '.jpg', '.png', '.webp' or None."""
    if data[:3] == PICTURES[".jpg"]:
        return ".jpg"
    if data[:8] == PICTURES[".png"]:
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None
