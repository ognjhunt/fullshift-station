"""Maintenance work must stay local, bounded and tied to the exact retained evidence."""
import base64
import errno
import hashlib
import io
import json
import os
import time
from pathlib import Path
from unittest.mock import patch

from .bench import Bench
from station import archive, checkin, files, fullshift, retention, runs, server


class Maintenance(Bench):
    def test_reuse_is_confined_to_one_drain_and_does_not_replay_a_cut_reply(self):
        from . import bench
        connections, interrupted, test = [], [], self

        class Receiver(bench.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            disable_nagle_algorithm = True

            def setup(self):
                super().setup()
                connections.append(self.connection)

            def parse_request(self):
                if not super().parse_request():
                    return False
                if self.path.endswith("/jobs/2") and not interrupted:
                    # Read and accept the full request, then disconnect before replying.
                    self.close_connection = test.fullshift.cut = True
                    interrupted.append(self.path)
                return True

        with patch.object(bench, "BaseHTTPRequestHandler", Receiver):
            self.ready()
        connections.clear()
        names = [self.run_once("work") for _ in range(4)]
        self.send()
        self.assertEqual(len(connections), 1)
        self.assertEqual(set(self.fullshift.jobs), {1, 2})
        self.assertEqual(len(fullshift.unsent(self.station)), 3)
        self.assertGreater(self.station.memory["later"], time.monotonic())
        self.send()
        self.assertEqual(len(connections), 2)
        self.assertEqual([runs.read(self.station, name)["sent"]["number"] for name in names], [1, 2, 3, 4])
        self.assertEqual(len(self.fullshift.jobs), 4)
        self.assertFalse(fullshift.unsent(self.station))
        self.run_once("work")
        self.send()
        self.assertEqual(len(connections), 3)
        self.assertEqual(len(self.fullshift.jobs), 5)

    def test_last_events_skip_bad_lines_and_keep_complete_utf8(self):
        journal = self.temp / "journal"
        text = "📷" * 12000
        rows = [b"not text\xff", b"5", b'{"what":"first"}', b"{}", b"null",
                json.dumps({"what": text}, ensure_ascii=False).encode(), b'{"event":3}', b'{"broken"']
        for separator in (b"\n", b"\r", b"\r\n"):
            journal.write_bytes(separator.join(rows))
            all_events = files.read_lines(journal)
            self.assertEqual(len(all_events), 4)
            self.assertEqual(all_events[-2]["what"], text)
            for limit in (1, 2, 4, 500, 0):
                self.assertEqual(files.read_lines(journal, limit), all_events[-limit:])

    def test_recent_journal_does_not_reread_the_shift(self):
        class Stream(io.BytesIO):
            read_bytes = 0

            def read(self, size=-1):
                data = super().read(size)
                self.read_bytes += len(data)
                return data

        stream = Stream(b'{"what":"camera came back"}\n' * 10000)
        with patch.object(Path, "open", return_value=stream):
            self.assertEqual(len(self.station.history(40)), 40)
        self.assertLessEqual(stream.read_bytes, 8192)

    def test_do_not_send_a_stale_pending_job_or_change_its_number(self):
        self.ready()
        there = fullshift.link(self.station)
        run = self.run_once("work")
        stale, = fullshift.unsent(self.station)
        self.send()
        kept = runs.read(self.station, run)
        calls = len(self.fullshift.calls)
        fullshift._send_job(self.station, there, stale)
        self.assertEqual(len(self.fullshift.calls), calls)
        self.assertEqual(runs.read(self.station, run), kept)
        self.assertEqual(fullshift.queued(self.station), 0)

    def test_old_lookup_cannot_reopen_or_overwrite_a_corrected_job(self):
        self.ready()
        run = self.run_once("work")
        self.send()
        there = fullshift.link(self.station)
        for response in ((404, {}), (200, {"answer": "finished", "because": "Earlier answer"})):
            with self.subTest(status=response[0]):
                waiting = runs.edit(self.station, run, lambda one: one.update(
                    answer="waiting", kept="here", because="Review"))
                sent = waiting["sent"]
                correction = dict(kept=[p["sha256"] for p in waiting["photos"]], number=sent["number"],
                                  sequence=1, answer="not finished", because="Independent correction")
                def delayed(*args, **kwargs):
                    checkin._correct(self.station, there, correction, runs.folder(self.station, run))
                    self.assertEqual(runs.read(self.station, run)["because"], correction["because"])
                    return response

                self.station.memory.pop("ask_at", None)
                with patch.object(fullshift, "ask", side_effect=delayed) as request:
                    fullshift._ask_again(self.station, there)
                    request.assert_called_once()
                current = runs.read(self.station, run)
                self.assertEqual(current["answer"], correction["answer"])
                self.assertEqual(current["because"], correction["because"])
                self.assertEqual(current["kept"], "here")
                self.assertFalse(fullshift.unsent(self.station))

    def test_old_upload_receipt_cannot_replace_an_answer_saved_while_waiting(self):
        self.ready()
        run = self.run_once("work")
        one, = fullshift.unsent(self.station)
        def late(*args, **kwargs):
            runs.edit(self.station, run, lambda current: current.update(
                kept="local receipt", answer="not finished", because="Newer decision"))
            return 200, dict(answer="finished", because="Late answer", kept=[s["sha256"] for s in one["photos"]])
        with patch.object(fullshift, "ask", side_effect=late) as upload:
            fullshift._send_job(self.station, fullshift.link(self.station), one)
            upload.assert_called_once()
        saved = runs.read(self.station, run)
        self.assertEqual(saved["answer"], "not finished")
        self.assertEqual(saved["kept"], "local receipt")

    def test_changed_retention_during_preparation_prevents_a_picture_upload(self):
        self.ready()
        run = self.run_once("work")
        one, = fullshift.unsent(self.station)
        original = fullshift._photos
        def prepare(*args):
            result = original(*args)
            runs.edit(self.station, run, lambda current: current.update(v2_until=1))
            return result
        with patch.object(fullshift, "_photos", side_effect=prepare), patch.object(fullshift, "ask") as request:
            request.return_value = (200, dict(answer="finished", because="Old",
                                              kept=[s["sha256"] for s in one["photos"]]))
            fullshift._send_job(self.station, fullshift.link(self.station), one)
            request.assert_not_called()
        self.assertFalse(runs.read(self.station, run).get("kept"))

    def test_same_numeric_value_cannot_hide_an_expiry_in_a_queued_snapshot(self):
        self.ready()
        run = self.run_once("work")
        there = fullshift.link(self.station)
        sent = dict(number=1, to=there["id"], setup=1)
        stale = runs.edit(self.station, run, lambda one: one.update(v2_until=1e2, sent=sent))
        runs.edit(self.station, run, lambda current: current.update(v2_until=100))
        with patch.object(fullshift, "ask") as request:
            request.return_value = (200, dict(answer="finished", because="Old",
                                              kept=[s["sha256"] for s in stale["photos"]]))
            fullshift._send_job(self.station, there, stale)
            request.assert_not_called()

    def test_acknowledgement_covers_the_transmitted_bytes(self):
        self.ready()
        run = self.run_once("work")
        path = runs.folder(self.station, run) / "after-side.jpg"
        original = runs.read(self.station, run)
        path.write_bytes(path.read_bytes() + b"changed")
        photos, digests = fullshift._photos(self.station, original)
        self.assertEqual(len(photos), 4)
        self.assertNotEqual(digests, {shot["sha256"] for shot in original["photos"]})
        self.assertEqual(digests, {hashlib.sha256(base64.b64decode(p["jpeg"])).hexdigest() for p in photos})
        self.fullshift.forget = 1
        self.send()
        self.assertEqual(fullshift.queued(self.station), 1)
        self.fullshift.forget = 0
        self.send()
        self.assertEqual(len(self.fullshift.jobs), 1)
        self.assertEqual(fullshift.queued(self.station), 0)

    def archive_one(self):
        self.ready()
        self.job_id = "FS-123456789ABC"
        files.write_json(fullshift._file(self.station), dict(key=self.fullshift.token, shifts=True, job=self.job_id))
        self.there = fullshift.link(self.station)
        with self.station.edit() as facts:
            facts.update(name=self.job_id, v2_retention=1)
        self.station.memory["shift_end"] = time.time()+120
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=self.job_id):
            run = self.run_once("work")
            self.send()
        dest = self.station.home / "older" / run
        dest.parent.mkdir()
        runs.folder(self.station, run).rename(dest)
        return dest / "run.json"

    def test_replacing_the_archive_during_a_correction_does_not_advance_the_cursor(self):
        path = self.archive_one()
        saved = files.read_json(path)
        top = path.parent.parent
        change = dict(kept=[p["sha256"] for p in saved["photos"]], number=saved["sent"]["number"],
                      sequence=4, answer="not finished", because="One loose cube.")
        scan = os.scandir

        def replace(folder):
            if folder == top:
                top.rename(top.with_name("elsewhere"))
                top.mkdir()
            return scan(folder)

        with patch.object(os, "scandir", replace):
            self.assertRaises(OSError, checkin.apply_answers, self.station, self.there, [change])
        self.assertFalse(self.station.facts.get("decisions"))
        top.rmdir()
        top.with_name("elsewhere").rename(top)
        self.assertEqual(files.read_json(path), saved)
        checkin.apply_answers(self.station, self.there, [change])
        self.assertEqual(files.read_json(path)["answer"], "not finished")

    def test_archive_ignores_links_at_all_three_levels(self):
        path = self.archive_one()
        top = path.parent.parent
        try:
            (top / "19990102-112233").symlink_to(path.parent, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Cannot create a test link here: {error}")
        folder = top / "19990102-112234"
        folder.mkdir()
        (folder / "run.json").symlink_to(path)
        self.assertEqual(list(archive.catalog(self.station)), [path.parent.name])
        moved = top.with_name("away")
        top.rename(moved)
        top.symlink_to(moved, target_is_directory=True)
        self.assertEqual(archive.catalog(self.station), {})
        self.assertNotIn("archives", self.station.memory)

    # Keep all 128 signatures recent so every fallback must recheck the bytes.
    # Otherwise records can cross the one-second threshold between scans.
    @patch.object(time, "time_ns", lambda: 0)
    def test_rechecking_a_large_archive_needs_no_spare_handle(self):
        path = self.archive_one()
        top = path.parent.parent
        for i in range(127):
            other = top / f"19990102-112233-{i}"
            other.mkdir()
            files.write_json(other / "run.json", {"sent": {"to": "local", "number": 1000+i}})
        # Hold the observation clock constant. On a busy disk the signatures
        # can otherwise cross the one-second settling boundary between scans.
        observed = patch.object(files.time, "time_ns", return_value=time.time_ns())
        observed.start()
        self.addCleanup(observed.stop)
        original = archive.catalog(self.station)
        self.assertEqual(len(original), 128)
        with patch.object(os, "supports_dir_fd", set()):
            self.assertEqual(archive.catalog(self.station), original)
        if not (hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW") and top.lstat().st_ino
                and os.stat in os.supports_dir_fd and os.stat in os.supports_follow_symlinks):
            return
        with patch.object(os, "open", side_effect=OSError(errno.EMFILE, "no spare handles")) as opening:
            self.assertEqual(archive.catalog(self.station), original)
            opening.assert_called_once()
        read = archive._scan
        used = []

        def low_handles(directory, folder, old, handle):
            used.append(handle)
            if handle is not None:
                raise OSError(errno.ENFILE, "no handle for reading")
            self.assertRaises(OSError, os.fstat, used[0])
            return read(directory, folder, old, handle)

        with patch.object(archive, "_scan", low_handles):
            self.assertEqual(archive.catalog(self.station), original)
            self.assertEqual(len(used), 2)
            self.assertIsNone(used[1])
        files.write_json(other / "run.json", {"sent": {"to": "local", "number": 9000}})
        with patch.object(archive, "_scan", wraps=read) as scanning:
            self.assertEqual(archive.catalog(self.station)[other.name].number, 9000)
            self.assertIsNotNone(scanning.call_args[0][-1])
        self.assertEqual(original[other.name].number, 1126)

    def test_correction_waits_through_read_errors_before_advancing_its_sequence(self):
        path = self.archive_one()
        saved = files.read_json(path)
        change = dict(kept=[p["sha256"] for p in saved["photos"]], number=saved["sent"]["number"],
                      sequence=3, answer="not finished", because="One loose cube.")
        ordinary = open

        def temporarily_unreadable(where, *args, **kwargs):
            if str(where) == str(path):
                raise PermissionError("slow volume")
            return ordinary(where, *args, **kwargs)

        for cached in (False, True):
            if cached:
                archive.catalog(self.station)
            with self.subTest(cached=cached), patch("builtins.open", temporarily_unreadable):
                self.assertRaises(OSError, checkin.apply_answers, self.station, self.there, [change])
                self.assertFalse(self.station.facts.get("decisions"))
            self.assertEqual(files.read_json(path), saved)
        checkin.apply_answers(self.station, self.there, [change])
        self.assertEqual(self.station.facts["decisions"]["sequence"], 3)
        self.assertEqual(files.read_json(path)["answer"], "not finished")

    def test_a_move_between_lookup_and_correction_leaves_the_cursor_for_retry(self):
        path = self.archive_one()
        saved = files.read_json(path)
        active = self.station.home / "runs" / path.parent.name
        path.parent.rename(active)
        change = dict(kept=[p["sha256"] for p in saved["photos"]], number=saved["sent"]["number"],
                      sequence=7, answer="not finished", because="Loose cube")
        original = checkin._correct

        def move(station, there, item, folder):
            self.assertEqual(folder, active)
            folder.rename(path.parent)
            return original(station, there, item, folder)

        with patch.object(checkin, "_correct", move):
            self.assertRaises(FileNotFoundError, checkin.apply_answers, self.station, self.there, [change])
        self.assertFalse(self.station.facts.get("decisions"))
        checkin.apply_answers(self.station, self.there, [change])
        self.assertEqual(files.read_json(path)["answer"], "not finished")
        self.assertEqual(self.station.facts["decisions"]["sequence"], 7)

    def test_batch_rechecks_duplicate_numbers_and_applies_in_sequence(self):
        path = self.archive_one()
        row = files.read_json(path)
        number = row["sent"]["number"]

        def copy(n, **fields):
            folder = path.parent.with_name(f"20000101-00000{n}")
            folder.mkdir()
            new = folder / "run.json"
            files.write_json(new, {**row, "run": folder.name, **fields})
            return new

        other = copy(1, sent={**row["sent"], "number": number+1})
        foreign = copy(2, sent={**row["sent"], "to": "other pairing"})
        mismatch = copy(3, photos=[{**photo, "sha256": "different"} for photo in row["photos"]])
        damaged = copy(4, sent={**row["sent"], "number": []})
        unchanged = {p: files.read_json(p) for p in (foreign, mismatch, damaged)}
        change = dict(kept=[p["sha256"] for p in row["photos"]], number=number, answer="not finished")
        replies = [dict(change, sequence=1, because="First review."),
                   dict(change, sequence=2, because="Second job.", number=number+1),
                   dict(change, sequence=3, because="Final review.", answer="finished"),
                   dict(change, sequence=2, because="Earlier reply."),
                   None, dict(change, sequence=4, because="After malformed entry.")]
        with patch.object(fullshift, "ask", side_effect=AssertionError("unexpected network")):
            checkin.apply_answers(self.station, self.there, replies)
        self.assertEqual(files.read_json(path), {**row, "answer": "finished", "because": "Final review."})
        self.assertEqual(files.read_json(other)["because"], "Second job.")
        for p, saved in unchanged.items():
            self.assertEqual(files.read_json(p), saved)
        self.assertEqual(self.station.facts["decisions"]["sequence"], 3)

    def test_late_correction_is_scoped_and_durable_and_never_reuploads(self):
        path = self.archive_one()
        saved = files.read_json(path)
        change = dict(kept=[p["sha256"] for p in saved["photos"]], number=saved["sent"]["number"],
                      answer="not finished", because="One loose cube.")
        with patch.object(fullshift, "ask", side_effect=AssertionError("unexpected network")):
            checkin.apply_answers(self.station, self.there, [{**change, "kept": ["wrong"], "sequence": 1}])
            checkin.apply_answers(self.station, {**self.there, "id": "another"}, [{**change, "sequence": 2}])
            self.assertEqual(files.read_json(path), saved)
            checkin.apply_answers(self.station, self.there, [{**change, "sequence": 3}])
            self.assertEqual(files.read_json(path), {**saved, "answer": "not finished", "because": change["because"]})
            reopened = server.App(self.station.home).station
            self.assertEqual(reopened.facts["decisions"]["sequence"], 3)
            self.assertEqual(archive.catalog(reopened)[path.parent.name].number, change["number"])
            checkin.apply_answers(self.station, self.there, [{**change, "answer": "finished", "sequence": 2}])
            self.assertEqual(files.read_json(path)["answer"], "not finished")
            self.assertFalse(runs.work(self.station))

    def test_one_unreadable_record_cannot_prevent_other_photos_expiring(self):
        path = self.archive_one()
        saved = files.read_json(path)
        files.write_json(path, {**saved, "v2_until": 1})
        others = []
        for top in ("runs", "older"):
            folder = self.station.home / top / "20000101-000000"
            folder.mkdir(parents=True)
            other = folder / "run.json"
            files.write_json(other, {**saved, "run": folder.name, "v2_until": 1})
            others.append(other)
        ordinary = open

        def partial(where, *args, **kwargs):
            if any(str(where) == str(p) for p in others):
                raise PermissionError("busy")
            return ordinary(where, *args, **kwargs)

        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=self.job_id), patch("builtins.open", partial):
            retention.expire(self.station)
        self.assertTrue(files.read_json(path)["v2_expired"])
        self.assertFalse(list(path.parent.glob("*.jpg")))
        self.assertTrue(all("v2_expired" not in files.read_json(p) for p in others))

    def test_expiry_rechecks_the_file_and_never_uses_an_old_permission(self):
        path = self.archive_one()
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=self.job_id):
            retention.expire(self.station)
            with patch.object(archive, "load", side_effect=AssertionError("reparsed unchanged record")):
                retention.expire(self.station)
            one = files.read_json(path)
            files.write_json(path, {**one, "v2_until": 1})
            old = archive.catalog(self.station)
            files.write_json(path, one)
            with patch.object(archive, "catalog", return_value=old):
                retention.expire(self.station)
            self.assertEqual(len(list(path.parent.glob("*.jpg"))), 4)
            files.write_json(path, {**one, "v2_until": 1})
            retention.expire(self.station)
            self.assertTrue(files.read_json(path)["v2_expired"])
            self.assertEqual(list(path.parent.glob("*.jpg")), [])
            self.assertEqual(files.read_json(path)["photos"], one["photos"])
