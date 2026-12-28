"""The index is disposable. A station opened again must always tell the same story."""
import errno
import json
import os
import shutil
import time
from datetime import datetime, timedelta
from unittest import skipUnless
from unittest.mock import patch

from .bench import Bench, JPEG
from station import api, files, fullshift, run_index, runs, server


class History(Bench):
    def setUp(self):
        super().setUp()
        self.top = self.station.home / "runs"
        self.start = datetime.now().astimezone().replace(hour=6, minute=0, second=0, microsecond=0)
        self.names = []

    def add(self, count, **changes):
        for _ in range(count):
            when = self.start + timedelta(seconds=len(self.names))
            run = when.strftime("%Y%m%d-%H%M%S")
            data = dict(run=run, kind="work", state="finished", started=when.isoformat(),
                        ended=when.isoformat(), finished_at=when.isoformat(), setup={"to": "here"},
                        views={}, photos=[], job={"id": "fixture"}, because="one")
            data.update(changes)
            (self.top / run).mkdir(parents=True)
            self.path(run).write_text(json.dumps(data), encoding="utf-8")
            self.names.append(run)
        return self.names[-1]

    def path(self, name):
        return self.top / name / "run.json"

    def test_photo_checks_the_locked_folder_and_rechecks_it_at_commit(self):
        name = self.add(1, state="running", views={"above": 1})
        with patch.object(runs, "inside", wraps=files.inside) as paths:
            self.do("run.photo", run=name, camera="above", when="before", data=JPEG)
        self.assertEqual([c.args[1] for c in paths.call_args_list if c.args[0] == self.top], [name, name])
        self.assertEqual((self.path(name).parent / "before-above.jpg").read_bytes(), JPEG)

    def test_photo_must_not_overwrite_a_concurrent_correction(self):
        name = self.add(1, state="running", views={"above": 1})
        record = self.path(name)
        saved = record.stat()
        corrected = record.read_bytes().replace(b'"one"', b'"two"')

        def during_write(path, data):
            files.write_bytes(path, data)
            record.write_bytes(corrected)
            os.utime(record, ns=(saved.st_atime_ns, saved.st_mtime_ns))

        with patch.object(runs, "write_bytes", during_write), self.assertRaises(files.Trouble):
            self.do("run.photo", run=name, camera="above", when="before", data=JPEG)
        self.assertEqual(record.read_bytes(), corrected)

    def test_photos_and_drop_reject_another_runs_record(self):
        other = self.add(1)
        name = self.add(1, run=other, state="running", views={"above": 1})
        with self.assertRaises(files.Trouble):
            self.do("run.photo", run=name, camera="above", when="before", data=JPEG)
        with self.assertRaises(files.Trouble):
            self.do("run.drop", run=name)
        self.assertFalse(list(self.path(name).parent.glob("*.jpg")))
        self.assertTrue(self.path(other).is_file())

    def test_finish_checks_the_photos_present_when_it_gets_the_lock(self):
        shot = {"camera": "above", "when": "after", "file": "after-above.jpg", "at": files.now()}
        name = self.add(1, kind="practice", state="running", views={"above": 1}, photos=[shot])
        record = self.path(name)
        saved = files.read_json(record)
        saved["photos"] = []

        def take_lock(home):
            if files.read_json(record)["photos"]:
                files.write_json(record, saved)
            return files.lock(home)

        with patch.object(runs, "lock", take_lock), self.assertRaisesRegex(files.Trouble, "no photo"):
            self.do("run.finish", run=name)
        self.assertEqual(files.read_json(record), saved)

    def test_a_camera_named_side_2_does_not_replace_a_second_side_photo(self):
        name = self.add(1, state="running", views={"side": 1, "side-2": 1})
        originals = [JPEG + bytes([i]) for i in range(3)]
        for camera, data in zip(("side", "side", "side-2"), originals):
            self.do("run.photo", run=name, camera=camera, when="during", data=data)
        shots = runs.read(self.station, name)["photos"]
        self.assertEqual([s["camera"] for s in shots], ["side", "side", "side-2"])
        self.assertEqual([(self.path(name).parent / s["file"]).read_bytes() for s in shots], originals)

    def test_retry_does_not_overwrite_a_file_left_by_an_interrupted_save(self):
        name = self.add(1, state="running", views={"above": 1})
        path = self.path(name).parent
        first = path / "after-above.jpg"
        first.write_bytes(JPEG + b" previous")
        self.do("run.photo", run=name, camera="above", when="after", data=JPEG)
        shots = runs.read(self.station, name)["photos"]
        self.assertEqual(first.read_bytes(), JPEG + b" previous")
        self.assertEqual(len(shots), 1)
        self.assertEqual((path / shots[0]["file"]).read_bytes(), JPEG)

    def test_missing_earlier_photos_keep_their_names_and_new_photos_still_expire(self):
        from station import retention
        job = "FS-123456789ABC"
        with self.station.edit() as facts:
            facts.update(name=job, v2_retention=1)
        name = self.add(1, state="running", views={"side": 1, "side-2": 1}, v2_job=job)
        root = self.path(name).parent
        for i, role in enumerate(("side", "side", "side-2")):
            self.do("run.photo", run=name, camera=role, when="during", data=JPEG + role.encode())
            if i == 0:
                (root / "during-side.jpg").unlink()
        self.assertFalse((root / "during-side.jpg").exists())
        row = runs.edit(self.station, name, lambda data: data.update(v2_until=1))
        self.assertEqual(len({s["file"] for s in row["photos"]}), 3)
        self.assertEqual(len(list(root.glob("*.jpg"))), 2)
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=job):
            retention.expire(self.station)
        self.assertTrue(runs.read(self.station, name)["v2_expired"])
        self.assertFalse(list(root.glob("*.jpg")))

    def check_reopen(self):
        before, after = api.running.state(), server.App(self.station.home).state()
        for key in ("today", "recent", "fullshift", "step"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(len(fullshift.unsent(self.station)), before["fullshift"]["unsent"])

    def test_unchanged_polls_read_no_runs_and_one_edit_updates_only_one(self):
        latest = self.add(180)
        runs.news(self.station)
        app = api.running
        first = app.state()
        self.assertEqual(first["today"]["waiting"], 180)
        self.assertEqual(first["fullshift"]["unsent"], 180)
        with patch.object(run_index, "load_for_page", wraps=run_index.load_for_page) as read, \
                patch.object(run_index, "stamp", wraps=run_index.stamp) as stamp, \
                patch.object(self.station.runs, "_folders", side_effect=AssertionError("rescanned")):
            for _ in range(4):
                stamp.reset_mock()
                self.assertEqual(app.wait(first["n"], 0), first["n"])
                self.assertLessEqual(stamp.call_count, runs.SHOWN + 2)
            self.assertEqual(app.state()["recent"], first["recent"])
            self.assertEqual(read.call_count, 0)
            runs.edit(self.station, latest, lambda row: row.update(because="two", answer="finished", kept="yes"))
            self.assertNotEqual(app.wait(first["n"], 0), first["n"])
            after = app.state()
            self.assertEqual(read.call_count, 1)
            self.assertEqual(after["today"]["finished"], 1)
            self.assertEqual(after["recent"][0]["because"], "two")
            self.assertEqual(after["fullshift"]["unsent"], 179)
        self.check_reopen()

    def test_external_same_size_station_edit_wakes_the_window_even_with_preserved_time(self):
        path = self.station.path
        self.assertEqual(self.station.facts["name"], "Bench")
        info = path.stat()
        before = api.running.mark()
        data = path.read_bytes()
        path.write_bytes(data.replace(b'"Bench"', b'"Other"'))
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(self.station.facts["name"], "Other")
        self.assertNotEqual(api.running.mark(), before)
        self.assertEqual(api.running.state()["station"]["name"], "Other")
        with self.station.edit() as facts:
            facts["name"] = "Third"
        self.assertEqual(self.station.facts["name"], "Third")

    def test_windows_path_and_handle_can_disagree_on_ctime(self):
        from types import SimpleNamespace
        same = dict(st_dev=3, st_ino=17, st_size=30, st_mtime_ns=140)
        path = SimpleNamespace(**same, st_birthtime_ns=100, st_ctime_ns=100)
        opened = SimpleNamespace(**same, st_birthtime_ns=100, st_ctime_ns=150)
        legacy = SimpleNamespace(**same, st_ctime_ns=100)
        with patch.object(files.sys, "platform", "win32"):
            self.assertEqual(files.metadata(path), files.metadata(opened))
            self.assertEqual(files.metadata(path), files.metadata(legacy))
            opened.st_mtime_ns += 1
            self.assertNotEqual(files.metadata(path), files.metadata(opened))
        opened.st_mtime_ns -= 1
        with patch.object(files.sys, "platform", "darwin"):
            self.assertNotEqual(files.metadata(path), files.metadata(opened))

    def test_index_matches_the_same_file_on_disk_after_an_in_place_edit(self):
        name = self.add(1)
        path = self.path(name)
        path.write_bytes(path.read_bytes().replace(b'"one"', b'"two"'))
        revision, data = run_index.read_record(path)
        self.assertEqual(revision.stamp, run_index.stamp(path))
        self.assertEqual(files.load(data)["because"], "two")
        if os.name == "nt":
            self.assertFalse(revision.settled)

    def test_open_file_and_cache_entry_agree_after_a_concurrent_replacement(self):
        path = self.station.path
        before = files.metadata(path.stat())
        name = self.station.home / "replacement.json"
        name.write_bytes(path.read_bytes().replace(b'"Bench"', b'"Other"'))
        name.replace(path)
        revision, data = files.changed_bytes(path, stamp=before)
        with path.open("rb") as current:
            self.assertEqual(data, current.read())
            self.assertEqual(revision.stamp, files.metadata(os.fstat(current.fileno())))
        self.assertEqual(files.load(data)["name"], "Other")

    def test_a_temporary_read_failure_cannot_restore_older_settings_over_the_current_station(self):
        path = self.station.path
        with self.station.edit() as facts:
            facts["name"] = "Current"
        backup = path.with_suffix(".json.before")
        before = path.read_bytes(), backup.read_bytes()
        def unavailable(item, *args, **kwargs):
            if item == path:
                raise PermissionError("station temporarily inaccessible")
            return open(item, *args, **kwargs)
        with patch.object(files, "open", unavailable, create=True):
            with self.assertRaises(files.Trouble):
                with self.station.edit() as facts:
                    facts["notes"] = "would replace newer work"
        self.assertEqual((path.read_bytes(), backup.read_bytes()), before)
        self.assertEqual(self.station.facts["name"], "Current")

    def test_a_damaged_station_does_not_hide_a_revised_backup_or_a_repair(self):
        path = self.station.path
        backup = path.with_suffix(".json.before")
        original = path.read_bytes()
        backup.write_bytes(original)
        path.write_bytes(b"broken")
        self.assertEqual(self.station.facts["name"], "Bench")
        before = api.running.mark()
        backup.write_bytes(original.replace(b'"Bench"', b'"Other"'))
        self.assertNotEqual(api.running.mark(), before)
        self.assertEqual(self.station.facts["name"], "Other")
        path.write_bytes(original)
        self.assertEqual(self.station.facts["name"], "Bench")
        first = self.station.facts
        first["parts"]["private"] = {"name": "this copy only"}
        self.assertNotIn("private", self.station.facts["parts"])

    def test_a_named_write_is_visible_even_with_coarse_directory_timestamps(self):
        first = self.add(1)
        runs.news(self.station)
        self.assertEqual(self.look("today")["waiting"], 1)
        stamp = run_index.stamp
        directory = stamp(self.top)
        known = stamp(str(self.path(first)))
        def coarse(path, *opened):
            if path == self.top:
                return directory
            return known if str(path) == str(self.path(first)) else stamp(path, *opened)
        with patch.object(run_index, "stamp", side_effect=coarse):
            other = self.add(1)
            runs.news(self.station, other)
            self.assertEqual(self.look("today")["waiting"], 2)
            self.path(first).write_text("}")
            runs.news(self.station, first)
            self.assertEqual(self.look("today")["waiting"], 1)
            self.assertIn(first, self.station.runs.damaged)
        self.check_reopen()

    def test_asking_for_pending_answers_only_rechecks_those_files(self):
        latest = self.add(240, kept="yes", answer="finished")
        station = self.station
        runs.news(station)
        self.look("today")
        there = {"id": "test", "key": "offline"}
        def ask():
            station.memory.pop("ask_at", None)
            fullshift._ask_again(station, there)
        with patch.object(fullshift, "ask", return_value=(200, {"answer": "waiting", "because": "Review"})) as get:
            with patch.object(run_index, "stamp", wraps=run_index.stamp) as stamps:
                ask()
                self.assertLessEqual(stamps.call_count, 3)
                get.assert_not_called()
            runs.edit(station, latest, lambda one: one.update(
                answer="waiting", because="Review", sent={"number": 20, "setup": 1, "to": "test"}))
            with patch.object(run_index, "stamp", wraps=run_index.stamp) as stamps:
                ask()
                self.assertLessEqual(stamps.call_count, 4)
            get.assert_called_once_with("GET", "/jobs/20", "offline", batch=None)
            get.reset_mock()
            other = runs.read(station, latest)
            files.write_json(self.path(latest), {**other, "answer": "finished"})
            ask()
            get.assert_not_called()
            files.write_json(self.path(latest), other)
            for _ in range(10):
                runs.reconcile(station)
            ask()
            get.assert_called_once_with("GET", "/jobs/20", "offline", batch=None)
            self.path(latest).unlink()
            get.reset_mock()
            ask()
            get.assert_not_called()

    def test_same_size_in_place_edit_on_a_coarse_volume_reaches_counts_and_numbers(self):
        latest = self.add(2, sent={"to": "here", "number": 3, "setup": 1})
        path = self.path(latest)
        regular = run_index.stamp
        info = regular(path)
        def coarse(item, *opened):
            return (*info[:3], 0, info[-1]) if os.fspath(item) == str(path) else regular(item, *opened)

        with patch.object(run_index, "stamp", side_effect=coarse):
            before = api.running.mark()
            with patch.object(run_index, "load_for_page", wraps=run_index.load_for_page) as read:
                self.assertEqual(api.running.mark(), before)
                read.assert_not_called()  # idle polls do not parse on every request
            path.write_bytes(path.read_bytes().replace(b'"one"', b'"two"'))
            for _ in range(10):
                runs.reconcile(self.station)
            self.assertEqual(api.running.state()["recent"][0]["because"], "two")
            path.write_bytes(path.read_bytes().replace(b'"number": 3', b'"number": 9'))
            self.assertEqual(fullshift._number(self.station, {"id": "here"}), 10)
            unchanged = api.running.mark()
            with patch.object(run_index, "load_for_page", wraps=run_index.load_for_page) as decode:
                for _ in range(10):
                    runs.reconcile(self.station)
                self.assertEqual(fullshift._number(self.station, {"id": "here"}), 10)
                decode.assert_not_called()
            self.assertEqual(api.running.mark(), unchanged)

    @patch.object(time, "time_ns", lambda: 0)
    def test_byte_checks_cover_every_record_without_relying_on_the_file_dates(self):
        here = {"id": "here"}
        latest = self.add(8, sent={"to": "here", "number": 4, "setup": 1})
        with patch.object(run_index, "BYTE_CHECKS", True):
            self.assertEqual(fullshift._number(self.station, here), 5)
            with patch.object(os, "fstat", wraps=os.fstat) as stats, patch.object(os, "open", wraps=os.open) as opened:
                self.assertEqual(fullshift._number(self.station, here), 5)
                self.assertEqual(sum(str(c.args[0]).endswith("run.json") for c in opened.call_args_list), 8)
                stats.assert_not_called()
            path = self.path(latest)
            old = path.stat()
            path.write_bytes(path.read_bytes().replace(b'"number": 4', b'"number": 9'))
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
            self.assertEqual(path.stat().st_size, old.st_size)
            with patch.object(os, "read", side_effect=OSError("interrupted")), self.assertRaises(runs.HistoryUnavailable):
                fullshift._number(self.station, here)
            read = os.read
            with patch.object(os, "read", lambda handle, size: read(handle, min(11, size))):
                self.assertEqual(fullshift._number(self.station, here), 10)
            path.unlink()
            self.assertEqual(fullshift._number(self.station, here), 5)
            self.check_reopen()

    @patch.object(run_index, "BYTE_CHECKS", False)  # Simulate a volume that can age into precise checks.
    def test_an_import_that_has_just_settled_only_needs_one_byte_check(self):
        here = {"id": "here"}
        self.add(16, sent={"to": "here", "number": 4, "setup": 1})
        with patch.object(time, "time_ns", lambda: 0):
            self.assertEqual(fullshift._number(self.station, here), 5)
        index = self.station.runs
        self.assertTrue(all(not info.settled for info, row in index.entries.values()))
        opened = []

        def settled(file, stamp):
            opened.append(index.guard.locked())
            info, data = files.snapshot(file, stamp)
            return info._replace(settled=True), data

        with patch.object(run_index, "snapshot", settled):
            self.assertEqual(fullshift._number(self.station, here), 5)
            self.assertEqual(opened, [False] * 16)
            self.assertTrue(all(info.settled for info, row in index.entries.values()))
            self.assertEqual(fullshift._number(self.station, here), 5)
            self.assertEqual(len(opened), 16)

    def test_a_late_check_cannot_promote_a_replacement_even_if_the_row_was_reused(self):
        here = {"id": "here"}
        name = self.add(1, sent={"to": "here", "number": 4, "setup": 1})
        with patch.object(time, "time_ns", lambda: 0):
            self.assertEqual(fullshift._number(self.station, here), 5)
        index = self.station.runs
        verify = index._verified
        info, row = index.entries[name]

        def settled(file, stamp):
            checked, data = files.snapshot(file, stamp)
            return checked._replace(settled=True), data

        def between(check):
            with patch.object(run_index, "snapshot", settled):
                matched = verify(check)
            # A second reader saw the same bytes, but its check supersedes
            # the first. A correction then lands within the same clock tick.
            index.entries[name] = info, row
            path = self.path(name)
            path.write_bytes(path.read_bytes().replace(b'"number": 4', b'"number": 9'))
            return matched

        with patch.object(index, "_verified", between):
            self.assertEqual(fullshift._number(self.station, here), 10)
        self.check_reopen()

    def test_two_writes_in_one_fine_grained_clock_tick_cannot_reuse_a_number(self):
        name = self.add(1, sent={"to": "here", "number": 3, "setup": 1})
        path = self.path(name)
        real, original = run_index.stamp, run_index.stamp(path)
        tick = 1_800_000_000_002_123_456

        def frozen(item, *opened):
            return (*original[:2], tick, tick, original[-1]) if os.fspath(item) == str(path) else real(item, *opened)

        with patch.object(run_index, "stamp", side_effect=frozen):
            with patch.object(time, "time_ns", return_value=tick + 100_000):
                self.assertEqual(fullshift._number(self.station, {"id": "here"}), 4)
                path.write_bytes(path.read_bytes().replace(b'"number": 3', b'"number": 9'))
            # Waiting before the next check cannot make the original snapshot safe.
            with patch.object(time, "time_ns", return_value=tick + 10_000_000_000):
                self.assertEqual(fullshift._number(self.station, {"id": "here"}), 10)

    @skipUnless(os.stat in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"), "directory handles unavailable")
    def test_a_scan_cannot_use_the_old_folders_numbers_after_replacement(self):
        name = self.add(128, sent={"to": "here", "number": 3, "setup": 1})
        here = {"id": "here"}
        self.assertEqual(fullshift._number(self.station, here), 4)
        # Exercise the settled fast path even on a low precision test volume.
        index = self.station.runs
        for key, (info, row) in index.entries.items():
            index.entries[key] = info._replace(settled=True), row
        other = self.top.with_name("incoming")
        (other / name).mkdir(parents=True)
        changed = self.path(name).read_bytes().replace(b'"number": 3', b'"number": 47')
        (other / name / "run.json").write_bytes(changed)
        handles, original = [], os.stat

        def swap(path, *args, **kw):
            result = original(path, *args, **kw)
            if kw.get("dir_fd") is not None and str(path).endswith("/run.json"):
                if not handles:
                    self.top.rename(self.top.with_name("previous"))
                    other.rename(self.top)
                handles.append(kw["dir_fd"])
            return result

        with patch.object(os, "stat", swap), patch.object(os, "supports_dir_fd", os.supports_dir_fd | {swap}):
            self.assertEqual(fullshift._number(self.station, here), 48)
        self.assertEqual(len(set(handles)), 1)
        self.assertEqual(len(index.entries), 1)
        self.check_reopen()

    @skipUnless(os.stat in os.supports_dir_fd and hasattr(os, "O_DIRECTORY"), "directory handles unavailable")
    def test_using_the_last_handle_for_a_folder_must_not_prevent_a_file_check(self):
        name = self.add(128, sent={"to": "here", "number": 3, "setup": 1})
        here = {"id": "here"}
        self.assertEqual(fullshift._number(self.station, here), 4)
        index = self.station.runs
        info, row = index.entries[name]
        index.entries[name] = info._replace(settled=False), row
        path = self.path(name)
        path.write_bytes(path.read_bytes().replace(b'"number": 3', b'"number": 51'))
        opened, original, read = [], os.open, run_index.read_record

        def directory(path, flags, *args, **kw):
            handle = original(path, flags, *args, **kw)
            if path == self.top and flags & os.O_DIRECTORY:
                opened.append(handle)
            return handle

        def limited(path):
            if opened:
                try:
                    os.fstat(opened[0])
                except OSError:
                    pass
                else:
                    raise OSError(errno.EMFILE, "no spare handle")
            return read(path)

        with patch.object(os, "open", directory), patch.object(run_index, "read_record", limited):
            self.assertEqual(fullshift._number(self.station, here), 52)
        self.assertEqual(len(opened), 1)
        self.check_reopen()

    def test_slow_inventory_checks_leave_the_screen_free_and_keep_concurrent_writes(self):
        latest = self.add(90, sent={"to": "here", "number": 3, "setup": 1})
        idx = self.station.runs
        app = api.running
        self.assertEqual(app.state()["today"]["waiting"], 90)
        real = run_index.same_bytes if run_index.BYTE_CHECKS else run_index.stamp
        for check in ("sweep", "all"):
            with self.subTest(check=check):
                visits = []

                def delayed(path, *opened):
                    value = real(path, *opened)
                    if visits or not str(path).endswith("run.json") or str(path) == str(self.path(latest)):
                        return value
                    visits.append(path)
                    # Re-enter from another reader while an old file is being
                    # inspected. A locked check would deadlock both requests.
                    self.assertTrue(idx.guard.acquire(blocking=False), "inventory blocked the page")
                    idx.guard.release()
                    self.assertEqual(app.state()["today"]["waiting"], 90)
                    runs.edit(self.station, latest, lambda one: one["sent"].update(number=9))
                    return value

                runs.edit(self.station, latest, lambda one: one["sent"].update(number=3))
                self.assertEqual(fullshift._number(self.station, {"id": "here"}), 4)
                with patch.object(run_index, real.__name__, delayed):
                    if check == "sweep":
                        runs.reconcile(self.station)
                    else:
                        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 10)
                self.assertTrue(visits)
                self.assertEqual(fullshift.progress(self.station, {"id": "here"})["last"], 9)
                self.check_reopen()

    @patch.object(time, "time_ns", lambda: 0)  # both checks use the same unsettled-file path
    def test_a_second_reader_cannot_make_an_old_check_cover_newer_bytes(self):
        name = self.add(1, sent={"to": "here", "number": 2, "setup": 1})
        # Create the notice before the check. Neither subsequent edit changes
        # folder membership and the second edit is an external correction.
        runs.news(self.station)
        here = {"id": "here"}
        def number():
            return fullshift._number(self.station, here)
        self.assertEqual(number(), 3)
        index = self.station.runs
        verify = index._verified

        def between(check):
            unchanged = verify(check)
            self.assertIn(name, unchanged)
            runs.edit(self.station, name, lambda one: one["sent"].update(number=6))
            self.assertEqual(fullshift.progress(self.station, here)["last"], 6)  # consumes the notice
            current = json.loads(self.path(name).read_bytes())
            current["sent"]["number"] = 9
            self.path(name).write_text(json.dumps(current), encoding="utf-8")
            return unchanged

        with patch.object(index, "_verified", between):
            self.assertEqual(number(), 10)

    def test_an_open_record_supplies_its_own_file_details(self):
        self.add(32)
        original = os.stat
        requests = []
        def trace(path, *args, **kwargs):
            if str(path).endswith("run.json"):
                requests.append(path)
            return original(path, *args, **kwargs)
        with patch.object(os, "stat", trace):
            self.assertEqual(self.look("today")["waiting"], 32)
        self.assertEqual(requests, [])

    def test_file_details_must_be_read_before_reserving_a_number(self):
        self.add(1, sent={"to": "here", "number": 44, "setup": 1})
        with patch.object(os, "fstat", side_effect=PermissionError("Cannot inspect this record")):
            with self.assertRaises(runs.HistoryUnavailable):
                fullshift._number(self.station, {"id": "here"})
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 45)

    def test_first_open_preserves_utf8_and_excludes_unreadable_values(self):
        newest = self.add(8, because="réglé")
        for i, name in enumerate(self.names):
            path = self.path(name)
            data = path.read_bytes()
            if i < 5:
                broken = (b'NaN', b'1e500', b'"\\ud800"', b'8'*301, b'"\xff"')[i]
                data = data[:-1] + b', "bad":' + broken + b'}'
            elif i == 5:
                data = json.dumps({**json.loads(data), "finished_at": "broken"}).encode()
            elif i == 7:
                data = b"\xef\xbb\xbf" + json.dumps(json.loads(data), ensure_ascii=False).encode()
            path.write_bytes(data)
        self.assertEqual(api.running.state()["today"]["waiting"], 2)
        self.assertEqual(api.running.state()["recent"][0]["run"], newest)
        self.assertEqual(api.running.state()["recent"][0]["because"], "réglé")
        self.check_reopen()

    def test_normal_first_open_does_not_encode_every_record_a_second_time(self):
        self.add(48, detail={"move": 0.25, "note": "test"})
        encoded = []
        encode = json.JSONEncoder.encode

        def observe(encoder, value):
            if isinstance(value, dict) and value.get("run") in self.names:
                encoded.append(value["run"])
            return encode(encoder, value)

        with patch.object(json.JSONEncoder, "encode", observe):
            self.assertEqual(api.running.state()["today"]["waiting"], 48)
        self.assertFalse(encoded)

    def test_first_open_only_checks_the_final_value_of_a_duplicate_key(self):
        # A UTF-16 pair is fine. An unpaired surrogate or overflowing float
        # cannot be sent to the browser, even inside a nested unused field.
        examples = [
            (br'"note": "\uD83D\uDE80"', True),
            (br'"\uD800": 0', False),
            (br'"note": {"detail": ["\udfff"]}', False),
            (br'"note": "\\uD800"', True),
            (br'"x": -1e900, "x": 0', True),
            (br'"x": 0, "x": -1e900', False),
            (br'"x": [1e-400, -0.0, 1e300]', True),
            (b'"x": ' + b'['*130 + b'1.0' + b']'*130, True),
        ]
        expected = set()
        for extra, valid in examples:
            name = self.add(1)
            path = self.path(name)
            path.write_bytes(path.read_bytes()[:-1] + b', ' + extra + b'}')
            self.assertEqual(runs.sound(files.read_json(path), name), valid)
            if valid:
                expected.add(name)
        self.assertEqual({r["run"] for r in api.running.state()["recent"]}, expected)
        self.check_reopen()

    def test_parallel_readers_keep_json_validation_after_malformed_input(self):
        from concurrent.futures import ThreadPoolExecutor

        def read(number):
            text = json.dumps({"id": number, "note": "ok", "data": {"x": [number, True, None]}})
            for _ in range(3):
                with self.assertRaises(ValueError):
                    files.load('{"bad": Infinity}')
                self.assertEqual(files.load(text), json.loads(text))

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(read, range(80)))
        self.assertEqual(files.load(b'{"id": 2}'), {"id": 2})

    def test_equal_numbers_of_different_json_types_can_change_expiry(self):
        name = self.add(1, v2_until=100)
        path = self.path(name)
        before = path.read_bytes()
        earlier = before.replace(b'"v2_until": 100', b'"v2_until": 1e2')
        self.assertNotEqual(before, earlier)
        path.write_bytes(earlier)
        regular = run_index.stamp
        info = regular(path)

        def coarse(item, *opened):
            return (*info[:3], 0, info[-1]) if os.fspath(item) == str(path) else regular(item, *opened)

        with patch.object(run_index, "stamp", side_effect=coarse):
            self.assertEqual(api.running.state()["fullshift"]["unsent"], 1)
            path.write_bytes(before)
            runs.reconcile(self.station)
            self.assertEqual(api.running.state()["fullshift"]["unsent"], 0)

    def test_a_coarse_archive_cannot_skip_a_changed_expiration(self):
        self.check_archived_deadline(0)

    def test_a_same_tick_archive_edit_is_checked_again_after_the_clock_moves_on(self):
        self.check_archived_deadline(1_800_000_000_002_123_456)

    def check_archived_deadline(self, tick):
        from station import archive
        from types import SimpleNamespace
        name = self.add(1, v2_until=900)
        top = self.station.home / "older"
        self.top.rename(top)
        path = top / name / "run.json"
        real = os.lstat
        original = real(path)
        def coarse(item, *args, **kwargs):
            if os.fspath(item) != str(path):
                return real(item, *args, **kwargs)
            return SimpleNamespace(st_mode=original.st_mode, st_dev=original.st_dev, st_ino=original.st_ino,
                                   st_size=original.st_size, st_mtime_ns=original.st_mtime_ns, st_ctime_ns=tick)
        with patch.object(archive.os, "lstat", side_effect=coarse):
            with patch.object(time, "time_ns", return_value=tick + 100_000):
                self.assertEqual(archive.catalog(self.station)[name].expires, 900)
                path.write_bytes(path.read_bytes().replace(b"900", b"800"))
            with patch.object(time, "time_ns", return_value=tick + 10_000_000_000):
                self.assertEqual(archive.catalog(self.station)[name].expires, 800)

    def test_external_replacement_same_mtime_changes_explanation_and_wakes_waiters(self):
        latest = self.add(2)
        mark = api.running.mark()
        path = self.path(latest)
        original = path.stat()
        other = path.with_suffix(".new")
        other.write_bytes(path.read_bytes().replace(b'"one"', b'"two"'))
        os.utime(other, ns=(original.st_atime_ns, original.st_mtime_ns))
        os.replace(other, path)
        self.assertEqual(path.stat().st_size, original.st_size)
        self.assertNotEqual(mark, api.running.wait(mark, 0))
        self.assertEqual(api.running.state()["recent"][0]["because"], "two")
        self.check_reopen()

    def test_another_process_and_unannounced_change_outside_the_latest_page(self):
        self.add(111)
        other = server.App(self.station.home)
        api.running.state()
        runs.edit(other.station, self.names[0], lambda one: one.update(refused="not accepted"))
        self.assertEqual(api.running.state()["today"]["refused"], 1)
        old = self.names[1]
        files.write_json(self.path(old), {**runs.read(self.station, old), "answer": "not finished"})
        mark = api.running.mark()
        for _ in range(10):
            runs.reconcile(self.station)
        self.assertNotEqual(api.running.mark(), mark)
        self.assertEqual(self.look("today")["not finished"], 1)
        self.check_reopen()
        extra = self.add(2)
        self.assertEqual(api.running.state()["recent"][0]["run"], extra)
        shutil.rmtree(self.path(extra).parent)
        self.assertEqual(sum(api.running.state()["today"].values()), 112)
        self.check_reopen()

    def test_midnight_and_photo_expiry_change_marks_without_writing(self):
        until = int(time.time()) + 110
        latest = self.add(3, v2_until=until, photos=[dict(when="after", camera="side", at="now", file="end.jpg")])
        with patch.object(time, "time", return_value=until-1):
            before = api.running.state()
            self.assertTrue(before["recent"][0]["photos"])
            self.assertEqual(before["fullshift"]["unsent"], 3)
        with patch.object(time, "time", return_value=until):
            expired = api.running.state()
            self.assertNotEqual(before["n"], expired["n"])
            self.assertFalse(expired["recent"][0]["photos"])
            self.assertEqual(expired["fullshift"]["unsent"], 0)
            self.check_reopen()
            tomorrow = self.start + timedelta(days=1)
            with patch.object(runs, "now", return_value=tomorrow.isoformat()):
                fresh = api.running.state()
                self.assertNotEqual(expired["n"], fresh["n"])
                self.assertEqual(sum(fresh["today"].values()), 0)
                self.assertEqual(fresh["recent"][0]["run"], latest)
                self.check_reopen()

    def test_unannounced_change_cannot_reserve_the_same_receiver_number(self):
        old = self.add(1, sent={"to": "here", "number": 7, "setup": 1})
        self.add(60, kept="yes", answer="finished")
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 8)
        with patch.object(run_index.Index, "_folders", side_effect=AssertionError("heartbeat did an inventory")):
            self.assertEqual(fullshift.progress(self.station, {"id": "here"}), {"queued": 1, "last": 7})
        path = self.path(old)
        corrected = json.loads(path.read_bytes())
        corrected["sent"]["number"] = 8
        files.write_json(path, corrected)
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 9)

    def test_background_discovers_new_folders_with_a_coarse_directory_stamp(self):
        self.add(2)
        self.assertEqual(self.look("today")["waiting"], 2)
        stamp, original = run_index.stamp, run_index.stamp(self.top)
        with patch.object(run_index, "stamp", side_effect=lambda p, *opened: original if p == self.top else stamp(p, *opened)):
            self.add(1)
            for _ in range(10):
                runs.reconcile(self.station)
            self.assertEqual(self.look("today")["waiting"], 3)

    def test_unspecified_change_notice_also_invalidates_identical_file_stamps(self):
        old = self.add(1)
        self.assertEqual(self.look("today")["waiting"], 1)
        stamp, before = run_index.stamp, run_index.stamp(self.path(old))
        def weak(path, *opened):
            return before if str(path) == str(self.path(old)) else stamp(path, *opened)
        with patch.object(run_index, "stamp", side_effect=weak):
            self.path(old).write_text("{")
            runs.news(self.station)
            self.assertEqual(self.look("today")["waiting"], 0)

    @patch.object(time, "time_ns", lambda: 0)
    def test_a_failed_byte_check_stays_visible_until_that_record_can_be_read(self):
        name = self.add(1, sent={"to": "here", "number": 19, "setup": 1})
        self.add(runs.SHOWN + 1)
        target = str(self.path(name))
        here = {"id": "here"}
        before = api.running.state()
        self.assertEqual(fullshift._number(self.station, here), 20)
        original = os.open
        refused = []

        def deny_one(path, *args, **kwargs):
            if str(path) == target:
                refused.append(target)
                raise PermissionError("the name is available but not the record")
            return original(path, *args, **kwargs)

        with patch.object(os, "open", deny_one):
            with self.assertRaises(runs.HistoryUnavailable):
                fullshift._number(self.station, here)
            for _ in range(2):
                held = api.running.state()
                self.assertIn("history", held.get("trouble", {}).get("why", ""))
                self.assertNotEqual(before["n"], held["n"])
            self.assertGreaterEqual(len(refused), 3)

        with patch.object(os, "open", wraps=os.open) as opened:
            recovered = api.running.state()
            self.assertEqual(recovered["recent"], before["recent"])
            self.assertNotEqual(held["n"], recovered["n"])
            self.assertEqual([str(c.args[0]) for c in opened.call_args_list if str(c.args[0]).endswith("run.json")], [target])
        self.assertEqual(fullshift._number(self.station, here), 20)

    def test_temporary_disk_errors_cannot_empty_history_or_reserve_an_old_number(self):
        name = self.add(1, sent={"to": "here", "number": 19, "setup": 1})
        there = {"id": "here"}
        before = api.running.state()
        self.assertEqual(fullshift._number(self.station, there), 20)
        checks = [(os, "scandir", self.top), (run_index, "stamp", self.path(name))]
        if run_index.BYTE_CHECKS:
            checks.append((os, "open", self.path(name)))
        for module, operation, target in checks:
            if operation == "stamp" and run_index.BYTE_CHECKS:
                runs.news(self.station)  # A rebuild still needs the open file identity.
            original = getattr(module, operation)

            def unavailable(path, *args, **kwargs):
                if str(path) == str(target):
                    raise PermissionError("temporarily inaccessible")
                return original(path, *args, **kwargs)

            with self.subTest(operation=operation), patch.object(module, operation, unavailable):
                with self.assertRaises(files.Trouble):
                    fullshift._number(self.station, there)
                unavailable_page = api.running.state()
                self.assertIn("history", unavailable_page["trouble"]["why"])
                self.assertNotEqual(unavailable_page["n"], before["n"])
            self.assertEqual(fullshift._number(self.station, there), 20)
            self.assertEqual(api.running.state()["recent"], before["recent"])

    def test_read_error_does_not_archive_intact_evidence(self):
        name = self.add(1)
        path = self.path(name)
        good = path.read_bytes()

        def unavailable(original):
            def check(where, *args, **kwargs):
                if str(where) == str(path):
                    raise OSError("temporary input error")
                return original(where, *args, **kwargs)
            return check

        # The index opens a descriptor. Archival opens a Python file.
        with patch("builtins.open", unavailable(open)), patch.object(os, "open", unavailable(os.open)):
            self.assertRaises(files.Trouble, runs.work, self.station)
            self.assertRaises(OSError, runs.put_away, self.station, name)
        self.assertEqual(path.read_bytes(), good)
        self.assertEqual(len(runs.work(self.station)), 1)
        self.assertFalse(runs.untold(self.station))
        self.check_reopen()

    def test_a_short_read_and_an_understated_size_cannot_truncate_a_record(self):
        name = self.add(1, because="réglé\r\n" * 22000)
        path = self.path(name)
        expected = path.read_bytes()
        self.assertGreater(len(expected), 65536)
        ordinary = os.read
        for limit in (1, 29, 65536):
            with self.subTest(limit=limit):
                def partial(fd, amount):
                    return ordinary(fd, min(limit, amount))
                # The first chunk can match a stale size without being EOF.
                stamp = (*run_index.stamp(path)[:-1], limit)
                with patch.object(run_index, "stamp", return_value=stamp), patch.object(os, "read", partial):
                    info, raw = run_index.read_record(path)
                self.assertEqual(raw, expected)
                self.assertEqual(info.stamp, stamp)
        self.assertEqual(self.look("today")["waiting"], 1)

    def test_an_error_checking_the_end_of_a_record_closes_the_handle_and_holds_numbering(self):
        name = self.add(1, sent={"to": "here", "number": 8, "setup": 1})
        original, handles = os.read, []

        def interrupted(fd, size):
            handles.append(fd)
            if len(handles) == 2:
                raise OSError("short disk read")
            return original(fd, size)

        with patch.object(os, "read", interrupted), self.assertRaises(runs.HistoryUnavailable):
            fullshift._number(self.station, {"id": "here"})
        self.assertEqual(len(handles), 2)
        self.assertEqual(handles[0], handles[1])
        with self.assertRaises(OSError):
            os.fstat(handles[0])
        self.assertTrue(self.path(name).is_file())
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 9)
        self.check_reopen()

    def test_reusing_a_folder_name_never_reuses_its_number_or_contents(self):
        name = self.add(1, sent={"to": "here", "number": 7, "setup": 1})
        there, path = {"id": "here"}, self.path(name)
        self.assertEqual(fullshift._number(self.station, there), 8)
        old = self.station.home / "previous"
        path.parent.rename(old)
        path.parent.mkdir()
        value = json.loads((old / "run.json").read_bytes())
        value["sent"]["number"] = 12
        files.write_json(path, value)
        self.assertEqual(fullshift._number(self.station, there), 13)
        shutil.rmtree(path.parent)
        path.parent.touch()
        self.assertEqual(fullshift._number(self.station, there), 1)
        self.assertFalse(runs.work(self.station))
        path.parent.unlink()
        old.rename(path.parent)
        self.assertEqual(fullshift._number(self.station, there), 8)
        self.check_reopen()

    def test_damaged_setup_cannot_stall_a_later_queued_job(self):
        broken = [self.add(1, setup=value) for value in ("to", ["to"], ["to", "number"])]
        good = self.add(1)
        self.assertEqual([r["run"] for r in fullshift.unsent(self.station)], [good])
        self.assertEqual(self.station.runs.damaged, set(broken))
        self.assertEqual(self.look("today")["waiting"], 1)

    def test_damaged_timing_or_boolean_receipt_cannot_break_or_steal_the_next_count(self):
        good = self.add(1, answer="finished", kept="yes")
        legacy = self.add(1, timing=None)
        broken = self.add(1, timing=["stopped"], answer="finished", kept="yes")
        boolean = self.add(1, sent={"to": "here", "number": True, "setup": 1}, kept="yes", answer="finished")
        runs.news(self.station)
        state = api.running.state()
        self.assertEqual(state["today"]["finished"], 1)
        self.assertEqual(state["today"]["waiting"], 1)
        self.assertEqual([row["run"] for row in state["recent"]], [legacy, good])
        self.assertEqual(self.station.runs.damaged, {broken, boolean})
        self.assertTrue(self.path(broken).exists() and self.path(boolean).exists())
        self.check_reopen()

    def test_sequence_numbers_and_queue_follow_moves_and_broken_records(self):
        self.add(42, sent={"to": "here", "number": 7, "setup": 1})
        latest = self.add(1, sent={"to": "here", "number": 8, "setup": 1})
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 9)
        self.path(self.names[0]).write_text("{", encoding="utf-8")
        self.assertEqual(len(fullshift.unsent(self.station)), 42)
        runs.edit(self.station, latest, lambda row: row.update(sent={"to": "there", "number": 2, "setup": 1}))
        self.assertEqual(fullshift._number(self.station, {"id": "here"}), 8)
        self.assertEqual(fullshift._number(self.station, {"id": "there"}), 3)
        runs.settle(self.station)
        self.assertTrue((self.station.home / "older" / self.names[0]).is_dir())
        self.check_reopen()

    def test_page_consults_one_setup_and_does_not_reuse_it_for_a_later_decision(self):
        self.ready()
        with patch.object(fullshift, "link", wraps=fullshift.link) as link, \
                patch.object(runs, "example", wraps=runs.example) as example:
            page = server.view(self.station)
        self.assertEqual(page["step"], "watch")
        self.assertTrue(page["fullshift"]["setup"]["ready"])
        self.assertEqual(link.call_count, 1)
        self.assertEqual(example.call_count, 2)
        path = fullshift._file(self.station)
        there = path.read_bytes()
        path.unlink()
        self.assertEqual(server.view(self.station)["step"], "connect")
        with self.assertRaises(files.Trouble):
            self.do("run.start", kind="work", tab="one")
        path.write_bytes(there)
        self.assertEqual(server.view(self.station)["step"], "watch")
        self.assertFalse(runs.work(self.station))

    def test_changes_to_example_files_cannot_authorize_recording(self):
        self.ready()
        example = runs.example(self.station, "practice", self.station.facts)
        self.path(example["run"]).write_bytes(b"invalid")
        with self.assertRaises(files.Trouble):
            self.do("run.start", kind="work", tab="one")
        self.assertFalse(runs.work(self.station))
        self.assertEqual(self.look("step"), "practice")
