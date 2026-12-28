"""Small file signatures for retention and late corrections. Never cache photos or a decision here."""
import errno
import os
import re
import stat
import threading
from typing import NamedTuple, Optional

from .files import Revision, changed_bytes, load, metadata


class Record(NamedTuple):
    signature: Revision
    job: Optional[str]
    expires: Optional[int]
    to: Optional[str]
    number: Optional[int]


_folder = re.compile(r"[0-9]{8}-[0-9]{6}(-[0-9]+)?").fullmatch
_run = os.sep + "run.json"


def catalog(station):
    """List archived candidates. Check the actual file under the station lock before any edit."""
    top = station.home / "older"
    with station.memory.setdefault("archive_lock", threading.Lock()):
        try:
            folder = top.lstat()
        except FileNotFoundError:
            folder = None
        if folder is None or not stat.S_ISDIR(folder.st_mode):
            station.memory.pop("archives", None)
            return {}
        old = station.memory.get("archives", {})
        current = _read(top, folder, old)
        station.memory["archives"] = current
        return current


def _read(top, folder, old):
    # Resolve the shared prefix once on large recurring checks. Keep
    # full paths for reading any changed bytes or if handles are scarce.
    if (len(old) >= 128 and folder.st_ino and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")
            and os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks):
        try:
            handle = os.open(top, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            if metadata(folder) != metadata(top.lstat()):
                raise
        else:
            try:
                if not os.path.samestat(folder, os.fstat(handle)):
                    raise OSError("The archive changed during the check.")
                return _scan(top, folder, old, handle)
            except OSError as error:
                if error.errno not in (errno.EMFILE, errno.ENFILE):
                    raise
            finally:
                os.close(handle)
    return _scan(top, folder, old, None)


def _scan(top, folder, old, handle):
    current = {}
    with os.scandir(top) as entries:
        for entry in entries:
            name = entry.name
            if not _folder(name) or not entry.is_dir(follow_symlinks=False):
                continue
            path = entry.path + _run
            try:
                info = (os.lstat(path) if handle is None else
                        os.stat(name + _run, dir_fd=handle, follow_symlinks=False))
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            previous = old.get(name)
            signature, data = changed_bytes(path, previous and previous.signature, stamp=metadata(info))
            if data is None:
                current[name] = previous if signature is previous.signature else previous._replace(signature=signature)
                continue
            try:
                one = load(data.decode("utf-8-sig"))
            except ValueError:
                continue
            if isinstance(one, dict):
                sent = one.get("sent") if isinstance(one.get("sent"), dict) else {}
                until = one.get("v2_until") if not one.get("v2_expired") else None
                current[name] = Record(signature, one.get("v2_job"), until, sent.get("to"), sent.get("number"))
    if metadata(folder) != metadata(top.lstat()):
        raise OSError("The archive changed during the check.")
    return current
