"""Which stations exist on this computer, which one is open, and making a new one."""
import os
import secrets
import sys
from pathlib import Path

from .facts import Station
from .files import fresh, lock, now, read_json, slug, write_json

ROOT = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent)       # the program's own files


def app_home():
    """The key of the page, the log and the list of stations. The trial has its own, so it never opens a station of the real program."""
    return Path(os.environ.get("FULLSHIFT_APP_HOME") or Path.home() / ".fullshift-trial")


def stations_home():
    return Path(os.environ.get("FULLSHIFT_STATIONS") or Path.home() / "Fullshift Trial")


def _list():
    value = read_json(app_home() / "stations.json")
    if not (isinstance(value, dict) and isinstance(value.get("stations"), list)):
        return {"open": None, "stations": []}
    return {"open": value["open"] if isinstance(value.get("open"), str) else None, "stations": [one for one in value["stations"] if isinstance(one, dict) and isinstance(one.get("path"), str)]}


def known():
    """Every station folder this computer has used that is still there, newest first."""
    out = []
    for one in _list()["stations"]:
        path = Path(one["path"])
        if path.is_dir():
            facts = read_json(path / "station.json")
            out.append({"path": str(path), "name": str((facts if isinstance(facts, dict) else {}).get("name") or path.name)[:60], "used": str(one.get("used") or "")})
    return sorted(out, key=lambda one: one["used"], reverse=True)


def remember(path):
    """This station was used just now. The page opens the one used last."""
    path = Path(path).resolve()
    app_home().mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock(app_home()):
        value = _list()
        value["stations"] = [one for one in value["stations"] if one.get("path") != str(path)] + [{"path": str(path), "used": now()}]
        value["open"] = str(path)
        write_json(app_home() / "stations.json", value, private=True)
    return path


def home():
    """The station the page should open, or None on a computer that has none. The one used last, also when it is not there:
    another one that opens instead, without a word, would watch the wrong work."""
    named = os.environ.get("FULLSHIFT_HOME")
    if named:
        return Path(named)
    last = _list().get("open")
    if last:
        return Path(last)
    rest = known()
    return Path(rest[0]["path"]) if rest else None


def make(name="My station", folder=None):
    """A new, empty station folder of its own, or in a folder that is there already."""
    name = " ".join(str(name).split())[:60] or "My station"
    folder = folder or fresh(stations_home() / (slug(name).capitalize() or "Station"))
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)      # photos of somebody's work: other accounts on this computer do not see them
    (folder / "jobs").mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    write_json(folder / "station.json", {"format": "fullshift-station-1", "id": "s-" + secrets.token_hex(4), "name": name, "made": now(), "job": None, "parts": {}})
    remember(folder)
    return folder


def adopt(folder):
    """Open a station folder that is there already."""
    folder = Path(folder).expanduser()
    Station(folder).facts                          # raises when it is damaged or gone, before this folder becomes the one that opens by itself
    try:
        return remember(folder)
    except OSError:                                # a full disk: it opens all the same
        return folder.resolve()
