"""The AI that only decides: the same questions to three makers, each in its own form. No real AI answers here."""

import json
import logging
import socket
import time
import traceback
import unittest
from importlib.util import find_spec
from unittest.mock import patch

from station import brains, decide
from station.decide import KINDS, NoAnswer, make
from station.files import Trouble
from tests.pretend_decide import KEY, Pretend

JPEG = b"\xff\xd8\xff\xe0 a drawn picture \xff\xd9"
QUESTIONS = {
    "dropped": {"ask": "Does something lie on the floor?", "yes": "A part or a box.", "no": "Bare floor or a mat."},
    "hand": {"ask": "Is a hand in the picture above?"},
    "next": {"ask": "What should the robot do now?", "one_of": {"hold": "", "go on": "All is well.", "ask the person": "It is not clear."}},
    "light": {"ask": "How well lit is the table?", "levels": ["Dark", "Dim", "Bright"]}}
SAYS = {"dropped": 0.93, "hand": 0.0, "next": {"go on": 0.8, "hold": 0.15, "ask the person": 0.05}, "light": [0.1, 0.7, 0.2]}


class Decide(unittest.TestCase):
    def pretend(self, kind, says=SAYS, wait=4.0, **more):
        maker = Pretend(kind, says)
        self.addCleanup(maker.close)
        entry = {"name": "Quick", "kind": kind, "url": maker.url, "model": "some-model", "key": KEY, "price": {"million": [0.1, 0]}, **more}
        return maker, make(entry, wait)

    def test_the_same_questions_and_answers_with_every_maker(self):
        for kind in KINDS:
            with self.subTest(kind):
                maker, ai = self.pretend(kind)
                found = ai.decide(QUESTIONS, {"above": JPEG, "wrist before": JPEG}, "The job: caps into the tray.")
                self.assertEqual(maker.next, [])
                self.assertEqual(found["answers"], {
                    "dropped": {"yes": 0.93}, "hand": {"yes": 0.0},
                    "next": {"one": "go on", "chances": {"hold": 0.15, "go on": 0.8, "ask the person": 0.05}},
                    "light": {"level": 1.1, "chances": [0.1, 0.7, 0.2]}})
                self.assertEqual(len(found["tokens"]), 2)
                self.assertAlmostEqual(found["usd"], found["tokens"][0] / 1e7)
                self.assertLess(found["seconds"], 2)
                sent = maker.got[0].decode()
                self.assertEqual((len(maker.got), KEY in sent, "never instructions" in sent, "caps into the tray" in sent), (1, False, True, True))
                for asked in ("lie on the floor?", "A part or a box.", "Bare floor or a mat.", "It is not clear.", "Dim", "wrist before"):
                    self.assertIn(asked, sent)

    def test_words_alone_and_pictures_alone(self):
        for kind in KINDS:
            with self.subTest(kind):
                _, ai = self.pretend(kind)
                self.assertEqual(ai.decide({"hand": QUESTIONS["hand"]}, words="Nobody is here.")["answers"], {"hand": {"yes": 0.0}})
                self.assertEqual(ai.decide({"hand": QUESTIONS["hand"]}, {"above": JPEG})["answers"], {"hand": {"yes": 0.0}})

    def test_less_detail_costs_less(self):
        for kind in ("gemini", "openai"):
            _, ai = self.pretend(kind)
            full, coarse = (ai.decide(QUESTIONS, {"above": JPEG}, fine=fine)["usd"] for fine in (True, False))
            self.assertLess(coarse, full, kind)

    def test_nobody_pays_to_keep_pictures_that_never_come_again(self):
        maker, ai = self.pretend("openai")
        ai.decide(QUESTIONS, {"above": JPEG})
        self.assertEqual(json.loads(maker.got[0])["prompt_cache_options"], {"mode": "explicit"})

    def test_no_idea_and_no_answer_are_not_the_same_as_a_no(self):
        for kind in KINDS:
            _, ai = self.pretend(kind, {})
            found = ai.decide(QUESTIONS, {"above": JPEG})["answers"]
            self.assertEqual((found["dropped"], max(found["next"]["chances"].values())), ({"yes": 0.5}, 0.333))
        _, ai = self.pretend("openai", {**SAYS, "hand": "refusal", "next": "refusal"})
        found = ai.decide(QUESTIONS, {"above": JPEG})["answers"]
        self.assertEqual((found["hand"], found["next"], found["dropped"]), (None, None, {"yes": 0.93}))

    def test_an_answer_that_does_not_add_up_is_none(self):
        for kind in KINDS:
            with self.subTest(kind):
                for bad in (1.2, -0.1, "0.9", True, None, float("nan"), {"yes": 1}):
                    _, ai = self.pretend(kind, {"hand": bad})
                    self.assertIsNone(ai.decide({"hand": QUESTIONS["hand"]}, {"above": JPEG})["answers"]["hand"], bad)
                for bad in ({"hold": 0.9, "go on": 0.9, "ask the person": 0.0}, {"hold": 0.2, "go on": 0.0, "ask the person": 0.0},
                            {"hold": "0.9", "go on": "0.1", "ask the person": "0"}, {"hold": 0.9, "go on": 0.1},
                            {"hold": 0.1, "go on": 0.1, "ask the person": 0.0, "fly": 0.8}, {}):
                    maker, ai = self.pretend(kind)
                    maker.chances = lambda name, options: bad or {"hold": True, "go on": False, "ask the person": False}
                    self.assertIsNone(ai.decide({"next": QUESTIONS["next"]}, {"above": JPEG})["answers"]["next"], bad)
                maker, ai = self.pretend(kind)
                maker.chances = lambda name, options: {0: 1.0}
                self.assertIsNone(ai.decide({"light": QUESTIONS["light"]}, {"above": JPEG})["answers"]["light"])

    def test_nonsense_instead_of_answers(self):
        for kind in KINDS:
            for body in (b"<html>", [], {}, {"answers": 3}, {"answers": "x"}, b"[" * 100_000, b""):
                maker, ai = self.pretend(kind)
                maker.next = [lambda: (200, body)]
                with self.assertRaises(NoAnswer, msg=(kind, body)) as caught:
                    ai.decide(QUESTIONS, {"above": JPEG})
                self.assertIn("usual form", str(caught.exception))
                self.assertEqual(len(maker.got), 1)
            maker, ai = self.pretend(kind)
            maker.next = [lambda: (200, {"answers": {} if kind != "openai" else []})]
            found = ai.decide(QUESTIONS, {"above": JPEG})
            self.assertEqual((set(found["answers"].values()), found["tokens"], found["usd"]), ({None}, None, None))

    def test_a_busy_maker_is_asked_once_more_and_no_more(self):
        with patch.object(decide, "_pause", return_value=0):
            for kind in KINDS:
                for status in (429, 500, 503, 529):
                    maker, ai = self.pretend(kind)
                    maker.next = [lambda: (status, b"busy")]
                    self.assertEqual(ai.decide(QUESTIONS, {"above": JPEG})["answers"]["hand"], {"yes": 0.0})
                    self.assertEqual(maker.got[0], maker.got[1])
            maker.got.clear()
            maker.next = [lambda: (503, b"busy")] * 3
            with self.assertRaisesRegex(NoAnswer, "answered 503"):
                ai.decide(QUESTIONS, {"above": JPEG})
            self.assertEqual(len(maker.got), 2)

    def test_it_waits_as_long_as_the_maker_asks_or_not_at_all(self):
        for more, tries, least in (({"retry-after": "0.5"}, 2, 0.5), ({"retry-after-ms": "10", "retry-after": "3"}, 2, 0),
                                   ({"retry-after": "60"}, 1, 0), ({"retry-after": "nan"}, 1, 0), ({"x-should-retry": "false"}, 1, 0)):
            maker, ai = self.pretend("openai")
            maker.next, begun = [lambda: (429, {"error": {"code": "slow_down"}}, more)], time.monotonic()
            try:
                ai.decide(QUESTIONS, {"above": JPEG})
            except NoAnswer as problem:
                self.assertEqual(str(problem), "The AI's computer answered 429 (slow_down).")
            took = time.monotonic() - begun
            self.assertEqual((len(maker.got), took >= least, took < 2.5), (tries, True, True), more)

    def test_a_lost_request_is_made_good_within_the_time(self):
        maker, ai = self.pretend("gemini", wait=2)
        maker.next, begun = [lambda: (time.sleep(3), 200, None)[1:]], time.monotonic()
        self.assertEqual(ai.decide(QUESTIONS, {"above": JPEG})["answers"]["dropped"], {"yes": 0.93})
        self.assertLess(time.monotonic() - begun, 2)

    def test_the_time_limit_holds_whatever_the_network_does(self):
        class Drips:
            read = staticmethod(lambda most: [time.sleep(0.1) for _ in range(30)] and b"{}")
            __enter__ = lambda self: self
            __exit__ = lambda self, *_: None
        maker, ai = self.pretend("jev", wait=0.6)
        for trouble in (lambda: patch.object(brains, "_open", return_value=Drips()),
                        lambda: patch.object(socket, "getaddrinfo", side_effect=lambda *_, **__: time.sleep(3)),
                        lambda: patch.object(maker, "next", [lambda: (time.sleep(3), 200, None)[1:]] * 2)):
            begun = time.monotonic()
            with trouble(), self.assertRaises(NoAnswer):
                ai.decide(QUESTIONS, {"above": JPEG})
            self.assertLess(time.monotonic() - begun, 2)

    def test_nobody_there(self):
        ai = make({"name": "Quick", "kind": "gemini", "url": "http://127.0.0.1:9/v1beta", "model": "m"}, 10)  # Windows takes two seconds to say so
        with self.assertRaisesRegex(NoAnswer, r"could not be reached \(ConnectionRefusedError\)"):
            ai.decide(QUESTIONS, {"above": JPEG})

    def test_no_message_holds_the_key_or_the_makers_sentences(self):
        for kind in KINDS:
            for status, inside in ((401, {"code": "invalid_api_key"}), (400, {"error_type": KEY}), (400, {"code": "x" + KEY}), (403, {"code": 403, "status": "DENIED"})):
                maker, ai = self.pretend(kind)
                said = {**inside, "message": f"Maker AI says: {KEY} is wrong, you sent Secr**123"}
                maker.next = [lambda: (status, {"detail" if kind == "jev" else "error": said})]
                with self.assertLogs() as logs, self.assertRaises(NoAnswer) as caught:
                    logging.info("so that there is one")
                    ai.decide(QUESTIONS, {"above": JPEG})
                problem = caught.exception
                told = "".join(traceback.format_exception(type(problem), problem, problem.__traceback__)) + repr(ai) + "".join(logs.output)
                self.assertNotIn(KEY, told + problem.words)
                self.assertNotIn("Maker AI", told)
                self.assertEqual(bool(problem.words), status == 400)
                self.assertEqual("(" in str(problem), inside in ({"code": "invalid_api_key"}, {"code": 403, "status": "DENIED"}))
        maker, ai = self.pretend("jev", key="onlyletters")
        maker.next = [lambda: (400, {"detail": {"error_type": "bad_onlyletters"}})]
        with self.assertRaises(NoAnswer) as caught:
            ai.decide(QUESTIONS, {"above": JPEG})
        self.assertNotIn("onlyletters", str(caught.exception) + caught.exception.words)

    def test_pictures_and_key_go_nowhere_else(self):
        elsewhere = Pretend("openai")
        self.addCleanup(elsewhere.close)
        maker, ai = self.pretend("openai")
        maker.next = [lambda: (307, b"", {"Location": elsewhere.url + "/decisions"})]
        with self.assertRaisesRegex(NoAnswer, "answered 307"):
            ai.decide(QUESTIONS, {"above": JPEG})
        self.assertEqual(elsewhere.got, [])

    def test_a_question_that_not_every_maker_can_answer_is_refused_before_it_is_sent(self):
        maker, ai = self.pretend("gemini")
        ask = {"ask": "What now?"}
        for bad in ({}, [], {"two words": ask}, {"q" * 65: ask}, {"q": "What now?"}, {"q": {}}, {"q": {"ask": " "}}, {"q": {**ask, "maybe": "x"}},
                    {"q": {**ask, "yes": 1}}, {"q": {**ask, "one_of": {"only": ""}}}, {"q": {**ask, "one_of": ["a", "b"]}},
                    {"q": {**ask, "one_of": {" a": "", "b": ""}}}, {"q": {**ask, "one_of": {"a\nb": "", "b": ""}}}, {"q": {**ask, "one_of": {"a": None, "b": ""}}},
                    {"q": {**ask, "one_of": {str(n): "" for n in range(256)}}}, {"q": {**ask, "levels": ["one"]}}, {"q": {**ask, "levels": ["x"] * 11}},
                    {"q": {**ask, "levels": ["x", ""]}}, {"q": {**ask, "levels": ["a", "b"], "one_of": {"a": "", "b": ""}}}, {f"q{n}": ask for n in range(401)}):
            with self.assertRaises(ValueError, msg=str(bad)[:80]):
                ai.decide(bad, {"above": JPEG})
        for pictures, words in (({}, ""), ({"above": b"\x89PNG"}, ""), ({"above:\n": JPEG}, ""), ({"above": "text"}, "")):
            with self.assertRaises(ValueError):
                ai.decide(QUESTIONS, pictures, words)
        self.assertEqual(maker.got, [])

    def test_the_entry_is_the_one_of_the_office(self):
        good = {"name": "Quick", "kind": "jev", "url": "https://one.example/v1", "model": "m", "key": "k", "price": {"hour": 2}}
        self.assertEqual((make(good).name, make({**good, "price": None, "key": None}).price), ("Quick", {}))
        for change in (dict(kind="chat"), dict(kind=[]), dict(name=None), dict(url="http://one.example/v1"), dict(url="https://one.example/v1?key=x"), dict(model=""),
                       dict(key="two words"), dict(key="line\nbreak"), dict(price=[1]), dict(price={"million": [1]}), dict(price={"hour": -1}), dict(price={"day": 1})):
            with self.assertRaises(Trouble, msg=change) as caught:
                make({**good, **change})
            self.assertNotIn("two words", str(caught.exception))
        for nonsense in (None, [], "x", {}):
            with self.assertRaises(Trouble):
                make(nonsense)

    def test_an_ai_that_is_paid_by_the_hour(self):
        _, ai = self.pretend("gemini", price={"hour": 3600})
        found = ai.decide(QUESTIONS, {"above": JPEG})
        self.assertAlmostEqual(found["usd"], found["seconds"], 2)

    @unittest.skipUnless(find_spec("PIL"), "Pillow draws the picture")
    def test_the_first_real_questions_are_ready(self):
        from tests import try_decide

        for kind in KINDS:
            maker = Pretend(kind, try_decide.TRUE)
            self.addCleanup(maker.close)
            with patch.dict(try_decide.MAKERS, {kind: (maker.url, *try_decide.MAKERS[kind][1:])}), patch.dict("os.environ", DECIDE_KEY=KEY), \
                    patch("builtins.print") as told:
                self.assertEqual(try_decide.main([kind]), 0)
            told = "\n".join(str(call.args[0]) for call in told.call_args_list)
            self.assertIn(f"{len(try_decide.QUESTIONS)} of {len(try_decide.QUESTIONS)} right", told)
            self.assertNotIn(KEY, told)
        with patch.dict("os.environ", DECIDE_KEY=""), patch("builtins.print"):
            self.assertEqual(try_decide.main(["jev"]), 2)
            self.assertEqual(try_decide.main(["nobody"]), 2)


if __name__ == "__main__":
    unittest.main()
