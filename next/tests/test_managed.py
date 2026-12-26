"""Shift monitoring is opt-in, a scheduled session cannot restart itself, and a result is scoped to its proof."""
import os
import time
from unittest.mock import patch

from .bench import Bench, api, fullshift, runs
from station import checkin
from station.files import Trouble, write_json


class Connected(Bench):
    def managed(self):
        self.ready()
        write_json(fullshift._file(self.station), {"key": self.fullshift.token, "shifts": True, "job": "FS-123456789ABC"})
        return fullshift.link(self.station)

    def test_old_peer_never_receives_checkins(self):
        self.ready()
        with patch.object(fullshift, "ask") as call:
            checkin.check_in(self.station)
            call.assert_not_called()

    def test_checkin_changes_page_state_expiry_and_disconnect(self):
        self.managed()
        app = api.running
        self.assertFalse(self.look("fullshift")["monitoring"])
        with self.assertRaises(Trouble):
            self.run_once("work")
        prior = app.mark()
        self.do("watch.look", tab="one", hidden=["side", "private camera name"], fault=True)
        with patch.object(fullshift, "ask", return_value=(200, {"monitoring": True, "until": (time.time()+60)*1000})) as ask:
            checkin.check_in(self.station)
            body = ask.call_args.args[3]
            self.assertEqual(body["hidden"], ["side"])
            self.assertTrue(body["fault"])
            self.assertEqual(body["setup"], 1)
            self.assertNotIn("photos", body)
        self.assertNotEqual(prior, app.mark())
        self.assertTrue(self.look("fullshift")["monitoring"])
        self.run_once("work")
        with patch.object(fullshift, "ask", side_effect=fullshift.Away("offline")):
            checkin.check_in(self.station)
        self.assertTrue(self.look("fullshift")["offline"])
        self.assertTrue(self.look("fullshift")["monitoring"])
        self.station.memory["shift_end"] = time.time() - 1
        self.assertFalse(self.look("fullshift")["monitoring"])
        with self.assertRaises(Trouble):
            self.run_once("work")
        with patch.object(fullshift, "ask", return_value=(401, {"connected": False})):
            checkin.check_in(self.station)
        self.assertFalse(self.look("fullshift")["connected"])
        self.assertEqual(len(fullshift.unsent(self.station)), 1)

    def test_incremental_answers_scope_and_wakeup(self):
        there = self.managed()
        self.station.memory["shift_end"] = time.time() + 60
        one = self.run_once("work")
        self.send()
        row = runs.read(self.station, one)
        self.assertEqual(row["answer"], "finished")
        base = {"kept": [p["sha256"] for p in row["photos"]], "number": row["sent"]["number"],
                "answer": "not finished", "because": "Five in the tower."}
        checkin.apply_answers(self.station, there, [{**base, "kept": ["different"], "sequence": 1}])
        self.assertEqual(runs.read(self.station, one)["answer"], "finished")
        checkin.apply_answers(self.station, there, [{**base, "sequence": 2}])
        self.assertEqual(runs.read(self.station, one)["answer"], "not finished")
        checkin.apply_answers(self.station, there, [{**base, "answer": "finished", "sequence": 1}])
        self.assertEqual(runs.read(self.station, one)["answer"], "not finished")
        with patch.object(fullshift, "ask", return_value=(200, {"renew": True})) as call:
            checkin.check_in(self.station)
        self.assertEqual(call.call_args.args[3]["cursor"], 2)
        self.assertFalse(self.look("fullshift")["setup"]["ready"])
        self.assertFalse(self.look("fullshift")["monitoring"])

    def test_managed_instance_cannot_change_site_or_job(self):
        self.managed()
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-123456789ABC"):
            for name in ("job.choose", "job.save", "station.open", "station.make", "station.name"):
                with self.assertRaisesRegex(Trouble, "one job"):
                    self.do(name)
            with patch.object(fullshift, "ask", return_value=(200, {"token": self.fullshift.token, "shifts": True, "job": "FS-ABCDEF123456"})):
                with self.assertRaisesRegex(Trouble, "another job"):
                    self.do("fullshift.connect", code=self.fullshift.code)
        self.assertEqual(fullshift.link(self.station)["job"], "FS-123456789ABC")

    def test_managed_photos_expire_even_when_offline_and_report_the_final_number(self):
        from station import retention
        self.managed()
        name = "FS-123456789ABC"
        with self.station.edit() as facts:
            facts.update(name=name, v2_retention=1)
        self.station.memory["shift_end"] = time.time()+60
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=name):
            run = self.run_once("work")
            folder = runs.folder(self.station, run)
            row = runs.read(self.station, run)
            self.assertEqual(row["v2_job"], name)
            self.assertEqual(row["sent"]["number"], 1)
            self.assertGreater(row["v2_until"], time.time()+86300)
            retention.expire(self.station)
            self.assertEqual(len(list(folder.glob("*.jpg"))), 4)
            outside = folder / "operator.jpg"
            outside.write_bytes(b"unrelated")
            runs.edit(self.station, run, lambda r: r.update(v2_until=1))
            self.assertEqual(runs.pictures(runs.read(self.station, run)), [])
            self.assertFalse(fullshift.unsent(self.station))
            retention.expire(self.station)
            self.assertEqual(list(folder.glob("*.jpg")), [outside])
            self.assertTrue(runs.read(self.station, run)["refused"])
            # Old non-managed examples are not retroactively changed.
            self.assertTrue(fullshift.setup(self.station)["practice"])
            with patch.object(fullshift, "ask", return_value=(200, {"monitoring": True, "until": (time.time()+60)*1000})) as call:
                checkin.check_in(self.station)
            self.assertEqual(call.call_args.args[3]["last"], 1)
            self.assertEqual(call.call_args.args[3]["queued"], 0)
            self.assertEqual(runs.read(self.station, self.run_once("work"))["sent"]["number"], 2)

    def test_expiration_preserves_changed_symlinked_and_unmanaged_files(self):
        from station import retention
        self.examples()
        name = "FS-123456789ABC"
        with self.station.edit() as facts:
            facts.update(name=name, v2_retention=1)
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=name):
            run = self.run_once("practice")
            folder = runs.folder(self.station, run)
            runs.edit(self.station, run, lambda r: r.update(v2_until=1))
            archived = self.station.home / "older" / run
            archived.parent.mkdir(exist_ok=True)
            folder.rename(archived)
            first, second, *_ = sorted(archived.glob("*.jpg"))
            first.write_bytes(b"edited")
            if os.name != "nt":
                outside = self.temp / "unrelated"
                second.rename(outside)
                second.symlink_to(outside)
        retention.expire(self.station)
        self.assertEqual(len(list(archived.glob("*.jpg"))), 4)
        with patch.dict(os.environ, FULLSHIFT_MANAGED_JOB=name):
            retention.expire(self.station)
            self.assertEqual(first.read_bytes(), b"edited")
            if os.name != "nt":
                self.assertTrue(second.is_symlink())
                self.assertTrue(outside.is_file())
            self.assertEqual(len(list(archived.glob("*.jpg"))), 1 if os.name == "nt" else 2)
            self.assertIn("inaccessible", self.station.history()[-1]["what"])
