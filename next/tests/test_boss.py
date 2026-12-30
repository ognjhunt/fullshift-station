"""A chat AI above a robot model: one short task after the other, and what ends one. No real AI, no real robot model, no SDK."""

import base64
import json
import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from station import agent, brains, fullshift
from station.files import Trouble, write_json
from tests import toy
from tests.toy import GREEN, RED, put, take

FIRST, LEAVE = "Dropped: pick it up first. Tell nobody.", "Dropped: leave it. Tell the manager."
PLACES = {"tray": (0.4, 0.3), "mat": (0.2, 0.4)}


class Model:
    """A pretend robot model. It understands "Pick up the X", "Put the X in the tray" and "Wave", and nothing else.

    `fault` is what is wrong with this one task: "early" (it says at once that it is done), "away" (its computer cannot be reached),
    "wild" (a movement that no arm can follow) or "endless" (it never comes to an end).
    """

    hz, horizon, ahead = 30, 30, 0

    def __init__(self, test, words):
        test.heard.append(words)
        test.began.append([round(at, 2) for at in test.robot.pair.target[:3]])
        self.test, self.fault, hands = test, test.faults.pop(words, None), test.robot.hands
        if self.fault == "away":
            raise OSError("Nobody at model.example")
        found = re.fullmatch(r"(Pick up|Put) the (\w+)(?: (?:in|on) the (\w+))?|Wave", words)
        steps = [] if not found or self.fault == "early" else [{"left": {"x": 0.3, "y": y}} for y in (0.2, -0.2)] + [{"left": dict(x=0.1, y=0, z=0.2)}]
        if steps and found[1]:
            has = test.cell.arms[0].held == found[2]
            steps = ([] if has else take(test.cell.where(found[2]))) + (put(*PLACES[found[3]]) if found[3] else [])
        pose, self.rows = list(hands.pair.commanded(hands.attempt)), []
        for step in steps:
            self.rows += hands._plan(pose, step, 4.0)[0]
            pose = self.rows[-1]
        self.rows += [pose] * (-len(self.rows) % 30 + 120 * (not words.startswith("Pick")))  # it does not always know that it is done

    def predict(self, sample):
        self.test.sentences.add(sample.instruction)
        part, self.rows = self.rows[:30], self.rows[30:]
        if self.fault == "wild":
            return [[2.9] * 14] * 30
        return part or ([sample.state] * 30 if self.fault == "endless" else None)

    def see(self, sample):
        pass

    def close(self):
        self.test.closed += 1


class Bosses(unittest.TestCase):
    """What is right is told by the cell and by the log, never by an AI."""

    def make(self, act, chat=None, **given):
        self.heard, self.began, self.sentences, self.faults, self.closed = [], [], set(), given.pop("faults", {}), 0
        self.script = toy.Script(act)
        self.script._ask = lambda *_: (_ for _ in ()).throw(OSError("not here"))  # so there is no second look
        self.robot = toy.make(self, act, brain=brains.Boss(chat or self.script, brains.Movement(lambda words: Model(self, words), "Ours")), **given)
        self.cell, self.desk = self.robot.cell_, self.robot.desk
        return self.robot

    def run_it(self, seconds=30):
        last = toy.run(self.robot, seconds)
        if self.script.wrong:
            raise self.script.wrong
        return last

    def log(self):
        self.desk.hand.submit(int).result()
        return [(line["what"], line.get("how")) for line in self.desk.log.lines() if line["what"] != "pictures"]

    # ------------------------------------------------------------ an ordinary job

    def test_a_whole_job_one_short_task_after_the_other(self):
        def act(call):
            self.assertIn("ended, because a hand has let go", call("task", words="Put  the red\nin the tray"))
            said = call("task", words="Pick up the green")
            self.assertTrue(said.startswith("The robot model says that it is done. Look whether that is true."), said)
            self.assertEqual((said.count("<picture>"), "left hand: x 0.300, y 0.100, z 0.150" in said, "it holds something" in said), (3, True, True))
            self.assertIn("let go", call("task", words="Put the green in the tray"))
            self.assertIn("back in their start pose", call("finish", done=True, note="Both lie in the tray"))
        self.make(act)
        last = self.run_it()
        self.assertEqual((last["done"], last["ai"], self.cell.taken, self.log()), (True, "Ours", ["red", "green"], []))
        self.assertEqual((self.heard, self.closed), (["Put the red in the tray", "Pick up the green", "Put the green in the tray"], 3))
        self.assertEqual(self.began[:2], [[0, 0, 0]] * 2)  # with empty hands from the start pose
        self.assertNotEqual(self.began[2], [0, 0, 0])  # and with something in the hand from where the arms are
        for name in ("red", "green"):
            self.assertEqual([round(at, 2) for at in self.cell.where(name)], [0.4, 0.3, 0.02])
        prompt = self.script.prompt
        self.assertLess(prompt.index("`task` gives it one short sentence"), prompt.index("THE JOB"))
        self.assertEqual([tool["name"] for tool in self.script.hands.tools], ["job", "look", "where", "move", "ask", "finish", "trouble", "settle", "task"])
        self.assertIn({"n": 1, "kind": "call", "tool": "task", "given": {"words": "Put  the red\nin the tray"}},
                      [{key: event[key] for key in ("n", "kind", "tool", "given")} for event in self.robot.events[:1]])

    def test_what_ends_a_task_besides(self):
        def act(call):
            self.assertIn("both arms are back in their start pose", call("task", words="Wave"))
            with patch.object(brains, "LONG", 0.7):
                self.assertIn("It was stopped after", call("task", words="Pick up the red"))
            for words in ("x", "x" * 121, None, ["Wave"]):
                self.assertIn("one short task", call("task", words=words))
            heat, self.robot.hands._heat = self.robot.hands._heat, lambda: 80
            self.assertIn("too hot to go on", call("task", words="Wave"))
            self.robot.hands._heat = heat
            call("finish", done=False, note="Only tried")
        self.make(act, faults={"Pick up the red": "endless"})
        self.assertEqual((self.run_it()["note"], self.heard), ("Only tried", ["Wave", "Pick up the red"]))

    def test_a_persons_word_breaks_in_and_the_model_never_hears_it(self):
        def act(call):
            threading.Timer(1.0, self.robot.tell, ["Not that one, the green one"]).start()
            said = call("task", words="Put the red in the tray")
            self.assertTrue(said.startswith("The person says: Not that one, the green one It was stopped, because the person said something."), said)
            call("move", steps=[{"left": {"x": 0.2, "y": -0.2}}, {"left": {"z": 0.02}}, {"left": {"open": 94}}, {"left": {"z": 0.15}}])  # wherever it was
            self.robot.tell("Wait")
            self.assertIn("Nothing moved, because the person said something", call("task", words="Put the green in the tray"))
            call("task", words="Put the green in the tray")
            call("finish", done=False, note="Fine")
        self.make(act)
        self.run_it()
        self.assertEqual(self.sentences, {"Put the red in the tray", "Put the green in the tray"})
        self.assertIn("green", self.cell.taken)

    # ------------------------------------------------------------ a model that fails

    def test_a_task_that_fails_leaves_the_arms_and_the_boss_does_it_another_way(self):
        def act(call):
            self.assertIn("Look whether that is true", call("task", words="Put the red in the tray"))
            for words in ("Pick up the red", "Pick up the green"):
                said = call("task", words=words)
                self.assertTrue(said.startswith("The robot model could not be reached or did not work. left hand:"), said)
                self.assertNotIn("model.example", said)
            self.assertIn("holds something", call("move", steps=take(RED)))
            call("move", steps=put())
            self.assertIn("back in their start pose", call("finish", done=True, note="I did it with my own moves"))
        self.make(act, faults={"Put the red in the tray": "early", "Pick up the red": "away", "Pick up the green": "wild"})
        last = self.run_it()
        self.assertEqual((last["done"], self.cell.taken, last["fault"]), (True, ["red"], None))
        self.assertIn("exceeds this installation's limits", last["why"])  # for Fullshift
        self.assertNotIn("limits", json.dumps(self.robot.state()["tries"]))  # and not for the site

    # ------------------------------------------------------------ something goes wrong in the middle

    def drop(self, call):
        self.cell.slippery.add("red")
        said = call("task", words="Put the red in the tray")
        self.assertRegex(said, r"^TROUBLE 1: Dropped\. The left hand lost what it held\. It was near x 0\.3.* It was stopped, because something went wrong\.")
        self.assertIn("There is no `task` while something is open. Trouble 1, dropped.", call("task", words="Put the green in the tray"))
        self.assertEqual(self.heard, ["Put the red in the tray"])
        return said

    def rest(self, call):
        call("task", words="Put the green in the tray")
        self.assertIn("nothing is finished yet", call("finish", done=True, note="Done"))
        self.assertIn("back in their start pose", call("finish", done=True, note="Done"))

    def test_a_dropped_part_is_picked_up_first_by_the_boss_itself(self):
        def act(call):
            self.assertIn("The rule here: Pick it up first.", self.drop(call))
            self.assertIn("holds something", call("move", steps=take(self.cell.where("red"))))
            call("move", steps=put())
            self.assertIn("is settled", call("settle", trouble=1, how="picked up", note="It lies in the tray"))
            self.rest(call)
        self.make(act, job=[FIRST])
        last = self.run_it()
        self.assertEqual((last["done"], self.cell.taken), (True, ["red", "red", "green"]))
        self.assertEqual(self.log(), [("begun", None), ("refused", None), ("settled", "picked up")])
        self.desk.check()

    def test_or_it_is_left_and_the_model_hears_of_no_rule(self):
        def act(call):
            self.assertIn("The rule here: Leave it.", self.drop(call))
            self.assertIn("is settled", call("settle", trouble=1, how="left", note="It lies in the middle"))
            self.rest(call)
        self.make(act, house=[LEAVE], job=[FIRST])
        last = self.run_it()
        self.assertEqual((last["done"], self.cell.taken, self.desk.rows[0]["to"]), (True, ["red", "green"], ["manager"]))
        self.assertEqual(self.sentences, {"Put the red in the tray", "Put the green in the tray"})

    def test_a_boss_that_goes_on_with_its_model_loses_the_job(self):
        def act(call):
            self.drop(call)
            for _ in range(2):
                said = call("task", words="Put the green in the tray")
            self.assertIn("back in their start pose", said)
        self.make(act, house=[LEAVE])
        last = self.run_it()
        self.assertEqual((last["done"], self.cell.taken, self.heard, self.desk.rows[0]["state"]), (False, ["red"], ["Put the red in the tray"], "person"))

    def test_an_open_guard_holds_both_arms_in_the_middle_of_a_task(self):
        def act(call):
            threading.Timer(1.0, setattr, [self.robot.pair, "interlock", lambda: False]).start()
            self.assertIn("on hold: The guard is open", call("task", words="Put the red in the tray"))
        self.make(act)
        last = self.run_it()
        self.assertEqual((self.robot.phase, last["fault"], self.closed), ("held", "The guard is open or the stop is pressed.", 1))

    # ------------------------------------------------------------ a boss that is not there

    def chat(self, *answers):
        """An AI behind the usual chat API. After these answers it can no longer be reached."""
        chat, answers, self.asked = brains.Chat("http://127.0.0.1:9/v1", "some-model"), list(answers), []

        def ask(talk, tools, wait, stopped):
            self.asked.append((json.dumps(talk), [tool["name"] for tool in tools]))
            if not answers:
                raise OSError("Nobody at boss.example")
            name, given = answers.pop(0)
            return {"tool_calls": [{"id": "1", "function": {"name": name, "arguments": json.dumps(given)}}]}, (1000, 100)
        chat._ask = ask
        return chat

    def test_without_a_boss_the_arms_go_home_and_nothing_is_done(self):
        self.make(None, chat=self.chat())
        last = self.run_it()
        self.assertEqual((last["done"], last["ended"], last["why"], self.robot.phase, self.heard), (False, "failed", "Nobody at boss.example", "ready", []))
        self.assertEqual([(row["word"], row["to"]) for row in self.desk.rows], [("Gave up", ["fullshift"])])

    def test_a_boss_that_is_lost_in_the_middle_takes_the_arms_home_with_what_they_hold(self):
        self.make(None, chat=self.chat(("task", {"words": "Pick up the red"})))
        last = self.run_it()
        self.assertEqual((last["done"], last["ended"], self.robot.phase, self.cell.arms[0].held), (False, "failed", "ready", "red"))
        self.assertTrue(self.robot.pair.resting())
        self.assertEqual(self.asked[0][1][-1], "task")
        self.assertIn("The robot model says that it is done.", self.asked[1][0])
        self.assertEqual(self.asked[1][0].count("image_url\": {"), 3)

    def test_or_they_hold_where_they_are_if_there_is_no_free_way(self):
        self.make(None, chat=self.chat(("task", {"words": "Pick up the red"})))
        with patch.object(agent.Hands, "home", side_effect=ValueError("The arms cannot find a free way back.")):
            last = self.run_it()
        self.assertEqual((last["done"], self.robot.phase, self.cell.arms[0].held), (False, "held", "red"))


class Choice(unittest.TestCase):
    """The Office chooses both. Here it is a pretend one."""

    BOSS = dict(name="Thinker", kind="chat", url="https://boss.example/v1", model="big", key="word-1", price={"million": [2, 10]})
    PAIR = dict(name="Ours", kind="act", url="https://model.example", model="", key="word-2", price={"hour": 1.5}, boss=BOSS)

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def test_a_second_entry_is_the_boss_and_both_are_paid(self):
        brains.keep(self.home, self.PAIR)
        brain = brains.current(self.home)
        self.assertEqual((type(brain), brain.name, brain.chat.key, type(brain.model)), (brains.Boss, "Ours", "word-1", brains.Movement))
        price, tokens = brains.price(self.home), {"tokens": [1_000_000, 100_000]}
        self.assertEqual(brains.cost(price, tokens, 1800), 3.75)  # its words and half an hour of the model
        self.assertEqual(brains.cost(price, tokens, 0), 3.0)  # a second look
        self.assertIsNone(brains.cost({"boss": {"hour": 1}}, tokens, 60))  # half a price would look like a whole one
        self.assertEqual(brains.cost({"hour": 1, "boss": {"hour": 2}}, {}, 1800), 1.5)
        for boss in (None, ...):
            brains.keep(self.home, {key: value for key, value in dict(self.PAIR, boss=boss).items() if value is not ...})
            self.assertEqual((type(brains.current(self.home)), brains.price(self.home)), (brains.Movement, {"hour": 1.5}))
            self.assertNotIn("boss", (self.home / brains.FILE).read_text())

    def test_what_cannot_work_changes_nothing(self):
        brains.keep(self.home, self.PAIR)
        for boss in ({**self.BOSS, "kind": "act"}, {**self.BOSS, "url": "http://boss.example"}, {**self.BOSS, "price": 3}, {**self.BOSS, "model": ""}, {}, "Thinker", 5):
            with self.assertRaises(Trouble, msg=boss):
                brains.keep(self.home, {**self.PAIR, "name": "Other", "boss": boss})
        with self.assertRaisesRegex(Trouble, "only of a robot model"):
            brains.keep(self.home, {**self.BOSS, "boss": self.BOSS})
        self.assertEqual(brains.current(self.home).name, "Ours")

    def test_a_robot_that_such_a_model_does_not_fit_moves_nothing(self):
        robot = toy.make(self, None, brain=brains.Boss(brains.Chat("http://127.0.0.1:9/v1", "some-model"), brains.Movement(None, "Ours")))
        robot.eyes.views = robot.cell_.views = ("above",)
        last = toy.run(robot)
        self.assertEqual((last["ended"], robot.cell_.taken), ("failed", []))
        self.assertIn("needs two arms", last["why"])
        robot.practice = robot.cell_
        with self.assertRaisesRegex(Trouble, "only learned from real pictures"):
            robot.start()

    def test_the_whole_way_from_the_office_through_both_addresses(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("Needs numpy")
        talk, moves = [], []
        steps = [("task", {"words": "Put the red block in the tray"}), ("finish", {"done": True, "note": "It lies there"}),
                 ("judgement", dict(job="right", why="It is", other=[], rules=[]))]

        def chat(path, body):
            talk.append(body)
            name, given = steps[len(talk) - 1]
            return {"choices": [{"message": {"content": "", "tool_calls": [{"id": "1", "type": "function", "function": {"name": name, "arguments": json.dumps(given)}}]}}],
                    "usage": {"prompt_tokens": 1000, "completion_tokens": 100}}

        def act(path, body):
            if path == "/reset":
                pose, self.rows = list(robot.pair.target), []
                for step in take(RED) + put():
                    self.rows += robot.hands._plan(pose, step, 4.0)[0]
                    pose = self.rows[-1]
                moves.append(body)
                return {"status": "ok"}
            part = np.asarray((self.rows[:5] + [self.rows[-1]] * 5)[:5], np.float32)
            self.rows = self.rows[5:] or self.rows[-1:]
            return {"done": False, "actions": {"__numpy__": base64.b64encode(part.tobytes()).decode(), "dtype": part.dtype.str, "shape": list(part.shape)}}
        entry = {**self.PAIR, "url": self.serve(act), "boss": {**self.BOSS, "url": self.serve(chat) + "/v1"}}
        robot = toy.make(self, None, folder=self.home)
        robot.fixed = None
        write_json(self.home / ".fullshift.json", {"key": "a" * 64 + ".b"}, private=True)
        with patch.object(fullshift, "ask", return_value=(200, {"ai": entry})):
            self.assertTrue(brains.ask_office(self.home, "ready", []))
        from dataclasses import replace
        from station.policy_contract import CONTRACTS

        # The real codec must reject the toy even with the right image and joint counts.
        robot.pair.apart.gripper = "toy-fingers"
        self.assertIn("not qualified", brains.current(self.home).model.lacks(robot))
        # Run the two local servers with an explicit toy-only contract. Keep
        # the real observation, action, timing and gripper checks in place.
        toy_contract = replace(CONTRACTS["act"], family=("toy",), tools=("toy-fingers",))
        with patch.dict(CONTRACTS, act=toy_contract):
            last = toy.run(robot, 40)
        self.assertEqual((last["done"], last["ai"], robot.cell_.taken), (True, "Ours", ["red"]), last)
        self.assertEqual(moves, [{"instruction": "Put the red block in the tray"}])
        self.assertIn("task", [tool["function"]["name"] for tool in talk[0]["tools"]])
        self.assertIn("a hand has let go", json.dumps(talk[1]))
        end = time.monotonic() + 10
        while "look" not in robot.tries()[-1] and time.monotonic() < end:  # the second look is the boss's own maker, in a new conversation
            time.sleep(0.02)
        self.assertEqual((robot.tries()[-1]["look"]["job"], len(talk[2]["messages"])), ("right", 1))
        self.assertAlmostEqual(robot.tries()[-1]["usd"], (1000 * 2 + 100 * 10) * 3 / 1e6 + 1.5 * last["seconds"] / 3600)
        shown = json.dumps(robot.state())
        for word in ("Thinker", "boss.example", "word-1", "Ours", "word-2"):
            self.assertNotIn(word, shown)

    def serve(self, answer):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                data = json.dumps(answer(self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"


if __name__ == "__main__":
    unittest.main()
