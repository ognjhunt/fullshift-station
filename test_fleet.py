import base64
import http.client
import json
import os
import sqlite3
import sys
import threading
import unittest
from unittest.mock import patch

import fleet
import fleet_server
import test_fullshift


class Fleet(unittest.TestCase):
    setUp = test_fullshift.Station.setUp
    run_it = test_fullshift.Station.run_it
    finding = test_fullshift.Station.finding
    saved = test_fullshift.Station.saved
    args = ("stack-all-cubes", "2020-01-01", "22:00-06:00")

    def work(self, **kwargs):
        defaults = dict(ended="2020-01-02T02:00:00", attempt="private-id")
        defaults.update(kwargs)
        done = self.run_it("record", said=self.finding(**defaults))
        self.assertEqual(done.returncode, 0, done.stderr)

    def events(self, events):
        path = self.home / "operations" / self.args[0] / "2020-01-01-2200.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(events))

    def preview(self):
        done = self.run_it("fleet", "preview", *self.args)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("private", done.stdout)
        return json.loads(done.stdout)

    def test_overnight_and_event_deduplication(self):
        self.work(verdict="not delivered", facts={"failure_category": "grip", "serial": "private"})
        self.work(attempt="b", verdict="cannot tell")
        self.work(attempt="c", kind="rehearsal")
        self.work(attempt="d", ended="2020-01-02T06:00:00")
        self.work(attempt="e", ended="unknown")
        fault = dict(kind="fault", id="private", at="2020-01-01T22:00:00")
        self.events([fault, fault, dict(kind="intervention", id="x", at="2020-01-02T01:00:00"),
                     dict(kind="downtime", id="a", at="2020-01-01T21:45:00", until="2020-01-01T22:20:00"),
                     dict(kind="downtime", id="b", at="2020-01-01T22:10:00", until="2020-01-01T22:30:00")])
        r = self.preview()
        self.assertEqual(r["day"], "2020-01-01")
        self.assertEqual(r["operations"], dict(fault=1, intervention=1, seconds=1800))
        self.assertEqual(r["causes"], {"grip": 1})
        self.assertEqual((r["delivered"], r["failed"], r["pending"]), (0, 1, 1))

    def test_missing_is_distinct_from_zero_and_invalid(self):
        self.work(verdict="not delivered", facts={"failure_category": "private"})
        r = self.preview()
        self.assertIsNone(r["operations"])
        self.assertEqual(r["causes"], {"unknown": 1})
        self.events([])
        self.assertEqual(self.preview()["operations"]["seconds"], 0)
        self.events([dict(id="x", kind="downtime", at="2020-01-01T23:00:00")])
        self.assertNotEqual(self.run_it("fleet", "preview", *self.args).returncode, 0)

    def test_send_and_correct(self):
        self.work(verdict="cannot tell")
        self.run_it("station", said={"job": self.args[0], "ready": False})
        with fleet_server.HTTPServer(("127.0.0.1", 0), fleet_server.Handler) as server:
            path = str(self.home / "test.sqlite")
            db = fleet_server.database(path)
            token = fleet_server.enroll(db, "Bench <1>")
            db.close()
            server.password = "test"
            def serve():
                server.db = fleet_server.database(path)
                try:
                    server.serve_forever(poll_interval=.05)
                finally:
                    server.db.close()
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                origin = f"http://127.0.0.1:{server.server_port}"
                with patch.dict(os.environ, FLEET_URL=origin, FLEET_TOKEN=token):
                    for _ in range(2):
                        done = self.run_it("fleet", "send", *self.args)
                        self.assertEqual(done.returncode, 0, done.stderr)
                    self.run_it("decide", self.saved()[0]["id"], "delivered", "Ana Silva", "private verification")
                    self.assertEqual(self.run_it("fleet", "send", *self.args).returncode, 0)
                fleet.send(origin, token, {"state": "idle", "current": self.preview()}, "/live")
                with self.assertRaisesRegex(ValueError, "400"):
                    fleet.send(origin, token, {"state": "fault", "current": None, "photo": "private"}, "/live")
                with sqlite3.connect(path) as reader:
                    row, = fleet_server.fleet_rows(reader)
                    self.assertEqual(row["live"]["state"], "idle")
                    self.assertEqual(len(row["history"]), 1)
                    self.assertNotIn(token, json.dumps(row))
                    only, = reader.execute("select report from shifts").fetchall()
                    self.assertEqual(json.loads(only[0])["delivered"], 1)
                    self.assertNotIn("private", only[0])
                    fleet_server.enroll(reader, "Other")
                reader.close()
                with self.assertRaisesRegex(ValueError, "401"):
                    fleet.send(origin, "invalid", {})
                with self.assertRaisesRegex(ValueError, "400"):
                    fleet.send(origin, token, dict(self.preview(), extra="private"))
                for auth, status in [("Bearer " + token, 401), ("Basic " + base64.b64encode(b"fleet:test").decode(), 200)]:
                    client = http.client.HTTPConnection("127.0.0.1", server.server_port)
                    client.request("GET", "/", headers={"Authorization": auth})
                    response = client.getresponse()
                    self.assertEqual(response.status, status)
                    if status == 200:
                        page = response.read().decode()
                        self.assertIn("Bench &lt;1&gt;", page)
                        self.assertIn("Awaiting first report", page)
                        self.assertIn("arm check", page)
                    client.close()
            finally:
                server.shutdown()
                thread.join()

    def test_plain_http_rejected_off_machine(self):
        with self.assertRaises(ValueError):
            fleet.send("http://example.org", "secret", {})

    def test_watch_retries_only_until_acknowledged_and_sends_changes(self):
        from unittest.mock import Mock
        station = Mock()
        station.jobs.return_value = [self.args[0]]
        original = {"day": "2020-01-01", "pending": 1}
        corrected = dict(original, pending=0)
        with patch.dict(os.environ, FLEET_URL="https://example.org", FLEET_TOKEN="secret"), \
                patch("fleet.reports", side_effect=[[original], [original], [original], [corrected]]), \
                patch("fleet.send", side_effect=[OSError("offline"), None, None]) as post, \
                patch("fleet.time.sleep", side_effect=[None, None, None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                fleet.run(station, ["watch", *self.args])
            self.assertEqual([c.args[2] for c in post.call_args_list], [original, original, corrected])

    def test_current_shift_and_stale_controller(self):
        from datetime import datetime, timedelta
        import runpy
        import types
        self.work()
        self.work(attempt="later", ended="2020-01-02T05:00:00")
        with patch.dict(os.environ, FULLSHIFT_HOME=str(self.home)), patch.object(sys, "argv", ["fullshift", "count"]):
            station = types.SimpleNamespace(**runpy.run_path(str(test_fullshift.HERE / "fullshift")))
        now = datetime(2020, 1, 2, 3).astimezone()
        args = station, self.args[0], datetime(2020, 1, 1).date(), self.args[2]
        r = fleet.heartbeat(*args, now)
        self.assertEqual(r["current"]["delivered"], 1)
        self.assertEqual(r["state"], "unknown")
        self.events([])
        status = self.home / "operations" / self.args[0] / "status.json"
        status.write_text(json.dumps({"at": now.isoformat(), "state": "fault"}))
        self.assertEqual(fleet.heartbeat(*args, now)["state"], "fault")
        self.assertEqual(fleet.heartbeat(*args, now + timedelta(seconds=90))["state"], "unknown")
        self.assertIsNone(fleet.heartbeat(*args, now + timedelta(hours=3))["current"])

    def test_hosted_live_uses_the_same_ai_summaries_as_desktop(self):
        from datetime import datetime
        from unittest.mock import Mock
        import monitor
        self.work()
        (self.home / "ai.csv").write_text("attempt," + monitor.AI_FIELDS.replace(" ", ",") +
                                          "\nprivate-id,Lab,Arm,2,1,0,80,0.015,0,0\n")
        station = Mock(HOME=self.home)
        station.jobs.return_value = [self.args[0]]
        station.now.side_effect = [datetime(2020, 1, 2, h).astimezone() for h in (3, 7)]
        with patch.dict(os.environ, FLEET_URL=fleet.HOSTED, FLEET_TOKEN="secret"), \
                patch("fleet.send") as post, patch("fleet.time.sleep", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                fleet.run(station, ["live", *self.args])
        usage = post.call_args_list[0].args[2]["current"]["ai"]
        self.assertEqual(usage["micros"], 15000)
        self.assertEqual(post.call_args.args[2]["ai"], usage)
        self.assertNotIn("private-id", str(post.call_args_list))

    def test_failed_pairing_save_does_not_leave_a_token_in_scratch(self):
        from datetime import datetime
        from unittest.mock import Mock, patch
        station = Mock(HOME=self.home)
        station.latest_station.return_value = {"job": {"id": self.args[0]}}
        station.jobs.return_value = [self.args[0]]
        station.now.return_value = datetime(2020, 1, 2, 3).astimezone()
        saved = self.home / ".fleet.json"
        saved.write_text('{"token": "previous"}')
        before = set(self.home.iterdir())
        for operation in ("replace", "utime"):
            station.stop.reset_mock()
            with self.subTest(operation=operation), patch.object(fleet, "pair", return_value="local-test"), \
                    patch("fleet.getpass.getpass", return_value="synthetic"), patch("fleet.run") as run, \
                    patch("builtins.input", side_effect=["22:00-06:00", "y", "n"]), \
                    patch.object(os, operation, side_effect=PermissionError("locked")):
                fleet.connect(station)
                station.stop.assert_called_once()
                run.assert_not_called()
                self.assertEqual(set(self.home.iterdir()), before)
                self.assertEqual(saved.read_text(), '{"token": "previous"}')

    def test_a_new_connection_uses_the_code_submission_time_even_if_the_answer_is_slow(self):
        from datetime import datetime
        from unittest.mock import Mock
        station = Mock(HOME=self.home)
        station.latest_station.return_value = {"job": {"id": self.args[0]}}
        station.jobs.return_value = [self.args[0]]
        station.now.return_value = datetime(2020, 1, 2, 3).astimezone()
        approved = 1_760_000_000
        path = self.home / ".fleet.json"

        def answer(code):
            self.assertEqual(code, "synthetic")
            # A later Stop must not be undone just because the network was slow.
            clock.time_ns.return_value = (approved + 20) * 10**9
            return "local-test"

        with patch.dict(os.environ), patch.object(fleet, "time") as clock, patch("fleet.run") as run, \
                patch("fleet.pair", side_effect=answer), patch("fleet.getpass.getpass", return_value="synthetic"), \
                patch("builtins.input", return_value="22:00-06:00"):
            clock.time_ns.return_value = approved * 10**9
            fleet.connect(station)
            self.assertEqual(path.stat().st_mtime, approved)
            fleet.connect(station, resume=True)
            self.assertEqual(path.stat().st_mtime, approved)
            self.assertEqual(run.call_count, 2)

    def test_connect_and_resume_without_cloud_keys_in_exports(self):
        from datetime import datetime
        from unittest.mock import Mock, patch
        station = Mock(HOME=self.home)
        station.latest_station.return_value = {"job": {"id": self.args[0]}}
        station.jobs.return_value = [self.args[0]]
        station.now.return_value = datetime(2020, 1, 2, 3).astimezone()
        connection = Mock()
        response = connection.getresponse.return_value
        response.status = 200
        token = "a"*64 + "." + "b"*43
        response.read.return_value = json.dumps({"token": token}).encode()
        with patch.dict(os.environ), patch("fleet.http.client.HTTPSConnection",return_value=connection), \
                patch("fleet.getpass.getpass",return_value="0123-4567-89ab-cdef"), \
                patch("builtins.input",return_value="22:00-06:00"), patch("fleet.run") as run:
            fleet.connect(station)
            self.assertEqual(connection.request.call_args.args[1], "/api/fleet/pair")
            self.assertEqual(os.environ["FLEET_TOKEN"],token)
            self.assertEqual(run.call_args.args[1],["live",self.args[0],"2020-01-01","22:00-06:00"])
            del os.environ["FLEET_TOKEN"]
            fleet.connect(station, resume=True)
            self.assertEqual(os.environ["FLEET_TOKEN"],token)
            connection.request.assert_called_once()
            self.assertNotIn("0123", (self.home/".fleet.json").read_text())
        self.assertEqual(self.run_it("pack").returncode,0)
        import zipfile
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            self.assertNotIn(".fleet.json",archive.namelist())

    def test_one_yes_covers_cameras_and_trouble_and_says_what_is_never_sent(self):
        from datetime import datetime
        from unittest.mock import Mock
        station = Mock(HOME=self.home)
        station.latest_station.return_value = {"job": {"id": self.args[0]}}
        station.jobs.return_value = [self.args[0]]
        station.now.return_value = datetime(2020, 1, 2, 3).astimezone()
        for answer, yes in (("y", True), ("", False), ("no", False), ("22:00-06:00", False)):
            asked = []

            def ask(question):
                asked.append(question)
                return "y" if "Replace" in question else answer if "Include" in question else "22:00-06:00"
            with patch.dict(os.environ), patch("fleet.pair", return_value="a.b"), patch("fleet.getpass.getpass", return_value="code"), \
                    patch("builtins.input", side_effect=ask), patch("fleet.run") as run, patch("builtins.print") as said:
                fleet.connect(station)
                fleet.connect(station, resume=True)
            kept = json.loads((self.home / ".fleet.json").read_text())
            self.assertEqual((kept["cameraAlerts"], kept["watch"]), (yes, yes))
            self.assertEqual([call.kwargs for call in run.call_args_list], [dict(camera_alerts=yes, trouble=yes)] * 2)
            self.assertEqual(sum("Include" in question for question in asked), 1)
            words = "\n".join(str(call.args[0]) for call in said.call_args_list)
            self.assertIn("Never sent: pictures, names, phone numbers, order IDs, robot logs", words)
        # A connection from before the watch was never asked, so nothing about trouble leaves with it.
        (self.home / ".fleet.json").write_text(json.dumps({key: value for key, value in dict(kept, cameraAlerts=True).items() if key != "watch"}))
        with patch.dict(os.environ), patch("fleet.run") as run:
            fleet.connect(station, resume=True)
        self.assertEqual(run.call_args.kwargs, dict(camera_alerts=True, trouble=False))

    def run_live(self, answers, trouble, hours=(7,), url=None):
        """`fullshift fleet live` on records alone, one pass for each hour. Returns what was sent: [(path, body)]."""
        import runpy
        import types
        from datetime import datetime
        with patch.dict(os.environ, FULLSHIFT_HOME=str(self.home)), patch.object(sys, "argv", ["fullshift", "count"]), patch("builtins.print"):
            station = types.SimpleNamespace(**runpy.run_path(str(test_fullshift.HERE / "fullshift")))
        clock = iter([datetime(2020, 1, 2, hour).astimezone() for hour in hours for _ in range(2)])
        station.now = lambda: next(clock)
        with patch.dict(os.environ, FLEET_URL=url or fleet.HOSTED, FLEET_TOKEN="secret"), patch("fleet.send", side_effect=answers) as post, \
                patch("fleet.time.sleep", side_effect=[None] * (len(hours) - 1) + [KeyboardInterrupt]), patch("sys.stderr"):
            with self.assertRaises(KeyboardInterrupt):
                fleet.run(station, ["live", *self.args], trouble=trouble)
        return [(call.args[3], call.args[2]) for call in post.call_args_list]

    def test_a_refused_moment_does_not_hold_back_finished_shifts(self):
        def answers(url, token, body, endpoint):
            if endpoint == "/live":
                raise fleet.Refused(400)
        self.work()
        self.assertEqual([path for path, _ in self.run_live(answers, False)], ["/live", "/shifts"])

    def test_a_shift_settled_with_other_numbers_does_not_hold_back_the_ones_before_it(self):
        def answers(url, token, body, endpoint):
            if body.get("day") == "2020-01-01":
                raise fleet.Refused(409)
        self.work()
        self.work(attempt="earlier", ended="2019-12-31T02:00:00")
        self.args = self.args[0], "2019-12-01", self.args[2]
        days = [body.get("day") for path, body in self.run_live(answers, False) if path == "/shifts"]
        self.assertEqual(sorted(days), ["2019-12-30", "2020-01-01"])

    def test_records_alone_send_the_watch_only_after_a_yes(self):
        facts = {"needed": None, "alone": 1, "by_person": 0, "held": 0, "help": None, "time": None, "back": None}
        self.work()
        with patch("share.facts", return_value=facts):
            for trouble, there in ((False, False), (True, True)):
                sent = self.run_live(None, trouble, hours=(3, 7, 8))
                self.assertEqual([path for path, _ in sent], ["/live", "/live", "/shifts", "/live"])
                self.assertEqual(["watch" in (body.get("current") or body) for _, body in sent], [there, False, there, False])
                self.assertTrue(fleet_server.validate(sent[2][1]))

            def older(url, token, body, endpoint):
                if "watch" in (body.get("current") or body):
                    raise fleet.Refused(400)
            sent = self.run_live(older, True, hours=(3, 7, 8))
            self.assertEqual([path for path, _ in sent], ["/live", "/live", "/live", "/shifts", "/live"])
            self.assertEqual(sum("watch" in (body.get("current") or body) for _, body in sent), 1)
        with patch("share.facts", side_effect=ValueError("damaged")):
            self.assertNotIn("watch", self.run_live(None, True)[1][1])

    def test_units_held_or_outside_the_shift_are_not_delivered(self):
        from datetime import datetime, timedelta, timezone
        import incidents
        self.work()
        self.work(attempt="decided")
        self.work(attempt="late", ended="2020-01-02T12:00:00")
        self.assertEqual(self.preview()["delivered"], 2)
        begun = datetime(2020, 1, 2, 1).astimezone(timezone.utc)
        name = incidents.open_incident(self.home, "camera_moved", begun, "It moved.")
        self.assertEqual({key: self.preview()[key] for key in ("delivered", "failed", "pending")}, dict(delivered=0, failed=0, pending=2))
        record, = [one for one in self.saved() if one["attempt"] == "decided"]
        done = self.run_it("decide", record["id"], "delivered", "Ana Silva", "seen on the bench")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual({key: self.preview()[key] for key in ("delivered", "pending")}, dict(delivered=1, pending=1))
        (self.home / "orders.csv").write_text("day,order,status,attempt\n2020-01-01,A,accepted,private-id\n")
        self.assertEqual({key: self.preview()[key] for key in ("delivered", "pending")}, dict(delivered=2, pending=0))
        incidents.add(self.home, name, "false alarm", begun + timedelta(minutes=5), who="person", by="sam", person="sam", why="It had not.")
        (self.home / "orders.csv").unlink()
        self.assertEqual(self.preview()["delivered"], 2)

    def test_a_unit_that_a_person_finished_waits_for_the_site(self):
        self.work(attempt="alone")
        self.work(attempt="helped", facts={"finished_by": "person"})
        self.work(attempt="helped-and-wrong", verdict="not delivered", facts={"finished_by": "person"})
        counts = lambda: tuple(self.preview()[key] for key in ("delivered", "failed", "pending"))
        self.assertEqual(counts(), (1, 1, 1))
        for status, expected in (("accepted", (2, 1, 0)), ("rejected", (1, 1, 1))):
            (self.home / "orders.csv").write_text(f"day,order,status,attempt\n2020-01-01,A,{status},helped\n")
            self.assertEqual(counts(), expected)
        (self.home / "orders.csv").unlink()
        record, = [one for one in self.saved() if one["attempt"] == "helped"]
        self.assertEqual(self.run_it("decide", record["id"], "delivered", "Ana Silva", "seen on the bench").returncode, 0)
        self.assertEqual(counts(), (2, 1, 0))

    def test_a_file_that_is_nested_without_end_is_only_a_damaged_file(self):
        self.work()
        path = self.home / "operations" / self.args[0] / "status.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[" * 200_000)
        with self.assertRaises(ValueError):
            fleet.controller_state(path, None)
        (self.home / "records" / "deep").mkdir()
        (self.home / "records" / "deep" / "record.json").write_text("[" * 200_000)
        done = self.run_it("fleet", "preview", *self.args)
        self.assertEqual((done.returncode, done.stderr.strip()), (1, "fullshift: Unreadable station records. Repair before reporting."))

    def test_a_damaged_key_is_never_shown(self):
        for token in ("secret\nkey", "secret\u00e9", "", None):
            with self.assertRaisesRegex(ValueError, "^The saved connection is damaged") as caught:
                fleet.send("https://example.org", token, {})
            self.assertNotIn("secret", str(caught.exception))

    def test_rejected_pairing(self):
        from unittest.mock import patch
        with patch("fleet.http.client.HTTPSConnection") as client:
            client.return_value.getresponse.return_value.status = 401
            with self.assertRaisesRegex(ValueError, "fresh code"):
                fleet.pair("0123456789abcdef")
