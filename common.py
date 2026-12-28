"""Small shared helpers for the watch: times, hours and files. Nothing here talks to a robot or a network."""
import contextlib
import errno
import ipaddress
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@lru_cache(maxsize=1)
def _reader_code(version):
    # The executable has no .py suffix. Only compile our bundled copy, never one in a data folder.
    script = Path(__file__).with_name("fullshift")
    return compile(script.read_bytes(), str(script), "exec", dont_inherit=True)


def reader(root, *, archive=None):
    """The bundled CLI with fresh globals per request. No shared records, argv or temporary modules."""
    script = Path(__file__).with_name("fullshift")
    info = script.stat()
    code = _reader_code((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    scope = {"__name__": "<run_path>", "__file__": str(script), "STATION_DATA_ROOT": Path(root),
             "STATION_EXPORT": archive}
    exec(code, scope)
    return SimpleNamespace(**scope)


def settled_version(info):
    """Identity for local export reads. A creation time, coarse clock or recent
    write still needs a byte comparison, including the first settled read."""
    if (os.name == "posix" and info.st_ino and info.st_ctime_ns % 1_000_000
            and info.st_ctime_ns < time.time_ns() - 1_000_000_000):
        return f"{info.st_dev:x}-{info.st_ino:x}-{info.st_size:x}-{info.st_ctime_ns:x}-{info.st_mtime_ns:x}"
    return None


def export_file(root, name):
    """Only a missing entry means the site supplies no list. A broken link or
    unreadable export must go through the reader so it can hold the work."""
    path = Path(root) / name
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        pass
    return path


def utcnow():
    return datetime.now(timezone.utc)


def stamp(at):
    """How every time is written: UTC, whole seconds."""
    return at.astimezone(timezone.utc).isoformat(timespec="seconds")


def moment(text):
    """A written time as UTC. A time with no zone is this computer's own local time."""
    if isinstance(text, datetime):
        return text.astimezone(timezone.utc)
    if not isinstance(text, str) or len(text.strip()) <= 10:
        raise ValueError("Expected a date and a time")
    text = text.strip()
    if text[-1] in "Zz":
        text = text[:-1] + "+00:00"
    # Python before 3.11 reads only 3 or 6 decimals, and robots write any number of them.
    text = re.sub(r"[.,](\d+)", lambda found: "." + (found.group(1) + "000000")[:6], text, count=1)
    return datetime.fromisoformat(text).astimezone(timezone.utc)


def dated(text):
    """The written time, or None where a damaged line holds something else."""
    try:
        return moment(text)
    except (ValueError, OverflowError):
        return None


def since(earlier, now):
    """Seconds from a written time until now, or None when there is no such time."""
    return None if not earlier else (now - moment(earlier)).total_seconds()


def spoken(seconds):
    """29 min, 2 h 5 min, 3 days. For people, never for sums."""
    seconds = int(max(0, seconds))
    if seconds < 90:
        return f"{seconds} s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 48:
        return f"{hours} h" + (f" {minutes} min" if minutes else "")
    return f"{hours // 24} days"


def clock(at):
    """A time as people on site read it, in this computer's zone: 2:14 AM."""
    local = moment(at).astimezone()
    return f"{local.hour % 12 or 12}:{local:%M} {'AM' if local.hour < 12 else 'PM'}"


# ------------------------------------------------------------------------------------------------ hours

def hours(text):
    """"always", "08:00-18:00", "Mon-Fri 08:00-18:00, Sat 09:00-12:00" as [(days, first, last)]. Raises ValueError."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Write hours like "Mon-Fri 08:00-18:00" or "always".')
    if text.strip().lower() in ("always", "any time", "24/7"):
        return [(frozenset(range(7)), "00:00", "00:00")]
    out = []
    for part in text.split(","):
        found = re.fullmatch(r"\s*(?:([A-Za-z]{3})(?:\s*-\s*([A-Za-z]{3}))?\s+)?((?:[01]\d|2[0-3]):[0-5]\d)\s*-\s*((?:[01]\d|2[0-3]):[0-5]\d)\s*", part)
        if not found or any(day and day.lower() not in DAYS for day in found.group(1, 2)):
            raise ValueError(f'{part.strip()!r} is not hours. Write them like "Mon-Fri 08:00-18:00" or "always".')
        first, last = (DAYS.index(day.lower()) if day else None for day in found.group(1, 2))
        days = (frozenset(range(7)) if first is None else
                frozenset([first]) if last is None else
                frozenset((first + n) % 7 for n in range((last - first) % 7 + 1)))
        out.append((days, found.group(3), found.group(4)))
    return out


def during(text, at):
    """Is this moment inside the written hours? A stretch that passes midnight belongs to the day it began."""
    return stretch(text, at) is not None


def opens(text, at):
    """The next moment, now included, that falls inside the written hours, or None within the coming eight days."""
    if during(text, at):
        return at
    best = None
    for days, first, _ in hours(text):
        for ahead in range(9):
            local = (at.astimezone().replace(tzinfo=None) + timedelta(days=ahead)).replace(
                hour=int(first[:2]), minute=int(first[3:]), second=0, microsecond=0)
            start = local.astimezone(timezone.utc)
            if local.weekday() in days and start >= at:
                best = min(best, start) if best else start
                break
    return best


def stretch(text, at):
    """The written stretch this moment falls in, as (start, end) in UTC, or None. For "always" it is the local day."""
    here = at.astimezone().replace(tzinfo=None)
    for days, first, last in hours(text):
        for back in (0, 1):
            day = here - timedelta(days=back)
            start = day.replace(hour=int(first[:2]), minute=int(first[3:]), second=0, microsecond=0)
            end = start.replace(hour=int(last[:2]), minute=int(last[3:]))
            if end <= start:
                end += timedelta(days=1)
            if day.weekday() in days and start <= here < end:
                return start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    return None


# ------------------------------------------------------------------------------------------------ files

def write(path, data, indent=1):
    """Replace the whole file at once, so that nobody ever reads half of it. No indent is much faster, for what nobody reads."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=indent) + "\n"
    replace_text(path, text)


def replace_text(path, text, prefix="tmp", *, modified_ns=None):
    """One private, same-directory file. Clean it up even if flushing or closing failed."""
    import tempfile
    tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=prefix, delete=False)
    try:
        with tmp:
            tmp.write(text)
        if modified_ns is not None:
            os.utime(tmp.name, ns=(modified_ns, modified_ns))
        os.replace(tmp.name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp.name)
        raise


NOBODY = set("""agent agents ai llm model assistant bot robot station system watch computer program app software cli sdk code api claude anthropic opus
    sonnet haiku chatgpt gpt openai codex gemini google cursor copilot vs windsurf cline goose opencode grok operator operators person people user users
    human someone somebody anybody anyone nobody none no one me myself i you we us it he she they them self the a an my your our this on call na n
    nothing null unknown anonymous test tester admin root name owner other who first last their nombre
    agente agentes asistente operador operadora persona usuario alguien nadie ninguno ninguna yo el la los las un una""".split())


def is_person(by):
    """Could this be somebody's name? The names of agents, "the operator", "n/a" and nothing are not. It is a reminder and no proof:
    Station cannot know who is speaking, so whoever hands in a name answers for having asked that person."""
    names = set(re.findall(r"[^\W\d_]+", by.lower())) if isinstance(by, str) and not by.strip().startswith("-") else set()
    return bool(names) and not names <= NOBODY


def addresses(host, look_up=False):
    """Every way to say which computer this is, so that two spellings of one address are seen to be one.

    192.168.0.10. and 3232235530 and [::ffff:192.168.0.10] are all 192.168.0.10. `look_up` also asks the network what a name
    stands for. That can take seconds, so it is for the moment a setting is saved, not for a call for help or a look each minute.
    """
    import socket
    host = str(host or "").strip().strip("[]").rstrip(".").lower().split("%")[0]
    out = {host} - {""}
    try:
        out.add(socket.inet_ntoa(socket.inet_aton(host)))    # also takes the short, the whole-number and the hex spelling
    except (OSError, ValueError):
        try:
            number = ipaddress.ip_address(host)
            out.add(str(getattr(number, "ipv4_mapped", None) or number))
        except ValueError:
            for found in _looked_up(host) if look_up and host else ():
                out |= addresses(found)
    return out


def _looked_up(name, wait=5):
    """The addresses the network gives for a name. It cannot be hurried and may take half a minute to say that there are none."""
    import socket
    out = []

    def ask():
        with contextlib.suppress(OSError, ValueError):
            out.extend(found[4][0] for found in socket.getaddrinfo(name, None))
    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(wait)
    return list(out)


def host_of(address):
    """The computer an address means: of https://ntfy.example/x, smtp.example:587 and robot.local alike."""
    text = str(address or "").strip()
    try:
        return str(ipaddress.ip_address(text.strip("[]")))
    except ValueError:
        pass
    try:
        return (urlsplit(text if "//" in text else "//" + text).hostname or "").lower()
    except ValueError:
        return ""


def belongs(kept, name, host):
    """May the key of this name be sent to this computer? Only when the person who typed the key said so.

    Settings are changed by agents too, and a page they read could ask them to send a key somewhere else. The key and the place
    it is for are therefore kept together, out of their reach.
    """
    there = addresses(host)
    return any(there & addresses(place) for place in str(kept.get(f"{name}@") or "").split())


def parse(text, **more):
    """JSON from outside. One that is nested without end is refused like any other damaged one, and never ends the program."""
    try:
        return json.loads(text, **more)
    except RecursionError:
        raise ValueError("it is nested too deeply") from None


def read(path, default=None):
    """The JSON in a file, or the default when there is no file. A damaged file raises, naming itself."""
    path = Path(path)
    try:
        return parse(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except ValueError as problem:
        raise ValueError(f"{path.name} is not readable JSON: {problem}") from None


def typed(raw):
    """The text of a file that a person made. Windows' own PowerShell writes UTF-16 when something is sent to a file with >."""
    return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")


def locked(path):
    """An open file that one program can hold at a time, or OSError. It is let go when it is closed or its program ends."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    file = path.open("a+")
    try:
        if os.name == "nt":
            import msvcrt
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as problem:
        file.close()
        raise BlockingIOError(problem.errno, f"{path.name} is held by another program.") from None
    return file


_changing = threading.RLock()
_held = {}                                                   # folder: how deep this program is inside changing() for it


@contextlib.contextmanager
def changing(root, wait=10):
    """Read, change and write the settings under watch/ inside this. Two programs that did it at once would each write back what
    they had read, and a person saved by the other would drop off the list. Whoever comes second waits."""
    with _changing:
        key, until, file = str(root), time.monotonic() + wait, None
        while not _held.get(key) and file is None:
            try:
                file = locked(Path(root) / "watch" / "settings.lock")
            except BlockingIOError as problem:
                if problem.errno not in (errno.EAGAIN, errno.EACCES, errno.EDEADLK):
                    break                                    # this disk knows no locks: then it goes on without one
                if time.monotonic() > until:
                    raise ValueError("Another program is changing the settings in this folder. Try again in a moment.") from None
                time.sleep(0.05)
        _held[key] = _held.get(key, 0) + 1
        try:
            yield
        finally:
            _held[key] -= 1
            if file:
                file.close()


def cannot_write(problem, root):
    """In words, when this error says that a folder cannot be written to. Otherwise None."""
    refused = problem.errno in (errno.EACCES, errno.EPERM) and str(Path(root)) in str(problem.filename or root)
    if not refused and problem.errno not in (errno.EROFS, errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)):
        return None
    return (f"Station cannot write in {root} ({problem.strerror}). Make room on that disk, or move the folder to where this user may "
            "write, such as the home folder. Then run: ./fullshift doctor")


def append(path, line):
    """Add one line to a record that is only ever added to."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    torn = path.exists() and path.stat().st_size and not _ends_whole(path)
    with path.open("ab") as out:                             # a line cut short by a power cut never swallows the next one
        out.write((b"\n" if torn else b"") + json.dumps(line, ensure_ascii=False).encode() + b"\n")
        out.flush()
        os.fsync(out.fileno())


def _ends_whole(path):
    with path.open("rb") as file:
        file.seek(-1, 2)
        return file.read(1) == b"\n"


def lines(path):
    """Every readable line of such a record. A line that a power cut left unfinished is skipped."""
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError:
        return []
    return line_records(raw)


def line_records(raw):
    """Decode a snapshot of the same bytes used to check a log for changes."""
    out = []
    for line in raw.split(b"\n"):
        try:
            value = parse(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            out.append(value)
    return out


def words(text, limit=300):
    """Text from outside, safe to show: one line, printable, not endless."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,59}")


def plain_id(text):
    """A short name that is safe as a folder: letters, digits and dashes."""
    if not isinstance(text, str) or not NAME.fullmatch(text):
        raise ValueError(f"{text!r}: use a short name of letters, digits and dashes.")
    return text
