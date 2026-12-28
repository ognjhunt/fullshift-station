"""Sample only test processes. Never treat shared RSS as private bytes or missing counts as zeros."""
import ctypes
import statistics
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil

from run import MIB, stats


if sys.platform == "darwin":
    lib = ctypes.CDLL(None)
    _scale = (ctypes.c_uint32 * 2)()
    lib.mach_timebase_info(ctypes.byref(_scale))
    tick = _scale[0] / _scale[1] / 1e9   # mach absolute time units → seconds


def darwin(pid):
    # Darwin <sys/resource.h>, rusage_info_v4. Energy counters are platform units, not joules.
    raw = (ctypes.c_uint64 * 37)()
    if lib.proc_pid_rusage(pid, 4, ctypes.byref(raw)) == 0:
        return dict(cpu_s=(raw[2]+raw[3])*tick, rss=raw[8], phys_footprint=raw[9], package_idle_wakeups=raw[4], interrupt_wakeups=raw[5], disk_read=raw[18],
                    disk_written=raw[19], logical_writes=raw[29], instructions=raw[31], cycles=raw[32],
                    billed_energy_units=raw[33])
    return {}


def read(process):
    with process.oneshot():
        # macOS can deny task_info for a signed helper while still supplying its CPU and I/O
        # through proc_pid_rusage. Missing thread or descriptor counts must not discard those.
        row = darwin(process.pid) if sys.platform == "darwin" else {}
        if not row:
            cpu = process.cpu_times()
            row.update(cpu_s=cpu.user+cpu.system, rss=process.memory_info().rss)
        try:
            row["threads"] = process.num_threads()
        except (psutil.AccessDenied, OSError):
            pass
        try:
            row["handles"] = process.num_handles() if sys.platform == "win32" else process.num_fds()
        except (psutil.Error, OSError):
            pass
        try:
            row["private"] = process.memory_full_info().uss
        except (psutil.Error, OSError, AttributeError):
            pass
        if sys.platform != "darwin" and hasattr(process, "io_counters"):
            try:
                io = process.io_counters()
                row.update(disk_read=io.read_bytes, disk_written=io.write_bytes)
            except (psutil.AccessDenied, OSError):
                pass
        return row


class MacWebKit:
    """The browser is our child. macOS starts its render, network and GPU services separately."""
    def __init__(self, pid, folder):
        self.driver = psutil.Process(pid)
        self.folder = folder.resolve()

    @staticmethod
    def service_pids():
        # Read short process names only. Asking psutil for every process's full
        # name also fetches command lines on some versions of macOS.
        name = ctypes.create_string_buffer(256)
        for pid in psutil.pids():
            if lib.proc_name(pid, name, len(name)) > 0 and name.value.startswith(b"com.apple.WebKit"):
                yield pid

    def children(self, recursive=True):
        direct = self.driver.children(recursive=recursive)
        kinds = set()
        extra = []
        # The executable has to be in this run's private engine directory.
        # Never attribute another browser or an unrelated WebKit view to Station.
        for pid in self.service_pids():
            try:
                proc = psutil.Process(pid)
                relative = Path(proc.exe()).relative_to(self.folder)
                if proc.status() == psutil.STATUS_ZOMBIE:
                    continue
            except (ValueError, psutil.Error, OSError):
                continue
            kinds.add(relative.parts[0])
            if proc not in direct:
                extra.append(proc)
        required = {"com.apple.WebKit." + name + ".xpc" for name in ("WebContent", "Networking", "GPU")}
        if not required.issubset(kinds):
            raise psutil.AccessDenied(self.driver.pid, msg="Incomplete WebKit service survey")
        return direct + extra


class Meter:
    def __init__(self, *, regions=False, **roots):
        self.roots = {k: pid if isinstance(pid, MacWebKit) else psutil.Process(pid) for k, pid in roots.items() if pid}
        self.rows = []
        self.last = {}
        self.errors = self.retried = 0
        self.missed = defaultdict(int)
        self.residency = None
        self.worker = self.pending = None
        if regions and sys.platform == 'darwin':
            from residency import Sampler
            self.residency = Sampler(self.roots)
        self.t0 = time.monotonic()
        self.sample()

    def request(self):
        """Keep at most one process survey in flight, away from the test controller's heartbeat."""
        if self.pending is not None:
            if not self.pending.done():
                return False
            self.pending.result()
        if self.worker is None:
            self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="station-benchmark-meter")
        self.pending = self.worker.submit(self.sample)
        return True

    def sample(self):
        moment = time.monotonic()
        groups, active = {}, set()
        for key, root in self.roots.items():
            values = defaultdict(list)
            try:
                processes = root.children(recursive=True)
                if key != "browser":  # exclude Playwright's driver from the browser group
                    processes.append(root)
            except psutil.Error as err:
                self.errors += 1
                self.missed[key+" tree "+type(err).__name__] += 1
                continue
            gone = 0
            for process in processes:
                active.add(process)
                try:
                    try:
                        row = read(process)
                    except (psutil.AccessDenied, OSError):
                        # A helper can still be starting or disappearing while enumerating the process tree.
                        self.retried += 1
                        time.sleep(.01)
                        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
                            gone += 1
                            continue
                        row = read(process)
                except psutil.NoSuchProcess:
                    gone += 1
                    continue
                except (psutil.Error, OSError) as err:
                    self.errors += 1
                    self.missed[key+" "+type(err).__name__] += 1
                    continue
                previous = self.last.get(process, {})
                for name, value in row.items():
                    if name in ("private", "phys_footprint", "rss", "handles", "threads"):
                        values[name].append(value)
                    else:
                        if not previous or name in previous:
                            values[name].append(max(0, value-previous.get(name, 0)) if self.rows else 0)
                self.last[process] = row
            groups[key] = {k: sum(entries) for k, entries in values.items() if len(entries) == len(processes)-gone}
            groups[key]["processes"] = len(processes)-gone
        for child in self.last.keys() - active:
            if not child.is_running():
                del self.last[child]
        self.rows.append(dict(at_s=round(moment-self.t0, 3),
                              survey_ms=round((time.monotonic()-moment)*1000, 3), **groups))
        if self.residency:
            self.residency.sample(moment-self.t0)

    def finish(self):
        if self.worker is not None:
            self.worker.shutdown()
            self.pending.result()
        self.sample()
        elapsed = self.rows[-1]["at_s"]
        result = dict(seconds=elapsed, errors=self.errors, retried=self.retried, missed=dict(self.missed), samples=self.rows, totals={})
        if self.residency:
            result['macos'] = self.residency.finish(elapsed)
        for group in [*self.roots, "app"]:
            keys = [group] if group != "app" else [k for k in ("station", "browser") if k in self.roots]
            series = [[row.get(k, {}) for k in keys] for row in self.rows]
            totals = result["totals"][group] = {}
            names = set.union(*(set(s) for row in series for s in row))
            for name in sorted(names):
                complete = [(stamp, sum(s[name] for s in row)) for stamp, row in zip(self.rows, series)
                            if all(name in s for s in row)]
                values = [v for _, v in complete]
                if not values:
                    continue
                if name in ("rss", "phys_footprint", "private", "handles", "threads", "processes"):
                    totals[name] = stats(values)
                    if elapsed >= 3900:
                        windows = [[v for row, v in complete if start <= row["at_s"] < start+1800]
                                   for start in (300, elapsed-1800)]
                        if all(windows):
                            totals[name]["steady_delta"] = statistics.median(windows[1])-statistics.median(windows[0])
                else:
                    if len(values) == len(series):
                        totals[name] = sum(values)
            if elapsed and "cpu_s" in totals:
                totals["cores"] = totals["cpu_s"] / elapsed
            if "private" in totals:
                totals["peak_private_mib"] = totals["private"]["worst"] / MIB
        return result
