"""Any cameras or none: what is recommended for a job, and what a station honestly cannot know without it."""
import json
import unittest
from pathlib import Path

import layouts
import work

OVERHEAD, SIDE = ({"id": name, "mount": "fixed", "marks": 9} for name in ("top", "side"))
WRIST = {"id": "wrist", "mount": "arm", "marks": 0}
EVERYTHING = {"robot_state": True, "tries": True, "helped": True}


def said(*args, **more):
    return "\n".join(layouts.advise(*args, **more)["says"])


class Layouts(unittest.TestCase):
    def test_every_kind_of_work_has_a_view_that_settles_it_and_a_proof_without_a_camera(self):
        for name, one in layouts.WORK.items():
            with self.subTest(name):
                self.assertTrue(one["title"] and one["needs"] and one["hides"] and one["proof"])
                self.assertEqual(set(one["needs"]) & set(one["better"]), set())
                found = layouts.advise(name, [])
                self.assertEqual((found["work"], [each["view"] for each in found["recommended"]]), (name, [*one["needs"], *one["better"]]))
                for line in found["says"]:
                    self.assertNotRegex(line, "[\u2013\u2014\u2026]")

    def test_the_jobs_that_come_with_station_are_understood(self):
        jobs = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in Path(layouts.__file__).with_name("jobs").glob("*.json")}
        shipped = {name: layouts.work_of(jobs[name]) for name in ("stack-all-cubes", "everything-into-the-bin")}
        self.assertEqual(shipped, {"stack-all-cubes": "stack", "everything-into-the-bin": "sort"})
        for title, kind in (("Pack customer orders into mailers", "pack orders"), ("Fold towels", "fold"),
                            ("Load and unload the CNC machine", "tend a machine"), ("Wipe the kitchen counter", "clean"), ("Dance", "other")):
            with self.subTest(title):
                self.assertEqual(layouts.work_of({"title": title}), kind)
        self.assertEqual((layouts.work_of({"title": "Fold towels", "work": "carry"}), layouts.work_of(None)), ("carry", "other"))

    def test_no_camera_at_all_is_allowed_and_says_what_is_not_known(self):
        found = layouts.advise("pack orders", [])
        self.assertIn("There is no camera. That is allowed.", "\n".join(found["says"]))
        self.assertEqual({name for name, _, _ in found["not known"]}, set(work.MEASURES) & {name for name, _, _ in found["not known"]})
        self.assertIn("good units", [name for name, _, _ in found["not known"]])
        found = layouts.advise("pack orders", [], instead=["site record"], **EVERYTHING)
        self.assertEqual([name for name, _, _ in found["not known"]], ["in its place"])
        self.assertIn("settled by the site's own scan", "\n".join(found["says"]))

    def test_a_full_station_has_nothing_unknown_and_nothing_missing(self):
        found = layouts.advise("sort", [OVERHEAD, SIDE, WRIST], **EVERYTHING)
        self.assertEqual((found["missing"], found["not known"], found["there"]), ([], [], {"overhead": ["top"], "side": ["side"], "wrist": ["wrist"]}))

    def test_a_missing_view_says_what_it_costs_and_what_can_stand_in(self):
        text = said("stack", [OVERHEAD], **EVERYTHING)
        self.assertIn("There is no side view", text)
        self.assertIn(layouts.WORK["stack"]["proof"], text)
        self.assertNotIn("There is no overhead view", text)

    def test_only_a_camera_on_the_arm_cannot_say_how_a_unit_came_out(self):
        found = layouts.known([WRIST], **EVERYTHING)
        self.assertEqual([name for name, _, _ in found], ["good units", "in its place"])
        self.assertEqual([name for name, _, _ in layouts.known([WRIST], instead=["scale"], **EVERYTHING)], ["in its place"])

    def test_each_thing_that_is_not_recorded_is_named(self):
        whole = layouts.known([OVERHEAD])
        self.assertEqual({name for name, _, _ in whole}, {"good alone", "stepped in", "where the time went", "back to work", "its own normal"})
        self.assertTrue(all(why and fix for _, why, fix in whole))

    def test_a_camera_that_is_bolted_down_is_not_on_the_arm_whatever_it_is_called(self):
        """The advice itself asks for a fixed camera "at the place things are handed over"."""
        for name in ("handover", "by-hand-wash"):
            with self.subTest(name):
                self.assertEqual(layouts.known([dict(SIDE, id=name)], **EVERYTHING), [])
        for name in ("handover", "stop"):
            with self.subTest(name):
                self.assertNotIn("overhead", layouts.advise("pack orders", [dict(SIDE, id=name)])["there"])
        self.assertNotEqual(layouts.known([{"id": "right-hand", "mount": "unknown", "marks": 3}], **EVERYTHING), [])

    def test_the_cameras_the_robots_model_uses_are_left_where_they_are(self):
        for cameras in ([], [WRIST], [OVERHEAD, SIDE]):
            self.assertIn("Leave the cameras that the robot's own model uses where they are.", said("fold", cameras))


if __name__ == "__main__":
    unittest.main()
