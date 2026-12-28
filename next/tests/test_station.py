"""Setting up, taking the photos, and getting every one of them to Fullshift."""
import errno
import json
import threading
import time
import unittest
from unittest import mock

from station import api, files, fullshift, runs, server
from station.files import Trouble
from tests.bench import Bench, Fullshift


class Setup(Bench):
    def test_persistent_local_replies_do_not_wait_for_a_second_small_write(self):
        from http.client import HTTPConnection
        import socket

        options = []

        class Handler(server.Handler):
            def setup(self):
                super().setup()
                options.append(self.connection.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))

        web = server.Server(("127.0.0.1", 0), Handler)
        self.addCleanup(web.server_close)
        web.app = api.running
        worker = threading.Thread(target=web.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(web.shutdown)
        port = web.server_address[1]
        line = HTTPConnection("127.0.0.1", port, timeout=5)
        self.addCleanup(line.close)
        headers = {"X-Station": server.word(web.app.key, "page", web.app.run, port)}

        def read(method, path):
            line.request(method, path, headers=headers)
            response = line.getresponse()
            self.assertEqual(response.status, 200)
            value = response.read()
            self.assertEqual(len(value), 0 if method == "HEAD" else int(response.getheader("Content-Length")))
            return value

        self.assertIn("it", json.loads(read("GET", "/alive")))
        self.assertIn("n", json.loads(read("GET", "/api/state")))
        read("HEAD", "/eyes.js")
        self.assertEqual(read("GET", "/eyes.js"), (server.place.ROOT / "web" / "eyes.js").read_bytes())
        self.assertIn("it", json.loads(read("GET", "/alive")))
        self.assertEqual(len(options), 1)
        self.assertTrue(options[0])

    def test_one_step_after_the_other(self):
        away = Fullshift(self)
        self.assertEqual(self.look("step"), "cameras")
        self.cameras()
        self.assertEqual(self.look("step"), "job")
        self.job()
        self.assertEqual(self.look("step"), "practice")
        self.run_once("practice", pauses=[1.2, 6.4])
        self.assertIsNone(self.look("fullshift")["setup"]["mistake"])
        self.assertEqual(self.look("step"), "connect")
        with self.assertRaisesRegex(Trouble, "does not work any more"):
            self.do("fullshift.connect", code="FFFF FFFF FFFF FFFF")
        self.do("fullshift.connect", code="0123-4567-89ab-cdef")
        self.assertEqual(self.look("step"), "testing")
        self.send()
        self.assertEqual(self.look("step"), "watch")
        self.assertEqual(self.look("fullshift")["setup"]["longest_pause_s"], 6.4)
        sent = away.setups[1]
        self.assertEqual(sent["job"]["title"], "Stack all the cubes into one tower")
        self.assertIn("one tower", sent["job"]["finished"])
        self.assertIn("left over", sent["job"]["not_counted"])
        self.assertEqual([[one["camera"] for one in photos] for photos in (sent["before"], sent["finished"], *sent["unfinished"])], [["above", "side"]] * 2)
        self.assertEqual(sent["unfinished"],[])

    def test_a_practice_run_that_failed_is_the_mistake(self):
        self.cameras()
        self.job()
        run = self.do("run.start", kind="practice")["run"]
        for role in ("above", "side"):
            self.do("run.photo", run=run, when="after", camera=role, data=b"\xff\xd8\xff fallen " + role.encode())
        self.do("run.finish", run=run, kind="mistake")
        self.assertEqual(self.look("step"), "practice")
        self.run_once("practice")
        self.assertEqual(self.look("step"), "connect")

    def test_an_example_needs_every_camera(self):
        self.cameras()
        self.job()
        run = self.do("run.start", kind="practice")["run"]
        self.do("run.photo", run=run, when="after", camera="above", data=b"\xff\xd8\xff only one")
        with self.assertRaisesRegex(Trouble, "gave no photo"):
            self.do("run.finish", run=run)
        self.assertEqual(self.look("step"), "practice")

    def test_photos_that_do_not_show_it_stop_here(self):
        away = Fullshift(self)
        away.ready = False
        self.examples()
        self.do("fullshift.connect", code=away.code)
        self.send()
        self.assertEqual(self.look("step"), "failed")
        self.assertIn("unclear", self.look("fullshift")["setup"]["because"])
        with self.assertRaisesRegex(Trouble, "try the example photos first"):
            self.do("run.start", kind="work")
        away.ready = True
        self.do("setup.again")
        self.assertEqual(self.look("step"), "practice")
        self.run_once("practice")
        self.send()
        self.assertEqual((self.look("step"), sorted(away.setups)), ("watch", [1, 2]))

    def test_other_words_are_tried_on_the_same_photos_and_an_old_job_is_ready_at_once(self):
        self.ready()
        first = self.station.job()
        self.do("job.save", id=first["id"], proof="Every cube is in one tower and the table is empty.")
        self.assertEqual(self.look("step"), "testing")
        self.send()
        self.assertEqual((self.look("step"), self.fullshift.setups[2]["job"]["finished"]), ("watch", "Every cube is in one tower and the table is empty."))
        self.assertEqual(self.fullshift.setups[2]["finished"], self.fullshift.setups[1]["finished"])
        self.job("Put everything on the tray into the bin")
        self.assertEqual(self.look("step"), "practice")
        self.do("job.choose", id=first["id"])
        self.assertEqual(self.look("step"), "watch")
        self.assertEqual(self.look("fullshift")["setup"]["number"], 2)

    def test_another_camera_needs_new_photos(self):
        self.ready()
        self.do("camera.use", cameras=[{"role": "above", "device": "dev-above", "label": "Work camera"}, {"role": "side", "device": "new", "label": "Another one"}])
        self.assertEqual(self.look("step"), "practice")

    def test_a_replacement_does_not_inherit_a_stream_or_an_old_windows_recording(self):
        self.ready()
        before = self.station.views()
        checked = {"side": True, "above": True}
        self.station.memory["commissioning"] = {"checked": checked}
        self.do("camera.state", role="side", state="on", rev=before["side"])
        self.assertEqual(self.station.live["side"], "on")
        self.do("camera.use", cameras=[dict(role="above", device="dev-above", label="Work camera"),
                                        dict(role="side", device="new-side", label="Work camera")])
        current = self.station.views()
        self.assertNotEqual(before["side"], current["side"])
        self.assertEqual(checked, {"above": True})
        self.do("camera.state", role="side", state="on", device="dev-side")
        self.assertNotIn("side", self.station.live)
        self.do("camera.state", role="side", state="on", rev=before["side"])
        self.assertNotIn("side", self.station.live)
        with self.assertRaisesRegex(Trouble, "camera"):
            self.do("run.start", kind="practice", views=before)
        self.do("camera.state", role="side", state="on", rev=current["side"])
        self.assertEqual(self.station.live["side"], "on")
        result = self.do("run.start", kind="practice", views=current)
        self.assertEqual(runs.read(self.station, result["run"])["views"], current)

    def test_an_assignment_changed_during_setup_validation_cannot_start_work(self):
        self.ready()
        from station import fullshift
        passed = fullshift.passed

        def switch(station):
            result = passed(station)
            self.do("camera.use", cameras=[dict(role="above", device="dev-above", label="Work camera")])
            return result

        before = list((self.station.home / "runs").iterdir())
        with mock.patch.object(fullshift, "passed", switch), self.assertRaisesRegex(Trouble, "camera"):
            self.do("run.start", kind="work", views=self.station.views())
        self.assertCountEqual(before, (self.station.home / "runs").iterdir())

    def test_an_old_window_cannot_bring_back_a_removed_camera(self):
        self.ready()
        self.do("camera.state", role="side", state="on")
        self.do("camera.use", cameras=[dict(role="above", device="dev-above", label="Work camera")])
        self.do("camera.state", role="side", state="on")
        self.assertNotIn("side", self.station.live)

    def test_the_same_camera_under_a_new_name_from_the_browser_is_the_same(self):
        self.ready()
        self.do("camera.use", cameras=[{"role": role, "device": "new-" + role, "label": "Work camera", "same": True} for role in ("above", "side")])
        self.assertEqual(self.look("step"), "watch")

    def test_one_camera_has_to_stand_still(self):
        with self.assertRaisesRegex(Trouble, "stand still"):
            self.cameras("robot")


class Shift(Bench):
    def setUp(self):
        super().setUp()
        self.ready()

    def job_done(self, **more):
        return self.run_once("work", **more)

    def test_finished_work_wakes_the_single_sender_even_during_a_slow_receipt(self):
        app = api.running
        started, release, received = threading.Event(), threading.Event(), threading.Event()
        original = fullshift._send_job

        def send(station, link, one, batch):
            if not started.is_set():
                started.set()
                if not release.wait(10):
                    raise AssertionError("The second run could not finish during an upload")
            original(station, link, one, batch)
            if len(self.fullshift.jobs) == 2:
                received.set()

        with mock.patch.object(fullshift, "_send_job", send):
            worker = threading.Thread(target=server._again, args=(app, 600, fullshift.outbox), daemon=True)
            worker.start()
            try:
                self.job_done()
                self.assertTrue(started.wait(3), "The saved job is still waiting for the polling timer")
                self.job_done()
                release.set()
                self.assertTrue(received.wait(3))
            finally:
                release.set()
                app.close()
                worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.look("today")["finished"], 2)
        self.assertEqual([path for method, path in self.fullshift.calls if method == "PUT" and "/jobs/" in path],
                         ["/api/fleet/jobs/1", "/api/fleet/jobs/2"])

    def test_work_does_not_cut_short_the_retry_wait_or_wake_before_commit(self):
        app = api.running
        self.assertFalse(app.upload.is_set())  # practice and setup are not finished work
        run = self.do("run.start", kind="work", tab="one")["run"]
        with mock.patch.object(runs, "write_json", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.do("run.finish", run=run)
        self.assertFalse(app.upload.is_set())
        self.station.memory["later"] = time.monotonic() + 60
        self.do("run.finish", run=run)
        self.assertFalse(app.upload.is_set())
        fullshift.outbox(self.station)
        self.assertEqual(self.fullshift.jobs, {})
        self.send()
        self.assertEqual(self.look("today")["finished"], 1)

    def test_a_job_goes_with_its_photos_and_comes_back_with_an_answer(self):
        self.job_done(when=("before", "during", "after"))
        self.assertEqual(self.look("today")["waiting"], 1)
        self.send()
        sent = self.fullshift.jobs[1]
        self.assertEqual([(one["when"], one["camera"]) for one in sent["photos"]], [(when, role) for when in ("before", "during", "after") for role in ("above", "side")])
        self.assertEqual((sent["setup"], len(sent["unwatched"])), (1, 1))
        self.assertEqual((self.look("today")["finished"], self.look("recent")[0]["because"], self.look("fullshift")["unsent"]), (1, "It shows a tower.", 0))
        self.send()
        self.assertEqual(len([one for one in self.fullshift.calls if one[1].endswith("/jobs/1")]), 1, "sent once is enough")

    def test_no_internet_loses_nothing_and_counts_nothing_twice(self):
        self.fullshift.away = True
        for _ in range(3):
            self.job_done()
        self.send()
        self.send()
        self.assertTrue(self.look("fullshift")["away"])
        self.assertEqual((self.look("fullshift")["unsent"], self.fullshift.jobs), (3, {}))
        self.fullshift.away, self.fullshift.cut = False, True                       # and now the line drops right after the first one was saved
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([1], 3))
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("today")["finished"], self.look("fullshift")["away"]), ([1, 2, 3], 3, None))
        self.assertEqual([one["started"] for one in self.fullshift.jobs.values()], sorted(one["started"] for one in self.fullshift.jobs.values()))

    def test_it_waits_longer_each_time_nobody_answers(self):
        self.fullshift.away = True
        self.job_done()
        self.station.memory["later"] = 0
        waits = []
        for _ in range(8):
            self.send()
            waits.append(round(self.station.memory["later"] - time.monotonic()))
        self.assertEqual(waits, [2, 4, 8, 16, 32, 60, 60, 60])

    def test_a_photo_that_did_not_arrive_goes_again(self):
        self.fullshift.forget = 1
        self.job_done()
        self.send()
        self.assertEqual(self.look("fullshift")["unsent"], 1)
        self.fullshift.forget = 0
        self.send()
        self.assertEqual((self.look("fullshift")["unsent"], sorted(self.fullshift.jobs)), (0, [1]))

    def test_a_sign_in_page_is_not_fullshift(self):
        self.fullshift.page = True
        self.job_done()
        self.send()
        self.assertEqual(self.look("fullshift")["unsent"], 1)

    def test_a_number_that_was_used_is_not_used_again(self):
        self.fullshift.jobs[1] = {"photos": [], "of": "an earlier copy of this folder"}
        self.job_done()
        self.send()
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([1, 2], 0))

    def test_one_that_is_refused_does_not_hold_up_the_rest(self):
        self.fullshift.refuse = (400, {"error": "photos.0.jpeg: Send each photo as a JPEG in base64."})
        self.job_done()
        self.send()
        self.fullshift.refuse = None
        self.job_done()
        self.send()
        self.assertEqual(sorted(self.fullshift.jobs), [2])                           # number 1 stays empty there, so the shift shows that one is missing
        self.assertEqual((self.look("recent")[1]["answer"], self.look("today")["refused"], self.look("today")["waiting"]), ("refused", 1, 0))
        self.assertIn("JPEG", self.look("recent")[1]["because"])

    def test_connected_again_as_another_station(self):
        self.job_done()
        self.send()
        self.fullshift.token = "b" * 64 + "." + "k" * 43
        self.job_done()
        self.send()
        self.assertEqual((self.look("step"), self.look("fullshift")["connected"]), ("connect", False))
        self.fullshift.jobs, self.fullshift.setups = {}, {}
        self.do("fullshift.connect", code=self.fullshift.code)
        self.send()
        self.assertEqual((self.look("step"), sorted(self.fullshift.setups), sorted(self.fullshift.jobs)), ("watch", [1], [1]))

    def test_an_answer_that_comes_later(self):
        self.fullshift.answer = "waiting"
        self.job_done()
        self.send()
        self.assertEqual((self.look("today")["waiting"], self.look("fullshift")["unsent"]), (1, 0))
        self.fullshift.answer = "not finished"
        self.send()
        self.assertEqual(self.look("today")["not finished"], 1)

    def test_each_waiting_job_is_asked_for_in_its_turn(self):
        """The oldest ones may wait for long. That does not hold up the answers to the others."""
        self.fullshift.answer = "waiting"
        for _ in range(12):
            self.job_done()
        self.send()
        old = [self.fullshift.jobs[number] for number in range(1, 7)]
        self.fullshift.answer = lambda job: "waiting" if job in old else "finished"
        for _ in range(3):
            self.fullshift.calls.clear()
            self.send()
            self.assertLessEqual(len([one for one in self.fullshift.calls if one[0] == "GET"]), 5, "only a few at a time")
        self.assertEqual((self.look("today")["finished"], self.look("today")["waiting"]), (6, 6))

    def test_a_job_keeps_the_setup_it_was_watched_with(self):
        self.fullshift.away = True
        self.job_done()
        self.send()
        self.do("job.save", id=self.station.job()["id"], proof="Every cube is in one tower, blue on top.")
        self.fullshift.away = False
        self.send()
        self.assertEqual((sorted(self.fullshift.setups), self.fullshift.jobs[1]["setup"]), ([1, 2], 1))

    def test_a_camera_that_does_not_show_it_any_more_is_said(self):
        self.job_done(unseen=["side", "nonsense"])
        self.send()
        self.assertEqual(self.fullshift.jobs[1]["unseen"], ["side"])

    def test_what_was_no_run_is_taken_away_and_a_finished_one_stays(self):
        run = self.do("run.start", kind="work")["run"]
        self.do("run.drop", run=run)
        self.assertEqual(self.do("run.drop", run=self.job_done()), {"kept": True})
        self.assertEqual(len(self.look("recent")), 1)

    def test_somebody_else_answers(self):
        """The website is put back to an older version, a server in between answers, or another program has the address."""
        self.fullshift.answer = "waiting"
        self.job_done()
        self.send()                                                                  # Fullshift has this one, and has not marked it yet
        for _ in range(4):
            self.job_done()
        for reply in ((404, b"<html>Not found</html>"), (401, b"Unauthorized"), (401, {"error": "Sign in first."}), (400, b"<html>Bad request</html>"), (403, {}), (500, {"error": "Oh."}), (404, {"error": "Not Found"})):
            self.fullshift.refuse = reply
            self.send()
            self.assertEqual((self.look("step"), self.look("today")["refused"], self.look("today")["waiting"]), ("watch", 0, 5), reply)
        self.fullshift.refuse, self.fullshift.answer = None, "finished"
        self.send()
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"], self.look("today")["finished"]), ([1, 2, 3, 4, 5], 0, 5))

    def test_one_that_fullshift_cannot_take_now_does_not_hold_up_the_rest(self):
        self.fullshift.refuse = lambda method, path: (503, {"error": "Try again shortly."}) if path.endswith("/jobs/1") else None
        for _ in range(3):
            self.job_done()
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([2, 3], 1))
        self.fullshift.refuse = None
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([1, 2, 3], 0))
        self.fullshift.refuse = (503, {"error": "Try again shortly."})               # and when it takes none, Station does not try them all
        for _ in range(5):
            self.job_done()
        before = len(self.fullshift.calls)
        self.send()
        self.assertEqual(len(self.fullshift.calls) - before, 3)

    def _managed_outage(self):
        from station import checkin, fullshift
        for _ in range(4):
            self.job_done()
        files.write_json(fullshift._file(self.station), dict(key=self.fullshift.token, shifts=True, job="FS-123456789ABC"), private=True)
        self.fullshift.refuse = (503, {})
        checkin.check_in(self.station)
        self.assertTrue(self.station.memory["unreachable"])

    def _tried(self):
        before = len(self.fullshift.calls)
        self.send()
        return [int(path.rsplit("/", 1)[-1]) for method, path in self.fullshift.calls[before:] if method == "PUT"]

    def test_limit_repeated_photos_only_while_both_services_are_down(self):
        from station import checkin
        self._managed_outage()
        self.assertEqual(self._tried(), [1, 2, 3])
        self.assertEqual(self._tried(), [1])
        self.assertEqual(self._tried(), [1, 2, 3], "periodically retry the full batch even without a heartbeat")
        self.assertEqual(self.look("fullshift")["unsent"], 4)
        self.fullshift.refuse = lambda method, path: (200, {}) if path.endswith("/live") else (503, {}) if path.endswith("/jobs/1") else None
        checkin.check_in(self.station)
        self.assertEqual(self._tried(), [1, 2, 3, 4])
        self.assertEqual(sorted(self.fullshift.jobs), [2, 3, 4])
        self.fullshift.refuse = None
        self.assertEqual(self._tried(), [1])
        self.assertEqual(self.look("today")["finished"], 4)

    def test_near_expiry_records_keep_every_opportunity_to_send(self):
        from station import fullshift
        self._managed_outage()
        self.assertEqual(self._tried(), [1, 2, 3])
        second = fullshift.unsent(self.station)[1]["run"]
        runs.edit(self.station, second, lambda one: one.update(v2_until=int(time.time())+45))
        self.fullshift.refuse = lambda method, path: (503, {}) if path.endswith("/jobs/1") else None
        self.assertEqual(self._tried(), [1, 2, 3, 4])
        self.assertEqual(sorted(self.fullshift.jobs), [2, 3, 4])

    def test_connection_can_recover_before_the_next_check_in(self):
        self._managed_outage()
        self.assertEqual(self._tried(), [1, 2, 3])
        self.fullshift.refuse = None
        self.assertEqual(self._tried(), [1, 2, 3, 4])
        self.assertEqual(self.look("fullshift")["unsent"], 0)

    def test_unrelated_or_mixed_failures_still_try_the_other_photos(self):
        self._managed_outage()
        self.fullshift.refuse = lambda method, path: (429 if path.endswith("/jobs/2") else 503, {})
        self.assertEqual(self._tried(), [1, 2, 3])
        self.assertEqual(self._tried(), [1, 2, 3])
        self.fullshift.refuse = (504, {})
        self.assertEqual(self._tried(), [1, 2, 3])
        self.fullshift.refuse = lambda method, path: (200, {}) if path.endswith("/live") else (429, {}) if path.endswith("/jobs/1") else None
        self.assertEqual(self._tried(), [1, 2, 3, 4])

    def test_a_wrong_code_and_no_answer_are_two_things(self):
        for reply, words in (((503, b"")), "does not answer"), (None, "does not work any more"):
            with mock.patch.object(self.fullshift, "take", (lambda *call: reply) if reply else self.fullshift.take), self.assertRaisesRegex(Trouble, words):
                self.do("fullshift.connect", code="FFFF FFFF FFFF FFFF")
        self.assertEqual(self.look("step"), "watch", "the key it has stays")


class Clock:
    """Stands in for the clocks of this computer. They only go on when the test says so."""

    def __init__(self):
        self.began, self.own = float(int(time.time()) + 1000), time.monotonic()
        self.at = self.began

    def time(self):
        return self.at

    def monotonic(self):
        return self.own + self.at - self.began


class Watched(Bench):
    """The times nobody watched. Each finished job tells the ones since the job before."""

    def setUp(self):
        super().setUp()
        self.ready()
        self.clock = Clock()
        for name, value in (("time", self.clock), ("now", lambda: runs.stamp(self.clock.at))):
            patch = mock.patch.object(runs, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.watch(0)
        self.told()                                                                  # what was before is told
        self.clock.began = self.clock.at
        self.clock.own = time.monotonic()

    def watch(self, seconds, tab="one"):
        """This window looks at the work for so long."""
        for _ in range(0, seconds + 1, 10):
            self.clock.at += 10 if seconds else 0
            api.running.pages[tab] = self.clock.monotonic()
            self.assertTrue(self.do("watch.look", tab=tab)["mine"])

    def told(self, tab="one"):
        """One more job, and the times nobody watched that go with it, in seconds of this test."""
        self.run_once("work", tab=tab)
        self.send()
        return [tuple(round(runs.moment(one[end]) - self.clock.began) for end in ("from", "to")) for one in self.fullshift.jobs[max(self.fullshift.jobs)].get("unwatched", [])]

    def test_waking_and_the_camera_reporting_the_same_gap_saves_it_once(self):
        start = runs.stamp(self.clock.began)
        self.clock.at += 3810
        self.watch(0)
        with mock.patch.object(runs, "write_json", wraps=runs.write_json) as write:
            self.assertTrue(self.do("watch.look", tab="one", since=start,
                                    delayed={"count": 1, "worst": 3810000})["mine"])
        self.assertEqual(self.told(), [(0, 3810)])
        self.assertFalse(any(call.args[0].name == ".unwatched.json" for call in write.call_args_list))
        self.assertEqual(self.told(), [])

    def test_an_unreadable_gap_list_is_not_replaced_with_only_the_latest_interval(self):
        first = {"from": runs.stamp(self.clock.began+1), "to": runs.stamp(self.clock.began+15)}
        other = dict(first, to=runs.stamp(self.clock.began+17))
        runs.tell(self.station, first)
        with mock.patch("builtins.open", side_effect=OSError(errno.EIO, "temporary read problem")):
            with self.assertRaises(OSError):
                runs.tell(self.station, other)
        self.assertEqual(runs.untold(self.station), [first])

    def test_distinct_unwatched_intervals_survive_duplicate_notifications(self):
        first = {"from": runs.stamp(self.clock.began+1), "to": runs.stamp(self.clock.began+15)}
        other = dict(first, to=runs.stamp(self.clock.began+17))
        runs.tell(self.station, first)
        runs.tell(self.station, first, other)
        self.assertEqual(self.told(), [(1, 15), (1, 17)])

    def test_only_the_watching_tab_reports_delayed_samples(self):
        def delays():
            return [r["intervals"] for r in self.station.history() if r.get("what") == "Camera sampling was delayed."]

        for invalid in (True, -1, "3", 3.5):
            self.do("watch.look", tab="one", delayed={"worst": 880, "count": invalid})
        self.do("watch.look", tab="two", delayed={"worst": 980, "count": 7})
        self.do("watch.look", tab="one", delayed={"worst": 880, "count": 2})
        self.assertEqual(delays(), [2])
        self.assertEqual(self.told(), [])
        self.do("page.bye", tab="one", delayed={"worst": 720, "count": 1})
        self.assertEqual(delays(), [2, 1])

    def test_nothing_is_said_when_somebody_always_watched(self):
        self.watch(100)
        self.assertEqual(self.told(), [])

    def test_closed_for_a_while_and_more_than_once(self):
        self.watch(90)                                                               # until 100
        self.clock.at += 500
        self.watch(40)                                                               # 610 to 650
        self.do("page.bye", tab="one")
        api.running = server.App(self.station.home)                                  # and the computer was started again
        self.addCleanup(setattr, api, "running", None)
        self.station = api.running.station
        self.clock.at += 3000
        self.watch(10, "two")                                                        # from 3660
        self.assertEqual(self.told("two"), [(100, 610), (650, 3660)])
        self.assertEqual(self.told("two"), [], "each of them is told once")

    def test_no_camera_showed_the_work(self):
        """The window says since when, with its next look. It is told however short it was, and also when the next job began before that look arrived."""
        at = lambda seconds: runs.stamp(self.clock.began + seconds)                   # noqa: E731
        self.watch(10)                                                               # until 20
        self.clock.at += 15
        self.do("watch.look", tab="one", since=at(23))
        self.assertEqual(self.told(), [(20, 35)])
        self.clock.at += 15
        run = self.do("run.start", kind="work", tab="one")["run"]
        self.do("watch.look", tab="one", since=at(40))
        self.do("run.finish", run=run)
        self.send()
        self.assertEqual([(one["from"], one["to"]) for one in self.fullshift.jobs[max(self.fullshift.jobs)]["unwatched"]], [(at(40), at(50))])
        self.clock.at += 60
        self.watch(0, "two")
        self.assertEqual(self.told("two"), [(50, 110)])
        self.do("page.bye", tab="two")
        self.do("watch.look", tab="one", since=at(60))
        self.assertEqual(self.told(), [], "the other window watched meanwhile")

    def test_the_page_is_loaded_again(self):
        """The window says goodbye, and the next one watches before the 40 seconds are over. The time between them is told, and also what the first one had not told yet."""
        at = lambda seconds: runs.stamp(self.clock.began + seconds)                   # noqa: E731
        self.watch(10)                                                               # until 20
        self.clock.at += 5
        self.do("page.bye", tab="one")
        self.clock.at += 4
        self.watch(0, "two")
        self.assertEqual(self.told("two"), [(25, 29)])
        self.watch(10, "two")                                                        # until 49
        self.clock.at += 15
        self.do("page.bye", tab="two", since=at(52))
        self.clock.at += 4
        self.watch(0, "three")
        self.assertEqual(self.told("three"), [(52, 68)])
        self.clock.at += 5
        self.do("page.bye", tab="two", since=at(70))
        self.watch(0, "three")
        self.assertEqual(self.told("three"), [], "that one had not watched for long")

    def test_the_first_day(self):
        (self.station.home / "runs" / ".watched").unlink()
        self.station.memory.clear()
        self.clock.at += 100
        self.watch(0)
        (since, first), = self.told()
        self.assertEqual((first, since < -20 * 365 * 86400), (100, True), "before the first look nobody ever watched")

    def test_old_jobs_move_out_of_the_way(self):
        def job(answer="finished"):
            self.clock.at += 60
            self.fullshift.answer = answer
            run = self.run_once("work")
            self.send()
            return run
        here = lambda: [one["run"] for one in runs.work(self.station)]                # noqa: E731
        first, days, examples = here(), 86400, [one["run"] for one in runs.everything(self.station) if one["kind"] != "work"]
        marked = first + [job() for _ in range(42)]
        waiting = job("waiting")
        cut = self.do("run.start", kind="work", tab="gone")["run"]
        self.clock.at += 60
        runs.settle(self.station)
        self.clock.at += 1.9 * days
        runs.tidy(self.station)
        self.assertEqual(here(), [*marked, waiting], "two days they stay")
        self.clock.at += 0.2 * days
        runs.tidy(self.station)
        self.assertEqual(here(), [*marked[4:], waiting])
        self.assertEqual([one["run"] for one in runs.everything(self.station) if one["kind"] != "work"], examples)
        self.assertEqual(sorted(one.name for one in (self.station.home / "older").iterdir()), sorted([*marked[:4], cut]))
        self.assertEqual(len(list((self.station.home / "older" / marked[0]).glob("*.jpg"))), 4, "with all their photos")
        job()
        self.assertEqual(max(self.fullshift.jobs), 45, "the numbers go on")
        for run in marked[4:6]:                                                       # one that never reached Fullshift stays, however old it is
            runs.edit(self.station, run, lambda one: one.update(kept=None))
        self.fullshift.away = True
        for _ in range(5):
            job()
        self.clock.at += 9 * days
        runs.tidy(self.station)
        self.assertEqual(here()[:3], [*marked[4:6], marked[10]])

    def test_a_job_that_was_cut_off(self):
        """The window is closed in the middle of it, or breaks, or the page gives it up. Whoever goes on watching, nobody saw how it ended."""
        self.watch(40)                                                               # until 50
        for how, ends in (("closed", 20), ("broken", 50), ("given up", 20)):
            with self.subTest(how):
                began = round(self.clock.at - self.clock.began)
                run = self.do("run.start", kind="work", tab="one")["run"]
                self.watch(10)
                if how == "closed":
                    self.do("page.bye", tab="one")
                    runs.settle(self.station)
                elif how == "broken":
                    self.clock.at += 50 - 20
                    self.assertFalse(self.do("watch.look", tab="two")["mine"], "it may still be there")
                    runs.settle(self.station)
                    self.assertEqual(runs.read(self.station, run)["state"], "running")
                    self.clock.at += 20
                    runs.settle(self.station)
                    ends = 70
                else:
                    self.do("run.drop", run=run)
                self.watch(0, "two" if how == "broken" else "one")
                self.assertEqual(self.told(), [(began, began + ends)])
                self.assertEqual(len([one for one in runs.everything(self.station) if one["state"] == "running"]), 0)
                self.clock.at += 60
                self.watch(0)
                self.told()

    def test_a_job_that_is_lost_while_the_next_one_goes(self):
        """The robot goes on at once, and only then it turns out that the photos of the one before could not be saved."""
        self.watch(10)
        lost = self.do("run.start", kind="work", tab="one")["run"]                    # at 20
        self.watch(10)
        after = self.do("run.start", kind="work", tab="one")["run"]                   # at 40
        self.clock.at += 5
        self.do("run.drop", run=lost)
        self.clock.at += 5
        self.do("run.finish", run=after)
        self.send()
        self.assertEqual([(one["from"], one["to"]) for one in self.fullshift.jobs[max(self.fullshift.jobs)]["unwatched"]], [(runs.stamp(self.clock.began + 20), runs.stamp(self.clock.began + 45))])
        self.assertEqual(self.told(), [], "and only once")

    def test_a_finished_job_whose_file_is_damaged(self):
        """It cannot be sent any more. That is told as a time nobody watched, and its photos are kept."""
        self.fullshift.away = True
        run = self.run_once("work")
        home, began = self.station.home / "runs" / run, runs.moment(runs.read(self.station, self.run_once("work"))["started"])
        (home / "run.json").write_text("{", encoding="utf-8")
        self.fullshift.away = False
        self.send()
        runs.settle(self.station)
        self.assertFalse(home.exists())
        self.assertEqual(len(list((self.station.home / "older" / run).glob("*.jpg"))), 4)
        self.assertIn(run, self.station.history()[-1]["what"])
        self.run_once("work")
        self.send()
        (gap,) = self.fullshift.jobs[max(self.fullshift.jobs)]["unwatched"]
        self.assertLessEqual(runs.moment(gap["from"]), time.time())
        self.assertGreater(runs.moment(gap["to"]), runs.moment(gap["from"]))

    def test_what_a_refused_job_told_is_told_by_the_next_one(self):
        self.clock.at += 500
        self.watch(0)
        self.fullshift.refuse = lambda method, path: (400, {"error": "No."}) if "/jobs/" in path else None
        self.run_once("work")
        self.send()
        self.fullshift.refuse = None
        self.assertEqual(len(self.told()), 1)

    def test_a_window_that_closes_only_ends_its_own_job(self):
        self.do("run.start", kind="work", tab="one")
        self.do("page.bye", tab="two")
        self.assertEqual([one["state"] for one in runs.everything(self.station) if one["kind"] == "work"][-1:], ["running"])

    def test_one_window_watches(self):
        api.running.pages["two"] = self.clock.monotonic()
        self.assertFalse(self.do("watch.look", tab="two")["mine"])
        self.do("page.bye", tab="one")
        self.assertTrue(self.do("watch.look", tab="two")["mine"])
        self.assertEqual((self.look("watch"), self.told("two")), ({"tab": "two"}, []))

    def test_reload_without_goodbye_reports_from_the_last_confirmed_look(self):
        """A browser can discard both the old long poll and its final pagehide request."""
        self.watch(10)                                      # last confirmed look at 20
        self.clock.at += 7
        api.running.pages.pop("one")
        self.watch(0, "two")                                # takeover before the 40 s watch timeout
        self.assertEqual(self.told("two"), [(20, 27)])
        self.do("page.bye", tab="one")                       # the late close cannot affect the new owner
        self.assertEqual(self.look("watch"), {"tab": "two"})
        self.assertEqual(self.told("two"), [])

    def test_replacing_a_dead_tab_within_the_same_second_adds_no_empty_gap(self):
        api.running.pages.pop("one")
        self.watch(0, "two")
        self.assertEqual(self.told("two"), [])

    def test_a_window_that_said_goodbye_does_not_come_back(self):
        """Its last question is still open when it closes. The answer to that must not count as a sign of life."""
        from http.client import HTTPConnection
        up = threading.Event()
        there = {}
        def ready(app, base):                                                        # noqa: E306
            there.update(app=app, port=int(base.rsplit(":", 1)[1]))
            up.set()
        thread = threading.Thread(target=server.serve, kwargs={"home": self.station.home, "port": 0, "ready": ready}, daemon=True)
        thread.start()
        self.assertTrue(up.wait(30))
        self.addCleanup(thread.join, 5)
        self.addCleanup(there["app"].server.shutdown)

        def ask(path, body=None):
            line = HTTPConnection("127.0.0.1", there["port"], timeout=30)
            line.request("POST" if body else "GET", path, body and json.dumps(body), {"X-Station": server.word(there["app"].key, "page", there["app"].run, there["port"]), "Content-Type": "application/json"})
            reply = json.loads(line.getresponse().read())
            line.close()
            return reply
        after = ask("/api/state?tab=old")["n"]
        waiting = threading.Thread(target=ask, args=(f"/api/state?tab=old&after={after}",))
        waiting.start()
        until = time.monotonic() + 5
        while time.monotonic() < until and "old" not in there["app"].pages:
            time.sleep(0.01)
        time.sleep(0.2)
        ask("/api/page.bye", {"tab": "old"})
        waiting.join(30)
        self.assertNotIn("old", there["app"].pages)

    def test_the_disk_is_full(self):
        """Nothing can be saved, so Station does not pretend to watch, and the time is told later."""
        self.watch(40)                                                               # until 50
        full = mock.patch.object(files.tempfile, "mkstemp", side_effect=OSError(errno.ENOSPC, "No space left on device"))
        with full:
            for call, body in (("run.start", {"kind": "work", "tab": "one"}), ("run.drop", {"began": runs.stamp(self.clock.at - 3)}), ("watch.look", {"tab": "one"})):
                with self.assertRaisesRegex(Trouble, "disk is full"):
                    self.do(call, **body)
            self.clock.at += 30
            with self.assertRaisesRegex(Trouble, "disk is full"):
                self.do("watch.look", tab="one")
        self.watch(0)
        self.assertEqual(self.told(), [(47, 80)])
        with full, self.assertRaises(Trouble):
            self.do("run.drop", began=runs.stamp(self.clock.at))
        with full, self.assertRaises(Trouble):
            self.do("watch.look", tab="one")
        self.station.memory.clear()                                                  # somebody starts the computer again, and then makes room
        self.clock.at += 600
        self.watch(0)
        self.assertEqual(self.told(), [(80, 680)])


if __name__ == "__main__":
    unittest.main()
