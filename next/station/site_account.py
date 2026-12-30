"""Outbound site supervision for one paired Linux Station. No network listener or automatic start.

Only a fresh local press, followed by the Office rechecking the current request, can reach the
same operator actions as the local page. Commands never contain code, jobs, URLs or device names.
"""
import base64
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from . import approved, autostart, fullshift
from .files import Trouble, write_bytes

UNIT = "fullshift-station.service"
KEYS = {"connect": "KEY_F11", "start": "KEY_F12"}
VIEWS = ("above", "wrist", "wrist2")
SYSTEM = "/usr/bin/evtest"


def button(device, op):
    """Query a single switch on the operator input explicitly assigned by the installer."""
    if not device or op not in KEYS:
        return None
    try:
        result = subprocess.run([SYSTEM, "--query", device, "EV_KEY", KEYS[op]],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=.5, check=False)
        return {0: False, 10: True}.get(result.returncode)
    except (OSError, subprocess.SubprocessError):
        return None


def unit(words, device, camera=False):
    def quoted(value):
        if not value or any(ord(c) < 32 for c in value):
            raise Trouble("Check the program path.")
        return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'
    if not words or not Path(words[0]).is_absolute():
        raise Trouble("Open the installed Linux copy first.")
    args = ' '.join(map(quoted, [*words, '--serve', '--background']))
    return f"""[Unit]
Description=Fullshift Station
StartLimitIntervalSec=90
StartLimitBurst=5

[Service]
Type=simple
ExecStart=:{args}
Environment={quoted("FULLSHIFT_CONFIRM_DEVICE=" + device)}
Environment=FULLSHIFT_SITE_CAMERA={int(camera)}
UMask=0077
Restart=on-failure
RestartSec=10s
TimeoutStopSec=infinity
NoNewPrivileges=yes

[Install]
WantedBy=default.target
"""


def install(device, camera=False):
    """Run once as the dedicated Ubuntu account after connecting Station, while idle."""
    from .app import data
    if sys.platform != 'linux' or os.getuid() == 0 or os.environ.get("FULLSHIFT_DATA"):
        raise Trouble("Use the dedicated, non-root Ubuntu account and the normal Station folder.")
    if not fullshift.link(SimpleNamespace(home=data() / 'robots/fullshift')):
        raise Trouble("Connect this Station to its site first.")
    if device and (not re.fullmatch(r"/dev/input/by-id/[A-Za-z0-9_.:+-]+-event-kbd", device)
                   or any(button(device, op) is not False for op in KEYS)):
        raise Trouble("Check evtest, the dedicated local key device and access. Release both keys.")
    words = autostart.command()[:-2]
    if getattr(sys, "frozen", False) and Path(words[0]).resolve().parent != (data() / 'program').resolve():
        raise Trouble("Open the installed copy first.")
    path = Path.home() / '.config/systemd/user' / UNIT
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    write_bytes(path, unit(words, device, camera).encode())
    # Never stop, take over or restart a running control process during setup.
    subprocess.run(["loginctl", "enable-linger", str(os.getuid())], check=True)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "--user", "enable", UNIT], check=True)
    autostart.turn(False)
    print("Enabled for the next boot. Check the local keys and power recovery on site.")


def snapshot(app):
    r = app.robot
    if app.wanted != "fullshift" or not app.joined or app.leaving or app.other or app.cut:
        return "waiting", [], None
    if not r:
        return ("connect" if app.ask and app.ask.get("connectArms") is True else "waiting"), [], None
    if r.practice or r.home != app.site or r.over.is_set():
        return "waiting", [], None
    # Reuse the exact mounting and crop restrictions used for support images. No raw camera fallback.
    consent = os.environ.get('FULLSHIFT_SITE_CAMERA') == "1" and r.bell.past.agreed
    views = [k for k in r.bell.past._open() if k in VIEWS] if consent else []
    current = approved._now(r)
    job = {k: current[k] for k in ("id", "version")} if current and not current["changed"] else None
    if r.phase == 'held':
        return 'held', views, job
    if r.phase in ('between', 'running', 'back') or r.front.now or r.batch.running:
        return 'running', views, job
    if r.phase != 'ready' or not job or not r.pair or r.pair.fault or r.front.trouble or r.places:
        return 'attention', views, job
    return 'ready', views, job


def frame(robot, watch, views):
    view = watch.get("view")
    if (os.environ.get("FULLSHIFT_SITE_CAMERA") != "1" or view not in views
            or not robot.bell.past.agreed or view in robot.eyes.late(1)):
        return
    past = robot.bell.past
    data = past._cut(view, robot.eyes.peek(view))
    if data and past.agreed and len(data) <= 90000:
        return dict(view=view, id=watch["id"], jpeg=base64.b64encode(data).decode("ascii"))


class Site:
    def __init__(self, app):
        self.app = app
        self.boot = secrets.token_hex(16)
        self.device = os.environ.get('FULLSHIFT_CONFIRM_DEVICE')
        self.waiting = self.ack = self.watch = self.link = None

    def current(self):
        return fullshift.link(SimpleNamespace(home=self.app.site))

    def poll(self):
        app = self.app
        link = self.current()
        if not link or not app.joined or link != self.link:
            self.link = link
            self.boot = secrets.token_hex(16)
            self.waiting = self.ack = self.watch = None
            return 2
        r, question = app.robot, app.ask
        phase, views, job = snapshot(app)
        info = dict(boot=self.boot, phase=phase, views=views, local=bool(self.device))
        if job:
            info['approved'] = job
        if self.ack:
            info["ack"] = self.ack
        if self.watch and r:
            try:
                picture = frame(r, self.watch, views)
                if picture:
                    info["frame"] = picture
            except (OSError, KeyError, TypeError, ValueError, Trouble):
                pass
        pressed = self.waiting
        self.waiting = None
        identity = (link['id'], r, question and question['id'], phase, job)
        if pressed and pressed[2] == identity and time.monotonic() < pressed[3]:
            info["confirm"] = pressed[0]
        start = time.monotonic()
        code, answer = fullshift.ask("POST", "/robot/site", link["key"], info, timeout=4)
        if code != 200 or not answer.get("enabled") or self.current() != link or app.done.is_set():
            self.watch = None
            return 5
        self.ack, self.watch = None, answer.get("watch")
        action = answer.get('execute')
        if action:
            command = action.get("op")
            result = "declined"
            try:
                now, _, assigned = snapshot(app)
                if r is app.robot and not app.leaving and not app.done.is_set() and now == phase:
                    if command == 'pause' and now == 'running':
                        r.batch.enough = True
                        result = 'pausing'
                    elif (pressed and info.get('confirm') == action['id'] and command == pressed[1]
                          and assigned == job and time.monotonic() < pressed[3] and time.monotonic()-start < 2):
                        if command == 'connect' and phase == 'connect' and app.ask is question:
                            app.post('answer', {'id':question['id']})
                            result = 'received'
                        elif command == 'start' and phase == 'ready' and job and r.interlock() is True:
                            approved.permit(r)
                            r.front.start(clear=True)
                            if not r.front.trouble:
                                result = 'received'
            except (Trouble, ValueError, OSError, KeyError):
                pass
            self.ack = dict(id=action['id'], result=result)
            return .25
        req = answer.get("request")
        if req and self.device and (phase, req.get('op')) in (('connect','connect'),('ready','start')):
            # Only a new up -> down transition counts. Never replay a held key, a prior press, or a command.
            until = time.monotonic() + 1.75
            up = False
            while time.monotonic() < until and not app.done.wait(.08):
                value = button(self.device, req['op'])
                if value is None:
                    break
                if up and value and time.monotonic()<until:
                    self.waiting = (req["id"], req["op"], identity, time.monotonic()+2)
                    break
                up = value is False
            return .01
        return 1 if self.watch else 2

    def run(self):
        while not self.app.done.is_set():
            try:
                wait = self.poll()
            except Exception:
                # A network or device failure never grants consent. Normal check-ins and stops are independent.
                self.waiting = self.watch = None
                wait = 4
            self.app.done.wait(wait)

    def start(self):
        threading.Thread(target=self.run, name='site-account', daemon=True).start()
