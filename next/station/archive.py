"""Small file signatures for retention and late corrections. Never cache photos or a decision here."""
import os
import re
import stat
import threading
from typing import NamedTuple, Optional

from .files import read_json, reliable_change


class Record(NamedTuple):
    signature: tuple
    job: Optional[str]
    expires: Optional[int]
    to: Optional[str]
    number: Optional[int]


def catalog(station):
    """List archived candidates. Check the actual file under the station lock before any edit."""
    top = station.home / "older"
    with station.memory.setdefault("archive_lock", threading.Lock()):
        old, current = station.memory.get("archives", {}), {}
        try:
            directory = stat.S_ISDIR(top.lstat().st_mode)
        except FileNotFoundError:
            directory = False
        if not directory:
            station.memory.pop("archives", None)
            return {}
        with os.scandir(top) as entries:
            for entry in entries:
                name = entry.name
                if not re.fullmatch(r"[0-9]{8}-[0-9]{6}(-[0-9]+)?", name) or not entry.is_dir(follow_symlinks=False):
                    continue
                path = os.path.join(entry.path, "run.json")
                try:
                    info = os.lstat(path)
                except FileNotFoundError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                mark = info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size
                if name in old and old[name].signature == mark and reliable_change(info.st_ino, info.st_ctime_ns):
                    current[name] = old[name]
                    continue
                one = read_json(path, require_read=True)
                if isinstance(one, dict):
                    sent = one.get("sent") if isinstance(one.get("sent"), dict) else {}
                    until = one.get("v2_until") if not one.get("v2_expired") else None
                    current[name] = Record(mark, one.get("v2_job"), until, sent.get("to"), sent.get("number"))
        station.memory["archives"] = current
        return current
