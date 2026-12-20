"""What the one command must do. Run: python3 -m unittest test_fullshift"""
import hashlib
import json
import os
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

    def test_an_unknown_job_or_verdict_says_what_is_allowed(self):
        self.assertIn("stack-all-cubes", self.run_it("record", said=self.finding(job="fold-towels")).stderr)
        self.assertIn("cannot tell", self.run_it("record", said=self.finding(verdict="probably")).stderr)

    def test_a_person_decides_and_the_agents_answer_stays(self):
        self.run_it("record", said=self.finding())
        name = self.saved()[0]["id"]
        done = self.run_it("decide", name, "not delivered", "There were six cubes; one is behind the base.")
        self.assertEqual(done.returncode, 0, done.stderr)
        record, = self.saved()
        self.assertEqual(record["verdict"], "delivered")                       # what the agent said stays
        self.assertEqual(record["decision"]["decision"], "not delivered")
        self.assertIn("There were six cubes", (self.home / "index.html").read_text(encoding="utf-8"))
        self.assertIn("delivered", self.run_it("decide", name, "maybe").stderr)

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
        self.run_it("decide", third, "delivered", "I looked: it is clear.")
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
        self.assertIn("Ready for Stack all cubes", page)
        self.assertNotIn("Plug in the side camera.", page)

    def test_the_arm_check_and_a_question_for_the_operator_show_on_the_page(self):
        self.setup(arm_check={"passed": True, "note": "Lift and all eight directions agreed with both cameras."})
        self.setup(ask="Accept the overhead camera's new view, or put it back?")           # a later look without a new arm check
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("Arm check passed", page)
        self.assertIn("all eight directions", page)
        self.assertIn("Accept the overhead camera", page)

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
        self.assertIn("no work", self.run_it("shift", "2001-01-01").stderr)

    def test_words_from_a_log_cannot_become_page_markup(self):
        self.run_it("record", said=self.finding(claimed="<script>alert(1)</script>", because=["<img src=x onerror=1>"]))
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script>alert(1)", page)
        self.assertNotIn("<img src=x", page)


if __name__ == "__main__":
    unittest.main()
