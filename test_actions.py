"""One set of actions for typed commands, agents and the desktop app: what each does, and what an agent can never do for a person."""
import contextlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import actions
import agent_link
import channels
import common
import incidents
import kinds
import picture

HERE = Path(__file__).resolve().parent
NOW = datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc)


class Actions(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(HERE / "jobs", self.root / "jobs")
        self.now, self.sent = NOW, []
        nothing_leaves = mock.patch.object(channels, "send", lambda orders, wires=None: [self.sent.append(one) or {"ok": True} for one in orders])
        nothing_leaves.start()
        self.addCleanup(nothing_leaves.stop)

    def do(self, name, later=0, **fields):
        self.now += timedelta(seconds=later)
        said = actions.do(self.root, name, fields, self.now)
        return said["text"] if isinstance(said, dict) else said

    def person(self, name, *ways):
        self.do("save", part="person", value=json.dumps({"id": name, "name": name.capitalize(), "roles": ["operator"], "channels": ways}))

    def refused(self, because, name, **fields):
        with self.assertRaisesRegex(ValueError, because):
            self.do(name, **fields)

    def test_every_action_is_a_tool_that_agents_accept(self):
        tools = actions.tools(self.root)
        self.assertEqual({one["name"] for one in tools}, set(actions.ACTIONS))
        for one in tools:
            with self.subTest(one["name"]):
                shape = agent_link.definition(one)
                self.assertLess(len(json.dumps(shape)), 4000)
                self.assertNotIn("\u2014", json.dumps(shape, ensure_ascii=False))
        self.assertLess(len(json.dumps([agent_link.definition(one) for one in tools])), 32000)

    def test_looking_changes_nothing(self):
        before = sorted(self.root.rglob("*"))
        for name, one in actions.ACTIONS.items():
            if one["reads_only"] and not any(field.get("required") for field in one["input"].values()) and name not in ("doctor", "robot_line"):
                with self.subTest(name), contextlib.suppress(ValueError):
                    self.do(name)
        self.assertEqual(sorted(self.root.rglob("*")), before)

    def test_what_a_person_must_say_needs_a_persons_name(self):
        for name, one in actions.ACTIONS.items():
            if one["person"] and "by" in one["input"]:
                with self.subTest(name):
                    self.assertTrue(one["input"]["by"]["required"])
        self.do("report", kind="spill", seen="Oil under the bench", by="Ana")
        for nobody in ("", "  ", "agent", "Claude", "codex", "AI"):
            with self.subTest(nobody):
                self.refused("name", "release", by=nobody)
                self.refused("name|person", "false_alarm", by=nobody, why="fine")
                self.refused("name|person", "answer", word="mine", by=nobody)

    def test_a_named_incident_needs_no_scan_of_other_folders(self):
        name = incidents.open_incident(self.root, "jam", self.now, "Two cups stuck")
        with mock.patch.object(incidents, "_all", side_effect=AssertionError("unrelated incidents read")):
            self.assertIn("Two cups stuck", self.do("trouble", incident=name))
        self.refused(name, "trouble", incident="missing")

    def test_trouble_from_the_first_word_to_the_end(self):
        said = self.do("report", kind="jam", seen="Two cups stuck in the feeder", by="Ana")
        self.assertIn("THE WATCH IS NOT RUNNING", said)
        self.assertIn("already open", self.do("report", kind="jam", seen="Still stuck", by="Ana"))
        self.assertIn("Two cups stuck", self.do("trouble"))
        self.do("answer", word="mine", by="Sam")
        self.refused("shown|missing|proof|first|not", "release", by="Sam")
        self.do("answer", word="fixed", by="Sam", says="Took both cups out", later=300)
        one = incidents.every(self.root, still_open=True)[0]
        self.assertEqual((one["owner"]["person"], one["fixed"]["what"]), ("Sam", "Took both cups out"))
        for check in list(one["missing"]):
            if check not in actions.proof.PROOFS:
                self.do("confirm", check=check, by="Sam", says="I walked around it, nothing is left", later=30)
        self.refused("use one of arm check", "confirm", check="next unit good", by="Sam", says="it was good")
        self.do("false_alarm", by="Sam", why="It was a test", later=30)
        self.assertTrue(self.do("trouble").startswith("Nothing is open."))

    def test_settings_are_checked_and_kept_apart(self):
        self.do("save", part="site", value='{"hours": "mon-fri 22:00-06:00", "travel_min": 40}')
        self.do("save", part="site", value='{"units_needed": 300}')
        self.assertEqual(common.read(self.root / "watch" / "site.json"), {"hours": "mon-fri 22:00-06:00", "travel_min": 40, "units_needed": 300})
        self.refused("means nothing here", "save", part="site", value='{"hour": "always"}')
        self.refused("JSON", "save", part="site", value="{hours: always}")
        self.refused("one of", "save", part="agent", value='{"agent": "hal"}')
        self.do("save", part="person", value='{"id": "sam", "name": "Sam", "roles": ["operator"], "channels": [{"by": "ntfy"}]}')
        self.do("save", part="person", value='{"id": "ana", "name": "Ana", "roles": ["floor"], "channels": [{"by": "ntfy"}]}')
        self.assertIn('"id": "ana"', self.do("settings", part="person"))
        topic = next(iter(common.read(self.root / "watch" / "secrets.json").values()))
        self.assertNotIn(topic, self.do("settings", part="person"))
        self.do("remove", part="person", id="ana", by="Sam") if "by" in actions.ACTIONS["remove"]["input"] else self.do("remove", part="person", id="ana")
        self.assertNotIn('"id": "ana"', self.do("settings", part="person"))
        self.assertIn("no longer on the list", self.sent[-1][2]["text"])

    def test_a_setting_cannot_read_out_a_key_or_silence_somebody_unheard(self):
        kept = self.root / "watch" / "secrets.json"
        common.write(kept, {"app": "a-very-private-key", "ntfy-ana-topic": "fs-hers"})
        sam = {"id": "sam", "name": "Sam", "roles": ["operator"], "channels": [{"by": "ntfy"}]}
        for field in ("topic", "answers"):
            for name in ("app", "ntfy-ana-topic"):
                self.refused("Leave", "save", part="person", value=json.dumps(dict(sam, channels=[{"by": "ntfy", field: name}])))
        self.assertIn(f"exactly: {common.read(kept).get('ntfy-sam-topic') or 'fs-'}", self.do("save", part="person", value=json.dumps(sam)))
        self.refused("was not kept for box.local", "save", part="person",
                     value=json.dumps(dict(sam, channels=[{"by": "ntfy", "server": "http://box.local", "token": "app"}])))
        self.assertEqual(self.sent, [])
        self.do("save", part="person", value=json.dumps(sam))                       # the same again changes nothing, and nobody is told
        self.assertEqual(self.sent, [])
        self.do("save", part="person", value=json.dumps(dict(sam, hours="mon-fri 09:00-17:00", drilled="yes")))
        self.assertIn("your hours or your roles", self.sent.pop()[2]["text"])
        self.assertNotIn("drilled", common.read(self.root / "watch" / "people.json")["people"][0])
        self.refused("already taken|agreed", "save", part="person", value=json.dumps(dict(sam, agreed="yes")))

    def test_a_second_injury_calls_again_and_other_trouble_is_one_incident(self):
        for _ in range(2):
            self.do("report", kind="someone_hurt", seen="Somebody is on the floor.", by="Ana")
            self.do("report", kind="noise_or_smell", seen="A new noise.", by="Ana")
        self.assertEqual(sorted(one["kind"] for one in incidents.every(self.root)), ["noise_or_smell", "someone_hurt", "someone_hurt"])

    def test_trouble_that_cannot_be_saved_says_whom_to_call(self):
        with mock.patch.object(common, "append", side_effect=OSError(28, "No space left on device")):
            self.refused("Call the emergency number and the operator yourself, now", "report", kind="someone_hurt", seen="Somebody is on the floor.")
            self.refused("Tell the operator yourself", "report", kind="noise_or_smell", seen="A new noise.")

    def test_trouble_that_is_reported_again_after_the_fix_was_not_fixed(self):
        self.do("report", kind="jam", seen="Two cups stuck", by="Ana")
        self.do("answer", word="fixed", by="Ana", later=60)
        self.assertIn("people are called again", self.do("report", kind="jam", seen="Another one is stuck", by="Ana", later=60))
        now, = incidents.every(self.root, still_open=True)
        self.assertEqual((now["fixed"], now["failed_fixes"]), (None, 1))
        self.assertIn("Your words are added", self.do("report", kind="jam", seen="Still stuck", by="Ana", later=60))

    def test_lines_about_units_are_no_word_about_how_the_robot_is(self):
        (self.root / "outbox").mkdir(exist_ok=True)
        for voices, asked in (({}, False), ({"outbox/robot": {"state": "running"}}, True)):
            common.write(self.root / "watch" / "state.json", {"feeds": {"voices": voices}})
            self.do("report", kind="robot_stopped", seen="It stands still", part=str(asked), by="Ana")
            self.assertEqual("robot answers" in incidents.every(self.root, still_open=True)[0]["needs"], asked)

    def test_an_entry_that_spoils_the_list_of_sources_can_be_put_right(self):
        (self.root / "runs").mkdir()
        common.write(self.root / "watch" / "sources.json", [{"id": "runs", "from": "runs"}])
        self.do("save", part="source", value=json.dumps({"id": "runs", "from": "runs", "path": str(self.root / "runs")}))
        self.assertEqual(common.read(self.root / "watch" / "sources.json")[0]["path"], str(self.root / "runs"))

    def test_no_report_waits_for_a_time_that_cannot_be_read(self):
        here = self.now.astimezone()
        ago = lambda minutes: here - timedelta(minutes=minutes)
        for said, good in ((f"{ago(80):%H:%M}", ago(80)), (f"{ago(-5):%H:%M}", ago(1435)), (f"{ago(80):%I:%M %p}", ago(80)),
                           ("yesterday", None), ("2099-01-01T10:00", None), ("25:61", None)):
            with self.subTest(said):
                told = self.do("report", kind="someone_hurt", seen="A cut hand.", last_good=said, later=60)
                name = re.search(r"Opened ([\w-]+)", told).group(1)
                kept = incidents.load(self.root, name)["last_good"]
                self.assertEqual(kept and common.moment(kept), good and good.replace(second=0, microsecond=0))
                here += timedelta(minutes=1)
        self.assertIn('"yesterday" is no moment', self.do("report", kind="someone_hurt", seen="A cut hand.", last_good="yesterday"))

    def test_trouble_that_a_person_reports_asks_only_for_what_this_station_can_show(self):
        self.do("report", kind="spill", seen="Oil under the bench", by="Ana")
        self.do("answer", word="fixed", by="Ana", later=60)
        self.do("confirm", check="area checked", by="Ana", says="It is dry.", later=60)
        self.assertIn("released", self.do("release", by="Ana", later=60))
        way = {"from": "url", "address": "http://127.0.0.1:9/x.jpg"}
        for mount, same in (("arm", False), ("fixed", True)):                      # the camera on the arm cannot say where the bench stands
            camera = {"id": "one", "view": "wrist" if mount == "arm" else "side", "mount": mount, "picture": way, "marks": [[0, 0]]}
            common.write(self.root / "watch" / "cameras.json", [camera])
            with self.subTest(mount), mock.patch.object(actions.cameras, "load", lambda root: common.read(root / "watch" / "cameras.json")):
                self.do("report", kind="bench_moved", seen="Somebody pushed it", part=mount, by="Ana")
                self.assertEqual("same view" in incidents.every(self.root, still_open=True)[0]["needs"], same)
                self.do("false_alarm", by="Ana", why="It was not", incident=incidents.every(self.root, still_open=True)[0]["id"], later=60)
        (self.root / "watch" / "sources.json").write_text("{ not whole", encoding="utf-8")
        self.assertIn("Opened", self.do("report", kind="spill", seen="Oil again", by="Ana"))

    def test_the_full_name_said_at_the_station_is_the_person_on_the_list(self):
        for name in ("sam", "ana"):
            self.person(name, {"by": "ntfy"})
        self.do("report", kind="jam", seen="Two cups stuck", by="Ana")
        self.do("answer", word="cannot", by="Sam Rivera")
        self.do("answer", word="mine", by="Ana Silva")
        one = incidents.every(self.root)[0]
        self.assertEqual((one["owner"]["person"], one["answers"][0]["person"], one["events"][-1]["by"]), ("ana", "sam", "Ana Silva"))
        self.do("answer", word="fixed", by="Ana Silva")
        self.assertEqual(incidents.every(self.root)[0]["claimed"]["person"], "ana")

    def test_an_agents_own_name_is_not_a_persons_word(self):
        self.do("report", kind="smoke_or_fire", seen="Smoke", by="Claude")
        self.do("answer", word="fixed", by="Ana Silva")
        self.assertIn("agent's reading", self.do("cause", cause="a worn cable", why="It is black.", sure="a guess", by="Claude"))
        one = incidents.every(self.root)[0]
        self.assertEqual((one["found_by"], one["cause"]["who"]), ("agent", "agent"))
        self.assertNotIn("agent's reading", self.do("cause", cause="a worn cable", why="I saw it.", sure="seen directly", by="Ana Silva"))
        self.assertEqual(incidents.every(self.root)[0]["cause"]["who"], "person")

    def test_what_they_answered_a_test_on_has_to_be_there_still(self):
        ntfy, email = {"by": "ntfy"}, {"by": "teams", "address": "https://example.logic.azure.com/x"}
        path = self.root / "watch" / "people.json"
        with mock.patch.object(channels, "fill", lambda by, way, kept: (way, [])):
            self.person("sam", ntfy)
            book = common.read(path)
            book["people"][0].update(drilled=common.stamp(self.now), drilled_on="ntfy")
            common.write(path, book)
            self.person("sam", ntfy, email)
            self.assertIn("drilled", common.read(path)["people"][0])
            self.person("sam", email)
            self.assertNotIn("drilled", common.read(path)["people"][0])

    def test_people_saved_by_two_programs_at_once_are_both_kept(self):
        read, both = common.read, threading.Barrier(2)

        def slowly(path, default=None):
            found = read(path, default)
            if Path(path).name == "people.json" and threading.current_thread() is not threading.main_thread():
                with contextlib.suppress(threading.BrokenBarrierError):
                    both.wait(0.2)                                  # both have read before either writes, unless one has to wait
            return found
        with mock.patch.object(common, "read", slowly):
            threads = [threading.Thread(target=self.person, args=(name, {"by": "ntfy"})) for name in ("ana", "ben")]
            [one.start() for one in threads], [one.join() for one in threads]
        self.assertEqual(sorted(one["id"] for one in common.read(self.root / "watch" / "people.json")["people"]), ["ana", "ben"])

    def test_an_agent_is_told_that_a_record_is_damaged(self):
        folder = self.root / "records" / "20260303T220000Z-r1"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text('{"id": "x", "att', encoding="utf-8")
        for name in ("count", "checked"):
            self.assertIn("20260303T220000Z-r1/record.json", self.do(name))

    def test_no_agent_signs_as_a_person(self):
        for name in ("GPT-5", "ChatGPT", "the operator", "n/a", "me", "Claude Opus", "test", "", "AI agent", "on call"):
            with self.subTest(name), self.assertRaises(ValueError):
                actions.person(name)
        for name in ("Sam", "Ana Ruiz", "Li", "Zoë"):
            self.assertEqual(actions.person(name), name)

    def test_a_planned_stop_is_a_day_at_most_and_says_which_day(self):
        self.refused("a day at most", "pause", minutes=60 * 24 * 14, why="holidays", by="Sam")
        self.assertRegex(self.do("pause", minutes=30, why="clean", by="Sam"), r"Planned: \w+ \d\d March ")

    def test_which_cameras_for_work_in_a_few_words(self):
        said = self.do("layout", job="pack orders into mailers")
        self.assertIn("Pack orders", said)
        self.assertIn("overhead", said)
        self.assertIn("Leave the cameras that the robot's own model uses", said)

    def test_typed_commands_take_values_in_order_or_by_name(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            actions.main(self.root, "report", ["noise_or_smell", "A grinding sound", "by=Ana"])
            actions.main(self.root, "report", ["--help"])
        one = incidents.every(self.root)[0]
        self.assertEqual((one["kind"], one["seen"]), ("noise_or_smell", "A grinding sound"))
        self.assertIn("may be left out", out.getvalue())
        with self.assertRaises(ValueError):
            actions.main(self.root, "report", ["nonsense", "x"])
        with contextlib.redirect_stdout(out):
            actions.main(self.root, "false-alarm", ["--by", "Ana Silva", "--why=It was the fan"])
        self.assertEqual(incidents.every(self.root)[0]["events"][-1]["by"], "Ana Silva")
        for typed, says in ((["--name", "Ana"], "There is no --name"), (["--by"], "by needs a value")):
            with self.assertRaisesRegex(ValueError, says):
                actions.main(self.root, "release", typed)

    def test_a_setting_that_a_shell_has_spoiled_is_told_about_the_file(self):
        for typed in (["site", "{hours: mon-fri", "22:00-06:00}"], ["site", "{hours:always}"]):
            with self.assertRaisesRegex(ValueError, "Put it in a file"):
                actions.main(self.root, "save", typed)
        file = self.root / "site.txt"
        file.write_bytes('{"hours": "always"}'.encode("utf-16"))                    # how PowerShell writes it
        with contextlib.redirect_stdout(io.StringIO()):
            actions.main(self.root, "save", ["site", str(file)])
        self.assertEqual(common.read(self.root / "watch" / "site.json"), {"hours": "always"})
        with self.assertRaisesRegex(ValueError, "Put it in a file"):
            actions.main(self.root, "save", ["site", "{standing:", "true}"])        # the black window of Windows takes the quotes out too
        with contextlib.redirect_stdout(io.StringIO()):      # so what the plan prints has none
            actions.main(self.root, "save", ["site", "standing=true", "stop_by=17:00", "settled_by=scale"])
        self.assertEqual(common.read(self.root / "watch" / "site.json"), {"hours": "always", "standing": True, "stop_by": "17:00", "settled_by": ["scale"]})

    def test_only_what_a_person_sees_now_is_approved(self):
        top = {"id": "top", "view": "overhead", "mount": "fixed", "picture": {"from": "file", "path": "top.png"}}
        self.do("save", part="camera", value=json.dumps(top))
        def put(shade, ago=0):
            picture.write_png(self.root / "top.png", 64, 48, [bytes((shade + x * y) % 256 for x in range(64)) for y in range(48)])
            os.utime(self.root / "top.png", (self.now.timestamp() - ago,) * 2)
            return (self.root / "top.png").read_bytes()
        def approved():
            self.do("approve_view", camera="top", by="Alex Lee")
            newest = max((self.root / "watch" / "views" / "top").iterdir())
            return [path.read_bytes() for path in sorted(newest.glob("[0-9]*.png"), key=lambda path: int(path.stem))]
        for shade in range(14):                              # weeks ago, when it hung somewhere else
            put(shade)
            self.do("look", camera="top", keep=True, later=60)
        self.now += timedelta(days=9)
        new = []
        for shade in range(100, 104):
            new.append(put(shade))
            self.assertIn(f"{len(new)} put aside", self.do("look", camera="top", keep=True, later=1))
        self.assertEqual(approved(), new)
        for shade in range(200, 215):                        # more than can be used: the newest count
            new.append(put(shade))
            self.do("look", camera="top", keep=True, later=1)
        self.assertEqual(approved(), new[-12:])

        put(1, ago=14 * 3600)
        said = actions.do(self.root, "look", {"camera": "top", "keep": True}, self.now)
        self.assertIn("14 h old", said["text"])
        self.assertNotIn("put aside", said["text"])
        self.assertEqual(said["pictures"][0]["label"], "top, not now: an old picture")
        self.refused("14 h old", "approve_view", camera="top", by="Alex Lee")

    def test_a_camera_is_never_the_robots_controller_under_another_name(self):
        common.write(self.root / "watch" / "sources.json", [{"id": "arm", "from": "ur", "host": "192.168.1.20"}])
        camera = {"id": "top", "view": "overhead", "mount": "fixed", "picture": {"from": "url", "address": "http://arm.local/restart"}}
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.20", 0))]):
            self.refused("own controller", "save", part="camera", value=json.dumps(camera))
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.21", 0))]):
            self.assertIn("Saved", self.do("save", part="camera", value=json.dumps(camera)))

    def test_half_a_name_never_signs_and_half_becomes_what_was_found(self):
        for typed in (["review", "Cory", "Roy"], ["samples", "Ana", "Silva", "they", "are", "not", "here", "yet"]):
            with self.assertRaisesRegex(ValueError, f'by="{typed[1]} {typed[2]}"'):
                actions.main(self.root, "tick", typed)
        self.assertFalse((self.root / "oneday.jsonl").exists() or list(self.root.glob("watch/oneday*")))

    def test_the_missing_cause_is_asked_for_by_name(self):
        one = {"step": "checking", "fixed": {}, "missing": ["cause written down"], "id": "x"}
        self.assertIn("cause CAUSE WHY SURE", actions._what_next(dict(one, fixed=True), self.root))

    def test_who_has_to_look_at_the_next_unit_is_said(self):
        one = {"step": "checking", "fixed": {"at": 1}, "missing": ["next unit good"], "id": "x"}
        self.assertIn("Somebody has to look at the next finished unit", actions._what_next(one, self.root))
        common.write(self.root / "watch" / "agent.json", {"agent": "claude", "checks_units": True, "units_a_day": 5})
        for kept, says in (({"job": {"id": "cups"}, "runs": 4}, "Nothing more is needed"), ({"job": {"id": "cups"}, "runs": 5}, "Somebody has to look"),
                           ({"job": None}, "Somebody has to look")):
            common.write(self.root / "watch" / "state.json", {"judging": kept})
            self.assertIn(says, actions._what_next(one, self.root), kept)

    def test_every_kind_can_be_reported(self):
        for kind in kinds.KINDS:
            with self.subTest(kind):
                self.do("report", kind=kind, seen="Seen by hand", part=kind[:20], by="Ana")

    def test_the_guide_has_every_heading(self):
        whole = self.do("guide")
        for heading in ("Keeping watch", "Any cameras, or none", "Checking an attempt"):
            self.assertIn(heading, whole)
            self.assertIn(f"## {heading}", self.do("guide", part=heading))

    def test_a_step_in_is_opened_and_closed(self):
        self.do("stepped_in", on=True, where="at the robot", what="cleared a cup", by="Ana")
        self.do("stepped_in", on=False, later=90)
        self.assertEqual([one["on"] for one in common.lines(self.root / "watch" / "help.jsonl")], [True, False])


if __name__ == "__main__":
    unittest.main()
