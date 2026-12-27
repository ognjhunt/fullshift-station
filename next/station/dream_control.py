"""Optional rented policy for a commissioned single-arm controller.

The controller provides observations and an independently guarded, expiring
motion buffer. Only the tick thread can submit a buffer. Inference workers
never have a reference to the driver. No job-page text goes to the provider.
"""

import base64
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .files import read_json
from .production import Executor
from .timing import digest
from .workcell import label, number, vector

SDK = "1.1.33"


def _open(key, checkpoint, hz, horizon, age):
    import dream

    if dream.__version__ != SDK:
        raise ValueError("Check the approved Dream client version.")
    client = dream.DreamClient(api_key=key)
    try:
        client.policy(
            dict(
                checkpoint=checkpoint,
                strict=True,
                _record=False,
                action_hz=hz,
                execution_horizon=horizon,
                timeout_ms=int(age * 1000),
            )
        )
        return client
    except Exception:
        client.close()
        raise


def _query(client, first, sample, prompt):
    stamp, state, images = sample
    if first:
        client.reset_episode()
    client.set_observation(
        {"video." + name: base64.b64encode(img).decode("ascii") for name, img in images.items()},
        {"state.right_arm": list(state[:6]), "state.right_gripper": [state[6]], "prompt": prompt},
        timestamp=stamp,
    )
    return client.get_action()


def _rows(result, initial, limits, step, horizon):
    if not isinstance(result, dict) or result.get("q_l_chunk") is not None:
        raise ValueError("Wrong policy output.")
    extra = result.get("per_key") or {}
    if not isinstance(extra, dict) or set(extra) - {"action.right_arm", "action.right_gripper"}:
        raise ValueError("Unexpected actuator.")
    rows = result.get("q_r_chunk")
    if hasattr(rows, "tolist"):
        rows = rows.tolist()
    if not isinstance(rows, (list, tuple)) or not horizon <= len(rows) <= 256:
        raise ValueError("Wrong prediction length.")
    output = []
    previous = initial
    for row in rows[:horizon]:
        if not vector(row, 7) or any(
            not lo <= x <= hi or abs(x - last) > delta
            for x, last, (lo, hi), delta in zip(row, previous, limits, step)
        ):
            raise ValueError("Predicted movement exceeds this installation's limits.")
        previous = tuple(row)
        output.append(previous)
    return tuple(output)


class DreamRun:
    """Drive a single commissioned six-joint arm through a guarded controller.

    open only on the approved controller with a scoped provider credential.
    Call tick after each Runner.tick. The guard must enforce all limits and
    hold independently on starvation. Never wait on the network in its loop.
    """

    def __init__(
        self,
        runner,
        *,
        guard,
        key,
        consent,
        checkpoint,
        prompts,
        views,
        limits,
        step,
        hz,
        horizon,
        max_age,
        calls,
        revision,
        **recipe,
    ):
        if (
            consent is not True
            or not isinstance(key, str)
            or not key.strip()
            or not isinstance(checkpoint, str)
            or not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9_.:/-]{0,159}", checkpoint)
            or not label(revision)
            or runner.profile.get("armCount", 1) != 1
            or runner.profile["driver"] not in ("ur5e", "ur10e", "xarm6", "i2rt")
            or set(prompts) != set(recipe["classes"]) - {"idle"}
            or not all(isinstance(p, str) and p.strip() and len(p) <= 512 for p in prompts.values())
            or not views
            or not set(views.values())
            <= set(read_json(runner.folder / "station.json")["equipment"]["views"])
            or len(set(views.values())) != len(views)
            or not all(re.fullmatch(r"[a-zA-Z0-9_]{1,64}", name) for name in views)
            or not vector(step, 7)
            or len(limits) != 7
            or not all(
                vector(v, 2) and v[0] < v[1] and 0 < d <= v[1] - v[0] for v, d in zip(limits, step)
            )
            or type(hz) is not int
            or not 1 <= hz <= 100
            or type(horizon) is not int
            or not 1 <= horizon <= hz * 0.5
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
        signature = digest(
            "dream",
            SDK,
            revision,
            checkpoint,
            prompts,
            views,
            limits,
            step,
            hz,
            horizon,
            max_age,
            calls,
        )
        self.engine = Executor(
            runner,
            revision="Dream-" + signature,
            protected=guard.protected,
            start=self._start,
            renew=guard.renew,
            stop=guard.stop,
            **recipe,
        )
        self.client = _open(key, checkpoint, hz, horizon, max_age)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rented-policy")

    def _start(self, label, attempt, lease):
        if self.pending or self.remaining <= 0 or label not in self.prompts:
            return False
        self.prompt = self.prompts[label]
        self.active, self.sequence = attempt, 0
        return self.guard.start(label, attempt, lease)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.engine.close()
        finally:
            if self.pending:
                self.pending.cancel()
            self.worker.submit(self.client.close)
            self.worker.shutdown(wait=False)

    def tick(self):
        if self.closed:
            return
        try:
            self.engine.tick()
            if self.engine.held:
                return self.close()
            attempt = self.engine.active
            if not attempt:
                if self.pending:
                    return self.close()
                return
            if attempt != self.active:
                return self.close()
            if self.pending:
                if not 0 <= time.monotonic() - self.stamp <= self.age:
                    return self.close()
                if not self.pending.done():
                    return
                result = self.pending.result()
                self.pending = None
                rows = _rows(result, self.position, self.limits, self.step, self.horizon)
                if (
                    self.guard.protected() is not True
                    or not 0 <= time.monotonic() - self.stamp <= self.age
                    or self.guard.submit(attempt, self.sequence, self.stamp, self.hz, rows)
                    is not True
                ):
                    return self.close()
                self.sequence += 1
                return
            needed = self.guard.needs_chunk(attempt)
            if needed is False:
                return
            if needed is not True or self.remaining <= 0:
                return self.close()
            stamp, position, images = self.guard.observe(attempt)
            if (
                not number(stamp)
                or stamp <= self.last_stamp
                or not 0 <= time.monotonic() - stamp <= self.age
                or not vector(position, 7)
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
                return self.close()
            self.stamp, self.last_stamp, self.position = stamp, stamp, tuple(position)
            sample = stamp, self.position, {name: images[role] for name, role in self.views.items()}
            self.remaining -= 1
            self.pending = self.worker.submit(
                _query, self.client, self.sequence == 0, sample, self.prompt
            )
        except Exception:
            self.close()
            raise
