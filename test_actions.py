"""One set of actions for typed commands, agents and the desktop app: what each does, and what an agent can never do for a person."""
import contextlib
import io
import json
import shutil
import tempfile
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
        self.assertIn("cause CAUSE WHY SURE", actions._what_next(dict(one, fixed=True)))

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
