"""Optional meter for a robot's own software. No SDK, network, payloads or control commands."""
from contextlib import contextmanager
from time import perf_counter_ns


class Usage:
    """One per production attempt. Wrap the existing calls, then save report() in run.json."""

    def __init__(self):
        self.models = set()
        self.calls = self.cloud = self.errors = self.elapsed = 0

    @contextmanager
    def request(self, provider, model, *, cloud):
        """Time a complete decision, including transport. Never swallow a provider failure."""
        self.models.add((provider, model))
        self.calls += 1
        self.cloud += int(cloud)
        start = perf_counter_ns()
        try:
            yield
        except BaseException:
            self.errors += 1
            raise
        finally:
            self.elapsed += perf_counter_ns() - start

    def report(self, *, cost_usd=None, human_s=None, offline_s=None):
        """Pass the attempt's actual AI charges and observed durations, or leave unknown."""
        if not self.models:
            provider, model = "No calls", ""
        elif len(self.models) == 1:
            provider, model = next(iter(self.models))
        else:
            provider, model = "Mixed", ""
        return dict(provider=provider, model=model, calls=self.calls, cloud_calls=self.cloud,
                    errors=self.errors, elapsed_ms=round(self.elapsed / 1_000_000),
                    cost_usd=cost_usd, human_s=human_s, offline_s=offline_s)
