"""Takes the Office of the earlier app to the website: finds it on this computer, makes one file of it, and opens the right page there.

The website shows what is in the file before anything comes in. Nothing on this computer is changed or deleted, and the old Office can
stay open meanwhile. No key goes into the file: keys were never in the old Office's records, and what opens its private links is left out.
"""

import json
import os
import socket
import sqlite3
import time
import urllib.error
import urllib.request
import webbrowser
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from .files import Trouble, read_json

LINKS = ("access", "managed_access")  # what opens private links and robots' connections
made, counted = None, (None, None)


def _records():
    return Path.home() / ".local/share/fullshift-v2/business.sqlite"


def _read(path):
    # `mode=ro`: not even a repair is written into the old Office.
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10))


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def _count(path):
    """What is worth moving. Practice is not."""
    with _read(path) as db:
        jobs = [one for one in (json.loads(row[0]) for row in db.execute("SELECT data FROM cases")) if not one.get("demo")]
        cases = json.loads(db.execute("SELECT data FROM managed").fetchone()[0])["jobs"] if _has(db, "managed") else []
        own = [one for one in jobs if not one.get("managedCase")]
        return dict(jobs=len(own) + len(cases), customers=len({one["site"].strip().lower() for one in own}) + len(cases),
                    photos=db.execute("SELECT count(*) FROM proof").fetchone()[0])


def state():
    """What the page shows, or None when there is nothing to move."""
    global counted
    path = _records()
    try:
        look = path.stat()
        key = (look.st_mtime_ns, look.st_size)
        if counted[0] != key:
            counted = key, _count(path)
    except FileNotFoundError:
        return None
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, AttributeError):
        counted = key, dict(jobs=0, customers=0, photos=0, broken=True)
    if not counted[1]["jobs"] and not counted[1].get("broken"):
        return None
    return dict(counted[1], made=made and made.name, size=made and made.is_file() and made.stat().st_size)


def _make():
    """One file in the person's Downloads, checked before anybody relies on it."""
    global made
    there = Path.home() / "Downloads"
    file = (there if there.is_dir() else Path.home()) / f"Fullshift Office of {socket.gethostname().split('.')[0]} {time.strftime('%Y-%m-%d %H%M%S')}.sqlite"
    half = file.with_suffix(".half")
    try:
        os.close(os.open(half, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        with _read(_records()) as old, closing(sqlite3.connect(half)) as copy:
            old.backup(copy)
            copy.execute("PRAGMA secure_delete=ON")
            for table in LINKS:
                if _has(copy, table):
                    copy.execute(f"DELETE FROM {table}")
            copy.commit()
            if copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError
        half.replace(file)
    except sqlite3.Error:
        raise Trouble("The old Office could not be read. Open the earlier Fullshift app once, close it, and press again. Nothing was changed.") from None
    except OSError:
        raise Trouble("The file could not be saved in your Downloads. Is there enough room, and may Fullshift write there? Nothing was changed.") from None
    finally:
        half.unlink(missing_ok=True)
    made = file


def _today(address):
    """Where the Office is now. An address that it had before points there."""
    try:
        with urllib.request.urlopen(address + "/jobs", timeout=20) as reply:
            there = reply.geturl()
    except urllib.error.HTTPError as reply:  # signed out
        there = reply.geturl()
    there = urlsplit(there)
    return f"https://{there.netloc}" if there.scheme == "https" else address


def _open():
    """The page of the website that takes the file in. On the owner's computer the spare key signs in, everywhere else a phone or a finger does."""
    own = read_json(Path.home() / ".config/fullshift-v2/remote-office.json") or {}
    address, key = own.get("origin"), own.get("key")
    if not (isinstance(address, str) and address.startswith("https://")):
        raise Trouble("This computer does not know the address of your Office. Open it in your browser, press Devices and copies, then Take in an old Office.")
    page = address + "/jobs#/jobs/move"
    try:
        address = _today(address)
        asked = urllib.request.Request(address + "/session/ticket", method="POST", headers={"Authorization": f"Bearer {key}", "Origin": address})
        with urllib.request.urlopen(asked, timeout=20) as reply:
            page = f"{address}/session/open#{reply.read(100).decode()}.move"
    except (OSError, ValueError):
        pass  # the page itself asks who is there
    if not webbrowser.open(page):
        raise Trouble(f"No browser opened. Go to {address} yourself, press Devices and copies, then Take in an old Office.")


def post(path, body):
    """`make` or `open`, as `web/move.js` presses them."""
    if path not in ("make", "open"):
        raise FileNotFoundError
    (_make if path == "make" else _open)()
    return {"move": state()}
