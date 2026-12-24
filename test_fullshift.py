"""What the one command must do. Run: python3 -m unittest test_fullshift"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOB = {"id": "stack-all-cubes", "title": "Stack all cubes",
       "description": "Stack ALL cubes in the workspace on top of each other.",
       "proof": "Every starting cube in one free-standing tower.", "reject": "Two towers."}


class Station(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / "jobs").mkdir()
        (self.home / "jobs" / "stack-all-cubes.json").write_text(json.dumps(JOB), encoding="utf-8")
        self.shots = self.home / "camera"
        self.shots.mkdir()
        for name in ("start-top", "start-side", "end-top", "end-side"):
            (self.shots / (name + ".jpg")).write_bytes(b"\xff\xd8 picture " + name.encode())

    def run_it(self, *words, said=None):
        return subprocess.run([sys.executable, str(HERE / "fullshift"), *words],
                              input=json.dumps(said) if said is not None else None,
                              capture_output=True, encoding="utf-8", env={**os.environ, "FULLSHIFT_HOME": str(self.home)})

    def finding(self, **change):
        finding = {"job": "stack-all-cubes", "attempt": "run-7", "source": "saved run", "verdict": "delivered",
                   "because": ["Five cubes at the start.", "One tower of five at the end, gripper away."],
                   "pictures": [{"when": when, "view": view, "path": str(self.shots / f"{when}-{short}.jpg")}
                                for when in ("start", "end") for view, short in (("overhead", "top"), ("side", "side"))],
                   "facts": {"cubes at start": 5, "towers at end": 1}, "claimed": "Stacked all five.",
                   "checked_by": "test agent"}
        finding.update(change)
        return finding

    def saved(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted((self.home / "records").glob("*/record.json"))]

    def test_a_finding_is_saved_with_its_pictures_and_shown_on_the_page(self):
        done = self.run_it("record", said=self.finding())
        self.assertEqual(done.returncode, 0, done.stderr)
        record, = self.saved()
        self.assertEqual(record["verdict"], "delivered")
        self.assertEqual(record["job"]["description"], JOB["description"])     # the job as it read on the day
        self.assertTrue(record["recorded_utc"].endswith("+00:00"))
        folder = self.home / "records" / record["id"]
        for picture in record["pictures"]:
            copy = folder / picture["file"]
            self.assertEqual(hashlib.sha256(copy.read_bytes()).hexdigest(), picture["sha256"])
            self.assertTrue(Path(picture["from"]).exists())                     # the original stays where it was
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Delivered", page)
        self.assertIn("One tower of five at the end, gripper away.", page)
        self.assertIn(record["id"], done.stdout)

    def test_delivered_needs_a_picture_of_the_end(self):
        only_start = [p for p in self.finding()["pictures"] if p["when"] == "start"]
        refused = self.run_it("record", said=self.finding(pictures=only_start))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("picture", refused.stderr)
        self.assertEqual(self.saved(), [])

    def test_without_a_camera_another_record_can_show_it_and_the_robots_word_cannot(self):
        for more, says in (({"settled_by": "scale"}, "reading"), ({"settled_by": "the robot", "reading": "done"}, "one of"), ({"reading": "412 g"}, "picture")):
            with self.subTest(more):
                refused = self.run_it("record", said=self.finding(pictures=[], **more))
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn(says, refused.stderr)
        self.assertEqual(self.saved(), [])
        done = self.run_it("record", said=self.finding(pictures=[], settled_by="scale", reading="412 g at 10:00:03"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((self.saved()[0]["verdict"], self.saved()[0]["reading"]), ("delivered", "412 g at 10:00:03"))
        self.assertIn("No picture shows this. Settled by: scale", (self.home / "index.html").read_text(encoding="utf-8"))
        look = {"job": "stack-all-cubes", "ready": True, "seen": ["the scale reads zero"]}
        self.assertNotEqual(self.run_it("station", said=look).returncode, 0)
        self.assertEqual(self.run_it("station", said=dict(look, settled_by="scale")).returncode, 0)

    def test_the_watch_is_reached_from_the_same_command(self):
        for words, says in ((["next"], "Next"), (["do"], "report"), (["now"], "never run"), (["trouble"], "Nothing is open"), (["practice"], "camera-moved"),
                            (["report", "--help"], "may be left out"), (["connect-agent"], "codex"), (["layout", "pack orders"], "Recommended")):
            with self.subTest(words):
                done = self.run_it(*words)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(says, done.stdout)
        wrong = self.run_it("moonwalk")
        self.assertNotEqual(wrong.returncode, 0)
        self.assertIn("moonwalk", wrong.stderr)
        self.assertNotIn("Traceback", wrong.stderr)

    def test_a_picture_that_is_not_there_is_named(self):
        pictures = self.finding()["pictures"]
        pictures[3]["path"] = str(self.shots / "nowhere.jpg")
        refused = self.run_it("record", said=self.finding(pictures=pictures))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("nowhere.jpg", refused.stderr)

    def test_cannot_tell_is_saved_with_its_question_and_no_pictures(self):
        done = self.run_it("record", said=self.finding(verdict="cannot tell", pictures=[], because=["Side camera missing."],
                                                       ask="Is the gripper clear of the tower?"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.saved()[0]["ask"], "Is the gripper clear of the tower?")
        self.assertIn("Is the gripper clear of the tower?", (self.home / "index.html").read_text(encoding="utf-8"))

    def test_the_same_picture_twice_is_pointed_out_not_refused(self):
        pictures = self.finding()["pictures"]
        pictures[2]["path"] = pictures[0]["path"]
        done = self.run_it("record", said=self.finding(pictures=pictures, verdict="not delivered"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("same picture", self.saved()[0]["notes"][0])
        self.assertIn("same picture", done.stdout)

    def test_an_end_picture_already_saved_for_another_attempt_is_pointed_out(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        again = self.run_it("record", said=self.finding(attempt="run-1"))       # checking the same attempt again is not a reuse
        self.assertNotIn("run-1", "".join(max(self.saved(), key=lambda one: one["recorded_utc"])["notes"]))
        self.assertEqual(again.returncode, 0, again.stderr)
        done = self.run_it("record", said=self.finding(attempt="run-2"))        # another attempt, the very same four files
        self.assertEqual(done.returncode, 0, done.stderr)                       # said, not refused: a person decides what it means
        second, = [one for one in self.saved() if one["attempt"] == "run-2"]
        self.assertEqual(len([note for note in second["notes"] if "end of attempt run-1" in note]), 2, second["notes"])
        self.assertIn("end of attempt run-1", done.stdout)
        self.assertIn("end of attempt run-1", self.page())
        self.run_it("summary")
        summary = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))
        self.assertIn("end of attempt run-1", " ".join({a["attempt"]: a for a in summary["attempts"]}["run-2"]["notes"]))

    def test_an_unknown_job_or_verdict_says_what_is_allowed(self):
        self.assertIn("stack-all-cubes", self.run_it("record", said=self.finding(job="fold-towels")).stderr)
        self.assertIn("cannot tell", self.run_it("record", said=self.finding(verdict="probably")).stderr)

    def test_a_person_decides_and_the_agents_answer_stays(self):
        self.run_it("record", said=self.finding())
        name = self.saved()[0]["id"]
        done = self.run_it("decide", name, "not delivered", "Ana Silva", "There were six cubes; one is behind the base.")
        self.assertEqual(done.returncode, 0, done.stderr)
        record, = self.saved()
        self.assertEqual(record["verdict"], "delivered")                       # what the agent said stays
        self.assertEqual(record["decision"]["decision"], "not delivered")
        self.assertIn("There were six cubes", (self.home / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(record["decision"]["by"], "Ana Silva")
        self.assertIn("delivered", self.run_it("decide", name, "maybe", "Ana Silva", "why").stderr)
        for nobody in ("agent", "the operator", ""):
            self.assertIn("name of the person", self.run_it("decide", name, "delivered", nobody, "It looks fine.").stderr, nobody)
        self.assertIn('by="Ana Silva"', self.run_it("decide", name, "delivered", "Ana", "Silva").stderr)      # half a name signs nothing
        self.assertEqual(self.saved()[0]["decision"]["decision"], "not delivered")

    def test_a_persons_word_still_stands_when_the_attempt_is_checked_again(self):
        self.run_it("record", said=self.finding(attempt="run-1", verdict="not delivered"))
        self.run_it("decide", self.saved()[0]["id"], "delivered", "Ana Silva", "I looked: the extra block was mine.")
        self.run_it("record", said=self.finding(attempt="run-1", verdict="not delivered"))      # the agent looks again later
        day, = self.count()
        self.assertEqual((day["attempts"], day["delivered"], day["not delivered"]), (1, 1, 0))
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("A person decided: delivered", page)
        self.assertIn("the extra block was mine", page)

    def count(self):
        done = self.run_it("count")
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_count_is_one_per_attempt_and_a_persons_word_is_final(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-2", verdict="not delivered"))
        self.run_it("record", said=self.finding(attempt="run-3", verdict="cannot tell", ask="Is it clear?"))
        day, = self.count()
        self.assertEqual((day["job"], day["attempts"]), ("stack-all-cubes", 3))
        self.assertEqual((day["delivered"], day["not delivered"], day["waiting for a person"]), (1, 1, 1))
        third = [r["id"] for r in self.saved() if r["attempt"] == "run-3"][0]
        self.run_it("decide", third, "delivered", "Ana Silva", "I looked: it is clear.")
        day, = self.count()
        self.assertEqual((day["delivered"], day["waiting for a person"]), (2, 0))

    def test_checking_the_same_attempt_again_does_not_count_it_twice(self):
        self.run_it("record", said=self.finding(attempt="run-1", verdict="not delivered"))
        self.run_it("record", said=self.finding(attempt="run-1"))
        day, = self.count()
        self.assertEqual((day["attempts"], day["delivered"], day["not delivered"]), (1, 1, 0))
        self.assertEqual(len(self.saved()), 2)                                  # both answers are kept
        self.assertIn("checked again", (self.home / "index.html").read_text(encoding="utf-8").lower())

    def test_rehearsals_and_tests_are_kept_but_never_counted_as_work(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        self.run_it("record", said=self.finding(attempt="run-0", kind="test", verdict="not delivered"))
        day, = self.count()
        self.assertEqual((day["attempts"], day["delivered"], day["not delivered"]), (1, 1, 0))
        self.assertEqual(len(self.saved()), 3)
        listed = self.run_it("checked").stdout
        self.assertIn("rehearsal", listed)                       # the same name as a test did not replace the rehearsal
        self.assertIn("test", listed)
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Rehearsal", page)
        self.assertIn("Bad case caught", page)
        self.assertIn("work", self.run_it("record", said=self.finding(kind="practice")).stderr)

    def test_a_bad_case_that_passes_is_called_out(self):
        self.run_it("record", said=self.finding(attempt="run-0", kind="test"))
        self.assertIn("count nothing", (self.home / "index.html").read_text(encoding="utf-8").lower())

    def test_the_day_of_a_unit_is_when_it_ended_not_when_a_later_still_was_taken(self):
        ended = self.shots / "end-side.jpg"
        for name in ("start-top", "start-side", "end-top", "end-side"):
            os.utime(self.shots / (name + ".jpg"), (1797000000, 1797000000))          # 2026-12-11
        later = self.shots / "later.jpg"
        later.write_bytes(b"\xff\xd8 a still from another day")
        pictures = self.finding()["pictures"] + [{"when": "after", "view": "side", "path": str(later)}]
        self.run_it("record", said=self.finding(pictures=pictures))
        day, = self.count()
        self.assertEqual(day["day"], "2026-12-11")

    def test_the_day_of_a_unit_can_come_from_the_stations_own_record(self):
        # Stills cut out of a recording today, for an attempt the recording says ended on the 11th.
        self.run_it("record", said=self.finding(ended="2026-12-11T15:04:00"))
        day, = self.count()
        self.assertEqual(day["day"], "2026-12-11")
        self.assertIn("Dec 11", (self.home / "index.html").read_text(encoding="utf-8"))

    def test_the_card_says_when_the_attempt_ended_and_does_not_date_cut_stills_by_when_they_were_cut(self):
        self.run_it("record", said=self.finding(ended="2026-12-11T15:04:00"))
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("ended Dec 11, 3:04 PM", page)
        self.assertNotIn("Start \u00b7 overhead \u00b7 taken", page)          # that would be the time the still was cut out
        self.assertIn("Start \u00b7 overhead", page)

    def test_a_unit_whose_day_nobody_knows_is_counted_under_unknown_day(self):
        self.run_it("record", said=self.finding(ended="unknown"))
        day, = self.count()
        self.assertEqual((day["day"], day["delivered"]), ("unknown day", 1))
        done = self.run_it("shift")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("unknown day,1,1", done.stdout)
        self.assertIn("day is not known", done.stderr)

    def test_a_jobs_file_name_is_its_id_whatever_the_file_says_inside(self):
        job = dict(JOB, id="Stack All The Cubes", counted_as="pallet")
        (self.home / "jobs" / "stack-all-cubes.json").write_text(json.dumps(job), encoding="utf-8")
        self.run_it("record", said=self.finding())
        day, = self.count()
        self.assertEqual(day["job"], "stack-all-cubes")
        done = self.run_it("shift")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(",pallet,", done.stdout.strip().splitlines()[1])         # the site's word for one unit is not lost

    def test_the_page_shows_the_count(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-2"))
        self.assertIn("2 delivered", (self.home / "index.html").read_text(encoding="utf-8"))

    def test_what_has_been_checked_can_be_listed(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        done = self.run_it("checked")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("run-1", done.stdout)
        self.assertIn("delivered", done.stdout)

    def setup(self, **change):
        look = {"name": "Bench", "job": "stack-all-cubes", "ready": False, "seen": ["Mac, macOS 15"], "inferred": [],
                "missing": ["side camera"], "next": "Plug in the side camera.",
                "pictures": [{"view": "overhead", "path": str(self.shots / "start-top.jpg")}]}
        look.update(change)
        return self.run_it("station", said=look)

    def test_a_first_setup_is_saved_with_what_each_camera_sees(self):
        done = self.setup()
        self.assertEqual(done.returncode, 0, done.stderr)
        folder, = (self.home / "records").glob("station-*")
        look = json.loads((folder / "station.json").read_text(encoding="utf-8"))
        self.assertEqual(look["job"]["title"], "Stack all cubes")
        picture, = look["pictures"]
        self.assertEqual(hashlib.sha256((folder / picture["file"]).read_bytes()).hexdigest(), picture["sha256"])
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Not ready yet for Stack all cubes", page)
        self.assertIn("Overhead \u00b7 taken ", page)                             # when the still was taken, not when it was saved
        self.assertIn("Plug in the side camera.", page)
        self.assertIn(picture["file"], page)

    def test_the_newest_look_at_the_station_is_the_one_shown(self):
        self.setup()
        done = self.setup(ready=True, missing=[], next="Nothing. Start when you like.",
                          pictures=[{"view": view, "path": str(self.shots / f"start-{short}.jpg")}
                                    for view, short in (("overhead", "top"), ("side", "side"))])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(list((self.home / "records").glob("station-*/station.json"))), 2)    # both are kept
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Set up for Stack all cubes", page)
        self.assertNotIn("Plug in the side camera.", page)

    def page(self):
        return (self.home / "index.html").read_text(encoding="utf-8")

    def test_only_pictures_are_kept_and_only_real_files_are_packed(self):
        import runpy
        old = runpy.run_path(str(Path(__file__).resolve().parent / "fullshift"))["is_picture"]
        for head, fine in ((b"\xff\xd8\xff\xe0", True), (b"\x89PNG\r\n\x1a\n....", True), (b"\0\0\0\x18ftypisom", True), (b"RIFF....WEBPVP8 ", True),
                           (b'{"app": "a key"}', False), (b"", False), (b"RIFF....WAVEfmt ", False)):
            (self.shots / "x.jpg").write_bytes(head)
            self.assertEqual(old(self.shots / "x.jpg"), fine, head)

    def both_views(self):
        return [{"view": view, "path": str(self.shots / f"start-{short}.jpg")} for view, short in (("overhead", "top"), ("side", "side"))]

    def test_ready_for_work_takes_the_setup_the_arm_check_a_delivered_rehearsal_and_a_caught_bad_case(self):
        self.setup(ready=True, missing=[], next="Check the arm.", pictures=self.both_views())
        self.assertIn("Set up for Stack all cubes", self.page())             # the cameras see and the robot answers: one step of four
        self.assertNotIn("Ready for work", self.page())
        self.setup(ready=True, missing=[], next="Rehearse the job.", pictures=self.both_views(),
                   arm_check={"passed": True, "note": "All moves agreed."})
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        self.assertNotIn("Ready for work", self.page())                      # nobody has shown yet that a miss gets caught
        self.run_it("record", said=self.finding(attempt="run-0", kind="test", verdict="not delivered"))
        self.assertIn("Ready for work", self.page())
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertTrue(station["ready_for_work"])
        self.assertEqual(station["steps"], {"set up": "done", "arm check": "done", "rehearsal": "done", "bad case": "done"})

    def test_the_page_says_which_of_the_four_steps_are_still_to_do(self):
        self.setup(ready=True, missing=[], next="Check the arm.", pictures=self.both_views())
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertFalse(station["ready_for_work"])
        self.assertEqual(station["steps"], {"set up": "done", "arm check": "not yet", "rehearsal": "not yet", "bad case": "not yet"})
        for words in ("Set up", "Arm check", "Rehearsal", "Bad case"):
            self.assertIn(words, self.page())

    def test_a_failed_arm_check_or_a_bad_case_that_passed_is_not_ready_for_work(self):
        self.setup(ready=True, missing=[], next="Call the technician.", pictures=self.both_views(),
                   arm_check={"passed": False, "note": "Sideways moves went the wrong way."})
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        self.run_it("record", said=self.finding(attempt="run-0", kind="test", verdict="delivered"))
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertFalse(station["ready_for_work"])
        self.assertEqual((station["steps"]["arm check"], station["steps"]["bad case"]), ("did not pass", "was not caught"))
        self.assertNotIn("Ready for work", self.page())
        self.assertIn("Not ready yet for Stack all cubes", self.page())     # a step that failed is not the same as a step still to do

    def test_the_arm_check_and_a_question_for_the_operator_show_on_the_page(self):
        self.setup(arm_check={"passed": True, "note": "Lift and all eight directions agreed with both cameras."})
        self.setup(ask="Accept the overhead camera's new view, or put it back?")           # a later look without a new arm check
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Arm check passed", page)
        self.assertIn("all eight directions", page)
        self.assertIn("Accept the overhead camera", page)

    def test_several_questions_for_the_operator_are_all_shown_and_reach_the_summary(self):
        self.setup(ask=["Where does the work area end?", "Which day were the first runs recorded?"])
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Where does the work area end?", page)
        self.assertIn("Which day were the first runs recorded?", page)
        self.assertNotIn("[&#x27;Where", page)                                  # shown as sentences, not as a list's own punctuation
        self.run_it("summary")
        summary = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["station"]["ask"], ["Where does the work area end?", "Which day were the first runs recorded?"])

    def test_one_question_reaches_the_summary_as_a_list_of_one(self):
        self.setup(ask="Accept the overhead camera's new view, or put it back?")
        self.run_it("summary")
        summary = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["station"]["ask"], ["Accept the overhead camera's new view, or put it back?"])

    def test_ready_needs_a_picture_from_a_camera(self):
        refused = self.setup(ready=True, missing=[], pictures=[])
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("picture", refused.stderr)

    def test_a_look_with_no_job_and_no_cameras_is_still_saved(self):
        done = self.run_it("station", said={"name": "Bench", "seen": ["Mac"], "missing": ["both cameras"],
                                             "next": "Plug in the cameras."})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("both cameras", (self.home / "index.html").read_text(encoding="utf-8"))

    def test_the_summary_for_the_site_has_the_answers_but_no_pictures_or_paths(self):
        self.setup()
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-2", verdict="not delivered"))
        done = self.run_it("summary")
        self.assertEqual(done.returncode, 0, done.stderr)
        text = (self.home / "summary.json").read_text(encoding="utf-8")
        summary = json.loads(text)
        self.assertEqual(summary["station"]["ready"], False)
        self.assertEqual(summary["station"]["job"], "stack-all-cubes")
        self.assertEqual(summary["count"][0]["delivered"], 1)
        answers = {a["attempt"]: a for a in summary["attempts"]}
        self.assertEqual(answers["run-2"]["outcome"], "not delivered")
        self.assertEqual(len(answers["run-1"]["picture_sha256"]), 4)
        self.assertNotIn(str(self.shots), text)                                # where the pictures live stays here
        self.assertNotIn(".jpg", text)
        self.assertIn("summary.json", done.stdout)

    def test_the_summary_gives_each_attempts_time_as_recorded_its_day_and_the_true_utc_instant(self):
        from datetime import datetime, timezone
        self.run_it("record", said=self.finding(attempt="run-1", ended="2026-12-11T08:58:58"))     # this computer's own time, as a run log has it
        self.run_it("record", said=self.finding(attempt="run-2", ended="2026-12-11"))              # a day and nothing more
        self.run_it("record", said=self.finding(attempt="run-3", ended="unknown"))
        self.run_it("summary")
        answers = {a["attempt"]: a for a in json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["attempts"]}
        there = datetime(2026, 12, 11, 8, 58, 58).astimezone().astimezone(timezone.utc).isoformat(timespec="seconds")
        self.assertEqual((answers["run-1"]["happened"], answers["run-1"]["day"], answers["run-1"]["happened_utc"]),
                         ("2026-12-11T08:58:58", "2026-12-11", there))            # never a local time under a name that says UTC
        self.assertEqual((answers["run-2"]["day"], answers["run-2"]["happened_utc"]), ("2026-12-11", None))    # no instant is known
        self.assertEqual((answers["run-3"]["day"], answers["run-3"]["happened_utc"]), ("unknown day", None))

    def test_the_station_file_for_the_site_holds_only_the_makes_and_models_the_site_takes(self):
        self.setup(ready=True, missing=[], pictures=self.both_views(),
                   equipment={"robot": "UR5e", "tool": " Robotiq 2F-85 ", "overheadCamera": "Logitech C920", "sideCamera": "Logitech C920",
                              "controller": "UR CB5", "computer": "Mac mini M2", "firmware": "5.21.4.1210215", "sdk": "cellctl 1.2",
                              "serial": "20235512044"})
        done = self.run_it("site-station")
        self.assertEqual(done.returncode, 0, done.stderr)
        taken = {"robot": "UR5e", "tool": "Robotiq 2F-85", "overheadCamera": "Logitech C920", "sideCamera": "Logitech C920",
                 "controller": "UR CB5", "computer": "Mac mini M2", "sdk": "cellctl 1.2"}
        self.assertEqual(json.loads((self.home / "site-station.json").read_text(encoding="utf-8")), taken)
        self.assertIn("firmware", done.stderr)          # 5.21.4.1210215 reads as an address and a long number: the site would refuse it
        self.assertIn("serial", done.stderr)            # not something the site takes at all
        self.assertIn("site-station.json", done.stdout)
        self.run_it("summary")
        self.assertEqual(json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]["equipment"], taken)

    def test_the_station_file_comes_from_the_newest_look_that_named_the_equipment(self):
        self.setup(ready=True, missing=[], pictures=self.both_views(), equipment={"robot": "UR5e"})
        self.setup(ready=True, missing=[], pictures=self.both_views())          # a start-of-shift look that says nothing about it
        self.assertEqual(self.run_it("site-station").returncode, 0)
        self.assertEqual(json.loads((self.home / "site-station.json").read_text(encoding="utf-8")), {"robot": "UR5e"})

    def test_without_a_robot_model_there_is_no_station_file(self):
        self.setup(equipment={"tool": "Robotiq 2F-85", "robot": "192.168.0.12"})
        refused = self.run_it("site-station")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("equipment", refused.stderr)
        self.assertFalse((self.home / "site-station.json").exists())

    def test_the_pack_for_the_site_has_the_page_the_answers_and_their_pictures(self):
        self.setup()
        self.run_it("record", said=self.finding(attempt="run-1"))
        done = self.run_it("pack")
        self.assertEqual(done.returncode, 0, done.stderr)
        import zipfile
        with zipfile.ZipFile(self.home / "pack.zip") as pack:
            names = pack.namelist()
            text = b"".join(pack.read(n) for n in names if n.endswith((".json", ".html"))).decode()
        self.assertIn("index.html", names)
        self.assertIn("summary.json", names)
        self.assertEqual(len([n for n in names if n.endswith("record.json")]), 1)
        self.assertEqual(len([n for n in names if n.endswith(".jpg")]), 5)      # four for the answer, one for the setup
        self.assertIn("One tower of five at the end, gripper away.", text)
        self.assertNotIn(str(self.home), text)                                  # nobody needs this computer's folder names
        self.assertIn("pack.zip", done.stdout)

    def test_the_days_count_comes_out_as_a_shift_summary_the_site_can_import(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-2"))
        self.run_it("record", said=self.finding(attempt="run-3", verdict="not delivered"))
        self.run_it("record", said=self.finding(attempt="run-4", verdict="cannot tell", ask="Is it clear?"))
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        done = self.run_it("shift")
        self.assertEqual(done.returncode, 0, done.stderr)
        heading, row = done.stdout.strip().splitlines()
        day = self.count()[0]["day"]
        self.assertEqual(heading, "date,shift,accepted,rejects,test units,test passed")
        self.assertEqual(row, f"{day},1,2,1,3,2")
        self.assertIn("1 attempt is waiting for a person", done.stderr)
        quiet = self.run_it("shift", "2001-01-01")
        self.assertIn("no work", quiet.stderr)
        self.assertEqual((quiet.returncode, quiet.stdout), (0, ""))           # a quiet day is not a failure: a schedule must not take it for one

    def test_an_ended_time_written_with_a_z_is_read_on_any_python(self):
        self.run_it("record", said=self.finding(ended="2026-12-11T15:04:00Z"))
        day, = self.count()
        self.assertIn(day["day"], ("2026-12-11", "2026-12-12"))               # whichever it is by this computer's clock; never "unknown day"
        self.assertIn("ended Dec 1", self.page())

    def test_an_ended_time_nobody_could_read_is_refused_with_the_form_to_use(self):
        for ended in ("12/11/2026 3:04 PM", 1797000000, "yesterday afternoon"):
            refused = self.run_it("record", said=self.finding(ended=ended))
            self.assertNotEqual(refused.returncode, 0, ended)
            self.assertIn("2026-12-19T10:15:38", refused.stderr)
            self.assertIn("unknown", refused.stderr)
        self.assertEqual(self.saved(), [])

    def test_one_damaged_record_does_not_stop_the_count_or_the_page_and_is_named(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        self.run_it("record", said=self.finding(attempt="run-2"))
        broken = sorted((self.home / "records").glob("*/record.json"))[0]
        broken.write_text('{"id": "x", "verd', encoding="utf-8")              # what a power cut in the middle of a save can leave
        counted = self.run_it("count")
        self.assertEqual(counted.returncode, 0, counted.stderr)
        self.assertEqual(json.loads(counted.stdout)[0]["attempts"], 1)
        self.assertIn(broken.parent.name, counted.stderr)                      # said, never passed over quietly
        saved = self.run_it("record", said=self.finding(attempt="run-3"))
        self.assertEqual(saved.returncode, 0, saved.stderr)
        self.assertIn("could not be read", self.page())
        self.assertIn(broken.parent.name, self.page())
        for command in ("checked", "shift", "summary", "pack"):
            self.assertEqual(self.run_it(command).returncode, 0, command)
        self.assertEqual(json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["could_not_be_read"],
                         [f"{broken.parent.name}/record.json"])
        refused = self.run_it("decide", broken.parent.name, "delivered", "Ana Silva", "I looked.")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("could not be read", refused.stderr)
        self.assertNotIn("Traceback", refused.stderr)

    def test_the_pack_names_a_damaged_record_without_carrying_what_is_left_of_it(self):
        self.run_it("record", said=self.finding(attempt="run-1"))
        broken, = (self.home / "records").glob("*/record.json")
        broken.write_text('{"id": "x", "pictures": [{"from": "' + str(self.shots).replace("\\", "/") + '/end-', encoding="utf-8")
        self.assertEqual(self.run_it("pack").returncode, 0)
        import zipfile
        with zipfile.ZipFile(self.home / "pack.zip") as pack:
            text = b"".join(pack.read(n) for n in pack.namelist() if n.endswith((".json", ".html"))).decode()
        self.assertIn(broken.parent.name, text)                                 # the site is told an answer is missing
        self.assertNotIn(self.shots.name + "/end-", text)                       # but gets none of this computer's folder names

    def test_a_damaged_look_at_the_station_is_passed_over_for_the_one_before_and_named(self):
        self.setup()
        self.setup(ready=True, missing=[], next="Nothing. Start when you like.", pictures=self.both_views())
        newest = max((self.home / "records").glob("station-*/station.json"),
                     key=lambda path: json.loads(path.read_text(encoding="utf-8"))["recorded_utc"])
        newest.write_text("", encoding="utf-8")
        done = self.run_it("page")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Plug in the side camera.", self.page())
        self.assertIn(newest.parent.name, self.page())

    def two_days(self, **first):
        self.run_it("record", said=self.finding(attempt="run-1", ended="2026-12-10T09:00:00", because=["Tenth: one tower."], **first))
        self.run_it("record", said=self.finding(attempt="run-2", ended="2026-12-11T09:00:00", because=["Eleventh: one tower."]))

    def test_the_front_page_keeps_the_newest_day_and_gives_each_earlier_day_its_own_page(self):
        self.two_days()
        front = self.page()
        self.assertIn("Eleventh: one tower.", front)
        self.assertNotIn("Tenth: one tower.", front)                           # months of work must not all land on one page
        self.assertIn('href="days/2026-12-10.html"', front)
        self.assertIn("2 delivered", front)                                    # the count is still of every day
        earlier = (self.home / "days" / "2026-12-10.html").read_text(encoding="utf-8")
        self.assertIn("Tenth: one tower.", earlier)
        self.assertNotIn("Eleventh: one tower.", earlier)
        self.assertIn('src="../records/', earlier)                             # its pictures still open from there
        self.assertIn('href="../index.html"', earlier)
        self.assertFalse((self.home / "days" / "2026-12-11.html").exists())    # the newest day is the front page

    def test_an_earlier_day_with_only_a_rehearsal_can_still_be_opened_from_the_front_page(self):
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal", ended="2026-12-09T09:00:00", because=["Ninth: rehearsed."]))
        self.two_days()
        front = self.page()
        self.assertEqual(front.count('href="days/2026-12-09.html"'), 1)        # it has no row in the count, so it is listed beside it
        self.assertEqual(front.count('href="days/2026-12-10.html"'), 1)        # a counted day is opened from its row
        self.assertIn("Ninth: rehearsed.", (self.home / "days" / "2026-12-09.html").read_text(encoding="utf-8"))

    def test_a_question_from_an_earlier_day_stays_on_the_front_page_until_a_person_answers(self):
        self.two_days(verdict="cannot tell", ask="Is the fifth cube behind the base?")
        self.assertIn("Is the fifth cube behind the base?", self.page())
        waiting, = [one["id"] for one in self.saved() if one["attempt"] == "run-1"]
        self.run_it("decide", waiting, "delivered", "Ana Silva", "I looked.")
        self.assertNotIn("Is the fifth cube behind the base?", self.page())
        self.assertIn("I looked.", (self.home / "days" / "2026-12-10.html").read_text(encoding="utf-8"))

    def test_the_pack_carries_the_earlier_days_too(self):
        self.two_days()
        self.assertEqual(self.run_it("pack").returncode, 0)
        import zipfile
        with zipfile.ZipFile(self.home / "pack.zip") as pack:
            self.assertIn("days/2026-12-10.html", pack.namelist())
            self.assertNotIn(str(self.home), pack.read("days/2026-12-10.html").decode())

    def test_a_shift_line_can_be_for_one_shifts_hours_even_past_midnight(self):
        ended = {"run-1": "2026-12-10T21:30:00",                               # the evening shift, before this one
                 "run-2": "2026-12-10T22:10:00", "run-3": "2026-12-11T01:00:00", "run-4": "2026-12-11T05:59:00",
                 "run-5": "2026-12-11T06:00:00"}                               # the morning shift, after it
        for attempt, time in ended.items():
            self.run_it("record", said=self.finding(attempt=attempt, ended=time, verdict="not delivered" if attempt == "run-3" else "delivered"))
        done = self.run_it("shift", "2026-12-10", "22:00-06:00", "3")
        self.assertEqual(done.returncode, 0, done.stderr)
        heading, row = done.stdout.strip().splitlines()
        self.assertEqual(heading, "date,shift,minutes,accepted,rejects,test units,test passed")     # its length is known now
        self.assertEqual(row, "2026-12-10,3,480,2,1,3,2")                      # dated by the day the shift began
        day = self.run_it("shift", "2026-12-10", "06:00-14:00")
        self.assertEqual((day.returncode, day.stdout), (0, ""))                # nothing ended in the morning shift of the 10th
        whole = self.run_it("shift", "2026-12-11")                             # without hours it is still the whole day
        self.assertEqual(whole.stdout.strip().splitlines()[1], "2026-12-11,1,2,1,3,2")

    def test_a_shifts_hours_need_the_day_it_began(self):
        self.run_it("record", said=self.finding(ended="2026-12-10T22:10:00"))
        refused = self.run_it("shift", "22:00-06:00")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("2026-12-19 22:00-06:00", refused.stderr)                # shows the form

    def test_a_unit_with_a_day_but_no_time_is_left_out_of_a_shifts_hours_and_said(self):
        self.run_it("record", said=self.finding(attempt="run-1", ended="2026-12-10"))
        self.run_it("record", said=self.finding(attempt="run-2", ended="2026-12-10T23:00:00"))
        done = self.run_it("shift", "2026-12-10", "22:00-06:00")
        self.assertEqual(done.stdout.strip().splitlines()[1], "2026-12-10,1,480,1,0,1,1")
        self.assertIn("no time of day", done.stderr)

    def test_a_unit_word_the_site_does_not_take_is_left_out_of_the_shift_line_and_said(self):
        # The site's import drops the accepted and rejected counts of a line whose unit it does not know.
        (self.home / "jobs" / "stack-all-cubes.json").write_text(json.dumps(dict(JOB, counted_as="tower")), encoding="utf-8")
        self.run_it("record", said=self.finding())
        done = self.run_it("shift")
        heading, row = done.stdout.strip().splitlines()
        self.assertEqual(heading, "date,shift,accepted,rejects,test units,test passed")
        self.assertIn("tower", done.stderr)
        self.assertIn("tray", done.stderr)                                     # and names the words the site does take
        (self.home / "jobs" / "stack-all-cubes.json").write_text(json.dumps(dict(JOB, counted_as="Boxes")), encoding="utf-8")
        self.assertIn(",Boxes,", self.run_it("shift").stdout)                  # the site reads plurals and capitals itself

    def test_the_shift_line_keeps_what_the_pictures_showed_apart_from_a_persons_word(self):
        self.run_it("record", said=self.finding(attempt="run-1"))                                           # the pictures show it delivered
        self.run_it("record", said=self.finding(attempt="run-2", verdict="cannot tell", ask="No pictures."))  # nobody could check it
        self.run_it("record", said=self.finding(attempt="run-3", verdict="not delivered"))                  # the pictures show a miss
        names = {one["attempt"]: one["id"] for one in self.saved()}
        self.run_it("decide", names["run-2"], "delivered", "Ana Silva", "I watched it.")
        self.run_it("decide", names["run-3"], "delivered", "Ana Silva", "I watched it.")
        day = self.count()[0]
        done = self.run_it("shift")
        # All three are accepted on the operator's word. Two could be checked from pictures, and one of those passed:
        # the site can see that two units rest on a person's say-so.
        self.assertEqual(done.stdout.strip().splitlines()[1], f"{day['day']},1,3,0,2,1")
        self.assertEqual((day["delivered"], day["checked from pictures"], day["of those delivered"]), (3, 2, 1))

    def test_words_from_a_log_cannot_become_page_markup(self):
        self.run_it("record", said=self.finding(claimed="<script>alert(1)</script>", because=["<img src=x onerror=1>"]))
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>alert(1)", page)
        self.assertNotIn("<img src=x", page)

    def test_asking_about_a_command_never_runs_it(self):
        before = sorted(self.home.rglob("*"))
        for command in ("watch", "keep-watch", "secret", "practice", "mcp", "connect-agent", "station", "record", "page", "pack", "sync", "decide", "checked"):
            done = self.run_it(command, "--help")
            self.assertEqual(done.returncode, 0, (command, done.stderr))
            self.assertIn({"decide": "settles one unit", "checked": "waits for one"}.get(command, f"./fullshift {command}"
                          if command != "connect-agent" else "connect-agent"), done.stdout, command)
        self.assertEqual(sorted(self.home.rglob("*")), before)
        self.assertIn("keep-watch off", self.run_it("keep-watch", "of").stderr)                # a slip must not switch it on

    def test_what_is_missing_is_said_in_plain_words(self):
        self.assertIn("cannot read look.json", self.run_it("station", "look.json").stderr)
        self.assertIn(str(self.home / "jobs"), self.run_it("record", said=self.finding(job="fold-towels")).stderr)
        shutil.rmtree(self.home / "jobs")
        done = self.run_it("pack")
        self.assertEqual((done.returncode, "Traceback" in done.stderr), (0, False), done.stderr)

    def test_an_agent_program_is_pointed_at_this_stations_own_folder(self):
        said = self.run_it("connect-agent", "other").stdout
        start = json.loads(said[said.index("{"):said.rindex("}") + 1])["mcpServers"]["fullshift-station"]
        self.assertEqual([Path(one).resolve() for one in (start["args"][0], start["args"][2])], [HERE / "fullshift", self.home.resolve()])
        asked = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "jobs", "arguments": {}}}]
        env = {key: value for key, value in os.environ.items() if key != "FULLSHIFT_HOME"}
        done = subprocess.run([start["command"], *start["args"]], input="".join(json.dumps(one) + "\n" for one in asked), capture_output=True, encoding="utf-8", env=env, timeout=30)
        self.assertIn("stack-all-cubes", done.stdout)


if __name__ == "__main__":
    unittest.main()
