"""The one look over everything: it finds what is wrong, says what to do, and one broken part never hides the rest."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cameras
import checkup
import common
import picture

NOW = datetime(2026, 3, 3, 23, 0, tzinfo=timezone.utc)


class Checkup(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def look(self, said="", system="Linux"):
        return {one["what"]: one for one in checkup.run(self.root, NOW, ask=lambda *_, **__: SimpleNamespace(stdout=said), system=system)}

    def test_an_empty_folder_says_what_is_missing_and_never_passes_what_it_cannot_see(self):
        found = self.look()
        self.assertEqual({name: found[name]["answer"] for name in ("the watch", "somebody to call", "cameras", "the robot", "shift hours", "the agent on call", "the website", "sleep")},
                         {"the watch": "failed", "somebody to call": "failed", "cameras": "could not check", "the robot": "could not check", "shift hours": "could not check",
                          "the agent on call": "could not check", "the website": "could not check", "sleep": "could not check"})
        for one in found.values():
            self.assertTrue(one["says"].endswith((".", "!")), one)
            self.assertEqual(bool(one["do"]), one["answer"] != "passed", one)

    def test_a_camera_whose_newest_picture_is_old_has_not_passed(self):
        path = self.root / "side.png"
        picture.write_png(path, 64, 48, [bytes(range(64))] * 48)
        cameras.save(self.root, [{"id": "side", "view": "side", "mount": "fixed", "picture": {"from": "file", "path": "side.png"}}])
        cameras.approve(self.root, "side", [path], NOW, "Alex")
        for hours, says in ((0, "It gives a picture"), (14, "14 h old")):
            os.utime(path, (NOW.timestamp() - hours * 3600,) * 2)
            found = self.look()["camera side"]
            self.assertIn(says, found["says"])
            self.assertEqual(found["answer"], "could not check")

    def test_a_damaged_file_is_named_and_the_rest_is_still_looked_at(self):
        (self.root / "watch").mkdir()
        for name in ("cameras", "people", "agent", "site", "sources"):
            (self.root / "watch" / f"{name}.json").write_text("{ not whole", encoding="utf-8")
        found = self.look()
        said = checkup.says(list(found.values()))
        for name in ("cameras", "agent", "site", "sources"):
            self.assertIn(f"{name}.json", said)
        self.assertIn("disk", found)

    def test_sleep_is_read_on_each_system(self):
        windows = "Minimum: 0x00000000\r\n    Hoechste: 0xffffffff\r\n    Netzbetrieb: 0x{:08x}\r\n    Akku: 0x00000258\r\n"
        for system, said, answer in (("Darwin", " displaysleep 10\n sleep                0 (sleep prevented)\n", "passed"), ("Darwin", " sleep                1\n", "failed"),
                                     ("Windows", windows.format(0), "passed"), ("Windows", windows.format(1800), "failed"), ("Windows", "nothing", "could not check"),
                                     ("Linux", "'nothing'\n", "passed"), ("Linux", "'suspend'\n", "failed"), ("Linux", "", "could not check")):
            with self.subTest(system=system, said=said):
                self.assertEqual(self.look(said, system)["sleep"]["answer"], answer)

    def test_a_watch_that_stopped_is_told_from_one_that_runs(self):
        for ago, answer in (("2026-03-03T22:59:50+00:00", "passed"), ("2026-03-03T22:30:00+00:00", "failed")):
            common.write(self.root / "watch" / "now.json", {"at": ago, "problems": ["the sources: gone"]})
            found = self.look()
            self.assertEqual(found["the watch"]["answer"], answer)
        self.assertNotIn("inside the watch", found)

    def test_somebody_who_never_answered_is_named_even_when_another_can_be_reached(self):
        found = {"ok": True, "say": None, "people": [{"name": "Ana", "why": None}, {"name": "Tom", "why": "has never answered a test alert"}]}
        with mock.patch.object(checkup.people, "check", return_value=[]), mock.patch.object(checkup.people, "load", return_value={"people": [{}]}), \
                mock.patch.object(checkup.people, "reachable", return_value=found):
            line, = checkup._people(self.root, NOW)
            self.assertEqual(line["answer"], checkup.UNCHECKED)
            self.assertIn("Tom has never answered a test alert. Then: test-call WHO", json.dumps(line))
            found["people"].pop()
            self.assertEqual(checkup._people(self.root, NOW)[0]["answer"], checkup.PASSED)

    def test_a_damaged_record_is_a_finding(self):
        self.assertNotIn("the records", self.look())
        common.write(self.root / "records" / "r1" / "record.json", {"id": "r1", "facts": ["3 cubes"]})
        self.assertIn("r1/record.json", self.look()["the records"]["says"])

    def test_what_is_wrong_comes_first(self):
        said = checkup.says(list(self.look().values())).splitlines()
        self.assertRegex(said[0], r"^\d+ failed, \d+ could not check")
        self.assertTrue(said[1].startswith("FAILED"))


if __name__ == "__main__":
    unittest.main()
