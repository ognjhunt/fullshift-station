"""A disposable index for one open station. Only run.json files are authoritative.

Station writers name a changed run. A .changed notice from another writer
invalidates the file signatures. Directory metadata detects added and removed
folders. A rolling check catches writes inside old folders without a notice.
"""
import errno
import hashlib
import os
import threading
import time
from bisect import bisect_left, bisect_right, insort
from collections import Counter, defaultdict
from typing import NamedTuple

from .files import Revision, load_for_page, metadata, read_bytes, snapshot

BYTE_CHECKS = os.name == "nt"


class _Settled(NamedTuple):
    original: tuple
    revision: Revision


def stamp(path, fd=None):
    if fd is not None:
        return metadata(os.fstat(fd))
    try:
        return metadata(os.stat(path))
    except (FileNotFoundError, NotADirectoryError):
        return None


def read_record(path):
    """Read the file and its signature through the same handle, including on a cold rebuild."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except (FileNotFoundError, NotADirectoryError):
        if stamp(path) is not None:
            raise
        return None, None
    try:
        return snapshot(fd, stamp(path, fd))
    finally:
        os.close(fd)


def same_bytes(path, previous):
    """A Windows creation time never ages into proof that a file is unchanged."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except (FileNotFoundError, NotADirectoryError):
        return False  # Check the path again while holding the index lock.
    try:
        return hashlib.sha256(read_bytes(fd, previous.stamp[4])).digest() == previous.digest
    finally:
        os.close(fd)


class Index:
    def __init__(self, home):
        self.top = home / "runs"
        self.notice = self.top / ".changed"
        self.guard = threading.Lock()
        self.names = {}
        self.order = []
        self.directory = self.changed = self.zone = None
        self.dirty, self.must_read = set(), set()
        self.version = self.cursor = self.sweeps = 0
        self.rebuild = True
        self._clear()

    def _clear(self):
        self.entries = {}
        self.days = defaultdict(Counter)
        self.examples = defaultdict(list)
        self.work, self.pending, self.running, self.awaiting = [], [], [], []
        self.expiries, self.pending_expiries = [], []
        self.damaged = set()
        self.numbers = defaultdict(list)

    def notify(self, name):
        # Called after the atomic write, under the existing station lock.
        # Even if touching the notice fails we must not keep the old entry.
        with self.guard:
            if name is not None:
                self.must_read.add(name)
            if name is None or stamp(self.notice) != self.changed:
                self.rebuild = True
            self.notice.touch()
            self.changed = stamp(self.notice)

    def _folders(self, directory):
        if directory is None:
            return {}
        try:
            with os.scandir(self.top) as stream:
                # Reuse the path string, never the membership or the file stamp.
                known = self.names.get
                return {entry.name: known(entry.name) or os.path.join(entry.path, "run.json")
                        for entry in stream if entry.is_dir()}
        except OSError:
            # An inaccessible folder is not an empty inventory. Retry before
            # reporting counts, assigning a job number or updating an answer.
            self.rebuild = True
            raise

    def _change(self, row, delta):
        """Maintain only the affected totals and sorted lists. Time and name together are unique."""
        def update(group, item):
            if delta > 0:
                if group and item < group[-1]:
                    insort(group, item)
                else:
                    group.append(item)
            else:
                group.pop(bisect_left(group, item))

        _, _, one, day, verdict = row
        expiry = one.get("v2_until")
        expires = type(expiry) is int and not one.get("v2_expired")
        if expires:
            update(self.expiries, expiry)
        if one["state"] == "running":
            update(self.running, row)
        if one["kind"] != "work":
            update(self.examples[one["kind"]], row)
        elif one["state"] == "finished":
            update(self.work, row)
            counts = self.days[day]
            counts[verdict] += delta
            if not counts[verdict]:
                del counts[verdict]
            if not counts:
                del self.days[day]
            sent = one.get("sent") or {}
            if isinstance(sent.get("to"), str):
                update(self.numbers[sent["to"]], sent["number"])
                if not self.numbers[sent["to"]]:
                    del self.numbers[sent["to"]]
            if one.get("answer") == "waiting" and sent:
                update(self.awaiting, row)
            if not (one.get("kept") or one.get("refused") or one.get("v2_expired")):
                update(self.pending, row)
                if expires:
                    update(self.pending_expiries, expiry)

    def pending_count(self):
        return len(self.pending) - bisect_right(self.pending_expiries, time.time())

    def mark(self, day):
        return self.version, day, bisect_right(self.expiries, time.time())

    def _read(self, name, valid, answer, rebuild, verify):
        path = self.names.get(name)
        known = self.entries.get(name)
        if path and known and known[1] is not None and name not in self.must_read and not rebuild:
            # Do not turn an unchanged page poll into a full scan. Recheck ambiguous
            # files on the rolling sweep, before a reservation and on every setup use.
            if (not verify and known[1][2]["kind"] == "work") or known[0].settled:
                if known[0].stamp == stamp(path):
                    return
        signature, data = read_record(path) if path else (None, None)
        if not known and signature is None:
            return
        row = None
        if signature is not None:
            # Preserve the distinction between JSON numbers and booleans, and
            # between ints and floats (only an int can be an expiry). Checking
            # the bytes also avoids revalidating every file on coarse volumes.
            if known and known[0].stamp == signature.stamp and known[0].digest == signature.digest:
                self.entries[name] = signature, known[1]
                return
            try:
                value = load_for_page(data)
            except (ValueError, RecursionError, OverflowError):
                value = None
            dates = valid(value, name)
            if dates:
                end, day = dates
                row = (end, name, value, day, answer(value))
        # Running photos have no page representation. Their actual record and
        # expiry are still tracked, and finish, damage or removal always wakes.
        if not (known and known[1] and row and known[1][2]["state"] == row[2]["state"] == "running"):
            self.version += 1
        if known:
            del self.entries[name]
            if known[1] is None:
                self.damaged.discard(name)
            else:
                self._change(known[1], -1)
        if signature is not None:
            self.entries[name] = signature, row
            if row is None:
                self.damaged.add(name)
            else:
                self._change(row, 1)

    def _slice(self):
        start, n = self.cursor % len(self.order), (len(self.order)+9)//10
        names = self.order[start:start+n]
        return names + self.order[:n-len(names)], start+n

    def _verified(self, check):
        """Check old files without blocking page reads or notifications on disk I/O.

        Keep references to immutable entries. A concurrent writer invalidates
        its entry by name, and a concurrent refresh replaces the tuple. The
        caller always checks membership under the lock before using this work.
        """
        with self.guard:
            if self.rebuild or not self.order:
                return {}
            paths, folder = self.names, self.directory
            if check == "all":
                entries = self.entries.copy()
            else:
                entries = {name: self.entries[name] for name in self._slice()[0] if name in self.entries}
        # Opening a directory for just a few lookups costs more than it saves.
        if len(entries) >= 128 and folder and folder[1] and os.stat in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"):
            try:
                fd = os.open(self.top, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    if metadata(os.fstat(fd)) != folder:
                        return {}
                    unchanged = self._unchanged(entries, paths, fd)
                    return unchanged if stamp(self.top) == folder else {}
                finally:
                    os.close(fd)
            except OSError as error:
                if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EMFILE, errno.ENFILE):
                    raise
                # A folder can move, or the extra handle may leave none for an unsettled file.
        return self._unchanged(entries, paths)

    def _unchanged(self, entries, paths, directory=None):
        unchanged = {}
        for name, entry in entries.items():
            signature, row = entry
            path = paths.get(name)
            if row is None or not path:
                continue
            try:
                if BYTE_CHECKS and not signature.settled:
                    # The correction can have exactly the same dates and size.
                    # Always check all bytes. Keep the old stamp with that row.
                    if same_bytes(path, signature):
                        unchanged[name] = entry
                    continue
                if not signature.settled:
                    # A file can age out of the ambiguous time window. Only
                    # reuse the row after checking both the stamp and the bytes.
                    current = read_record(path)[0]
                    if current and current.stamp == signature.stamp and current.digest == signature.digest:
                        unchanged[name] = _Settled(entry, current) if current.settled else entry
                    continue
                if directory is None:
                    same = signature.stamp == stamp(path)
                else:
                    try:
                        same = signature.stamp == metadata(os.stat(name + "/run.json", dir_fd=directory))
                    except (FileNotFoundError, NotADirectoryError):
                        continue  # Recheck the absolute path under the lock.
                if same:
                    unchanged[name] = entry
            except OSError:
                # Even an old file outside the visible page must be opened
                # again before we can say the history is available.
                with self.guard:
                    self.must_read.add(name)
                raise
        return unchanged

    def read(self, valid, answer, select, check=None):
        """Selectors copy the requested range under the lock. Replaced records remain safe to read."""
        verify = check in ("sweep", "all")
        verified = self._verified(check) if verify else None
        with self.guard:
            directory, changed = stamp(self.top), stamp(self.notice)
            zone = (time.tzname, time.timezone, os.environ.get("TZ"))
            if self.zone != zone:
                self._clear()
                self.zone, self.rebuild = zone, True
                self.version += 1
            rebuild = self.rebuild or self.changed != changed
            if rebuild or directory != self.directory:
                verified = None
            if check == "sweep":
                self.sweeps += 1
            # Also reconcile membership once per background cycle. Imports may not
            # touch .changed and some volumes report only coarse directory times.
            inventory = check == "all" or (check == "sweep" and self.sweeps % 10 == 0)
            # A new local folder and its neighbour can share a directory timestamp.
            # Discover the name from the directory even on coarse file systems.
            if rebuild or inventory or directory != self.directory or any(name not in self.names for name in self.must_read):
                # An interrupted forced refresh must also retry files whose
                # metadata could not distinguish two different contents.
                self.rebuild = rebuild
                names = self._folders(directory)
                if rebuild or directory is None or not self.directory or directory[:2] != self.directory[:2]:
                    self.dirty.update(names)
                else:
                    self.dirty.update(names.keys() - self.names.keys())
                self.dirty.update(self.names.keys() - names.keys())
                self.directory, self.changed, self.names = directory, changed, names
                self.order = list(names)
            if check == "sweep" and self.order:
                # Cover every known file in ten turns, independently of the number of windows.
                portion, self.cursor = self._slice()
                self.dirty.update(portion)
            elif check == "all":
                self.dirty.update(self.names)
            elif callable(check):
                self.dirty.update(row[1] for row in check(self))
            self.dirty.update(self.must_read)
            # Run names begin with the timestamp. Sequential reads let a
            # cold index append almost every row instead of shifting lists.
            for name in sorted(self.dirty) if rebuild else self.dirty:
                if verified and name in verified and name not in self.must_read:
                    match, known = verified[name], self.entries.get(name)
                    if match is known:
                        continue
                    if isinstance(match, _Settled) and match.original is known:
                        self.entries[name] = match.revision, known[1]
                        continue
                try:
                    self._read(name, valid, answer, rebuild, verify)
                except OSError:
                    self.must_read.add(name)
                    raise
            self.rebuild = False
            self.dirty.clear()
            self.must_read.clear()
            return select(self)
