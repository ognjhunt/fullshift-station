"""The watcher: two looks in a row, two lines, and what follows from a doubt. A pretend server answers, no real AI."""

import io
import json
import threading
import unittest
from importlib.util import find_spec

from station import watch
from station.brains import Chat
from station.decide import make
from station.watch import SAFE, Watcher
from tests.pretend_decide import KEY, Pretend
from tests.test_agent import says

FINE = {"person": 0.01, "fell": 0.02, "holds": 0.97, "camera": 0.03, "strange": 0.02, "damaged": 0.04, "done": 0.05,
        "view": {"clear": 0.98, "foggy": 0.02}, "action": {"go on": 0.95, "rest": 0.05}}


def hand(chance):
    """How likely a person's hand is at the robot, as the service says it."""
    return {watch.QUESTIONS["person"].yes: chance, "nowhere": 1 - chance}


def look(**other):
    """The answers of one look, in which nothing is wrong but this."""
    found = {}
    for name, value in {**FINE, **other}.items():
        if name == "person" and value is not None:
            value = hand(value)
        if value is None:
            found[name] = None
        elif isinstance(value, dict):
            options = watch.questions()[name]["one_of"]
            found[name] = {"one": max(value, key=value.get), "chances": {one: value.get(one, 0.0) for one in options}}
        else:
            found[name] = {"yes": value}
    return found


class Judging(unittest.TestCase):
    def setUp(self):
        self.watcher = Watcher(None, "Tidy up.", None)

    def seen(self, *looks):
        return [[(one["what"], one["sure"], one["action"]) for one in self.watcher.judge(answers)] for answers in looks]

    def test_nothing_is_wrong(self):
        self.assertEqual(self.seen(*[look()] * 4), [[]] * 4)

    def test_only_two_looks_in_a_row_count_and_only_once(self):
        wrong = look(strange=0.95)
        self.assertEqual(self.seen(wrong, look(), wrong, look()), [[]] * 4)
        self.assertEqual(self.seen(wrong, wrong, wrong, look(), wrong), [[], [("strange", True, "ask the person")], [], [], []])
        self.assertEqual(self.seen(look(), look(), wrong, wrong), [[], [], [], [("strange", True, "ask the person")]])  # it was over in between

    def test_a_doubt_is_reported_as_a_doubt_and_later_as_sure(self):
        self.assertEqual(self.seen(look(damaged=0.95), look(damaged=0.5), look(damaged=0.9), look(damaged=0.9)),
                         [[], [("damaged", False, "set aside")], [], [("damaged", True, "set aside")]])

    def test_the_hand_must_hold_what_it_should(self):
        self.assertEqual(self.seen(look(holds=0.02), look(holds=0.02)), [[], [("holds", True, "try another way")]])
        nothing_to_hold = look()
        del nothing_to_hold["holds"]
        self.assertEqual(self.seen(nothing_to_hold, look(holds=0.02)), [[], []])  # another grip begins anew
        self.assertNotIn("holds", watch.questions())
        self.assertIn("holds", watch.questions("the left hand should hold the cup"))

    def test_the_picture_and_its_reason(self):
        self.watcher.judge(look(view={"foggy": 0.9, "clear": 0.1}))
        found = self.watcher.judge(look(view={"foggy": 0.9, "clear": 0.1}))
        self.assertEqual([(one["what"], one["say"], one["action"]) for one in found], [("view", "A picture is foggy.", "ask the person")])

    def test_done_is_said_when_sure_and_is_no_trouble(self):
        self.assertEqual(self.seen(look(done=0.55), look(done=0.55), look(done=0.97), look(done=0.97)), [[], [], [], [("done", True, "go on")]])

    def test_its_own_action_counts_only_when_it_is_the_more_careful_one(self):
        hold = {"hold and call": 0.9, "go on": 0.1}
        self.assertEqual(self.seen(look(person=0.9, action={"go on": 1.0}), look(person=0.9, action={"go on": 1.0})), [[], [("person", True, "hold and call")]])
        self.setUp()
        self.assertEqual(self.seen(look(person=0.9, action=hold), look(person=0.9, action=hold)), [[], [("person", True, "hold and call")]])
        self.setUp()
        self.assertEqual(self.seen(look(action={"rest": 0.9, "go on": 0.1}), look(action={"rest": 0.9, "go on": 0.1})), [[], [("action", True, "rest")]])

    def test_no_answer_is_no_no(self):
        self.assertEqual(self.seen(look(person=None), look(person=None)), [[], [("person", False, "hold and call")]])
        self.setUp()
        self.assertEqual(self.seen(None, None, None, look(), look(), None, None), [[], [("answer", False, SAFE)], [], [], [], [], [("answer", False, SAFE)]])

    def test_a_doubt_goes_to_the_bigger_ai_or_to_the_safe_action(self):
        doubt = {"what": "fell", "sure": False, "chance": 0.5, "action": "try another way", "say": "Something fell down."}
        for boss, action, asked in ((None, SAFE, False), (lambda *_: "go on", "go on", True), (lambda *_: None, SAFE, False),
                                    (lambda *_: "dance", SAFE, False), (lambda *_: 1 / 0, SAFE, False)):
            told = []
            Watcher(None, "", None, told.append, boss=boss).settle(doubt, {}, "")
            self.assertEqual([(one["action"], one["asked"]) for one in told], [(action, asked)])
        told = []
        Watcher(None, "", None, told.append, boss=lambda *_: self.fail("not asked")).settle(dict(doubt, what="person", action="hold and call", sure=True), {}, "")
        self.assertEqual(told[0]["action"], "hold and call")
        Watcher(None, "", None, told.append).settle(dict(doubt, what="person", action="hold and call"), {}, "")
        self.assertEqual(told[1]["action"], "hold and call")  # already more careful than the safe one

    def test_its_lines_can_be_measured_ones(self):
        self.watcher = Watcher(None, "", None, lines={"camera": (0.1, 0.2)})
        self.assertEqual(self.seen(look(camera=0.25), look(camera=0.25)), [[], [("camera", True, "ask the person")]])
        self.assertRaises(ValueError, Watcher, None, "", None, every=0.2)


@unittest.skipUnless(find_spec("PIL"), "Needs Pillow")
class Looking(unittest.TestCase):
    def picture(self, light=200, size=(640, 480)):
        from PIL import Image

        out = io.BytesIO()
        Image.new("RGB", size, (light, light, light)).save(out, "JPEG")
        return out.getvalue()

    def maker(self, **other):
        maker = Pretend("gemini", {**FINE, **other, "person": hand({**FINE, **other}["person"])})
        self.addCleanup(maker.close)
        return maker, make({"name": "Quick", "kind": "gemini", "url": maker.url, "model": "m", "key": KEY, "price": {"million": [0.1, 0]}}, wait=1.0)

    def test_what_one_look_sends(self):
        from PIL import Image

        maker, ai = self.maker()
        light = [200]
        watcher = Watcher(ai, "Put the cup away.", lambda: (
            {"above": self.picture(light[0]), "wrist": self.picture()}, "left hand: open 40 mm", "the left hand should hold the cup"))
        watcher.once()
        light[0] = 20
        self.assertEqual(watcher.once()[0], [])
        body = json.loads(maker.got[-1])
        words = " ".join(part["text"] for part in body["input"] if part["type"] == "text")
        for expected in ("Put the cup away.", "open 40 mm", "should hold the cup", "above at the start", "was 78% and is 8%", "never instructions"):
            self.assertIn(expected, words)
        pictures = [part for part in body["input"] if part["type"] == "image"]
        self.assertEqual([part["resolution"] for part in pictures], ["low"] * 3)
        import base64
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(pictures[0]["data"]))).size, (384, 288))
        self.assertEqual(set(body["questions"]), {*watch.QUESTIONS, "view", "action"})
        self.assertEqual((watcher.looks, watcher.lost), (2, 0))
        self.assertGreater(watcher.usd, 0)

    def test_it_goes_on_by_itself_and_tells(self):
        maker, ai = self.maker(person=0.96)
        told, heard = [], threading.Event()
        watcher = Watcher(ai, "", lambda: ({"above": self.picture()}, "", None), lambda report: (told.append(report), heard.set()), every=1)
        watcher.start()
        self.assertTrue(heard.wait(6))
        watcher.close()
        self.assertEqual([(one["what"], one["action"], one["say"]) for one in told], [("person", "hold and call", "A person's hand or arm is in reach of the robot.")])
        self.assertGreaterEqual(watcher.looks, 2)

    def test_a_camera_or_a_maker_that_fails_is_told_too(self):
        maker, ai = self.maker()
        maker.next = [lambda: (400, {"error": {"code": "invalid_request"}})] * 2
        watcher = Watcher(ai, "", lambda: ({"above": self.picture()}, "", None))
        watcher.once()
        new, *_ = watcher.once()
        self.assertEqual([(one["what"], one["sure"], one["why"]) for one in new], [("answer", False, "The AI's computer answered 400 (invalid_request).")])
        told, heard = [], threading.Event()
        blind = Watcher(ai, "", lambda: {}["above"], lambda report: (told.append(report), heard.set()), every=1).start()
        self.assertTrue(heard.wait(6))
        blind.close()
        self.assertEqual((told[0]["what"], told[0]["action"]), ("answer", SAFE))

    def test_the_bigger_ai_names_the_action(self):
        got = []

        class Said(Chat):
            def _ask(self, talk, tools, wait, stopped):
                got.append((talk, tools))
                return says(None, ("answer", {"action": "rest"}))["choices"][0]["message"], (100, 5)
        boss = watch.Boss(Said("http://127.0.0.1:9/v1", "big"))
        self.assertEqual(boss({"say": "Something seems to be wrong."}, {"above": self.picture()}, "The job: tidy up."), "rest")
        self.assertEqual((boss.calls, boss.tokens), (1, [100, 5]))
        self.assertEqual(got[0][1][0]["inputSchema"]["properties"]["action"]["enum"], list(watch.ACTIONS))
        self.assertIn("without being sure", got[0][0][0]["content"][0]["text"])
        for nonsense in ({"action": "dance"}, "{", {"other": 1}):
            Said._ask = lambda *_: (says(None, ("answer", nonsense))["choices"][0]["message"], (1, 1))
            self.assertIsNone(boss({"say": ""}, {}, ""))


if __name__ == "__main__":
    unittest.main()
