import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import outbox

NOW = datetime(2026, 12, 24, 2, 0, tzinfo=timezone.utc)


class Outbox(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root, self.memory = Path(place.name), {}
        self.file = self.root / "outbox" / "robot.jsonl"
        self.file.parent.mkdir()

    def add(self, raw):
        with self.file.open("ab") as out:
            out.write(raw if isinstance(raw, bytes) else raw.encode())

    def look(self):
        """One look, with the memory going through JSON as it does between two starts of Station."""
        events, problems = outbox.read(self.root, self.memory)
        self.memory = json.loads(json.dumps(self.memory))
        return events, [one["seen"] for one in problems]

    def test_a_line_is_read_once_and_only_when_it_is_whole(self):
        self.add('{"at":"2026-12-24T01:00:00Z","event":"start","attempt":"r17","order":"A-1042","operator":"Jo"}\n{"event":"end","att')
        events, problems = self.look()
        self.assertEqual(events, [{"at": "2026-12-24T01:00:00+00:00", "event": "start", "attempt": "r17", "order": "A-1042",
                                   "by": "outbox/robot"}])                         # a field nobody knows goes nowhere
        self.assertEqual(problems, [])
        self.add('empt":"r17","claim":"done"}\n')
        events, problems = self.look()
        self.assertEqual([(one["event"], one["claim"], one["at"]) for one in events], [("end", "done", None)])
        self.assertEqual(self.look(), ([], []))

    def test_a_last_line_without_a_line_end_is_said_once(self):
        self.add('{"event":"alive"}')
        self.assertEqual(self.look(), ([], []))                                    # somebody may still be writing it
        self.assertIn("no line end", self.look()[1][0])

    def test_bad_lines_are_counted_and_quoted_and_the_good_ones_still_read(self):
        self.add('nonsense\n[1]\n{"event":"end"}\n{"event":"state","state":"paused"}\n' + "[" * 100000 + '\n\n{"event":"alive"}\n')
        events, problems = self.look()
        self.assertEqual([one["event"] for one in events], ["alive"])
        self.assertEqual(len(problems), 1)
        self.assertIn('5 lines could not be read. The first: "nonsense"', problems[0])
        self.assertLess(len(problems[0]), 400)

    def test_a_part_that_makes_no_sense_is_left_out_and_said_never_guessed(self):
        self.add('{"at":"soon","event":"end","attempt":17,"claim":"success"}\n{"at":1766570000,"event":"alive"}\n'
                 '{"at":"1970-01-01T00:00:09Z","event":"alive"}\n{"event":"measure","name":"x","value":NaN}\n')
        events, problems = self.look()
        self.assertEqual([one["at"] for one in events], [None, "2025-12-24T09:53:20+00:00", None])
        self.assertEqual(events[0], {"at": None, "event": "end", "attempt": "17", "by": "outbox/robot"})
        self.assertTrue(any('"claim" was left out' in one for one in problems))
        self.assertTrue(any("clock has not been set" in one for one in problems))
        self.assertTrue(any("expected a number" in one for one in problems))

    def test_trouble_is_never_lost_for_its_name(self):
        self.add('{"event":"problem","kind":"jam"}\n{"event":"problem","kind":"squeak","seen":"axis 3 squeaks"}\n{"event":"problem"}\n')
        events, problems = self.look()
        self.assertEqual([one["kind"] for one in events], ["jam", "other"])
        self.assertTrue(events[0]["seen"])
        self.assertEqual(len(problems), 1)

    def test_times_as_tools_write_them(self):
        for text in ("2026-12-24T03:00:00+0200", "2026-12-24T01:00:00.1234567Z", "2026-12-24 02:00:00+01:00", 1798074000000):
            with self.subTest(text):
                self.assertEqual(outbox.when(text), "2026-12-24T01:00:00+00:00")

    def test_byte_order_mark_utf16_and_windows_text(self):
        self.add(b"\xef\xbb\xbf" + '{"event":"alive"}\r\n'.encode())
        self.add('{"event":"start","attempt":"Gr\u00f6\u00dfe"}\n'.encode("cp1252"))
        self.assertEqual([one.get("attempt") for one in self.look()[0]], [None, "Gr\u00f6\u00dfe"])
        self.file.write_bytes('\ufeff{"event":"alive"}\r\n{"event":"start","attempt":"\u00d61"}\r\n'.encode("utf-16-le"))
        events, problems = self.look()
        self.assertEqual([one.get("attempt") for one in events], [None, "\u00d61"])
        self.assertTrue(any("UTF-16" in one for one in problems))
        self.add('{"event":"alive"}\r\n'.encode("utf-16-le"))
        self.assertEqual((len(self.memory), [one["event"] for one in self.look()[0]]), (1, ["alive"]))

    def test_zeros_left_by_a_power_cut_do_not_cost_the_line_behind_them(self):
        self.add(b"\0" * 40 + b'{"event":"alive"}\n' + b"\0" * 9 + b"\n")
        events, problems = self.look()
        self.assertEqual(([one["event"] for one in events], len(problems)), (["alive"], 0))

    def test_a_file_cut_short_or_replaced_is_read_again_and_said(self):
        self.add('{"event":"start","attempt":"a"}\n{"event":"end","attempt":"a"}\n')
        self.look()
        self.file.write_text('{"event":"start","attempt":"b"}\n')
        events, problems = self.look()
        self.assertEqual([one["attempt"] for one in events], ["b"])
        self.assertIn("cut short or replaced", problems[0])
        self.file.write_text('{"event":"start","attempt":"c"}\n' * 5)              # longer than the old one, and still another file
        self.assertEqual(len(self.look()[0]), 5)
        self.file.unlink()
        self.assertEqual((self.look(), self.memory), (([], []), {}))

    def test_a_runaway_file_is_read_in_pieces_and_never_whole(self):
        with patch("outbox.BLOCK", 100):
            self.add('{"event":"alive"}\n' * 12)
            counts = [len(self.look()[0]) for _ in range(4)]
            self.assertEqual(counts, [5, 5, 2, 0])
            self.add("x" * 250)
            said = [one for _ in range(4) for one in self.look()[1]]
            self.assertIn("passed over", said[0])
            self.add('\n{"event":"alive"}\n')
            self.assertEqual([one["event"] for one in self.look()[0]], ["alive"])

    def test_a_cloudevents_envelope_is_opened(self):
        event, _ = outbox.tidy({"specversion": "1.0", "id": "1", "source": "/cell", "type": "com.example.end", "time": "2026-12-24T01:00:00Z",
                                "data": {"attempt": "r1", "claim": "failed"}})
        self.assertEqual(event, {"at": "2026-12-24T01:00:00+00:00", "event": "end", "attempt": "r1", "claim": "failed"})

    def test_say_writes_a_line_that_reads_back_and_refuses_a_wrong_one(self):
        outbox.say(self.root, "robot", {"event": "help", "on": True, "where": "remote"}, NOW)
        self.assertEqual(self.look()[0], [{"at": "2026-12-24T02:00:00+00:00", "event": "help", "on": True, "where": "remote",
                                           "by": "outbox/robot"}])
        for writer, event in (("robot", {"event": "end", "attempt": "a", "claim": "good"}), ("../robot", {"event": "alive"})):
            with self.subTest(writer), self.assertRaises(ValueError):
                outbox.say(self.root, writer, event, NOW)

    def test_the_python_writer(self):
        room = {}
        exec(compile(outbox.how("python", self.root), "python", "exec"), room)
        room["tell"]("start", attempt="r1", order="A-1")
        self.assertEqual([(one["event"], one["order"]) for one in self.look()[0]], [("start", "A-1")])
        with patch("builtins.open", side_effect=OSError("disk full")), patch("builtins.print"):
            room["tell"]("alive")                                                  # the robot's own program goes on

    @unittest.skipIf(os.name == "nt" or not shutil.which("sh"), "needs a Unix shell")
    def test_the_shell_writer(self):
        root = self.root / "Jo's cell"
        text = outbox.how("shell", root) + "\ntell '\"event\":\"end\",\"attempt\":\"r1\",\"claim\":\"done\"'\n"
        subprocess.run(["sh", "-c", text], stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=5)
        events, problems = outbox.read(root, {})
        self.assertEqual(([one["claim"] for one in events], problems), (["done"], []))
        self.assertTrue(events[0]["at"])

    def test_the_ros_writer_tells_the_start_and_the_end_of_each_goal_once(self):
        node = type("Node", (), {"__init__": lambda self, name: None, "create_timer": lambda self, every, call: call(),
                                 "create_subscription": lambda self, *what: None})
        parts = {"rclpy": {}, "action_msgs": {}, "action_msgs.msg": {"GoalStatusArray": object}, "rclpy.node": {"Node": node},
                 "rclpy.qos": {"QoSProfile": lambda **_: None, "DurabilityPolicy": types.SimpleNamespace(TRANSIENT_LOCAL=1),
                               "ReliabilityPolicy": types.SimpleNamespace(RELIABLE=1)}}
        fakes = {name: types.ModuleType(name) for name in parts}
        for name, inside in parts.items():
            vars(fakes[name]).update(inside)
        room = {"__name__": "station_outbox"}
        with patch.dict(sys.modules, fakes):
            exec(compile(outbox.how("ros2", self.root), "ros2", "exec"), room)
            station = room["Station"]()
        goal = lambda number, status: types.SimpleNamespace(status=status, goal_info=types.SimpleNamespace(
            goal_id=types.SimpleNamespace(uuid=[number] * 16)))
        for goals in ([goal(9, 4), goal(1, 1)], [goal(9, 4), goal(1, 2)], [goal(1, 6)], [goal(1, 6), goal(2, 2)]):
            station.heard(types.SimpleNamespace(status_list=goals))
        self.assertEqual([(one["event"], one.get("attempt", "")[:2], one.get("claim")) for one in self.look()[0]],
                         [("alive", "", None), ("start", "01", None), ("end", "01", "failed"), ("start", "02", None)])

    def test_every_writer_names_the_file(self):
        for kind in outbox.HOW:
            with self.subTest(kind):
                text = outbox.how(kind, self.root, "arm-1")
                self.assertIn(self.root.resolve().as_posix() + "/outbox/arm-1.jsonl", text)
                self.assertNotIn("OUTBOX_FILE", text)


if __name__ == "__main__":
    unittest.main()
