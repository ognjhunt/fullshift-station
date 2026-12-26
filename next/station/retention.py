"""Only newly recorded photos in a managed job use that job's retention agreement."""
import hashlib
import os
import re
import time

from .api import every
from .files import Trouble, lock, now, read_json, write_json


def managed(facts):
    name = os.environ.get("FULLSHIFT_MANAGED_JOB", "")
    return name if name == facts.get("name") and re.fullmatch("FS-[A-F0-9]{12}", name) else None


def policy(facts):
    if not managed(facts):
        return {}
    days = facts.get("v2_retention")
    if type(days) is not int or not 1 <= days <= 3650:
        raise Trouble("Open Station from its Fullshift job to check the photo agreement.")
    return {"v2_job": facts["name"], "v2_until": int(time.time()) + days * 86400}


def due(run):
    return bool(run.get("v2_expired") or (type(run.get("v2_until")) is int and run["v2_until"] <= time.time()))


def _remove(folder, shot):
    name = shot["file"]
    if not re.fullmatch(r"(before|during|after)-[a-zA-Z0-9_-]+\.jpg", name):
        return False
    try:
        path = folder / name
        if path.is_symlink():
            return False
        if not path.exists():
            return True
        if not path.is_file() or path.stat().st_size > 2900000:
            return False
        if hashlib.sha256(path.read_bytes()).hexdigest() != shot.get("sha256"):
            return False
        path.unlink()
        return True
    except OSError:
        return False


@every(600)
def expire(station):
    from . import runs
    job = managed(station.facts)
    if not job:
        return
    clean, check = 0, 0
    for label in ("runs", "older"):
        top = station.home / label
        if top.is_symlink() or not top.is_dir():
            continue
        for folder in list(top.iterdir()):
            if folder.is_symlink() or not re.fullmatch(r"[0-9]{8}-[0-9]{6}(-[0-9]+)?", folder.name):
                continue
            path = folder / "run.json"
            if path.is_symlink() or not path.is_file():
                continue
            one = read_json(path)
            if not isinstance(one, dict) or one.get("v2_job") != job or one.get("v2_expired") or not due(one):
                continue
            with lock(station.home):
                one = read_json(path)
                if (folder.is_symlink() or path.is_symlink() or not runs.sound(one, folder.name)
                        or one.get("v2_job") != job or one.get("v2_expired") or not due(one)):
                    continue
                # Keep the digest, timing and decision. Never delete another file just because it is in this folder.
                removed = [_remove(folder, shot) for shot in one["photos"]]
                if one.get("state") == "running":
                    one["state"] = "stopped"
                if one["kind"] == "work" and not one.get("kept") and not one.get("refused"):
                    one["refused"] = "Photos expired before upload. This job cannot count."
                if all(removed):
                    one["v2_expired"] = now()
                    one.pop("v2_check", None)
                    clean += 1
                elif not one.get("v2_check"):
                    one["v2_check"] = True
                    check += 1
                else:
                    continue
                write_json(path, one)
                if label == "runs":
                    runs.news(station)
    if clean:
        station.note(f"The photo agreement expired for {clean} runs. Only the records remain.")
    if check:
        station.note("Check the station folder. Changed or inaccessible photos could not be removed.")
