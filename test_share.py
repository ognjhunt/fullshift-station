import http.client
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import common
import fleet
import fleet_server
import incidents
import practice
import rounds
import share
from common import stamp

NOW = datetime(2026, 3, 4, 1, 0).astimezone(common.timezone.utc)
START, END = NOW - timedelta(hours=3), NOW + timedelta(hours=5)
PAIR = {"watch": True, "token": "station-token.never-shown"}


def made(**changes):
    """What work.shift() returns, for a shift with a bit of everything in it."""
    return {"from": stamp(START), "until": stamp(NOW), "help known": True, "held": 4, "needed": 60, "good": 41,
            "seconds": {"working": 7000, "waiting for the site": 600, "idle": 100, "stopped": 900, "by hand": 200, "planned stop": 1800, "not known": 200},
            "units": {"good alone": 38, "good with remote help": 2, "good with hands on": 1, "finished by a person": 2, "not good": 3, "not settled": 5},
            "stepped in": {"at the robot": 2, "from afar": 1, "not said where": 0, "seconds": {"at the robot": 300, "from afar": 40, "not said where": 0}},
            "back to work": {"middle": 420, "longest": 900, "times": 2}, **changes}


class Told(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def now_json(self, at=NOW, **changes):
        common.write(self.root / "watch" / "now.json", {
            "at": stamp(at), "shift": {"start": stamp(START), "end": stamp(END), "state": "on"}, "robot": {"state": "running", "fresh": True, "says": "PRIVATE"},
            "cameras": [], "incidents": [], "last round": None, "stop": None, "so far": {"at": stamp(at), "shift": stamp(START), "facts": made()}, **changes})

    def packet(self, now=NOW):
        body = share.packet(self.root, now)
        if body:
            self.assertTrue(fleet_server.right_now(json.loads(json.dumps(body)), now.timestamp() * 1000), body)
        return body

    def trouble(self, kind="camera_moved", at=NOW, **more):
        return incidents.open_incident(self.root, kind, at, "PRIVATE words", part="PRIVATE-part", **more)


class RightNow(Told):
    def test_a_whole_pretend_night_fits_the_website_and_tells_it_nothing_private(self):
        night = practice.play({"start": "22:00", "hours": 1, "cameras": {"PRIVATE-cam": "fixed", "wrist": "arm"}, "units": 60,
                               "then": [{"at": "0:20", "camera PRIVATE-cam": "moved"}, {"at": "0:30", "sam": "mine"}]}, self.root)
        body = self.packet(night["end"])
        self.assertEqual([(one["kind"], one["step"], one["held"]) for one in body["incidents"]], [("camera_moved", "owned", True)])
        self.assertEqual((body["state"], body["at"]), ("running", int(night["end"].timestamp() * 1000)))
        self.assertGreater(body["held"], 20)
        self.assertEqual({(one["view"], one["state"]) for one in body["cameras"]}, {("other", "trouble"), ("wrist", "fine")})
        self.assertGreater(body["until"], body["at"])
        for private in ("PRIVATE", "sam", "ana", "u1", "Camera", "%"):
            self.assertNotIn(private, json.dumps(body))

    def test_silence_instead_of_an_old_state(self):
        self.assertIsNone(self.packet())
        self.now_json()
        self.assertIsNotNone(self.packet(NOW + timedelta(seconds=180)))
        self.assertIsNone(self.packet(NOW + timedelta(seconds=181)))
        self.assertIsNone(self.packet(NOW - timedelta(minutes=5)))              # this computer's clock was put back

    def test_every_word_comes_from_the_table_and_an_unknown_one_is_unknown(self):
        for robot, word in ((("running", True), "running"), (("idle", True), "paused"), (("by hand", True), "by hand"), (("fault", True), "fault"),
                            (("running", False), "unknown"), (("unknown", True), "unknown"), (("PRIVATE", True), "unknown"), ((None, None), "unknown")):
            self.now_json(robot={"state": robot[0], "fresh": robot[1]})
            self.assertEqual(self.packet()["state"], word, robot)

    def test_no_end_outside_a_shift_or_in_a_planned_stop(self):
        until = lambda **state: (self.now_json(**state), self.packet()["until"])[1]
        on = {"start": stamp(START), "end": stamp(END), "state": "on"}
        self.assertEqual(until(), int(END.timestamp() * 1000))
        self.assertIsNone(until(shift={"start": None, "end": None, "state": "off"}))
        self.assertIsNone(until(shift=dict(on, state="before")))
        self.assertIsNone(until(stop={"from": stamp(NOW), "until": stamp(NOW + timedelta(minutes=5))}))
        self.assertIsNotNone(until(stop={"from": stamp(START), "until": stamp(NOW - timedelta(minutes=5))}))

    def test_incidents_by_urgency_and_how_far_each_one_is(self):
        for number in range(22):
            self.trouble("disk_low", NOW - timedelta(minutes=30 + number))
        self.trouble("robot_by_hand", NOW - timedelta(minutes=9))               # only for the record
        mine = self.trouble("camera_moved", NOW - timedelta(minutes=8))
        door = self.trouble("robot_silent", NOW - timedelta(minutes=7))
        done = self.trouble("camera_missing", NOW - timedelta(minutes=6))
        self.trouble("person_in_area", NOW + timedelta(seconds=4))              # opened by somebody while this turn was running
        incidents.add(self.root, mine, "has it", NOW, who="person", by="PRIVATE", person="PRIVATE")
        incidents.add(self.root, door, "access", NOW, state="asked")
        incidents.add(self.root, done, "fixed", NOW, who="person", by="PRIVATE", what="PRIVATE")
        self.now_json()
        found = self.packet()["incidents"]
        self.assertEqual([(one["kind"], one["step"], one["held"]) for one in found[:4]],
                         [("person_in_area", "open", True), ("camera_moved", "owned", True), ("robot_silent", "open", False), ("camera_missing", "checking", True)])
        self.assertEqual(found[0]["opened"], int(NOW.timestamp() * 1000))
        self.assertEqual(([one["kind"] for one in found[4:]], len(found)), (["disk_low"] * 16, 20))
        incidents.add(self.root, done, "check", NOW, check="fresh picture", passed=True)
        incidents.add(self.root, door, "has it", NOW, who="person", by="PRIVATE", person="PRIVATE")
        steps = {one["id"]: one["step"] for one in self.packet()["incidents"]}
        self.assertEqual((steps[door], done in steps), ("owned", False))

    def test_a_camera_is_fine_only_when_nothing_was_left_open(self):
        def camera(view="overhead", at=NOW, on=(), says=None, **more):
            return dict({"id": f"PRIVATE-{view}", "view": view, "on": None if on is None else list(on), "says": says, "at": at and stamp(at)}, **more)
        common.write(self.root / "watch" / "cameras.json", [{"id": "PRIVATE-front", "mount": "arm"}, "a broken entry"])
        for one, view, state in ((camera(), "overhead", "fine"), (camera("left side", on=["camera_dark"], says="PRIVATE"), "side", "trouble"),
                                 (camera("wrist", says="PRIVATE"), "wrist", "cannot tell"), (camera("wrist", says="PRIVATE", answer="in place"), "wrist", "fine"),
                                 (camera("front"), "wrist", "fine"), (camera("PRIVATE"), "other", "fine"), (camera(None), "other", "fine"),
                                 (camera(at=NOW - timedelta(minutes=4)), "overhead", "cannot tell"), (camera(at=None, on=None), "overhead", "cannot tell")):
            self.now_json(cameras=[one])
            self.assertEqual(self.packet()["cameras"], [{"view": view, "state": state}], one)
        self.now_json(cameras=[camera()] * 14 + [camera("side", on=["camera_moved"], says="PRIVATE")])
        found = self.packet()["cameras"]
        self.assertEqual((len(found), found[0]), (12, {"view": "side", "state": "trouble"}))

    def test_held_is_null_when_nobody_knows(self):
        for so_far, held in (({"facts": made()}, 4), ({"facts": made(held=0)}, 0), (None, None),
                             ({"facts": made(held=0, units=dict.fromkeys(made()["units"], 0))}, None)):
            self.now_json(**{"so far": so_far})
            self.assertEqual(self.packet()["held"], held)

    def test_the_last_round_is_the_last_one_station_made(self):
        def line(at, name, *answers):
            return {"at": stamp(at), "round": name, "items": [{"item": "PRIVATE", "answer": answer, "says": "PRIVATE"} for answer in answers]}
        by_hand = line(NOW, "by hand", rounds.PASSED)
        self.now_json(**{"last round": by_hand})
        self.assertIsNone(self.packet()["round"])
        hourly = line(NOW - timedelta(minutes=20), "hourly", rounds.PASSED, rounds.PASSED, rounds.FAILED, rounds.UNCHECKED)
        for one in (hourly, by_hand):
            common.append(self.root / "watch" / "checks.jsonl", one)
        self.assertEqual(self.packet()["round"], {"at": int((NOW - timedelta(minutes=20)).timestamp() * 1000), "passed": 2, "failed": 1, "unknown": 1})
        self.trouble()
        for spoiled in ({"round": "hourly", "items": []}, {"x": 1}, dict(hourly, at="soon"), dict(hourly, items=None), dict(hourly, items=["x"]), ["x"]):
            self.now_json(**{"last round": spoiled})
            body = self.packet()
            self.assertEqual((body["round"], len(body["incidents"])), (None, 1), spoiled)


class OneShift(Told):
    def test_the_shift_that_is_on(self):
        self.now_json()
        found = share.facts(self.root, START, END, NOW)
        self.assertEqual(found, {
            "needed": 60, "alone": 38, "by_person": 2, "held": 4, "help": {"here": 2, "afar": 1, "unsaid": 0, "seconds": 340},
            "time": {"working": 7000, "site": 600, "idle": 100, "stopped": 900, "by_hand": 200, "planned": 1800, "unknown": 200},
            "back": {"middle": 420, "longest": 900, "times": 2}})
        self.assertTrue(fleet_server.watched(found))
        self.assertIsNone(share.facts(self.root, START - timedelta(hours=1), END, NOW))
        self.assertIsNone(share.facts(self.root, START, END - timedelta(hours=1), NOW))         # other hours on the website than here
        self.assertIsNone(share.facts(self.root, START, END, NOW + timedelta(minutes=4)))       # the watch has gone quiet

    def test_what_could_not_be_known_is_null_and_never_nought(self):
        nothing = dict.fromkeys(made()["seconds"], 0)
        blind = made(**{"help known": False, "stepped in": None, "back to work": None, "needed": None, "seconds": dict(nothing, **{"not known": 9000, "planned stop": 1800})})
        self.now_json(**{"so far": {"shift": stamp(START), "facts": blind}})
        found = share.facts(self.root, START, END, NOW)
        self.assertEqual([found[key] for key in ("needed", "alone", "help", "time", "back")], [None] * 5)
        self.assertTrue(fleet_server.watched(found))
        self.now_json(**{"so far": {"shift": stamp(START), "facts": made(units=dict.fromkeys(made()["units"], 0))}})
        self.assertIsNone(share.facts(self.root, START, END, NOW)["alone"])     # the watch has no unit on record at all
        # A shift that so far was one long agreed stop is known to the second. A number nobody could mean costs only itself.
        odd = made(needed=60.5, seconds=dict(nothing, **{"planned stop": 10800}), **{"back to work": {"middle": -3, "longest": 9, "times": 1}})
        self.now_json(**{"so far": {"shift": stamp(START), "facts": odd}})
        found = share.facts(self.root, START, END, NOW)
        self.assertEqual((found["needed"], found["back"], found["time"]["planned"]), (None, None, 10800))

    def test_a_finished_shift_comes_from_its_newest_sheet(self):
        later, folder = END + timedelta(days=2), self.root / "shifts" / f"{START.astimezone():%Y-%m-%d-%H%M}"
        self.now_json()
        self.assertIsNone(share.facts(self.root, START, END, later))
        for number, good in ((1, 1), (9, 9), (10, 10)):
            common.write(folder / f"sheet-{number}.json", {"shift": stamp(START), "until": stamp(END),
                                                           "facts": made(units=dict(made()["units"], **{"good alone": good}))})
        self.assertEqual(share.facts(self.root, START, END, later)["alone"], 10)
        self.assertIsNone(share.facts(self.root, START, END + timedelta(hours=1), later))

    def test_the_sheet_the_watch_really_writes(self):
        night = practice.play({"start": "05:00", "hours": 1.2, "units": 60, "site": {"hours": "04:30-06:00", "units_needed": 100, "help_recorded": True},
                               "then": [{"at": "0:10", "help": "at the robot"}, {"at": "0:12", "help": "over"}]}, self.root)
        start, end = night["start"] - timedelta(minutes=30), night["start"] + timedelta(hours=1)
        found = share.facts(self.root, start, end, night["end"])
        self.assertTrue(fleet_server.watched(found))
        self.assertEqual((found["needed"], found["help"]["here"], found["help"]["seconds"]), (100, 1, 120))
        self.assertEqual(sum(found["time"].values()), 5400)
        self.assertGreater(found["alone"], 40)


class Sending(Told):
    def send(self, now, pairing=PAIR, answer=None):
        with patch("fleet.send", side_effect=answer) as post:
            try:
                sent = share.send_watch(self.root, now, pairing)
            finally:
                self.posted = post.call_args_list
        self.assertEqual(sent, bool(self.posted) and answer is None)
        return sent

    def test_once_a_minute_and_at_once_when_something_happens(self):
        sent, mine = [], None
        for second in range(0, 400, 5):
            now = NOW + timedelta(seconds=second)
            if second == 100:
                mine = self.trouble(at=now)
            if second == 105:
                incidents.add(self.root, mine, "has it", now, who="person", by="sam", person="sam")
            if second == 200:
                incidents.add(self.root, mine, "false alarm", now, who="person", by="sam", person="sam", why="nothing")
            self.now_json(now)
            if self.send(now):
                sent.append(second)
        self.assertEqual(sent, [0, 55, 100, 110, 165, 200, 255, 310, 365])
        self.assertEqual(self.posted, [])
        kept = common.read(self.root / "watch" / "share.json")
        self.assertEqual((kept["told"], kept["problem"]), (stamp(NOW + timedelta(seconds=365)), None))

    def test_only_after_a_yes(self):
        self.now_json()
        for pairing in ({}, {"token": "x"}, dict(PAIR, watch=False), dict(PAIR, watch="yes"), {"token": "x", "cameraAlerts": True}):
            self.assertFalse(self.send(NOW, pairing))
        self.assertFalse(self.send(NOW, None))
        common.write(self.root / ".fleet.json", PAIR)                           # ./fullshift connect in this folder
        self.assertTrue(self.send(NOW, None))
        self.assertEqual(self.posted[0].args[:2] + self.posted[0].args[3:], (fleet.HOSTED, PAIR["token"], "/watch"))

    def test_an_older_website_is_asked_again_after_an_hour(self):
        self.now_json()
        self.assertFalse(self.send(NOW, answer=fleet.Refused(404)))
        self.assertEqual(len(self.posted), 1)
        self.trouble()
        for minutes, tries in ((1, 0), (59, 0), (60, 1)):
            self.now_json(NOW + timedelta(minutes=minutes))
            self.send(NOW + timedelta(minutes=minutes))
            self.assertEqual(len(self.posted), tries, minutes)

    def test_a_failure_is_one_sentence_without_the_key_and_never_ends_the_watch(self):
        now = NOW
        for answer, says in ((OSError(PAIR["token"]), "could not be reached"), (http.client.BadStatusLine(PAIR["token"]), "could not be reached"),
                             (fleet.Refused(400), "clock"), (fleet.Refused(503), "HTTP 503"), (SystemExit("Station disconnected. Get a new code."), "disconnected")):
            now += timedelta(minutes=1)
            self.now_json(now)
            with self.assertRaisesRegex(ValueError, says) as caught:
                self.send(now, answer=answer)
            self.assertNotIn(PAIR["token"], str(caught.exception))
            self.assertEqual(common.read(self.root / "watch" / "share.json")["problem"], str(caught.exception))
            with self.assertRaises(ValueError) as again:                        # not tried every turn, and not taken for well either
                self.send(now + timedelta(seconds=20))
            self.assertEqual((str(again.exception), self.posted), (str(caught.exception), []))
        self.now_json(now + timedelta(minutes=1))
        self.assertTrue(self.send(now + timedelta(minutes=1)))
        self.assertFalse(self.send(now + timedelta(minutes=1, seconds=20)))
        now += timedelta(minutes=1)
        for token in ("a\nb", "caf\u00e9", "", None):
            now += timedelta(minutes=1)
            self.now_json(now)
            with self.assertRaisesRegex(ValueError, "^The saved connection is damaged"):
                share.send_watch(self.root, now, dict(PAIR, token=token))

    def test_a_damaged_memory_only_sends_once_more(self):
        self.now_json()
        self.assertTrue(self.send(NOW))
        (self.root / "watch" / "share.json").write_text('{"tried": ')
        self.assertTrue(self.send(NOW))
        self.now_json(NOW - timedelta(hours=1))                                 # the clock was put back: no waiting for it to catch up
        self.assertTrue(self.send(NOW - timedelta(hours=1)))

    def test_a_report_for_a_website_that_does_not_know_the_key(self):
        pairing, report = dict(PAIR), {"day": "2026-03-03", "watch": {"held": 1}}
        for body, plain in ((report, {"day": "2026-03-03"}), ({"state": "idle", "current": report}, {"state": "idle", "current": {"day": "2026-03-03"}})):
            pairing.pop("watch_refused", None)
            with patch("fleet.send", side_effect=[fleet.Refused(400), None]) as post:
                self.assertEqual(share.send_report("url", "t", body, "/x", pairing, NOW), plain)
            self.assertEqual([call.args[2] for call in post.call_args_list], [body, plain])
            self.assertFalse(share.wanted(pairing, NOW + timedelta(hours=23)))
            self.assertTrue(share.wanted(pairing, NOW + timedelta(hours=24)))
        # It was not the key: then nothing is learned about the website, and the refusal is told.
        for answers in ([fleet.Refused(503)], [fleet.Refused(400), fleet.Refused(400)]):
            pairing = dict(PAIR)
            with patch("fleet.send", side_effect=answers), self.assertRaises(fleet.Refused):
                share.send_report("url", "t", report, "/x", pairing, NOW)
            self.assertTrue(share.wanted(pairing, NOW))
        with patch("fleet.send", side_effect=fleet.Refused(400)) as post, self.assertRaises(fleet.Refused):
            share.send_report("url", "t", {"day": "2026-03-03"}, "/x", pairing, NOW)
        self.assertEqual(post.call_count, 1)


class ToTheReceiver(Told):
    def test_the_real_receiver_takes_and_keeps_all_of_it(self):
        now = datetime.now(common.timezone.utc)
        path = str(self.root / "test.sqlite")
        db = fleet_server.database(path)
        token = fleet_server.enroll(db, "Bench")
        with fleet_server.HTTPServer(("127.0.0.1", 0), type("Quiet", (fleet_server.Handler,), {"log_message": lambda *_: None})) as server:
            server.password = "test"

            def serve():
                server.db = fleet_server.database(path)
                try:
                    server.serve_forever(poll_interval=.02)
                finally:
                    server.db.close()
            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                for number in range(25):
                    self.trouble(at=now)
                self.now_json(now, cameras=[{"id": str(n), "view": "overhead", "on": [], "says": "x", "at": stamp(now)} for n in range(12)])
                with patch("fleet.HOSTED", url):
                    self.assertTrue(share.send_watch(self.root, now, dict(PAIR, token=token)))
                body = share.packet(self.root, now)
                self.assertGreater(len(json.dumps(body)), 2500)
                self.assertLess(len(json.dumps(body)), 5000)
                fleet.send(url, token, dict(body, at=body["at"] - 1000, state="fault", incidents=[]), "/watch")          # late: taken, and changes nothing
                self.assertEqual(fleet_server.fleet_rows(db)[0]["watch"], body)
                report = dict(day="2026-03-03", hours="22:00-06:00", minutes=480, delivered=3, failed=0, pending=0, causes={}, checks=None, checked=None,
                              operations=dict(seconds=50, fault=0, intervention=1), controller_time=dict(human_s=30, offline_s=None),
                              ai=dict(provider="Lab", model="Arm-v1", tracked=3, calls=2 * 10**7, errors=0, cloud_calls=0, cloud_attempts=0,
                                      elapsed_ms=10**9, micros=None, human_s=30, offline_s=None, unassisted=None),
                              watch=share.facts(self.root, START, END, NOW) or {"needed": None, "alone": None, "by_person": 0, "held": 0, "help": None, "time": None, "back": None})
                fleet.send(url, token, report)
                fleet.send(url, token, {"state": "idle", "current": dict(report, ai=None, ai_error=True)}, "/live")
                row, = fleet_server.fleet_rows(db)
                self.assertEqual((row["history"], row["live"]["current"]["ai_error"]), ([report], True))
                for endpoint, bad in (("/watch", dict(body, note="PRIVATE")), ("/watch", dict(body, at=body["at"] - 200_000)), ("/watch", dict(body, state="PRIVATE")),
                                      ("/watch", dict(body, incidents=[dict(body["incidents"][0], id="a b")])), ("/watch", dict(body, incidents=body["incidents"][:1] * 2)),
                                      ("/watch", dict(body, held=True)), ("/watch", []), ("/shifts", dict(report, watch=dict(report["watch"], note="PRIVATE"))),
                                      ("/shifts", dict(report, watch=None)), ("/shifts", dict(report, ai_error=True)), ("/shifts", dict(report, ai=dict(report["ai"], provider="sk-1"))),
                                      ("/shifts", dict(report, operations=None))):
                    with self.assertRaisesRegex(fleet.Refused, "400", msg=bad):
                        fleet.send(url, token, bad, endpoint)
                with self.assertRaisesRegex(fleet.Refused, "413"):
                    fleet.send(url, token, dict(report, day="x" * 20000))
                fleet_server.enroll(db, "Bench")
                row, = fleet_server.fleet_rows(db)
                self.assertEqual((row["watch"], row["live"], len(row["history"])), (None, None, 1))
            finally:
                server.shutdown()
                thread.join()
                db.close()


if __name__ == "__main__":
    unittest.main()
