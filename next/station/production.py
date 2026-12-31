"""One local, supervised program at a time. No executable inputs from the office.

Run Executor in the controller loop alongside workcell.Runner. The controller
owns motion limits, protective stops and a separate expiring motion permit.
The browser and office can withdraw permission but cannot reset a fault.
"""

import math
import re
import secrets
import threading
import time

from . import api, fullshift, hardware, runs, workcell, qualification, field_run
from .files import read_json, write_json, Trouble
from .timing import digest

COMMAND = "station-cycle.json"
REPORT = "station-executor.json"
LOCK = threading.RLock()
LEASE = 1.8


def fresh(value, seconds):
    return workcell.number(value) and 0 <= time.time() - value < seconds


def fingerprint(profile):
    return digest("production-1", profile)


def recipe(profile):
    """Digest supplied by the integrator before the physical serial is known."""
    return digest("approved-recipe-1", {k:v for k,v in profile.items() if k not in ("asset","job","hardware","installation","measuredInstallation")})


def decision(profile, pixels):
    """Classify an aligned 16x16 RGB crop against calibrated exemplars or colour clusters."""
    if (
        not isinstance(pixels, list)
        or len(pixels) != 768
        or any(type(v) is not int or not 0 <= v <= 255 for v in pixels)
    ):
        return None
    rgb = [sum(pixels[k::3]) / 256 for k in range(3)]
    distances = sorted(
        (math.dist(rgb, point) if len(point) == 3 else math.dist(pixels, point) / 16, label)
        for label, point in profile["classes"].items()
    )
    best, label = distances[0]
    if (
        best > profile["tolerance"]
        or len(distances) > 1
        and distances[1][0] - best < profile["margin"]
    ):
        return None
    return label


def live(row, profile, connection):
    return (
        isinstance(row, dict)
        and row.get("connected") is True
        and row.get("actual") == profile["plan"]
        and row.get("job") == profile["job"]
        and row.get("id") == profile["hardware"]
        and row.get("driver") == profile["driver"]
        and row.get("connection") == connection
        and row.get("asset") == profile["asset"]
        and fresh(row.get("at"), 1.5)
        and row.get("fault") is False
        and row.get("sim") is False
        and row.get("calibrated", profile["driver"] not in workcell.NETWORK) is True
        and row.get("phase") in ("ready", "running", "completed")
    )


class MeasurementRequired(Trouble):
    """Return the calculated controller revision for commissioning, without creating an executor."""

    def __init__(self, revision):
        self.revision = revision
        super().__init__("The single or two-arm controller needs a measured installation and independent safeguards. "
                         f"Check the controller revision {revision} with the installer.")


class Executor:
    """Bind one measured installation to nonblocking controller operations.

    start(label, attempt, seconds) must atomically recheck protection, lock the
    selected routine and enforce a controller-side timeout. renew(attempt, seconds)
    extends only that same local permit. stop(attempt) cancels and inhibits it.
    Each must return True only after controller acknowledgement.
    blame() may say more exactly why the arms hold: {"code": a word of `station.stops`}, or None.
    """

    def __init__(
        self,
        runner,
        *,
        asset,
        revision,
        camera,
        crop,
        classes,
        tolerance,
        margin,
        protected,
        start,
        renew,
        stop,
        max_seconds=60,
        read_setup=None,
        blame=lambda: None,
    ):
        if (
            not workcell.label(asset)
            or not workcell.label(revision)
            or camera not in read_json(runner.folder / "station.json")["equipment"]["views"]
            or not workcell.vector(crop, 4)
            or min(crop) < 0
            or min(crop[2:]) <= 0
            or crop[0] + crop[2] > 1
            or crop[1] + crop[3] > 1
            or not isinstance(classes, dict)
            or "idle" not in classes
            or not 2 <= len(classes) <= 32
            or len({len(v) for v in classes.values()}) != 1
            or not all(
                workcell.label(k)
                and (workcell.vector(v, 3) or workcell.vector(v, 768))
                and min(v) >= 0
                and max(v) <= 255
                for k, v in classes.items()
            )
            or not 0 < tolerance <= 100
            or not 0 < margin <= 100
            or not 1 <= max_seconds <= 600
        ):
            raise ValueError("Check the approved motion recipe and camera classifier.")
        self.profile = dict(
            job=runner.job,
            hardware=runner.setup,
            driver=runner.profile["driver"],
            plan=runner.plan,
            revision=revision,
            asset=asset,
            camera=camera,
            crop=list(crop),
            classes=classes,
            tolerance=tolerance,
            margin=margin,
            limit=max_seconds,
        )
        self.read_setup = read_setup
        if read_setup is not None:
            self.profile["qualification"] = qualification.binding(runner.folder, read_setup)
        field = field_run.field
        path = runner.folder / "installation.json"
        if not path.exists():
            raise MeasurementRequired(revision)
        record = read_json(path)
        if not isinstance(record,dict):
            raise Trouble("Check the measured installation record.")
        kind = record.get("requested")
        driver, count = runner.profile["driver"], runner.profile.get("armCount",1)
        # A catalogue entry never adds a controller. Only existing workcell programs
        # can reach start, with the approved driver, surveyed hardware and safety loop.
        if (driver not in workcell.SUPPORTED or kind not in field.profiles(driver,count)
                or not field.PROFILES[kind]["feedback"]):
            raise Trouble("Wrong driver or arm count. I2RT, Anvil and other installations are separate.")
        self.field = field_run.Monitor(runner.folder, record)
        observed = record["observed"]
        if (observed["job"] != runner.job or observed["controller"] != revision
                or observed["owner"] != asset or observed["rules"] != field.fingerprint(runner.plan)):
            raise Trouble("Check the measured job, controller, asset and rules.")
        # Station calls the first wrist view "robot". The reference kits use "wrist".
        self.roles = {"robot" if kind in ("tray", "desk") and role == "wrist" else role
                      for role in observed["cameras"]}
        if (observed.get("hardware") != runner.setup or not self._assigned(runner)
                or any(arm["tool"] != runner.plan["tool"] for arm in observed["arms"])):
            raise Trouble("Check the installed tool, hardware and assigned views.")
        self.profile["measuredInstallation"] = self.field.key
        self.cycle = field_run.Cycle(runner.folder, self.field.key)
        self.runner, self.key = runner, fingerprint(self.profile)
        self.protected, self.start, self.renew, self.stop = protected, start, renew, stop
        self.session = secrets.token_hex(16)
        self.active, self.last, self.count = None, None, 0
        self.held, self.deadline = False, 0
        self.blame, self.why, self.stopped, self.said = blame, None, None, 0
        self.last_tick = time.monotonic()
        self.edge = None

    def _report(self):
        self.said = time.monotonic()
        write_json(
            self.runner.folder / REPORT,
            dict(
                at=time.time(),
                profile=self.profile,
                connection=self.runner.connection,
                session=self.session,
                key=self.key,
                cycles=self.count,
                attempt=self.active,
                last=self.last,
                state="held" if self.held else "running" if self.active else "ready",
                why=self.why,
                stopped=self.stopped,
                inspection=self.field.issue,
            ),
            private=True,
        )

    def close(self, why=None):
        """Withdraw the permission for good. `why` is a word of `station.stops`, and the first one is kept. A program that
        ends between two jobs needs none."""
        if not self.held:
            try:
                cause = self.blame()
            except Exception:  # whatever it is, the arms are stopped all the same
                cause = None
            self.why = isinstance(cause, dict) and cause.get("code") or why or ("ended" if self.active else None)
            self.stopped = time.time() if self.why else None
        self.held = True
        try:
            if self.active and self.stop(self.active) is not True:
                raise RuntimeError("Cancellation unconfirmed. Check the controller on site.")
        finally:
            self._report()

    def _assigned(self, runner):
        current = read_json(runner.folder / "station.json")
        equipment = current.get("equipment") if isinstance(current, dict) else None
        return (isinstance(equipment, dict) and current.get("name") == runner.job
                and equipment.get("id") == runner.setup and equipment.get("workcell") == runner.plan
                and equipment.get("driver") == runner.profile["driver"]
                and equipment.get("armCount", 1) == runner.profile.get("armCount", 1)
                and sorted(equipment.get("views", [])) == sorted(self.roles))

    def tick(self):
        """After each fresh Runner.tick, at least four times per second. A fault latches, and is then only told."""
        if self.held:
            if time.monotonic() - self.said >= 1:
                try:
                    self._report()
                except (OSError, Trouble):  # a full disk must not end the program that holds the arms
                    pass
            return
        try:
            now = time.monotonic()
            row = read_json(self.runner.path)
            if not live(row, self.profile, self.runner.connection):
                return self.close("not-live")
            if not self._assigned(self.runner):
                self.field.issue = "identity"
                return self.close("changed")
            try:
                sample, _ = self.field.read()
            except Trouble:
                return self.close("changed")
            if self.protected() is not True:
                return self.close("unprotected")
            if (
                self.read_setup is not None
                and qualification.measured(self.read_setup) != self.profile["qualification"]["machine"]
                or self.key != fingerprint(self.profile)
            ):
                return self.close("changed")
            if self.active and now - self.last_tick > 0.9:
                return self.close("slow")
            self.last_tick = now
            cmd = read_json(self.runner.folder / COMMAND) or {}
            valid = (
                cmd.get("session") == self.session
                and cmd.get("key") == self.key
                and fresh(cmd.get("at"), LEASE)
                and workcell.number(cmd.get("until"))
                and cmd["until"] > time.time()
                and workcell.label(cmd.get("attempt"))
            )
            if self.active:
                if not valid or cmd["attempt"] != self.active:
                    return self.close("permit")
                if now >= self.deadline:
                    return self.close("too-long")
                if row["phase"] == "running":
                    if self.runner._running != (self.profile["asset"], self.active):
                        return self.close("wrong-routine")
                    self.edge = True
                elif self.edge:
                    if row.get("completed") != self.active:
                        return self.close("unconfirmed")
                    try:
                        self.cycle.verify(self.field.record, sample, self.active)
                    except field_run.Hold as failure:
                        self.field.issue = failure.code
                        return self.close("unconfirmed")
                    self.last, self.active = self.active, None
                    self.count += 1
                if (
                    self.active
                    and self.renew(
                        self.active, min(LEASE, cmd["until"] - time.time(), self.deadline - now)
                    )
                    is not True
                ):
                    return self.close("permit")
            elif valid and cmd["attempt"] != self.last:
                if (
                    row["phase"] != "ready"
                    or cmd.get("action") == "idle"
                    or cmd.get("action") not in self.profile["classes"]
                    or cmd.get("after") != self.count
                    or cmd["until"] - time.time() < LEASE
                ):
                    return self.close("not-ready")
                try:
                    self.cycle.begin(cmd["attempt"])
                    # Syncing the intent can stall on a full or slow disk.
                    self.field.read()
                except field_run.Hold as failure:
                    self.field.issue = failure.code
                    return self.close("changed")
                if (self.protected() is not True or cmd["until"] - time.time() < LEASE
                        or not self._assigned(self.runner) or read_json(self.runner.folder / COMMAND) != cmd):
                    return self.close("permit")
                self.active, self.edge = cmd["attempt"], False
                self.deadline = now + self.profile["limit"]
                if self.start(cmd["action"], self.active, LEASE) is not True:
                    return self.close("not-started")
            self._report()
        except Exception:
            if not self.held:
                self.close("error")
            raise


def read(station):
    p = station.memory.get("kit") or {}
    if not p.get("workcell"):
        return
    r = read_json(station.home / REPORT)
    if not isinstance(r, dict) or not fresh(r.get("at"), 1.5):
        return
    profile = r.get("profile") or {}
    if (
        fingerprint(profile) != r.get("key")
        or profile.get("hardware") != p["id"]
        or profile.get("job") != station.facts.get("name")
        or profile.get("plan") != p["workcell"]
        or profile.get("driver") != p["driver"]
        or profile.get("camera") not in p["views"]
    ):
        return
    path = "robot-status.json" if p["driver"] in workcell.NETWORK else "work-status.json"
    row = read_json(station.home / path)
    if (
        not live(row, profile, r["connection"])
        or workcell.status(station, p, row)["state"] not in ("matched","commissioning")
    ):
        return
    return dict(r, phase=row["phase"])


def report(station):
    r = read(station)
    if r:
        info = {k: r[k] for k in ("key", "state", "cycles")}
        if qualification.grant(station):
            info.update(recipe=recipe(r["profile"]), asset=r["profile"]["asset"])
            if qualification.managed(station) and r["profile"].get("qualification"):
                info["qualified"] = True
        return info


def stopped(station):
    """Why the program for paid work holds, also when its last report has grown old: {"code", "at"} in seconds, or None."""
    r = read_json(station.home / REPORT)
    if not isinstance(r, dict) or r.get("state") != "held" or not workcell.number(r.get("stopped")):
        return None
    kit, profile = station.memory.get("kit") or {}, r.get("profile") or {}
    if not kit.get("id") or profile.get("hardware") != kit["id"] or not re.fullmatch("[a-z][a-z-]{1,30}", str(r.get("why"))):
        return None
    result = {"code": r["why"], "at": round(r["stopped"], 1)}
    issue = r.get("inspection")
    if isinstance(issue,str) and issue in field_run.field.ACTIONS:
        result["inspection"] = issue
    return result


def setup_current(station):
    if not qualification.managed(station):
        return True
    if not station.memory.get("one_test"):
        return False
    h = hardware.state(station)
    return bool(h and h["verified"] and h["arm"] == "online" and not h["missing"]
                and not h["moved"] and set(h["aligned"]) == set(h["views"])
                and h.get("source") == "controller" and h.get("cell", {}).get("state") == "commissioning")


def check(station, r):
    mem = station.memory
    permit = mem.get("execution") or {}
    assignment = fullshift.link(station)
    setup = fullshift.setup(station).get("sent") or {}
    if r and r["profile"].get("intelligence"):
        from . import deployments
        try:
            if deployments.selected(station.home)[0] != r["key"]:
                return False
        except (OSError, Trouble, TypeError, KeyError):
            return False
    return bool(
        r
        and permit
        and r["state"] != "held"
        and assignment
        and assignment["id"] == permit["link"]
        and permit["key"] == r["key"]
        and permit["hardware"] == r["profile"]["hardware"]
        and permit["asset"] == r["profile"]["asset"]
        and setup_current(station)
        and setup.get("ready")
        and setup.get("number") == permit["setup"]
        and permit["end"] / 1000 == mem.get("shift_end")
        and permit["start"] / 1000 <= time.time() < mem["shift_end"]
        and fresh(permit["at"], 14)
        and time.monotonic() - permit["seen"] < 14
        and not mem.get("unreachable")
    )


def receive(station, there, reply):
    value = reply.get("execution")
    if (
        isinstance(value, dict)
        and set(value) == {"key", "asset", "setup", "hardware", "start", "end"}
        and workcell.number(value["start"])
        and workcell.number(value["end"])
    ):
        station.memory["execution"] = dict(
            value, link=there["id"], at=time.time(), seen=time.monotonic()
        )
    else:
        station.memory.pop("execution", None)


def cancel(station, reason):
    with LOCK:
        s = station.memory.pop("production", None)
        if s:
            station.memory.setdefault("lost_control",int(time.time()*1000))
            station.memory["control_note"] = reason
            write_json(station.home / COMMAND, {}, private=True)


@api.part_of_state("execution")
def state(station):
    r = read(station)
    s = station.memory.get("production")
    if not r and not s and not station.memory.get("control_note") and not station.memory.get("local_shift"):
        return None
    allowed = check(station, r)
    return dict(
        local=station.memory.get("local_shift"),
        allowed=allowed,
        active=bool(s),
        cycles=r["cycles"] if r else 0,
        phase=r["state"] if r else "offline",
        fingerprint=r["key"] if r else "",
        note=station.memory.get("control_note", ""),
        camera=r["profile"]["camera"] if allowed else None,
        crop=r["profile"]["crop"] if allowed else None,
    )


@api.offer("production.stop")
def stop(station, body):
    cancel(station, "Run permission removed. Confirm the machine state at the controller.")


@api.offer("production.start")
def start_run(station, body):
    if body.get("confirm") is not True:
        raise Trouble("Confirm this local start.")
    return command(station, body, True)


@api.offer("production.pulse")
def command(station, body, starting=False):
    with LOCK:
        mem = station.memory
        r = read(station)
        watching = runs.watched(station)
        if not watching or watching["tab"] != body.get("tab"):
            raise Trouble("Only the watching window can run this installation.")
        watch = mem["watch"]
        s = mem.get("production")
        h = hardware.state(station) if r else None
        if (
            not check(station, r)
            or watch.get("hidden")
            or watch.get("fault")
            or not h
            or not h["verified"]
            or h["arm"] != "online"
            or h["missing"]
            or h["moved"]
            or not h.get("active")
            or set(h["aligned"]) != set(h["views"])
            or (api.running and api.running.full())
        ):
            cancel(station, "Control on hold. Check cameras, robot and the current shift.")
            raise Trouble("No current permission to run this installation.")
        p = mem["execution"]
        binding = (r["session"], r["key"], p["link"], p["start"], mem.get("cycle", 0), body["tab"])
        if starting:
            if s or r["state"] != "ready" or r["phase"] != "ready":
                raise Trouble("Check the controller before starting.")
            mem["production"] = dict(
                binding=binding,
                token=secrets.token_hex(20),
                seen=time.monotonic(),
                count=r["cycles"],
            )
            mem.pop("control_note", None)
            return {"token": mem["production"]["token"]}
        if not s or s["token"] != body.get("token"):
            raise Trouble("Start a new run locally.")
        if s["binding"] != binding or time.monotonic() - s["seen"] > LEASE:
            cancel(station, "Interrupted. Check the controller locally.")
            raise Trouble("Run interrupted.")
        s["seen"] = time.monotonic()
        pending = s.get("pending")
        if pending:
            if r["last"] == pending["attempt"] and r["cycles"] == s["count"] + 1:
                del s["pending"]
                s["count"] += 1
                s["rest"] = time.monotonic() + 2
                s["await_clear"] = True
                write_json(station.home / COMMAND, {}, private=True)
                return {}
            if (
                r["cycles"] != s["count"]
                or r["attempt"] not in (None, pending["attempt"])
                or time.monotonic() > pending["deadline"]
            ):
                cancel(station, "Unconfirmed cycle. Inspect the controller before resuming.")
                raise Trouble("Controller outcome unknown.")
        elif (
            body.get("ready") is True
            and r["phase"] == "ready"
            and r["state"] == "ready"
            and time.monotonic() > s.get("rest", 0)
            and mem["shift_end"] - time.time() > r["profile"]["limit"] + LEASE
        ):
            action = decision(r["profile"], body.get("pixels"))
            if action == "idle":
                s.pop("await_clear", None)
            if not action or action == "idle" or s.get("await_clear"):
                s.pop("candidate", None)
                return {}
            if s.get("candidate") != action:
                s["candidate"] = action
                return {}
            s.pop("candidate", None)
            pending = s["pending"] = dict(
                attempt=secrets.token_hex(16),
                action=action,
                session=r["session"],
                after=s["count"],
                key=r["key"],
                deadline=time.monotonic() + r["profile"]["limit"],
            )
        else:
            s.pop("candidate", None)
        if pending:
            write_json(
                station.home / COMMAND,
                dict(pending, at=time.time(), until=mem["shift_end"]),
                private=True,
            )
        return {}


@api.every(0.5)
def guard(station):
    with LOCK:
        s = station.memory.get("production")
        if s and (time.monotonic() - s["seen"] > LEASE or not check(station, read(station))):
            if station.memory.get("shift_end", 0) and time.time() >= station.memory["shift_end"]:
                cancel(station, "Scheduled time complete. Confirm the machine state locally.")
            else:
                cancel(station, "Run interrupted. Check the local controller and start again.")
