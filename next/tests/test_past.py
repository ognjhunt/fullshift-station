"""What the cameras saw before a stop, and who gets it. Pretend arms and cameras, a pretend Office on this computer, no AI."""

import base64
import io
import json
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

try:
    from PIL import Image
except ImportError:
    Image = None

from station import bell, eyes, fullshift, past
from station.files import Trouble, read_json
from . import test_stops
from .bench import unittest


def shot(colour, noise=False):
    out = io.BytesIO()
    picture = Image.effect_noise((640, 480), 90).convert("RGB") if noise else Image.new("RGB", (640, 480), colour)
    picture.paste((255, 255, 255), (0, 0, 60, 480))  # a strip of the room, outside the box
    picture.save(out, "JPEG", quality=95)
    return out.getvalue()


@unittest.skipUnless(Image, "Pillow is not installed")
class Pictures(test_stops.Told):
    for name in dir(test_stops.Told):  # its own tests have run already
        if name.startswith("test_"):
            locals()[name] = None
    del name

    def setUp(self):
        self.got, self.line, self.colours = [], lambda body: (200, {"ok": True}), {}
        real = fullshift.ask

        def ask(method, path, key, body=None, **more):
            if path != "/robot/pictures":
                return real(method, path, key, body, **more)
            answer = self.line(body)
            self.got.append(json.loads(json.dumps(body)))
            return answer
        there = patch.object(fullshift, "ask", ask)
        there.start()
        self.addCleanup(there.stop)
        super().setUp()
        self.office.answer["pictures"] = ""  # the site has said yes
        self.robot.bell.news.set()
        self.until(lambda: self.robot.bell.past.agreed)

    def make(self, listen=20.0):
        one = super().make(listen=0)
        one.eyes.cameras = {"above": {"inside": [0.25, 0, 1, 1]}, "wrist": {"on": "left"}, "wrist2": {"on": "right"}}
        self.count = 0

        def peek(view):
            self.count += 1
            return shot((self.count % 250, 90, 40), view == "wrist")
        one.eyes.peek = peek
        one.bell.listen(listen)
        return one

    def stop(self):
        """A try with a few steps that is stopped by the guard after about three seconds. Returns the number of the stop."""
        self.robot.start()
        self.until(lambda: self.robot.hands)
        self.robot._note(kind="says", text="I shall take the llama of Mrs. Smith.")
        self.robot._note(kind="call", tool="look", given={})
        self.robot._note(kind="answer", tool="look", wrong=False, text="left hand: x 1")
        self.robot._note(kind="call", tool="move", given={"steps": [{"left": {"x": 0.3}}, {"left": {"open": 0}, "right": {"z": 1}}]})
        self.until(lambda: self.robot.pair.target[8] > 0.59)
        time.sleep(2.2)
        self.shut = False
        self.until(lambda: self.office.stops())
        return self.office.stops()[-1]["id"]

    def test_a_few_pictures_are_kept_cut_and_sent_when_the_office_asks(self):
        name = self.stop()
        self.office.answer["pictures"] = name
        self.robot.bell.news.set()
        self.until(lambda: self.got)
        body = self.got[0]
        self.assertEqual((body["stop"], body["part"], set(body)), (name, "stop", {"stop", "part", "pictures", "steps"}))
        self.assertEqual(body["steps"], [{"n": 2, "tool": "look"}, {"n": 4, "tool": "move", "moves": 2, "arms": ["left", "right"]}])
        self.assertNotIn("llama", json.dumps(body))
        seconds = sorted({one["seconds"] for one in body["pictures"]})
        self.assertTrue(4 <= len(seconds) <= 5 and seconds[0] < -1 and any(abs(s) < 0.8 for s in seconds) and 1 < seconds[-1] < 3, seconds)
        self.assertEqual(len(body["pictures"]), 3 * len(seconds))
        for one in body["pictures"]:
            data = base64.b64decode(one["jpeg"])
            self.assertLessEqual(len(one["jpeg"]), 120_000)
            with Image.open(io.BytesIO(data)) as picture:
                self.assertEqual(picture.size, {"above": (480, 480), "wrist": (320, 240), "wrist2": (640, 480)}[one["camera"]])  # one of them is all noise
                if one["camera"] == "above":  # nothing of the room beside the box
                    self.assertLess(picture.convert("L").getextrema()[1], 200)
        # What was sent is what lies here, in the folder of the try. It goes with the try.
        folder = self.home / "tries" / name / "stop"
        self.assertEqual(len(list(folder.glob("*.jpg"))), len(body["pictures"]))
        kept = read_json(folder / "past.json")
        self.assertEqual((kept["stop"]["code"], len(kept["pictures"])), ("guard", len(body["pictures"])))
        self.assertGreater(len(kept["readings"]), 12)
        self.assertEqual((len(kept["readings"][0]["here"]), kept["readings"][0]["heat"]), (14, 30.0))
        # The Office asks again until it has them, and gets them once.
        for _ in range(3):
            self.robot.bell.news.set()
            time.sleep(0.15)
        self.assertEqual(len(self.got), 1)
        self.assertEqual(self.robot.phase, "held")

    def test_new_pictures_come_once_for_each_time_that_they_are_asked_for(self):
        name = self.stop()
        for count, calls in ((1, 1), (1, 1), (2, 2)):
            self.office.answer["look"] = count
            self.robot.bell.news.set()
            self.until(lambda: len(self.got) == calls)
            time.sleep(0.2)
            self.assertEqual(len(self.got), calls)
        self.assertEqual([(one["part"], one["stop"], len(one["pictures"])) for one in self.got], [("now", name, 3)] * 2)
        self.assertGreaterEqual(self.got[0]["pictures"][0]["seconds"], 0)
        self.shut = True
        self.robot.back(True)
        self.until(lambda: self.robot.phase == "ready" and not self.robot.bell.stops)
        self.office.answer["look"] = 3  # the arms are back: there is nothing to look at any more
        self.robot.bell.news.set()
        time.sleep(0.4)
        self.assertEqual(len(self.got), 2)

    def test_without_the_yes_of_the_site_nothing_is_kept_or_sent(self):
        del self.office.answer["pictures"]
        self.robot.bell.news.set()
        self.until(lambda: not self.robot.bell.past.agreed)
        self.robot.health._peek = dict  # it compares the pictures of each day, here on this computer only
        self.count = 0
        name = self.stop()
        self.office.answer["look"] = 1
        self.until(lambda: self.robot.phase == "held")
        time.sleep(past.AFTER + 0.5)
        self.assertEqual((self.count, self.got, len(self.robot.bell.past.pictures)), (0, [], 0))
        self.assertFalse((self.home / "tries" / name / "stop").exists())
        self.assertEqual(self.robot.state()["setup"]["uncut"], [])

    def test_a_standing_camera_shows_nothing_until_somebody_clicked_its_corners(self):
        self.robot.eyes.cameras["above"] = {}
        self.assertEqual(self.robot.state()["setup"]["uncut"], ["above"])
        keep = self.robot.bell.past
        self.assertEqual((keep._open(), keep._cut("above", shot("red"))), (["wrist", "wrist2"], None))
        for view, corners in (("above", None), ("above", [[0, 0]]), ("above", [[0, 0], [0.05, 1]]), ("above", [[0, 0], [1, 1.2]]), ("above", [["a", 0], [1, 1]]),
                              ("above", [[0, 0], [float("nan"), 1]]), ("wrist", [[0, 0], [1, 1]]), ("nowhere", [[0, 0], [1, 1]])):
            with self.subTest(view=view, corners=corners), self.assertRaises(Trouble):
                keep.cut(view, corners)
        keep.cut("above", [[0.9, 0.8], [0.25, 0.1]])
        self.assertEqual(read_json(self.home / "cell.json")["cameras"], {"above": {"inside": [0.25, 0.1, 0.9, 0.8]}})
        self.assertEqual((self.robot.state()["setup"]["uncut"], keep._open()), ([], ["above", "wrist", "wrist2"]))
        with Image.open(io.BytesIO(keep._cut("above", shot("red")))) as picture:
            self.assertEqual(picture.size, (416, 336))
        self.robot.start()
        with self.assertRaises(Trouble):  # not while the arms move
            keep.cut("above", [[0, 0], [1, 1]])
        self.robot.stop()

    def test_a_slow_or_broken_line_costs_no_check_in(self):
        gone = threading.Event()

        def slow(body):
            gone.wait(8)
            raise fullshift.Away("timed out")
        self.line = slow
        name = self.stop()
        self.office.answer["pictures"] = name
        with patch.object(bell, "SOON", 0.3):
            self.robot.bell.news.set()
            self.until(lambda: self.robot.bell.past.busy.locked())
            heard = len(self.office.heard)
            self.until(lambda: len(self.office.heard) >= heard + 4, 5)
            self.assertEqual(self.got, [])
            self.line = lambda body: (200, {"ok": True})
            gone.set()
            self.until(lambda: self.got)  # it was asked for again
        self.assertEqual(self.robot.phase, "held")

    def test_cameras_and_disks_that_fail_change_nothing_for_the_arms(self):
        def broken(view):
            raise OSError("no picture")
        self.robot.eyes.peek = broken
        with patch.object(past, "write_json", side_effect=OSError(28, "No space left")):
            name = self.stop()
            self.office.answer["pictures"] = name
            self.robot.bell.news.set()
            self.until(lambda: self.got)
        self.assertEqual((self.got[0]["pictures"], len(self.got[0]["steps"])), ([], 2))
        self.assertEqual((self.robot.phase, self.robot.pair.cause["code"]), ("held", "guard"))
        self.robot.arms[0].arm.get_joint_pos = lambda: 1 / 0  # and an arm that does not answer is no matter of this file
        self.assertEqual(self.robot.bell.past._pose(), (None, None, None))

    def test_what_people_do_between_two_tries_is_not_kept(self):
        self.robot.start()
        self.until(lambda: len(self.robot.bell.past.pictures) > 1)
        self.robot.end()
        self.until(lambda: self.robot.phase == "ready" and not self.robot.bell.past.pictures)
        self.count = 0
        time.sleep(1.3)
        self.assertEqual((self.count, list(self.robot.bell.past.poses)), (0, []))


class Small(unittest.TestCase):
    def test_many_cameras_stay_under_what_the_site_was_told(self):
        for cameras, moments in ((1, 5), (3, 5), (4, 4), (6, 3), (9, 2), (30, 1)):
            names = [f"c{n}" for n in range(cameras)]
            robot = SimpleNamespace(eyes=SimpleNamespace(views=names, cameras={name: {"on": "left"} for name in names}, peek=lambda view: b"x"), practice=None,
                                    over=threading.Event(), home=None)
            keep = past.Past(robot)
            keep._cut = lambda view, data: data
            now = time.time() - past.AFTER
            keep.pictures.extend((now + s, dict.fromkeys(names, b"x")) for s in range(-25, 3))
            written = []
            folder = MagicMock()
            folder.__truediv__.side_effect = lambda name: SimpleNamespace(write_bytes=lambda data: written.append(name))
            keep._folder = lambda name: folder
            with patch.object(past, "write_json"):
                keep._keep({"id": "20261229-180348-ab12", "at": now}, threading.Event())
            self.assertEqual(len(written), min(cameras, past.MOST) * moments)
            self.assertLessEqual(len(written), past.MOST)
            self.assertLessEqual(len(written) + len(keep._now({"at": now})["pictures"]), past.ALL)
            self.assertTrue(any("+0.0" in name for name in written))

    def test_only_a_real_part_of_a_picture_counts(self):
        self.assertTrue(eyes.part([0, 0, 1, 1]) and eyes.part((0.2, 0.1, 0.9, 0.5)))
        for wrong in (None, 1, [0, 0, 1], [0, 0, 1, 2], [0.5, 0, 0.5, 1], [0.9, 0, 0.1, 1], [0, 0, "1", 1], [0, 0, True, 1]):
            self.assertFalse(eyes.part(wrong), wrong)

    def test_a_stop_on_the_way_back_has_its_own_folder_and_no_name_leaves_the_tries(self):
        keep = past.Past(SimpleNamespace(home=test_stops.Path("home")))
        self.assertEqual(keep._folder("20261229-180348-ab12-b2").as_posix(), "home/tries/20261229-180348-ab12/stop-b2")
        with patch.object(keep, "_send") as sent:
            keep.robot.bell = SimpleNamespace(stops=[])
            for odd in ("../../x", "20261229-180348-ab12/..", "", 7, None):
                keep.asked({"pictures": odd, "look": 1})
            sent.assert_not_called()
            self.assertFalse(keep.agreed)

    def test_a_step_is_its_tool_and_numbers(self):
        for event, step in (({"n": 3, "tool": "where", "given": {"points": [[1, 2]]}}, {"n": 3, "tool": "where"}),
                            ({"n": 4, "tool": "move", "given": {"steps": "x"}}, {"n": 4, "tool": "move"}),
                            ({"n": 5, "tool": "finish", "given": None}, {"n": 5, "tool": "finish"})):
            self.assertEqual(past._step(event), step)


if __name__ == "__main__":
    unittest.main()
