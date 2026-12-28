"""macOS private pages in a test process tree. No memory contents, file names or addresses are recorded."""
import ctypes
import errno
import os
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import psutil

from run import stats


# Darwin <sys/proc_info.h> struct proc_regioninfo. No mach task port required.
class Region(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64 if name in ("offset", "address", "size") else ctypes.c_uint32)
                for name in ("protection maximum inheritance flags offset behavior wired tag resident shared_now_private "
                             "swapped dirty refs shadow_depth mode private shared obj_id depth address size").split()]


info = ctypes.CDLL(None, use_errno=True).proc_pidinfo
info.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int)
info.restype = ctypes.c_int
PAGE = os.sysconf("SC_PAGE_SIZE")
PROC_PIDREGIONINFO = 7
SM_COW, SM_PRIVATE, SM_PRIVATE_ALIASED, SM_LARGE_PAGE = 1, 2, 6, 8
SUBMAP = 1


def memory(process):
    if ctypes.sizeof(Region) != 96 or not process.is_running():
        raise ValueError("No live region sample")
    cursor, r = 0, Region()
    private = swap = 0
    for count in range(100000):
        n = info(process.pid, PROC_PIDREGIONINFO, cursor, ctypes.byref(r), ctypes.sizeof(r))
        if n != ctypes.sizeof(r):
            if count and ctypes.get_errno() == errno.EINVAL and process.is_running():
                return dict(private_resident=private*PAGE, private_plus_swap=(private+swap)*PAGE)
            raise OSError(ctypes.get_errno(), "No complete region sample")
        if r.address+r.size <= cursor:
            raise ValueError("Region enumeration did not advance")
        cursor = r.address+r.size
        if r.flags & SUBMAP:
            continue
        if r.mode in (SM_PRIVATE, SM_PRIVATE_ALIASED, SM_LARGE_PAGE):
            private += r.resident
        elif r.mode == SM_COW:
            private += r.resident if r.refs == 1 else r.private
        else:
            continue
        # A separate conservative proxy, including swapped pages of copy-on-write mappings.
        swap += r.swapped
    raise ValueError("Too many regions for the bounded sampler")


def tree(roots, stamp):
    start = time.monotonic()
    totals = Counter()
    sample = dict(at_s=stamp)
    for group in ("station", "browser"):
        if group not in roots:
            continue
        root, result = roots[group], Counter()
        try:
            processes = root.children(recursive=True)
            if group != "browser":
                processes.append(root)
            for process in processes:
                try:
                    if process.status() != psutil.STATUS_ZOMBIE:
                        result.update(memory(process))
                except psutil.NoSuchProcess:
                    continue
                except (OSError, ValueError):
                    if process.is_running() and process.status() != psutil.STATUS_ZOMBIE:
                        raise
            if not result:
                raise ValueError("Empty process tree")
            sample[group] = dict(result)
            totals.update(result)
        except (OSError, ValueError, psutil.Error) as exc:
            sample["error"] = f"{group} {type(exc).__name__}"
    if "error" not in sample:
        sample["app"] = dict(totals)
    sample["duration_s"] = time.monotonic()-start
    return sample


class Sampler:
    """At most one pending reading. Never stall the observer or synthetic program for a diagnostic."""
    def __init__(self, roots):
        self.roots = roots
        self.worker = ThreadPoolExecutor(max_workers=1)
        self.next = 0
        self.readings = []

    def sample(self, elapsed):
        if elapsed >= self.next and (not self.readings or self.readings[-1].done()):
            self.next = elapsed+59
            self.readings.append(self.worker.submit(tree, self.roots, elapsed))

    def finish(self, elapsed):
        self.worker.shutdown()
        samples = [f.result() for f in self.readings]
        report = dict(samples=samples, errors=sum("error" in s for s in samples))
        for key in ("private_resident", "private_plus_swap"):
            data = [(s["at_s"], s["app"][key]) for s in samples if "app" in s]
            summary = report[key] = stats([v for _, v in data])
            if elapsed >= 3900:
                windows = [[v for t, v in data if start <= t < start+1800] for start in (300, elapsed-1800)]
                summary["windows"] = [stats(values) for values in windows]
                if all(windows):
                    summary["steady_delta"] = statistics.median(windows[1])-statistics.median(windows[0])
        return report
