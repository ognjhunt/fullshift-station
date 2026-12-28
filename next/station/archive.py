"""Small file signatures for retention and late corrections. Never cache photos or a decision here."""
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
        station.memory["archives"] = current
        return current
