"""The controller owns motion. A policy consumes observations and proposes only bounded samples."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from threading import Event
from typing import Mapping, Optional, Protocol, Sequence
import re
import time

from . import deployments, equipment, ledger, production
from .files import read_json, Trouble
from .timing import digest
from .workcell import label, number, vector


@dataclass(frozen=True)
class Observation:
    captured: float  # local monotonic seconds
    state: tuple  # six joints + grip per arm, left then right for a coordinated pair
    images: Mapping[str, bytes]  # approved view aliases only
    instruction: str  # installed controller program only
    first: bool


@dataclass(frozen=True)
class Prediction:
    rows: Sequence[Sequence[float]]
    micro_usd: Optional[int] = None  # only an actual charge from the provider


class Provider(Protocol):
    def predict(self, sample: Observation) -> Prediction: ...
    def close(self) -> None: ...


@dataclass(frozen=True)
class Model:
    provider: str
    model: str
    version: str
    sdk: str
    drivers: tuple
    # One explicitly qualified paired driver, with a single atomic guard.
    paired_drivers: tuple = ()
    seconds: float = 0.5  # the longest stretch of movement one prediction may cover
    paced: bool = False  # slow its setpoints to the allowed change, as `paced` below explains
    stays: bool = False  # connect before the first job and stay connected: a computer rented by the hour costs the same


class _Session:
    """Only the single inference worker touches the provider. No access to the driver."""

    def __init__(self, connect):
        self.connect = connect
        self.provider = None

    def prepare(self, ready):
        if not ready():
            return False
        if self.provider is None:
            self.provider = self.connect()
            # A cold connection can outlive the lease, the observation or permission.
            if not ready():
                self.close()
                return False
        return True

    def predict(self, sample):
        return self.provider.predict(sample)

    def close(self):
        if self.provider is not None:
            provider, self.provider = self.provider, None
            provider.close()


def authorized(folder, selection):
    try:
        return deployments.selected(folder) == selection
    except (OSError, Trouble, KeyError, TypeError):
        return False


def _ready(folder, selection, session, attempt, stamp, age, stopped):
    """Recheck the actual permit after waiting for the worker and durable meter."""
    if stopped.is_set() or not authorized(folder, selection):
        return False
    cmd = read_json(folder / production.COMMAND)
    return (
        isinstance(cmd, dict)
        and cmd.get("session") == session
        and cmd.get("key") == selection[0]
        and production.fresh(cmd.get("at"), production.LEASE)
        and number(cmd.get("until"))
        and cmd["until"] > time.time()
        and cmd.get("attempt") == attempt
        and 0 <= time.monotonic() - stamp <= age
        and not stopped.is_set()
    )


def bounded(rows, initial, limits, step, horizon):
    if hasattr(rows, "tolist"):
        rows = rows.tolist()
    if not isinstance(rows, (list, tuple)) or not horizon <= len(rows) <= 256:
        raise ValueError("Wrong prediction length.")
    width = len(limits)
    if width not in (7, 14) or not vector(initial, width) or not vector(step, width):
        raise ValueError("Wrong number of measured channels.")
    output = []
    previous = initial
    for row in rows[:horizon]:
        if not vector(row, width) or any(
            not lo <= x <= hi or abs(x - last) > delta
            for x, last, (lo, hi), delta in zip(row, previous, limits, step)
        ):
            raise ValueError("Predicted movement exceeds this installation's limits.")
        previous = tuple(row)
        output.append(previous)
    return tuple(output)


def paced(rows, sent, limits, step, horizon):
    """Setpoints no faster than `step` a sample, from where the arms were last sent.

    Policies learned from people close a gripper in one jump and count on the controller to slow it.
    The grippers (every seventh value) are therefore only slowed and kept in range. A joint outside its
    range, or one that asks for more than twice its step, is a prediction nobody should follow.
    """
    if hasattr(rows, "tolist"):
        rows = rows.tolist()
    if not isinstance(rows, (list, tuple)) or not horizon <= len(rows) <= 256:
        raise ValueError("Wrong prediction length.")
    output, asked, last = [], sent, sent
    for row in rows[:horizon]:
        if not vector(row, len(limits)) or any(
            k % 7 != 6 and (not lo <= x <= hi or abs(x - before) > 2 * delta)
            for k, (x, before, (lo, hi), delta) in enumerate(zip(row, asked, limits, step))
        ):
            raise ValueError("Predicted movement exceeds this installation's limits.")
        asked = tuple(row)
        last = tuple(
            min(max(x, lo, was - delta), hi, was + delta)
            for x, was, (lo, hi), delta in zip(row, last, limits, step)
        )
        output.append(last)
    return tuple(output)


class PolicyRun:
    """One preinstalled, explicitly allowed model connected to the existing guarded executor."""

    def __init__(
        self,
        runner,
        *,
        model: Model,
        connect,
        guard,
        consent,
        prompts,
        views,
        limits,
        step,
        hz,
        horizon,
        max_age,
        calls,
        revision,
        estimate_micro_usd=None,
        describe_only=False,
        receiver=None,
        safeguards=None,
        **recipe,
    ):
        arms = runner.profile.get("armCount", 1)
        if type(arms) is not int or arms not in (1, 2):
            raise ValueError("Check the commissioned arm count.")
        width = 7 * arms
        if (
            (not describe_only and consent is not True)
            or not label(model.provider)
            or not label(model.sdk)
            or recipe.get("read_setup") is None
            or not all(
                isinstance(name, str)
                and "://" not in name
                and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,159}", name)
                for name in (model.model, model.version)
            )
            or (
                estimate_micro_usd is not None
                and (type(estimate_micro_usd) is not int or not 0 <= estimate_micro_usd <= 10**12)
            )
            or not label(revision)
            or (arms == 2 and runner.profile["driver"] not in model.paired_drivers)
            or (receiver is not None and not label(receiver))
            or (safeguards is not None and not re.fullmatch("[a-f0-9]{64}", str(safeguards)))
            or runner.profile["driver"] not in model.drivers
            or set(prompts) != set(recipe["classes"]) - {"idle"}
            or not all(isinstance(p, str) and p.strip() and len(p) <= 512 for p in prompts.values())
            or not views
            or not set(views.values()) <= set(read_json(runner.folder / "station.json")["equipment"]["views"])
            or len(set(views.values())) != len(views)
            or not all(re.fullmatch(r"[a-zA-Z0-9_]{1,64}", name) for name in views)
            or not vector(step, width)
            or len(limits) != width
            or not all(vector(v, 2) and v[0] < v[1] and 0 < d <= v[1] - v[0] for v, d in zip(limits, step))
            or type(hz) is not int
            or not 1 <= hz <= 100
            or type(horizon) is not int
            or not 1 <= horizon <= hz * model.seconds
            or not number(max_age)
            or not 0.01 <= max_age <= 0.8
            or type(calls) is not int
            or calls <= 0
        ):
            raise ValueError("Review consent, hardware, approved policy and measured limits.")
        self.views, self.prompts = dict(views), dict(prompts)
        self.limits, self.step = tuple(map(tuple, limits)), tuple(step)
        self.hz, self.horizon, self.age, self.remaining = hz, horizon, max_age, calls
        self.guard, self.pending, self.active = guard, None, None
        self.closed = False
        self.last_stamp, self.sequence = 0, 0
        self.folder = runner.folder
        self.provider, self.estimate = model.provider, estimate_micro_usd
        self.paced, self.stays = model.paced, model.stays
        description = dict(
            provider=model.provider,
            model=model.model,
            version=model.version,
            sdk=model.sdk,
            controller=revision,
            views=dict(views),
            hz=hz,
            horizon=horizon,
            input="jpeg-joints6-grip-instruction.v1" if arms == 1 else "jpeg-left-right-joints6-grip-instruction.v1",
            output="joints6-grip.v1" if arms == 1 else "left-right-joints6-grip.v1",
            callLimit=calls,
            maxAgeSeconds=max_age,
            bounds=self.limits,
            maxStep=self.step,
        )
        # Only what differs is added, so an approval of a single arm keeps its fingerprint.
        if arms == 2:
            description["arms"] = 2
        if model.paced:
            description["paced"] = True
        if receiver is not None:
            description["receiver"] = receiver
        if safeguards is not None:
            description["safeguards"] = safeguards
        signature = digest("policy-1", description, prompts, limits, step, max_age, calls)
        self.engine = production.Executor(
            runner,
            revision="Policy-" + signature,
            protected=guard.protected,
            start=self._start,
            renew=guard.renew,
            stop=guard.stop,
            blame=lambda: getattr(guard, "cause", None) or getattr(guard, "doubt", None),
            **recipe,
        )
        self.engine.profile["intelligence"] = description
        facts = read_json(self.folder / "station.json", require_read=True)
        self.engine.profile["installation"] = deployments.binding(facts, self.folder)
        self.engine.key = production.fingerprint(self.engine.profile)
        if describe_only:
            self.closed = True
            return
        self.selection = deployments.selected(self.folder)
        self.stopped, self.job = Event(), ledger.scope(facts)
        if self.selection[0] != self.engine.key:
            raise ValueError("This model and measured setup do not match the approved selection.")
        if not authorized(self.folder, self.selection):
            raise ValueError("Check this installation's model permissions.")
        self.client = _Session(connect)
        if self.stays:
            self.client.provider = connect()
        self.disconnecting = None
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rented-policy")

    def _start(self, label, attempt, lease):
        if self.pending or self.disconnecting or self.remaining <= 0 or label not in self.prompts:
            return False
        self.prompt = self.prompts[label]
        self.active, self.sequence = attempt, 0
        return self.guard.start(label, attempt, lease)

    def close(self, why=None):
        if self.closed:
            return
        self.closed = True
        self.stopped.set()
        try:
            self.engine.close(why)
        finally:
            if self.pending:
                self.pending.cancel()
            self.worker.submit(self.client.close)
            self.worker.shutdown(wait=False)

    def tick(self):
        if self.closed:
            if self.engine.held:
                self.engine.tick()  # it only goes on telling why it holds
            return
        try:
            if not authorized(self.folder, self.selection):
                return self.close("permit")
            if self.disconnecting and self.disconnecting.done():
                self.disconnecting.result()
                self.disconnecting = None
            self.engine.tick()
            if self.engine.held:
                return self.close(self.engine.why)
            attempt = self.engine.active
            if not attempt:
                if self.pending:
                    return self.close("unconfirmed")
                if self.active is not None:
                    # The controller completed the attempt. Keep the local guard and
                    # remaining call budget, but release any billable remote session.
                    self.active = None
                    if not self.stays:
                        self.disconnecting = self.worker.submit(self.client.close)
                return
            if attempt != self.active:
                return self.close("error")
            if self.pending:
                if not 0 <= time.monotonic() - self.stamp <= self.age:
                    return self.close("ai-late")
                # Only the independent site reader can say the target is still the same.
                # Do not compare the moving robot itself against a frozen image.
                measured = self.engine.field.sample
                if measured.get("scene") != self.scene:
                    return self.close("stale")
                if (not self.pending.done() or measured["robotAt"] <= self.observed_at or
                        any(frame["at"] <= self.observed_at for frame in measured["frames"].values())):
                    return  # wait within the original inference deadline for fresh exposures
                result = self.pending.result()
                self.pending = None
                if self.paced:
                    sent = self.guard.commanded(attempt)
                    if not vector(sent, len(self.limits)):
                        return self.close("arm-silent")
                    rows = paced(result.rows, tuple(sent), self.limits, self.step, self.horizon)
                else:
                    rows = bounded(result.rows, self.position, self.limits, self.step, self.horizon)
                if (
                    not authorized(self.folder, self.selection)
                    or self.guard.protected() is not True
                    or not 0 <= time.monotonic() - self.stamp <= self.age
                    or self.guard.submit(attempt, self.sequence, self.stamp, self.hz, rows) is not True
                ):
                    return self.close("refused-move")
                self.sequence += 1
                return
            needed = self.guard.needs_chunk(attempt)
            if needed is False:
                return
            if needed is not True:
                return self.close("error")
            if self.remaining <= 0:
                return self.close("too-long")
            stamp, position, images = self.guard.observe(attempt)
            if (
                not number(stamp)
                or stamp <= self.last_stamp
                or not 0 <= time.monotonic() - stamp <= self.age
                or not vector(position, len(self.limits))
                or any(not lo <= x <= hi for x, (lo, hi) in zip(position, self.limits))
                or set(images) != set(self.views.values())
                or not all(
                    isinstance(img, bytes)
                    and 4 < len(img) <= 4000000
                    and img.startswith(b"\xff\xd8")
                    and img.endswith(b"\xff\xd9")
                    for img in images.values()
                )
                or self.guard.protected() is not True
            ):
                return self.close("stale")
            measured = self.engine.field.sample
            self.scene = measured.get("scene")
            if not isinstance(self.scene,str) or not self.scene.strip():
                return self.close("stale")
            self.observed_at = time.time()
            self.stamp, self.last_stamp, self.position = stamp, stamp, tuple(position)
            sample = Observation(
                stamp,
                self.position,
                MappingProxyType({name: images[role] for name, role in self.views.items()}),
                self.prompt,
                self.sequence == 0,
            )
            self.remaining -= 1
            self.pending = self.worker.submit(
                ledger.usage,
                self.folder,
                equipment.signal(self.engine.runner, self.engine.profile["asset"], attempt),
                self.engine.key,
                self.provider,
                self.estimate,
                partial(self.client.predict, sample),
                job=self.job,
                ready=partial(
                    self.client.prepare,
                    partial(
                        _ready,
                        self.folder,
                        self.selection,
                        self.engine.session,
                        attempt,
                        self.stamp,
                        self.age,
                        self.stopped,
                    ),
                ),
                model=self.engine.profile["intelligence"]["model"],
                version=self.engine.profile["intelligence"]["version"],
                hardware=self.engine.profile["hardware"],
                controller=self.engine.profile["intelligence"]["controller"],
            )
        except Exception:
            self.close("error")
            raise
