"""What the one command must do. Run: python3 -m unittest test_fullshift"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

import incidents
import watch
from common import moment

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

    def test_markup_in_answers_is_text_and_template_tokens_are_not_replaced(self):
        from common import reader
        station = reader(self.home)
        words = "Load {{COUNT}} {{PROMPT}} {{WHEN}} {{SUMMARY}} <a> & {{STATION}}"
        station.record(self.finding(because=[words]), show=False)
        station.page()
        self.assertIn("Load {{COUNT}} {{PROMPT}} {{WHEN}} {{SUMMARY}} &lt;a&gt; &amp; {{STATION}}", self.page())
        self.assertEqual(self.page().count('<table class="count">'), 1)

    def test_check_prompt_and_copy_button_precede_the_links_for_earlier_days(self):
        from common import reader
        station = reader(self.home)
        days = '<table class="count"><tr><td><a href="days/earlier.html">Earlier</a></td></tr></table>'
        html = station.filled("", "", "", days, "", True)
        button = html.index(station.ASK_BUTTON)
        prompt = html.index('id="say"')
        self.assertLess(button, prompt)
        self.assertIn('aria-controls="say" aria-expanded="false"', station.ASK_BUTTON)
        self.assertLess(prompt, html.index('id="copy"'))
        self.assertLess(html.index('id="copy"'), html.index(days))
        self.assertLess(html.index("document.getElementById('check').onclick"), html.index(days))
        shared = station.filled("", "", "", days, "", False)
        self.assertIn(days, shared)
        self.assertNotIn('id="say"', shared)
        self.assertNotIn('id="check"', shared)

    def test_long_day_remains_a_complete_static_document_in_order(self):
        from common import reader
        from html.parser import HTMLParser
        station = reader(self.home)

        class Cards(HTMLParser):
            def handle_starttag(self, tag, attrs):
                if tag == "article":
                    seen.append(dict(attrs)["id"])

        for size in (1, station.GROUP_AT-1, station.GROUP_AT, station.STAGE_AT-1, station.STAGE_AT+1):
            items = [f'<article id="{i}">Attempt {i}</article>' for i in range(size)]
            static = station.grouped_cards(items)
            seen = []
            Cards().feed(static)
            self.assertEqual(seen, [str(i) for i in range(size)])
            self.assertTrue(static.startswith(items[0]))
            # A click on the visible Check button must work while a long history is parsing.
            html = station.filled("", "", "", "", static, True, size >= station.GROUP_AT)
            bound = html.index("document.getElementById('check').onclick")
            self.assertLess(html.index(station.ASK_BUTTON), bound)
            self.assertLess(bound, html.index(items[0]))
            self.assertEqual("<script>" in static, size >= station.STAGE_AT)
            if size < station.GROUP_AT:
                self.assertEqual(static, "".join(items))

    def test_a_saved_record_still_has_to_be_utf8(self):
        from common import reader
        station = reader(self.home)
        path = self.home / "record.json"
        content = json.dumps(dict(self.finding(because=["Café ✓"]), id="new", job=JOB), ensure_ascii=False)
        path.write_bytes(content.encode("utf-8"))
        self.assertEqual(station.read(path)["because"], ["Café ✓"])
        for broken in (content.encode("utf-16"), content.encode("utf-8-sig"), content.encode("utf-8") + b"\xff"):
            path.write_bytes(broken)
            self.assertIsNone(station.read(path))
        self.assertTrue(station.damaged())

    def test_page_uses_one_read_and_rechecks_a_replacement_before_rendering(self):
        from collections import OrderedDict
        from common import reader
        result = self.run_it("record", said=self.finding())
        self.assertEqual(result.returncode, 0, result.stderr)
        station = reader(self.home)
        read = mock.Mock(wraps=station.read)
        with mock.patch.dict(station.page.__globals__, read=read):
            station.page()
        reads = [call for call in read.call_args_list if call.args[0].name == "record.json"]
        stat = reads[0].args[0].stat()
        self.assertEqual(len(reads), 1 if station.BYTE_RECORDS or station.fine_clock(stat) else 2)
        details = OrderedDict()
        saved, _, _ = station.standing(details)
        one, = saved
        target = self.home / "records" / one["id"] / "record.json"
        original = target.stat()
        replacement = target.with_suffix(".part")
        replacement.write_bytes(target.read_bytes().replace(b"Five cubes", b"Four cubes"))
        os.utime(replacement, ns=(original.st_atime_ns, original.st_mtime_ns))
        os.replace(replacement, target)
        self.assertIn("Four cubes", station.whole(one, details)["because"][0])
        target.write_bytes(b"{")
        self.assertNotIn("because", station.whole(one, details))
        self.assertTrue(station.damaged())

    def test_record_rechecks_earlier_answers_while_preparing_its_page(self):
        from common import reader
        station = reader(self.home)
        station.record(self.finding(attempt="earlier"), show=False)
        path, = (self.home / "records").glob("*/record.json")
        saved = path.stat()
        def correct(folder, pictures):
            result = station.keep(folder, pictures)
            tmp = path.with_suffix(".replacement")
            tmp.write_bytes(path.read_bytes().replace(b"Five cubes", b"Four cubes"))
            os.utime(tmp, ns=(saved.st_atime_ns, saved.st_mtime_ns))
            tmp.replace(path)
            return result
        with mock.patch.dict(station.record.__globals__, keep=correct), contextlib.redirect_stdout(io.StringIO()):
            station.record(self.finding(attempt="next"))
        self.assertIn("Four cubes", self.page())
        self.assertIn("same picture", self.page())
        self.assertFalse(station.damaged())

    def test_the_byte_check_reuses_only_the_parse_and_reads_again_before_rendering(self):
        from collections import OrderedDict
        from common import reader
        station = reader(self.home)
        station.record(self.finding(attempt="earlier"), show=False)
        path, = (self.home / "records").glob("*/record.json")
        reads, decoded = mock.Mock(wraps=station.byte_record), mock.Mock(wraps=station.read)
        details = OrderedDict()
        with mock.patch.dict(station.standing.__globals__, BYTE_RECORDS=True, byte_record=reads, read=decoded):
            saved, _, _ = station.standing(details)
            one, = saved
            self.assertIn("Five cubes", station.whole(one, details)["because"][0])
            self.assertEqual(sum(Path(call.args[0]) == path for call in reads.call_args_list), 2)
            self.assertEqual(sum(call.args[0] == path for call in decoded.call_args_list), 1)
            original = path.stat()
            path.write_bytes(path.read_bytes().replace(b"Five cubes", b"Four cubes"))
            os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
            self.assertEqual(path.stat().st_size, original.st_size)
            self.assertIn("Four cubes", station.whole(one, details)["because"][0])
            path.write_bytes(b"{")
            self.assertNotIn("because", station.whole(one, details))
            self.assertTrue(station.damaged())

    def test_unchanged_small_answer_is_reused_only_with_a_reliable_signature(self):
        from common import reader
        station = reader(self.home)
        station.record(self.finding(attempt="earlier"), show=False)
        path, = (self.home / "records").glob("*/record.json")
        read = mock.Mock(wraps=station.read)
        with mock.patch.dict(station.record.__globals__, read=read), contextlib.redirect_stdout(io.StringIO()):
            station.record(self.finding(attempt="later"))
        stamp = path.stat()
        if station.BYTE_RECORDS or station.fine_clock(stamp):
            self.assertEqual(sum(call.args[0] == path for call in read.call_args_list), 1)
        self.assertIn("earlier", self.page())
        self.assertIn("same picture", self.page())

    def test_reuse_of_current_day_summaries_does_not_keep_a_later_decision(self):
        from collections import OrderedDict
        from common import reader
        station = reader(self.home)
        station.record(self.finding(attempt="first"), show=False)
        details = OrderedDict()
        saved = station.answers(details=details)
        key, = saved
        # Counting can apply a human's decision from an earlier record and
        # compute the local day. Neither should change the source summary.
        saved[key]["decision"] = {"name": "draft"}
        saved[key]["day"] = "another day"
        checked = station.answers(details=details)
        self.assertNotIn("day", checked[key])
        self.assertIsNone(checked[key].get("decision"))

    def test_large_active_day_rechecks_and_reuses_only_the_recent_details(self):
        from collections import OrderedDict
        from common import reader
        station = reader(self.home)
        top = self.home / "records"
        instant = station.now()
        for i in range(6):
            name = f"{instant:%Y%m%d}T00000{i}Z-t{i}"
            (top / name).mkdir(parents=True)
            (top / name / "record.json").write_text(json.dumps(dict(
                id=name, job=JOB, attempt=f"t{i}", recorded_utc=instant.isoformat(), verdict="cannot tell")))
        details = OrderedDict()
        with mock.patch.dict(station.answers.__globals__, RECENT_DETAILS=3, now=lambda: instant):
            before = station.answers(details=details)
            self.assertLessEqual(len(details), 3)
            eligible = set(details)
            read = mock.Mock(wraps=station.read)
            with mock.patch.dict(station.answers.__globals__, read=read):
                after = station.answers(details=details)
            self.assertEqual(after, before)
            self.assertEqual({call.args[0].parent.name for call in read.call_args_list}, set(before)-eligible)
            self.assertLessEqual(len(details), 3)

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

    def test_ready_after_setup_arm_check_and_normal_rehearsal(self):
        self.setup(ready=True, missing=[], next="Check the arm.", pictures=self.both_views())
        self.assertIn("Set up for Stack all cubes", self.page())             # the cameras see and the robot answers: one step of three
        self.assertNotIn("Ready for work", self.page())
        self.setup(ready=True, missing=[], next="Rehearse the job.", pictures=self.both_views(),
                   arm_check={"passed": True, "note": "All moves agreed."})
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        self.assertIn("Ready for work", self.page())
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertTrue(station["ready_for_work"])
        self.assertEqual(station["steps"], {"set up": "done", "arm check": "done", "rehearsal": "done"})

    def test_page_shows_remaining_steps(self):
        self.setup(ready=True, missing=[], next="Check the arm.", pictures=self.both_views())
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertFalse(station["ready_for_work"])
        self.assertEqual(station["steps"], {"set up": "done", "arm check": "not yet", "rehearsal": "not yet"})
        for words in ("Set up", "Arm check", "Rehearsal"):
            self.assertIn(words, self.page())

    def test_a_failed_arm_check_or_a_bad_case_that_passed_is_not_ready_for_work(self):
        self.setup(ready=True, missing=[], next="Call the technician.", pictures=self.both_views(),
                   arm_check={"passed": False, "note": "Sideways moves went the wrong way."})
        self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal"))
        self.run_it("record", said=self.finding(attempt="run-0", kind="test", verdict="delivered"))
        self.run_it("summary")
        station = json.loads((self.home / "summary.json").read_text(encoding="utf-8"))["station"]
        self.assertFalse(station["ready_for_work"])
        self.assertEqual(station["steps"]["arm check"],"did not pass")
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

    def test_the_summary_keeps_quoted_and_multiline_answers_together(self):
        path = self.home / "summary.json"
        self.assertEqual(self.run_it("summary").returncode, 0)
        empty = json.loads(path.read_bytes())
        self.assertEqual((empty["attempts"], empty["count"]), ([], []))
        note = ['Ordered “café” \U0001f4e6\nChecked "unit 1" \\ ✓', 'A brace }, { and a tab\tend']
        self.assertEqual(self.run_it("record", said=self.finding(because=note)).returncode, 0)
        self.assertEqual(self.run_it("summary").returncode, 0)
        text = path.read_text(encoding="utf-8")
        attempt, = json.loads(text)["attempts"]
        self.assertEqual(attempt["because"], note)
        self.assertIn(json.dumps(attempt, ensure_ascii=False), text)
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(path.read_bytes(), text.replace("\n", os.linesep).encode("utf-8"))

    def test_each_report_uses_the_same_inspection_for_setup_and_arm_checks(self):
        from common import reader

        self.setup()
        station = reader(self.home)
        for make in (station.summary, station.page):
            inspections = mock.Mock(wraps=station.all_stations)
            with mock.patch.dict(make.__globals__, all_stations=inspections), contextlib.redirect_stdout(io.StringIO()):
                make()
            inspections.assert_called_once_with()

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

    def test_pack_streams_the_same_bytes_and_a_failed_write_keeps_the_previous_export(self):
        import errno
        import zipfile
        import common
        self.assertEqual(self.run_it("record", said=self.finding()).returncode, 0)
        folder, = (self.home / "records").iterdir()
        import random
        varied = b"\xff\xd8" + random.Random(20261227).randbytes(80000)
        compact = b"\xff\xd8" + b"z" * 80000
        (folder / "sample.jpg").write_bytes(varied)
        (folder / "plain.jpg").write_bytes(compact)
        tail = varied + b"z" * 20000
        middle = varied + b"z" * 20000 + varied
        (folder / "tail.jpg").write_bytes(tail)
        (folder / "middle.jpg").write_bytes(middle)
        (folder / "unfinished.part").write_bytes(b"partial")
        self.assertEqual(self.run_it("pack").returncode, 0)
        target = self.home / "pack.zip"
        original = target.read_bytes()
        prefix = f"records/{folder.name}/"
        with zipfile.ZipFile(target) as packed:
            self.assertIsNone(packed.testzip())
            self.assertEqual(packed.read(prefix+"sample.jpg"), varied)
            self.assertEqual(packed.read(prefix+"plain.jpg"), compact)
            self.assertEqual(packed.getinfo(prefix+"sample.jpg").compress_type, zipfile.ZIP_STORED)
            self.assertEqual(packed.getinfo(prefix+"plain.jpg").compress_type, zipfile.ZIP_DEFLATED)
            for name, expected in (("tail.jpg", tail), ("middle.jpg", middle)):
                self.assertEqual(packed.read(prefix + name), expected)
                self.assertEqual(packed.getinfo(prefix + name).compress_type, zipfile.ZIP_DEFLATED)
            self.assertNotIn(prefix+"unfinished.part", packed.namelist())
        station = common.reader(self.home)
        with mock.patch("shutil.copyfileobj", side_effect=OSError(errno.ENOSPC, "test full disk")):
            with self.assertRaises(OSError):
                station.pack()
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(list(self.home.glob(".pack-*")), [])
        self.assertEqual((folder / "sample.jpg").read_bytes(), varied)

    def test_pack_draws_from_the_filtered_copy_even_if_an_answer_changes(self):
        import common
        import zipfile
        self.setup()
        self.assertEqual(self.run_it("record", said=self.finding(attempt="tray-1")).returncode, 0)
        original, = (self.home / "records").glob("*/record.json")
        name = original.relative_to(self.home).as_posix()
        station = common.reader(self.home)
        reader = common.reader
        rendered = []

        def render(root, **kwargs):
            if kwargs.get("archive") is not None:
                rendered.append(name)
                self.assertFalse((root / name).exists())
                saved = json.loads(original.read_bytes())
                saved["because"] = ["A later private edit"]
                original.write_text(json.dumps(saved), encoding="utf-8")
                page = reader(root, **kwargs)
                # Exported answers must not consult a detail cache from a local page.
                one = json.loads(kwargs["archive"].read(name))
                cached = {one["id"]: ("unused", saved)}
                with mock.patch.object(Path, "stat", side_effect=AssertionError("read outside the archive")):
                    self.assertEqual(page.whole(one, cached)["because"], one["because"])
                return page
            return reader(root, **kwargs)

        with mock.patch.object(common, "reader", render), contextlib.redirect_stdout(io.StringIO()):
            station.pack()
        self.assertEqual(rendered, [name])
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            answer = json.loads(archive.read(name))
            self.assertEqual(len(answer["pictures"]), 4)
            self.assertTrue(all("from" not in shot for shot in answer["pictures"]))
            self.assertIn(b"One tower of five", archive.read("index.html"))
            for entry in archive.namelist():
                if entry.endswith((".html", ".json")):
                    self.assertNotIn(b"A later private edit", archive.read(entry))
                    self.assertNotIn(str(self.home).encode(), archive.read(entry))

    def test_an_unreadable_export_member_does_not_replace_the_prior_pack(self):
        import common
        import zipfile
        self.assertEqual(self.run_it("record", said=self.finding()).returncode, 0)
        self.assertEqual(self.run_it("pack").returncode, 0)
        target = self.home / "pack.zip"
        before = target.read_bytes()
        station = common.reader(self.home)
        with mock.patch.object(zipfile.ZipFile, "read", side_effect=zipfile.BadZipFile("damaged during export")):
            with self.assertRaises(zipfile.BadZipFile), contextlib.redirect_stdout(io.StringIO()):
                station.pack()
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(list(self.home.glob(".pack-*")), [])

    def test_pack_keeps_the_warning_for_an_unreadable_original(self):
        import zipfile
        self.assertEqual(self.run_it("record", said=self.finding()).returncode, 0)
        broken = self.home / "records" / "20260101-missing" / "record.json"
        broken.parent.mkdir()
        broken.write_text('{"private": "unfinished', encoding="utf-8")
        done = self.run_it("pack")
        self.assertEqual(done.returncode, 0, done.stderr)
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            self.assertEqual(archive.read(broken.relative_to(self.home).as_posix()), b"")
            self.assertIn(b"20260101-missing/record.json", archive.read("index.html"))
            self.assertIn("20260101-missing/record.json", json.loads(archive.read("summary.json"))["could_not_be_read"])

    def test_shared_pages_keep_the_camera_hold_without_reporting_a_damaged_summary(self):
        import camera_watch
        import common
        import zipfile

        self.setup(ready=True, missing=[], pictures=self.both_views(),
                   arm_check={"passed": True, "note": "Simulated agreement."})
        self.assertEqual(self.run_it("record", said=self.finding(attempt="run-0", kind="rehearsal")).returncode, 0)
        self.assertIn("Ready for work", self.page())
        (self.home / "camera-feed").mkdir()
        station = common.reader(self.home)
        with mock.patch.object(camera_watch, "scan", return_value={"incident": True}), contextlib.redirect_stdout(io.StringIO()):
            station.pack()
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            summary = json.loads(archive.read("summary.json"))
            self.assertFalse(summary["station"]["ready_for_work"])
            self.assertEqual(summary["station"]["steps"]["set up"], "camera review required")
            self.assertFalse(summary["could_not_be_read"])
            exported = archive.read("index.html").decode()
        with mock.patch.dict(os.environ, FULLSHIFT_SHARED="1"), contextlib.redirect_stdout(io.StringIO()):
            common.reader(self.home).page()
        for page in (exported, (self.home / "index.html").read_text(encoding="utf-8")):
            self.assertIn("camera review required", page)
            self.assertNotIn("Ready for work", page)
            self.assertNotIn("summary.json", page)

    def test_pack_uses_its_own_summary_when_another_export_replaces_the_local_one(self):
        import common
        import zipfile

        self.setup()
        self.assertEqual(self.run_it("record", said=self.finding()).returncode, 0)
        station = common.reader(self.home)

        def competing_export(*args, **kwargs):
            report = station.summary(*args, **kwargs)
            (self.home / "summary.json").write_text('{"other":"another export"}', encoding="utf-8")
            return report

        with mock.patch.dict(station.pack.__globals__, summary=competing_export), contextlib.redirect_stdout(io.StringIO()):
            station.pack()
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            report = json.loads(archive.read("summary.json"))
            self.assertNotIn("other", report)
            self.assertEqual([line["attempt"] for line in report["attempts"]], ["run-7"])
            self.assertNotIn(b"summary.json", archive.read("index.html"))
        self.assertEqual(json.loads((self.home / "summary.json").read_bytes()), {"other": "another export"})

    def test_pack_counts_the_decision_in_the_copy_even_when_it_changes_during_export(self):
        import common
        import zipfile

        self.assertEqual(self.run_it("record", said=self.finding()).returncode, 0)
        station = common.reader(self.home)
        answer, = self.saved()

        @contextlib.contextmanager
        def correction():
            with station.packing() as archive:
                changed = self.run_it("decide", answer["id"], "not delivered", "Fixture reviewer", "A loose cube.")
                self.assertEqual(changed.returncode, 0, changed.stderr)
                yield archive

        with mock.patch.dict(station.pack.__globals__, packing=correction), contextlib.redirect_stdout(io.StringIO()):
            station.pack()
        with zipfile.ZipFile(self.home / "pack.zip") as archive:
            summary = json.loads(archive.read("summary.json"))
            record = json.loads(archive.read(f'records/{answer["id"]}/record.json'))
            self.assertEqual(record["decision"]["decision"], "not delivered")
            self.assertEqual(summary["attempts"][0]["outcome"], "not delivered")
            self.assertTrue(summary["attempts"][0]["decided_by_a_person"])
            self.assertEqual(summary["count"][0]["delivered"], 0)
            self.assertEqual(summary["count"][0]["not delivered"], 1)
            self.assertIn(b"A person decided: not delivered", archive.read("index.html"))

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

    def test_an_answer_in_the_wrong_shape_is_refused_and_an_old_one_is_named(self):
        for wrong, says in ((dict(facts=["3 cubes"]), '"facts" must be'),
                            (dict(pictures=[str(self.shots / "end-top.jpg")]), '"pictures" must be'),
                            (dict(because=5), '"because" must be'), (dict(job={"id": "stack-all-cubes"}), "no job called")):
            with self.subTest(says):
                refused = self.run_it("record", said=self.finding(**wrong))
                self.assertIn(says, refused.stderr)
                self.assertNotIn("Traceback", refused.stderr)
        self.assertEqual(self.saved(), [])
        self.run_it("record", said=self.finding())
        old = self.home / "records" / "20260101T000000Z-old"
        old.mkdir()
        (old / "record.json").write_text(json.dumps(dict(self.saved()[0], id=old.name, attempt="old", facts=["3 cubes"])), encoding="utf-8")
        for command in ("page", "count", "pack"):
            done = self.run_it(command)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("20260101T000000Z-old/record.json", done.stderr)
        self.assertEqual(json.loads(self.run_it("count").stdout)[0]["attempts"], 1)

    def test_an_attempt_has_a_name_and_12_is_the_same_name_as_12(self):
        for nameless in (None, "", "  "):
            self.assertIn('"attempt" is', self.run_it("record", said=self.finding(attempt=nameless)).stderr)
        self.assertEqual(self.saved(), [])
        self.run_it("record", said=self.finding(attempt=12))
        self.run_it("record", said=self.finding(attempt=" 12", verdict="not delivered"))
        row, = json.loads(self.run_it("count").stdout)
        self.assertEqual((row["attempts"], row["not delivered"]), (1, 1))
        saved = self.saved()[0]
        kept = self.home / "records" / saved["id"] / "record.json"
        kept.write_text(json.dumps(dict(saved, attempt=12)), encoding="utf-8")                  # as it was kept before
        self.assertEqual(json.loads(self.run_it("count").stdout)[0]["attempts"], 1)

    def test_count_leaves_packaging_and_address_lookup_until_requested(self):
        # Check Station's own imports only. Standard library dependencies
        # and modules preloaded by the user's interpreter vary by version.
        code = """import builtins, runpy, sys
original = builtins.__import__
def observed(name, globals=None, locals=None, fromlist=(), level=0):
    if (globals or {}).get('__name__') in ('__main__', 'common'):
        if name in ('socket', 'subprocess', 'tempfile', 'zipfile'):
            raise AssertionError('Unexpected import for a local count: ' + name)
    return original(name, globals, locals, fromlist, level)
builtins.__import__ = observed
sys.argv = ['fullshift', 'count']
runpy.run_path('fullshift', run_name='__main__')
"""
        done = subprocess.run([sys.executable, "-c", code], cwd=str(HERE), capture_output=True, timeout=60,
                              env={**os.environ, "FULLSHIFT_HOME": str(self.home)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), [])

    def test_a_full_disk_costs_no_answer_and_is_said_in_words(self):
        self.run_it("record", said=self.finding())
        before = self.saved()
        code = ("import errno, runpy, sys, common\n"
                "def full(*_, **__): raise OSError(errno.ENOSPC, 'No space left on device')\n"
                "common.os.replace = full\n"
                f"sys.argv = ['fullshift', *sys.argv[1:]]; runpy.run_path({str(HERE / 'fullshift')!r}, run_name='__main__')")
        for words in (["decide", before[0]["id"], "not delivered", "Ana Silva", "It fell"], ["summary"]):
            done = subprocess.run([sys.executable, "-c", code, *words], capture_output=True, encoding="utf-8", cwd=str(HERE),
                                  env={**os.environ, "FULLSHIFT_HOME": str(self.home)})
            self.assertIn("Station cannot write in", done.stderr)
            self.assertIn("Make room", done.stderr)
            self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.saved(), before)

    def test_a_watch_that_cannot_write_says_that_nobody_is_watching(self):
        code = ("import errno, runpy, sys, watch\n"
                "def refused(root): raise PermissionError(errno.EACCES, 'Permission denied', str(root / 'watch' / 'now.json'))\n"
                "watch.run = refused\n"
                f"sys.argv = ['fullshift', 'watch']; runpy.run_path({str(HERE / 'fullshift')!r}, run_name='__main__')")
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, encoding="utf-8", cwd=str(HERE), timeout=60,
                              env={**os.environ, "FULLSHIFT_HOME": str(self.home)})
        self.assertIn("NOBODY IS WATCHING", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_record_never_marks_its_unfinished_folder_damaged(self):
        from common import reader
        station = reader(self.home)
        with contextlib.redirect_stdout(io.StringIO()):
            station.record(self.finding(attempt="original"))
            self.assertFalse(station.damaged())
            self.assertNotIn("could not be read", self.page())
            station.record(self.finding(attempt="original"), show=False)
            self.assertFalse(station.damaged())
            self.assertEqual(len(self.saved()), 2)
            self.assertEqual(station.tally()[0]["attempts"], 1)
            self.assertEqual(len(list(station.answers_of("original"))), 2)
            _, broken = sorted((self.home / "records").glob("*/record.json"))
            broken.write_bytes(b"{")
            station.record(self.finding(attempt="different"))
        self.assertEqual(station.damaged(), [f"{broken.parent.name}/record.json"])
        self.assertIn(broken.parent.name, self.page())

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

    def test_report_does_not_scan_every_jobs_totals_for_each_earlier_day(self):
        from common import reader

        class Rows(list):
            scans = 0

            def __iter__(self):
                self.scans += 1
                return super().__iter__()

        (self.home / "jobs" / "second.json").write_text(json.dumps(dict(JOB, id="second", title="Other job")), encoding="utf-8")
        station = reader(self.home)
        for day in range(1, 11):
            station.record(self.finding(attempt=f"run-{day}", ended=f"2026-12-{day:02}T09:00:00"), show=False)
        station.record(self.finding(job="second", attempt="another", ended="2026-12-04T10:00:00"), show=False)
        rows = Rows(station.tally())
        with mock.patch.dict(station.page.__globals__, tally=lambda **kwargs: rows):
            station.page()
        self.assertLessEqual(rows.scans, 6)  # one grouping pass, one table and three sums
        self.assertEqual(self.page().count('href="days/2026-12-04.html"'), 2)
        earlier = (self.home / "days" / "2026-12-04.html").read_text(encoding="utf-8")
        self.assertIn("<td>Other job</td><td>1</td>", earlier)
        self.assertIn("<td>Stack all cubes</td><td>1</td>", earlier)
        self.assertIn("2 delivered", earlier)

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


class Counted(unittest.TestCase):
    """The count itself: right after a crash, after a year, and with trouble. Records are written by hand, on days that are over."""

    setUp = Station.setUp
    run_it = Station.run_it
    finding = Station.finding
    saved = Station.saved

    def old(self, attempt, verdict="delivered", day="2026-03-04", at="02:00:00", said=None, **more):
        """An answer of an earlier day, as `record` would have left it. Times are UTC. Returns its folder."""
        said = said or f"{day}T{at}+00:00"
        folder = self.home / "records" / f"{moment(said):%Y%m%dT%H%M%SZ}-{attempt}{more.pop('again', '')}"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(json.dumps({
            "id": folder.name, "recorded_utc": said, "job": {"id": JOB["id"], "title": JOB["title"]}, "attempt": attempt, "kind": "work",
            "verdict": verdict, "because": ["Looked."], "ended": f"{day}T{at}+00:00", "facts": {}, "pictures": [], "decision": None, **more}), encoding="utf-8")
        return folder

    def station(self):
        return watch.older(self.home)

    def units(self):
        return {one["attempt"]: one["verdict"] for one in self.station().everything()[0]}

    def came(self):
        """What each answer that stands counts as, and why it waits."""
        saved, _, state = self.station().standing()
        return {one["attempt"]: state[one["id"]] for one in saved if one["id"] in state}

    def day_file(self):
        return self.home / "days" / "20260304.json"

    # ---- a day that is over is kept in brief, and is never wrong

    def test_a_kept_day_follows_every_change_of_its_records(self):
        first, second = self.old("u1"), self.old("u2", "not delivered")
        self.assertEqual(self.units(), {"u1": "delivered", "u2": "not delivered"})
        self.assertTrue(self.day_file().is_file())
        done = self.run_it("decide", second.name, "delivered", "Ana Silva", "I looked.")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.station().tally()[0]["delivered"], 2)
        self.old("u3")                                       # copied here from another computer
        shutil.rmtree(first)
        self.assertEqual(set(self.units()), {"u2", "u3"})
        self.old("u3", "not delivered", again="-2", said="2026-03-04T05:00:00+00:00")
        self.assertEqual((self.came()["u3"][0], self.station().tally()[0]["attempts"]), ("not delivered", 2))

    def test_same_size_in_place_change_on_a_coarse_volume_invalidates_a_kept_day(self):
        self.check_edited_day(0)

    def test_an_edit_in_the_same_tick_invalidates_a_kept_day_and_its_details(self):
        self.check_edited_day(1_800_000_000_002_123_456)

    def check_edited_day(self, tick):
        from collections import OrderedDict
        from types import SimpleNamespace
        path = self.old("u1", "not delivered") / "record.json"
        real, info = os.stat, path.stat()
        def coarse(item, *args, **kwargs):
            if isinstance(item, int) or os.fspath(item) != str(path):
                return real(item, *args, **kwargs)
            return SimpleNamespace(st_mode=info.st_mode, st_dev=info.st_dev, st_ino=info.st_ino,
                                   st_size=info.st_size, st_mtime_ns=info.st_mtime_ns, st_ctime_ns=tick)
        with mock.patch.object(os, "stat", side_effect=coarse):
            station, details = self.station(), OrderedDict()
            with mock.patch.object(time, "time_ns", return_value=tick + 100_000):
                old, = station.answers(details=details).values()
                self.assertEqual(old["verdict"], "not delivered")
                path.write_bytes(path.read_bytes().replace(b'"not delivered"', b'"cannot tell"  '))
            with mock.patch.object(time, "time_ns", return_value=tick + 10_000_000_000):
                self.assertEqual(self.units(), {"u1": "cannot tell"})
                self.assertEqual(station.whole(old, details)["verdict"], "cannot tell")
                self.assertEqual(self.station().tally()[0]["waiting for a person"], 1)

    def test_unchanged_recent_import_keeps_its_page_and_stops_reading_after_a_later_check(self):
        path = self.old("u1") / "record.json"
        station, info = self.station(), path.stat()
        with mock.patch.object(time, "time_ns", return_value=info.st_ctime_ns + 1):
            first = station.answers()[path.parent.name]
        with mock.patch.object(time, "time_ns", return_value=info.st_ctime_ns + 2_000_000_000):
            self.assertEqual(first["mark"], station.answers()[path.parent.name]["mark"])
            if station.fine_clock(info):
                ordinary = open
                def observe(item, *args, **kwargs):
                    self.assertNotEqual(str(item), str(path))
                    return ordinary(item, *args, **kwargs)
                with mock.patch("builtins.open", observe):
                    self.assertEqual(station.answers()[path.parent.name]["mark"], first["mark"])

    def test_same_size_replacement_with_preserved_date_invalidates_a_kept_day(self):
        original = self.old("u1", "not delivered") / "record.json"
        self.assertEqual(self.units(), {"u1": "not delivered"})
        info = original.stat()
        replacement = original.with_suffix(".tmp")
        replacement.write_bytes(original.read_bytes().replace(b'"not delivered"', b'"cannot tell"  '))
        os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(replacement.stat().st_size, info.st_size)
        replacement.replace(original)
        self.assertEqual(self.units(), {"u1": "cannot tell"})
        self.assertEqual(self.station().tally()[0]["waiting for a person"], 1)

    def test_what_was_damaged_is_not_missed_any_more_once_it_was_done_again(self):
        self.old("u1")
        self.old("u2", at="02:10:00")
        (self.old("u1-b", at="02:20:00") / "record.json").write_text('{"id": "x", "verd', encoding="utf-8")
        station = self.station()
        self.assertEqual((len(station.everything()[1]), len(station.damaged())), (2, 1))
        self.old("u1", said="2026-03-04T09:00:00+00:00")     # another attempt, checked again: that settles nothing for u1-b
        self.assertEqual((self.station().everything(), len(station.damaged()))[1], 1)
        self.old("u1-b", at="02:20:00", said="2026-03-04T09:10:00+00:00")
        station = self.station()
        self.assertEqual((len(station.everything()[1]), station.damaged(), station.left_out()), (3, [], ""))
        slashed = self.old("n-1", at="02:30:00") / "record.json"                    # the folder of n/1 looks like the one of n-1
        slashed.write_text(slashed.read_text(encoding="utf-8").replace('"n-1"', '"n/1"')[:-40], encoding="utf-8")
        self.old("n-1", at="02:30:00", said="2026-03-04T09:20:00+00:00")
        station = self.station()
        self.assertEqual((len(station.everything()[1]), len(station.damaged())), (4, 1))
        self.assertIn("move its folder out of records", station.left_out())

    def test_an_answer_that_an_older_station_took_still_counts(self):
        for number, odd in enumerate(({"a": 1}, 5)):
            path = self.old(f"u{number}") / "record.json"
            path.write_text(json.dumps(dict(json.loads(path.read_text(encoding="utf-8")), because=odd)), encoding="utf-8")
        station = self.station()
        self.assertEqual((len(station.everything()[1]), station.damaged()), (2, []))

    def test_an_agents_word_on_the_kind_takes_no_persons_word_away(self):
        self.old("u1", decision={"decision": "delivered", "by": "Ana Silva", "utc": "2026-03-04T05:00:00+00:00"})
        self.old("u1", kind="rehearsal", said="2026-03-04T06:00:00+00:00")
        self.old("u2")
        self.old("u2", kind="rehearsal", said="2026-03-04T06:00:00+00:00")
        saved, counted, state = self.station().standing()
        self.assertEqual([(one["attempt"], state[one["id"]][0]) for one in saved if one["id"] in counted and one["kind"] == "work"], [("u1", "delivered")])

    def test_a_kept_day_that_is_damaged_or_of_another_shape_is_made_again(self):
        self.old("u1")
        self.units()
        good = self.day_file().read_text(encoding="utf-8")
        for bad in ("", good[:40], "[]", "null", good.replace('"shape":[2', '"shape":[1').replace("delivered", "not delivered"), '{"shape":1}',
                    good[:good.index(',"answers"')] + "}", good[:good.index(',"answers"')] + ',"answers":[1]}', good.replace('"mark"', '"marks"')):
            with self.subTest(bad[:20]):
                self.day_file().write_text(bad, encoding="utf-8")
                self.assertEqual(self.units(), {"u1": "delivered"})
                self.assertEqual(self.day_file().read_text(encoding="utf-8"), good)

    def test_a_damaged_summary_cannot_turn_a_hold_into_a_delivery(self):
        original = self.old("u1", "cannot tell") / "record.json"
        record = original.read_bytes()
        self.assertEqual(self.station().tally()[0]["waiting for a person"], 1)
        good = self.day_file().read_bytes()
        # Syntactically valid damage. Source identity and all dates still match.
        self.day_file().write_bytes(good.replace(b'"cannot tell"', b'"delivered"  '))
        self.assertEqual(self.station().tally()[0]["waiting for a person"], 1)
        self.assertEqual(self.day_file().read_bytes(), good)
        self.assertEqual(original.read_bytes(), record)

    def test_byte_only_reader_keeps_every_byte_across_short_and_large_reads(self):
        path = self.old("u1") / "record.json"
        station = self.station()
        original = os.read
        for data in (b"", b"\x00", b"a" * 16384, b"b" * 65537, b"end\x1a\r\n\xff"):
            path.write_bytes(data)
            with mock.patch("os.read", side_effect=lambda fd, size: original(fd, min(5, size))):
                self.assertEqual(station.byte_record(path), (hashlib.sha256(data).hexdigest(), data))
            self.assertEqual(station.byte_record(path)[1], data)
        path.unlink()
        self.assertEqual(station.byte_record(path), (None, None))

    def test_byte_only_count_sees_same_size_rewrites_and_rechecks_the_dashboard(self):
        path = self.old("u1", "cannot tell") / "record.json"
        status = path.stat()
        self.assertEqual(self.units(), {"u1": "cannot tell"})
        station, versions = self.station(), {}
        with mock.patch.dict(station.answers.__globals__, BYTE_RECORDS=True):
            station.everything(versions=versions)
            self.assertTrue(station.same_records(versions))
            self.assertEqual(station.tally()[0]["waiting for a person"], 1)
            path.write_bytes(path.read_bytes().replace(b'"cannot tell"', b'"delivered"  '))
            os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns))
            self.assertEqual(path.stat().st_size, status.st_size)
            self.assertFalse(station.same_records(versions))
            self.assertEqual(station.tally()[0]["delivered"], 1)
            path.write_bytes(b"{")
            self.assertEqual(station.answers(), {})
            self.assertTrue(station.damaged())

    def test_a_failed_byte_read_keeps_the_day_and_closes_the_descriptor(self):
        self.old("u1")
        station = self.station()
        with mock.patch.dict(station.answers.__globals__, BYTE_RECORDS=True):
            station.answers()
            saved = self.day_file().read_bytes()
            for error in (OSError("disk read"), FileNotFoundError("disappeared during read")):
                with mock.patch("os.read", side_effect=error) as read, mock.patch("os.close", wraps=os.close) as close, \
                        self.assertRaises(type(error)):
                    station.answers()
                close.assert_any_call(read.call_args.args[0])
                self.assertEqual(self.day_file().read_bytes(), saved)

    def test_an_io_error_cannot_remove_a_job_from_a_day_or_its_summary(self):
        path = self.old("u1") / "record.json"
        self.assertEqual(self.units(), {"u1": "delivered"})
        saved = self.day_file().read_bytes()
        def unavailable(real):
            def access(name, *args, **kwargs):
                if not isinstance(name, int) and Path(name) == path:
                    raise OSError("interrupted read")
                return real(name, *args, **kwargs)
            return access
        with mock.patch("os.stat", side_effect=unavailable(os.stat)), mock.patch("os.open", side_effect=unavailable(os.open)), \
                self.assertRaisesRegex(OSError, "interrupted read"):
            self.units()
        self.assertEqual(self.day_file().read_bytes(), saved)
        self.assertEqual(self.units(), {"u1": "delivered"})

    def test_only_what_changed_is_read_again(self):
        for number in range(40):
            self.old(f"u{number}", at=f"02:{number:02d}:00")
        self.units()
        station, read = self.station(), []
        with mock.patch.dict(station.answers.__globals__, read=lambda path, *args: read.append(path.parent.name) or station.read(path, *args)):
            station.everything()
            self.assertEqual(read, [])
            changed = self.old("u40", at="03:00:00")
            self.assertEqual(len(station.everything()[0]), 41)
        self.assertEqual(read, [changed.name])

    def test_a_damaged_record_of_a_kept_day_is_named_every_time(self):
        self.old("u1")
        broken = self.old("u2") / "record.json"
        broken.write_text(broken.read_text(encoding="utf-8")[:60], encoding="utf-8")
        for _ in range(2):
            done = self.run_it("count")
            self.assertEqual(json.loads(done.stdout)[0]["attempts"], 1)
            self.assertIn(broken.parent.name, done.stderr)

    def test_an_earlier_days_page_is_written_only_when_something_on_it_changed(self):
        old, _ = self.old("u1"), self.old("u2", day="2026-03-06")
        self.station().page()
        path = self.home / "days" / f"{moment('2026-03-04T02:00:00+00:00').astimezone():%Y-%m-%d}.html"
        os.utime(path, (1, 1))
        self.station().page()
        self.assertEqual(path.stat().st_mtime, 1)
        self.run_it("decide", old.name, "not delivered", "Ana Silva", "It fell.")
        self.assertIn("It fell.", path.read_text(encoding="utf-8"))

    # ---- a save is whole or it is not there

    def test_a_save_that_is_cut_short_leaves_what_was_there_before_and_nothing_beside_it(self):
        folder = self.old("u1")
        before = (folder / "record.json").read_bytes()
        station = self.station()
        with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            station.decide([folder.name, "not delivered", "Ana Silva"])
        self.assertEqual([(path.name, path.read_bytes()) for path in folder.iterdir()], [("record.json", before)])
        with mock.patch("os.fsync", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            station.record(self.finding())
        self.assertEqual([path.name for path in (self.home / "records").iterdir()], [folder.name])      # and no pictures without an answer

    def test_two_programs_that_save_in_one_second_keep_both(self):
        station = self.station()
        real, first = Path.mkdir, []

        def slow(path, *given, **more):                      # the other program makes the folder between looking and making
            if not first and path.parent.name == "records":
                first.append(path)
                real(path, *given, **more)
            return real(path, *given, **more)
        with mock.patch.object(Path, "mkdir", slow), contextlib.redirect_stdout(io.StringIO()):
            station.record(self.finding())
        self.assertEqual([one["id"] for one in self.saved()], [first[0].name + "-2"])

    # ---- one name is one unit, and one unit is one kind of thing

    def test_a_name_that_is_used_again_the_next_night_is_refused(self):
        self.assertEqual(self.run_it("record", said=self.finding(attempt="u1", ended="2026-12-07T23:00:00")).returncode, 0)
        refused = self.run_it("record", said=self.finding(attempt="u1", ended="2026-12-08T23:00:00", verdict="not delivered"))
        self.assertIn("already has an answer, for work that ended 2026-12-07T23:00:00", refused.stderr)
        self.assertIn("2026-12-08-u1", refused.stderr)       # a name that can be used
        self.assertEqual([one["verdict"] for one in self.saved()], ["delivered"])
        for more in ({"ended": "2026-12-07T22:58:00"}, {"ended": "2026-12-07"}, {"kind": "rehearsal"}, {"attempt": "u11"}, {"same_attempt": True}):
            done = self.run_it("record", said=self.finding(**{"attempt": "u1", "ended": "2026-12-08T23:00:00", **more}))
            self.assertEqual(done.returncode, 0, (more, done.stderr))

    def test_a_name_that_starts_again_each_shift_is_refused_too(self):
        """Attempt 1 at one in the morning and attempt 1 at nine are two units. So may they be where nobody wrote a time down."""
        self.run_it("record", said=self.finding(attempt="1", ended="2026-12-07T01:00:00"))
        for ended in ("2026-12-07T09:00:00", "unknown", None):
            refused = self.run_it("record", said=self.finding(attempt="1", ended=ended, verdict="not delivered"))
            self.assertIn('"same_attempt": true', refused.stderr, ended)
            self.assertEqual(len(list((self.home / "records").iterdir())), 1)        # and nothing of it stays behind
        self.run_it("record", said=self.finding(attempt="no time", ended="unknown"))
        self.assertEqual(self.run_it("record", said=self.finding(attempt="no time", ended="unknown")).returncode, 0)     # a moment later

    def test_the_newest_word_of_a_person_stands_whichever_answer_it_was_given_on(self):
        word = lambda came, at: {"decision": came, "by": "Ana Silva", "utc": f"2026-03-04T{at}+00:00"}
        self.old("u1", decision=word("not delivered", "12:00:00"))
        self.old("u1", again="-2", said="2026-03-04T05:00:00+00:00", decision=word("delivered", "05:30:00"))
        self.assertEqual(self.came(), {"u1": ("not delivered", None)})

    def test_a_unit_that_nobody_timed_waits_when_something_was_wrong_that_day(self):
        self.old("only the day", ended="2026-03-04")
        self.old("unknown", ended="unknown", said="2026-03-04T02:40:00+00:00")
        self.old("the day before", ended="2026-03-02")
        self.old("decided", ended="2026-03-04", decision={"decision": "delivered", "by": "Ana Silva", "utc": "2026-03-04T05:00:00+00:00"})
        self.assertEqual({came for came, _ in self.came().values()}, {"delivered"})
        self.trouble()
        self.assertEqual({name: came for name, (came, _) in self.came().items()},
                         {"only the day": "cannot tell", "unknown": "cannot tell", "the day before": "delivered", "decided": "delivered"})

    def test_a_site_export_that_cannot_be_opened_is_not_the_same_as_no_export(self):
        self.old("u1")
        self.assertEqual(self.came()["u1"][0], "delivered")
        (self.home / "orders.csv").mkdir()
        self.assertEqual(self.came()["u1"][0], "cannot tell")
        self.assertIn("cannot be read", self.came()["u1"][1])

    def test_with_a_damaged_list_of_the_site_nothing_counts_as_delivered(self):
        """It may have lost the very line that says "rejected"."""
        self.old("u1")
        self.old("u2", decision={"decision": "delivered", "by": "Ana Silva", "utc": "2026-03-04T05:00:00+00:00"})
        (self.home / "orders.csv").write_text("day,order,status,attempt\n2026-03-04,A1,rejec", encoding="utf-8")
        self.assertEqual({name: came for name, (came, _) in self.came().items()}, {"u1": "cannot tell", "u2": "delivered"})
        self.assertIn("cannot be read", self.came()["u1"][1])

    def test_an_answer_without_a_name_is_refused_because_two_would_count_as_one(self):
        for attempt in (None, "", " "):
            self.assertIn("the run's own name", self.run_it("record", said=self.finding(attempt=attempt)).stderr)
        self.assertEqual(self.saved(), [])

    def test_a_rehearsal_that_the_watch_took_for_work_is_a_rehearsal(self):
        self.old("r1")                                       # nobody had told the watch what it was
        self.old("r1", again="-2", said="2026-03-04T02:05:00+00:00", kind="rehearsal")
        self.assertEqual(self.station().tally(), [])
        self.old("r1", again="-3", said="2026-03-04T02:06:00+00:00")
        self.assertEqual(self.station().tally()[0]["delivered"], 1)      # it was work after all: the newest word stands

    # ---- what waits for a person says so, everywhere

    def trouble(self, kind="camera_moved", opened="02:30:00", good="02:10:00", **more):
        at = lambda text: moment(f"2026-03-04T{text}+00:00")
        return incidents.open_incident(self.home, kind, at(opened), "What was seen.", last_good=good and at(good), **more)

    def test_a_held_unit_waits_for_a_person_on_the_page_and_in_every_count(self):
        self.old("before", at="02:05:00")
        held = self.old("after", at="02:20:00")
        self.trouble()
        self.assertEqual(self.came(), {"before": ("delivered", None), "after": ("cannot tell", "Held: A camera is no longer where it was approved")})
        self.station().page()
        page = (self.home / "index.html").read_text(encoding="utf-8")
        self.assertIn("<b>Waiting for a person</b> Held: A camera is no longer where it was approved. The answer itself was: delivered.", page)
        self.assertIn("1 waiting for you", page)
        self.assertIn("cannot tell (Held: A camera is", self.run_it("checked").stdout)
        self.assertEqual([self.station().tally()[0][key] for key in ("delivered", "waiting for a person")], [1, 1])
        begins = moment("2026-03-04T01:00:00+00:00").astimezone()
        line = self.run_it("shift", f"{begins:%Y-%m-%d}", f"{begins:%H:%M}-{begins + timedelta(hours=3):%H:%M}", "3").stdout
        self.assertTrue(line.strip().endswith(",3,180,1,0,0,0"), line)
        self.run_it("decide", held.name, "delivered", "Ana Silva", "I looked.")
        self.assertEqual(self.came()["after"], ("delivered", None))

    def test_an_answer_that_comes_after_the_trouble_from_pictures_of_the_trouble_frees_nothing(self):
        picture = lambda at: [{"when": "end", "view": "side", "file": "a.jpg", "sha256": at, "file_time_utc": f"2026-03-04T{at}+00:00"}]
        self.old("late", at="02:20:00", said="2026-03-04T04:00:00+00:00", pictures=picture("02:20:05"))
        self.old("looked again", at="02:20:00", said="2026-03-04T04:00:00+00:00", pictures=picture("03:30:00"), source="live")
        self.old("cut out later", at="02:20:00", said="2026-03-04T04:00:00+00:00", pictures=picture("03:30:00"), source="saved run")
        self.old("scale", at="02:20:00", said="2026-03-04T04:00:00+00:00", pictures=picture("02:20:05"), settled_by="weight")
        name = self.trouble()
        incidents.add(self.home, name, "false alarm", moment("2026-03-04T02:40:00+00:00"), who="person", person="sam", why="It was not.")
        self.assertEqual({came for came, _ in self.came().values()}, {"delivered"})
        name = self.trouble(opened="02:41:00")
        incidents.add(self.home, name, "fixed", moment("2026-03-04T03:00:00+00:00"), who="person", what="put back")
        for check in incidents.load(self.home, name)["missing"]:
            incidents.add(self.home, name, "check", moment("2026-03-04T03:00:00+00:00"), who="person", check=check, passed=True)
        incidents.add(self.home, name, "released", moment("2026-03-04T03:00:00+00:00"), who="person", person="sam")
        self.assertEqual({name: came for name, (came, _) in self.came().items()},
                         {"late": "cannot tell", "looked again": "delivered", "cut out later": "cannot tell", "scale": "delivered"})

    def test_a_site_correction_reaches_the_saved_page_after_restoring_the_timestamp(self):
        self.old("u1")
        path = self.home / "orders.csv"
        state, made = {}, []

        def write(key, action, root):
            self.assertEqual(key, "page")
            action(root)
            made.append((root / "index.html").read_text(encoding="utf-8"))
            return True

        io = mock.Mock(page=watch.page, later=write)
        for word in ("accepted", "rejected", "accepted"):
            path.write_text(f"day,order,status,attempt\n2026-03-04,1,{word},u1\n", encoding="utf-8")
            os.utime(path, ns=(1_800_000_000_000_000_000,)*2)
            watch.keep_page(self.home, io, state)
            state["page"]["making"] = False
            watch.keep_page(self.home, io, state)
        self.assertEqual(len(made), 3)
        self.assertEqual(["<b>Waiting for a person</b>" in page for page in made], [False, True, False])
        self.assertIn("record says not delivered", made[1])

    def test_where_the_site_says_something_else_it_waits_for_a_person(self):
        for name, verdict in (("yes-no", "delivered"), ("no-yes", "not delivered"), ("yes-yes", "delivered"), ("ask-yes", "cannot tell")):
            self.old(name, verdict)
        self.old("helped", facts={"finished_by": "person"})
        (self.home / "orders.csv").write_text("day,order,status,attempt\n2026-03-04,1,rejected,yes-no\n2026-03-04,2,accepted,no-yes\n"
                                              "2026-03-04,3,accepted,yes-yes\n2026-03-04,4,accepted,ask-yes\n", encoding="utf-8")
        came = self.came()
        self.assertEqual({name: state for name, (state, _) in came.items()}, {
            "yes-no": "cannot tell", "no-yes": "cannot tell", "yes-yes": "delivered", "ask-yes": "delivered", "helped": "cannot tell"})
        self.assertEqual(came["yes-no"][1], "The site's record says not delivered and Station's answer says delivered")
        self.assertIn("The site decides", came["helped"][1])
        (self.home / "orders.csv").write_text("not,a,list\n1,2\n", encoding="utf-8")
        self.assertIn("orders.csv", self.run_it("count").stderr)          # said, and never a reason to show no count

    def test_packed_page_and_summary_follow_the_current_site_list_without_sharing_it(self):
        import zipfile

        self.old("u1")
        path = self.home / "orders.csv"
        for word, outcome in (("accepted", "delivered"), ("rejected", "cannot tell"), ("rejec", "cannot tell")):
            path.write_text(f"day,order,status,attempt\n2026-03-04,1,{word},u1\n", encoding="utf-8")
            os.utime(path, ns=(1_800_000_000_000_000_000,)*2)
            done = self.run_it("pack")
            self.assertEqual(done.returncode, 0, done.stderr)
            with zipfile.ZipFile(self.home / "pack.zip") as archive:
                self.assertNotIn("orders.csv", archive.namelist())
                raw = archive.read("summary.json")
                self.assertEqual(raw, (self.home / "summary.json").read_bytes())
                report = json.loads(raw)
                self.assertEqual(report["attempts"][0]["outcome"], outcome)
                self.assertEqual(bool(report["could_not_be_read"]), word == "rejec")
                self.assertEqual(b"<b>Waiting for a person</b>" in archive.read("index.html"), outcome == "cannot tell")

    def test_the_sites_copy_says_the_same_and_names_no_trouble_file(self):
        self.old("u1", at="02:20:00")
        self.trouble()
        self.assertEqual(self.run_it("pack").returncode, 0)
        import zipfile
        with zipfile.ZipFile(self.home / "pack.zip") as pack:
            self.assertIn("Waiting for a person", pack.read("index.html").decode())
            self.assertFalse([name for name in pack.namelist() if "incidents" in name or name.startswith("days/2026030") and name.endswith(".json")])


if __name__ == "__main__":
    unittest.main()
