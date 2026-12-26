"""Join a managed visit through its download browser, without a key in the installer.

The office sees a challenge and the technician's session. The matching private
value stays on this computer. No job key is issued until installation acceptance.
"""
import hashlib
import os
import re
import secrets
import threading
import time
from urllib.parse import urlsplit

from . import api, fullshift
from .files import Trouble, read_json, write_json

_guard = threading.Lock()


def _file(station):
    return station.home / ".install.json"


def start(station, port):
    """For the local launch page only. Never put a page token on the remote site."""
    hint = os.environ.get("FULLSHIFT_INSTALL_ID", "")
    job = os.environ.get("FULLSHIFT_MANAGED_JOB", "")
    target = urlsplit(fullshift.ADDRESS)
    if (not station or target.scheme != "https" or port not in range(8757, 8767)
            or not re.fullmatch(r"FS-[0-9A-F]{12}", job) or not re.fullmatch(r"[\w-]{43}", hint, re.ASCII)
            or station.facts.get("name") != job or fullshift.link(station) or not station.memory.get("kit")):
        return None
    with _guard:
        prior = read_json(_file(station)) or {}
        if prior.get("hint") == hint:
            return None
        secret = secrets.token_hex(32)
        challenge = hashlib.sha256(secret.encode("ascii")).hexdigest()
        write_json(_file(station), {"secret": secret, "hint": hint, "at": time.time()}, private=True)
        return f"https://{target.netloc}/p/{job}/technician/activate/{hint}/{challenge}/{port}"


@api.offer("install.receive")
def receive(station, body):
    """A receipt without the local secret cannot connect a computer."""
    with _guard:
        pending = read_json(_file(station)) or {}
        if (fullshift.link(station) or not pending.get("secret") or pending.get("receipt")
                or pending.get("hint") != os.environ.get("FULLSHIFT_INSTALL_ID")
                or not 0 <= time.time() - pending["at"] < 600):
            return {}
        receipt = body.get("receipt")
        if not isinstance(receipt, str) or not re.fullmatch("[A-Za-z0-9_-]{43}", receipt):
            write_json(_file(station), {"hint": pending["hint"]}, private=True)
            return {}
        write_json(_file(station), {**pending, "receipt": receipt}, private=True)
    return {}


def waiting(station):
    if not station or not os.environ.get("FULLSHIFT_INSTALL_ID") or fullshift.link(station):
        return False
    pending = read_json(_file(station)) or {}
    return bool(pending.get("receipt") and pending.get("hint") == os.environ.get("FULLSHIFT_INSTALL_ID"))


@api.every(5)
def finish(station):
    if not waiting(station):
        return
    pending = read_json(_file(station))
    target = os.environ.get("FULLSHIFT_MANAGED_JOB")
    if not target or station.facts["name"] != target or not pending.get("secret"):
        return
    try:
        status, reply = fullshift.ask("POST", "/activate", pending["receipt"] + "." + pending["secret"],
                                     {"job": target}, timeout=5)
    except fullshift.Away:
        return
    if status == 200 and reply.get("waiting") is True:
        return
    with _guard:
        if read_json(_file(station)) != pending or fullshift.link(station):
            return
        if status == 200:
            try:
                fullshift.accept(station, target, status, reply)
            except Trouble:
                return
        elif status != 401:
            return
        write_json(_file(station), {"hint": pending["hint"]}, private=True)
        if api.running:
            api.running.touch()
