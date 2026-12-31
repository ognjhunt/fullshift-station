"""Why the arms stopped, and who hears of it. Pretend arms, a pretend Office on this computer, no AI."""

import ast
import json
import re
import shutil
import tempfile
import threading
import time
from importlib.util import find_spec
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import bell, brains, checkin, fullshift, names, production, robot, setups, stops
from station.arms import YAM
from station.files import Trouble, read_json, write_json
from station.pair import BEAT, Held
from station.yam import Yam
from . import test_execution
from .bench import ROOT, unittest
from .test_two_arms import HOME, LIMITS, picture, yam

AI = dict(name="Alphabrain", kind="chat", url="https://alphabrain.example/v1", model="alphabrain-pro-2", key="sk-secret", price={"hour": 1})


# ---------------------------------------------------------------- the words

def calls(name, within=""):
    """Every call of a method in a file of `station`, or in one class of it."""
    whole = ast.parse((ROOT / "station" / f"{name}.py").read_text(encoding="utf-8"))
    parts = [one for one in whole.body if isinstance(one, ast.ClassDef) and one.name == within] if within else [whole]
    return [node for part in parts for node in ast.walk(part) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]


class Words(unittest.TestCase):
    def test_every_place_that_stops_the_arms_has_a_word_from_the_table(self):
        found = set()

        def known(node, first, name):
            where = f"{name}.py, line {node.lineno}: {ast.unparse(node)}"
            self.assertGreater(len(node.args), first, f"{where} does not say why")
            self.assertIsInstance(node.args[first], ast.Constant, where)
            code, how = node.args[first].value, next((word.value.value for word in node.keywords if word.arg == "how"), None)
            self.assertIn(code, stops.STOPS, where)
            self.assertTrue(how is None or how in stops.STOPS[code].get("also", {}), where)
            found.add(code)
        for node in calls("pair", "Pair"):
            handed_on = ast.unparse(node) in ("self._blame(code, **facts)", "self._refuse(code, **facts)", "self._hold(**self.doubt)")
            if ast.unparse(node.func) in ("self._hold", "self._refuse", "self._blame") and not handed_on and "code or" not in ast.unparse(node):
                known(node, 0, "pair")
        for name in ("robot", "agent", "rules"):
            for node in calls(name):
                if ast.unparse(node.func).endswith("pair.stop") and ast.unparse(node) != "self.pair.stop(attempt)":  # that one has been refused before
                    known(node, 1, name)
        for name, within in (("production", "Executor"), ("intelligence", "PolicyRun")):
            for node in calls(name, within):
                if ast.unparse(node.func) == "self.close" and ast.unparse(node) != "self.close(self.engine.why)":
                    known(node, 0, name)
        self.assertLessEqual({"guard", "no-follow", "camera-stuck", "program", "ended", "not-home", "stopped", "slow", "too-long", "ai-late", "error"}, found)

    def test_the_table_is_whole_and_a_sentence_never_fails(self):
        for code, row in stops.STOPS.items():
            with self.subTest(code):
                self.assertRegex(code, "^[a-z][a-z-]{1,30}$")
                self.assertIn(row["needs"], ("nobody", "site", "fullshift", "both", "everybody"))
                self.assertIn(row["level"], ("note", "soon", "now", "danger"))
                self.assertIs(type(row["look"]), bool)
                for how in (None, "never heard of", *row.get("also", {})):
                    for facts in ({}, dict(arm="left"), dict(arm="right", joint=3, joints=6), dict(arm="left", joint=7, joints=7), dict(camera="wrist2", state="x")):
                        said = stops.sentence(code, how, **facts)
                        self.assertRegex(said, r"^[A-Z][^{}]*\.$")
                        # Without power these arms drop. Nobody may be sent in while they stand stretched out.
                        self.assertNotRegex(said.lower(), "open the (door|guard)|reach in|put your hand")
        self.assertEqual(stops.sentence("from-a-newer-station"), "The robot stopped.")

    def test_a_joint_and_a_camera_have_the_names_that_people_know(self):
        self.assertEqual(stops.sentence("no-follow", arm="left", joint=3, joints=6), "The left arm does not follow at its elbow. Look for something in its way.")
        self.assertIn("at its joint 3.", stops.sentence("no-follow", arm="left", joint=3, joints=7))
        self.assertEqual(stops.sentence("no-follow"), "An arm does not follow. Look for something in its way.")
        self.assertIn("“right hand” sent the same picture twice", stops.sentence("camera-stuck", camera="wrist2"))
        self.assertIn("“left_side”", stops.sentence("camera-stuck", camera="left_side"))

    def test_who_has_to_come_for_several_things(self):
        for codes, who in (((), "nobody"), (("freed",), "nobody"), (("guard",), "site"), (("guard", "arm-silent"), "both"), (("ai-lost",), "fullshift"),
                           (("no-follow",), "both"), (("guard", "hurt"), "everybody"), (("from-a-newer-station",), "fullshift")):
            self.assertEqual(stops.needs(*codes), who, codes)

    def test_the_name_of_an_ai_becomes_the_robot(self):
        hide = names.hider(("Alphabrain", "vendor/alphabrain-pro-2"), '{"do": "Put the llama toys in the Gemini box."}')
        for said, shown in (
                ("I am Alphabrain and I will start.", "I am the robot and I will start."),
                ("alphabrain-pro-2 did it, says vendor.", "the robot did it, says the robot."),
                ("As Claude Opus 4.5, made by Anthropic, I see 3 blocks.", "As the robot, made by the robot, I see 3 blocks."),
                ("GPT-4o-mini. ChatGPT's turn (GPT 5.1)!", "the robot. the robot's turn (the robot)!"),
                ("The llama lies in the Gemini box.", "The llama lies in the Gemini box."),
                ("Grokking takes an opuscule.", "Grokking takes an opuscule.")):
            self.assertEqual(hide(said), shown)
        self.assertEqual(hide({"given": {"question": "Shall Claude go on?", "x": 1.5}, "n": [1, "Qwen"]}), {"given": {"question": "Shall the robot go on?", "x": 1.5}, "n": [1, "the robot"]})
        self.assertEqual(names.hider(("A", ""))("A block and Mistral"), "A block and the robot")
        self.assertEqual(names.hider(("Fast", "accounts/x/models/beta-1:latest"))("beta-1 took the latest of the models"), "the robot took the latest of the models")

    def test_a_second_wire_tells_the_stop_button_from_the_guard(self):
        plug = SimpleNamespace(cts=True, dsr=True)
        with patch.dict("sys.modules", serial=SimpleNamespace(Serial=lambda port: plug)):
            one, two = robot.Line("a"), robot.Line("a", stop=True)
            self.assertTrue(plug.rts and plug.dtr and one() and two())
            plug.cts = plug.dsr = False  # a pressed stop opens the relay too
            self.assertEqual((one(), one.code(), two(), two.code()), (False, "guard", False, "stop-button"))
            plug.dsr = True
            self.assertEqual((two(), two.code()), (False, "guard"))
            plug.cts, plug.dsr = True, False  # its wire is broken
            self.assertEqual((one(), two(), two.code()), (True, False, "stop-button"))
        cell = setups.full({"setup": "two-yams", "stop": True, "hands": "tried", "emergency": "112"})
        self.assertEqual((cell["stop"], cell["hands"], cell["emergency"]), (True, "tried", "112"))


# ---------------------------------------------------------------- a robot, and an Office that it can reach

class Reach:
    """Of arms that go anywhere in a straight line."""

    arm, one, opening = YAM, False, 0.09
    range = [[limit for limit in LIMITS[:6]]] * 2

    def hands(self, pose):
        return [((0.3, 0, 0.5), 90, 0, 0)] * 2

    @staticmethod
    def timed(start, corners, seconds, rate, step):
        rows = []
        for corner in corners:
            count = max(int(max(abs(a - b) for a, b in zip(start, corner)) / 0.04) + 1, 5)
            rows += [[a + (b - a) * n / count for a, b in zip(start, corner)] for n in range(1, count + 1)]
            start = corner
        return rows


class Apart:
    settings = None

    def __call__(self, pose, share):
        return True

    def why(self, pose):
        return None


class Script:
    """In place of an AI: does what the test wants with the arms."""

    name, model = "Alphabrain", "alphabrain-pro-2"

    def __init__(self):
        self.act = self.out

    def run(self, hands, prompt, stopped, seconds):
        return self.act(hands, stopped) or {"ended": "stopped" if stopped.is_set() else "ended"}

    def out(self, hands, stopped):
        """Both arms out over the table, and then nothing until somebody stops it."""
        self.go(hands, {1: 0.6, 6: 0.2, 8: 0.6})
        stopped.wait(20)

    @staticmethod
    def go(hands, there):
        hands._play(Reach.timed(hands.pair.commanded(hands.attempt), [[there.get(k, HOME[k]) for k in range(14)]], 0, 0, 0))


class Office:
    """Fullshift's Office: it takes a check-in as strictly as the real one, and keeps what it heard."""

    OLD = {"using", "phase", "tries"}
    NEW = OLD | {"why", "needs", "stop", "heat", "resting", "alarm", "practice"}

    def __init__(self, test):
        self.heard, self.asked, self.answer, self.known, self.down, self.hangs = [], 0, {"ai": AI, "setup": "two-yams"}, self.NEW, False, False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.asked += 1
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if outer.hangs:
                    time.sleep(12)
                if outer.down or outer.hangs:
                    return self.connection.close()
                wrong = outer.wrong(body)
                if not wrong:
                    outer.heard.append((time.monotonic(), body))
                answer = {"error": wrong} if wrong else {**outer.answer, **({"heard": body["stop"]["id"]} if "stop" in body else {})}
                data = json.dumps(answer).encode()
                self.send_response(400 if wrong else 200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass
        web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        web.handle_error = lambda *_: None
        threading.Thread(target=web.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        test.addCleanup(web.server_close)
        test.addCleanup(web.shutdown)
        there = patch.object(fullshift, "ADDRESS", f"http://127.0.0.1:{web.server_port}/api/fleet")
        there.start()
        test.addCleanup(there.stop)

    def wrong(self, body):
        """What the Office's own form refuses, or None."""
        stop, alarm = body.get("stop"), body.get("alarm")
        number = lambda x: type(x) in (int, float)
        phases = ("ready", "running", "held", "back", "hands") + (("closed",) if self.known is self.NEW else ())
        good = (
            set(body) <= self.known and self.OLD <= set(body) and body["phase"] in phases and len(json.dumps(body)) < 32768
            and len(body.get("why", "")) <= 300 and len(body.get("needs", "")) <= 40 and number(body.get("heat", 0)) and type(body.get("resting", True)) is bool
            and (stop is None or set(stop) <= {"id", "at", "code", "arm", "joint", "camera", "resting", "holds", "over"}
                 and re.fullmatch(r"\d{8}-\d{6}-[0-9a-f]{4}(-b\d{1,3})?", stop["id"]) and number(stop["at"]) and number(stop.get("over", 1))
                 and re.fullmatch("[a-z][a-z-]{1,30}", stop["code"]) and stop.get("arm", "left") in ("left", "right") and stop.get("joint", 1) in range(1, 8)
                 and re.fullmatch("[a-z][a-z0-9]{0,15}", stop.get("camera", "x")) and type(stop["resting"]) is bool and set(stop["holds"]) <= {"left", "right"})
            and (alarm is None or {"id", "at", "kind"} <= set(alarm) <= {"id", "at", "kind", "over"} and re.fullmatch("[0-9a-f]{16}", alarm["id"])
                 and alarm["kind"] in ("hurt", "smoke") and number(alarm["at"]) and number(alarm.get("over", 1))))
        return None if good else "Check the supplied fields."

    def stops(self):
        return [body["stop"] for _, body in self.heard if "stop" in body]


class Told(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)  # a try that has just ended may still write its last file
        self.office = Office(self)
        write_json(self.home / ".fullshift.json", {"key": "a" * 64 + ".b"}, private=True)
        write_json(self.home / "job" / "x.json", {})
        self.script, self.shut, self.warm, self.sees = Script(), True, 30.0, None
        self.robot = self.make()

    def make(self, listen=20.0):
        self.arms = [yam(), yam()]
        for arm in self.arms:
            arm.q, arm.goal = list(YAM.home) + [1.0], list(YAM.home) + [1.0]
        real = [Yam(arm) for arm in self.arms]
        for arm in real:
            arm.heat, arm.close = lambda: self.warm, lambda: None
        eyes = SimpleNamespace(sits=lambda view: None, views=("above", "wrist", "wrist2"), words="", alive=self.see, look=lambda: self.see()[1],
                               cameras={"above": {}, "wrist": {}, "wrist2": {}}, unmeasured=lambda: [], tells=lambda view: True)
        cell = setups.full({"setup": "two-yams"})
        cell["measured"] = list(setups.MEASURE)
        one = robot.Robot(self.home, real, eyes, Apart(), Reach(), lambda: self.shut, right=(0, -0.6, 0), brain=self.script, cell=cell)
        self.addCleanup(one.quit)
        one.job.write(title="Tidy", do="Put the red block in the tray.")
        if listen:
            one.bell.listen(listen)
        return one

    def see(self):
        return time.monotonic(), {view: self.sees or picture() for view in ("above", "wrist", "wrist2")}

    def until(self, good, seconds=8, why=None):
        end = time.monotonic() + seconds
        while not good():
            self.assertLess(time.monotonic(), end, why or (self.robot.phase, self.robot.pair and self.robot.pair.fault, self.office.heard[-2:]))
            time.sleep(0.01)

    def out(self):
        """A try with both arms out over the table. The left hand holds something."""
        self.robot.start()
        self.until(lambda: self.robot.pair.target[8] > 0.59)
        real = self.arms[0].get_joint_pos
        self.arms[0].get_joint_pos = lambda: [*real()[:6], 0.5]

    def test_a_stop_is_told_within_a_second_with_all_that_is_known(self):
        self.out()
        begun = time.monotonic()
        self.shut = False
        self.until(lambda: self.office.stops())
        when, body = next(one for one in self.office.heard if "stop" in one[1])
        self.assertLess(when - begun, 1)
        name = body["stop"]["id"]
        self.assertAlmostEqual(body["stop"].pop("at"), time.time(), delta=3)
        self.assertEqual(body["stop"], dict(id=name, code="guard", resting=False, holds=["left"]))
        self.assertEqual((body["why"], body["needs"], body["resting"], body["heat"]), ("The guard is open or the stop is pressed.", "site", False, 30.0))
        self.until(lambda: self.robot.phase == "held")
        self.assertEqual(name, self.robot.tries()[-1]["id"])
        # It is told once, and after that only what changes. While it is open there is a check-in every three seconds.
        self.until(lambda: self.office.heard[-1][1]["phase"] == "held")
        count = len(self.office.heard)
        self.until(lambda: len(self.office.heard) > count, 4)
        self.assertEqual(len(self.office.stops()), 1)
        self.shut = True
        self.robot.back(True)
        self.until(lambda: "over" in self.office.stops()[-1])
        self.assertEqual((self.office.stops()[-1]["id"], self.robot.phase), (name, "ready"))
        time.sleep(0.4)
        self.until(lambda: read_json(self.home / bell.OPEN) == [])  # written once the Office has heard it
        self.assertEqual(self.office.heard[-1][1]["needs"], "nobody")
        self.assertNotIn("why", self.office.heard[-1][1])

    def test_rounds_that_ended_early_call_somebody_although_the_arms_rest(self):
        def ends(why, state="stopped"):
            batch = self.robot.batch
            batch.row = dict(id=self.robot._name(), at=time.time(), words="w", seconds=5, rounds=[], events=[], state="running", why=None, say=None)
            batch.running, self.robot.phase = True, "between"
            batch._over(why, None)
            self.assertEqual(batch.row["state"], state)
        ends("fell")
        self.until(lambda: self.office.stops())
        body = next(one for _, one in self.office.heard if "stop" in one)
        self.assertEqual((body["phase"], body["stop"]["code"], body["needs"], body["why"]), ("ready", "waits", "site", "Something fell down, or lies where I cannot get it."))
        time.sleep(0.4)
        self.assertNotIn("over", self.office.stops()[-1])  # the arms rest and are ready, and still somebody has to come
        self.robot.start()  # somebody came and pressed
        self.until(lambda: "over" in self.office.stops()[-1])
        self.robot.end()
        self.until(lambda: self.robot.phase == "ready" and not self.robot.now)
        count = len(self.office.stops())
        for why, state in (("all done", "over"), ("stop", "stopped"), ("enough", "stopped"), ("guard", "stopped")):  # nobody has to come, or somebody is there
            ends(why, state)
        time.sleep(0.6)
        self.assertEqual(len(self.office.stops()), count)
        ends("is it right", "asks")
        self.until(lambda: len(self.office.stops()) > count)
        self.assertEqual((self.office.stops()[-1]["code"], self.office.heard[-1][1]["why"]), ("waits", "Is this right?"))
        self.robot.batch.row.update(state="stopped", why="answered")
        self.until(lambda: "over" in self.office.stops()[-1])

    def test_an_arm_that_is_held_says_which_joint(self):
        for joint, stuck in ((3, True), (2, False)):
            self.doCleanups()
            self.setUp()

            def act(hands, stopped, stuck=stuck, joint=joint):
                self.script.go(hands, {1: 0.6, 2: 0.6})
                real = self.arms[0].get_joint_pos
                here = list(real())
                here[joint - 1] -= 0.2 if stuck else 0.4  # short of where it should be, or far from it
                self.arms[0].get_joint_pos = lambda: here
                stopped.wait(9)
            self.script.act = act
            self.robot.pair.quick = [False, False]  # these readings jump, and here that is not what counts
            self.robot.start()
            self.until(lambda: self.office.stops())
            stop = self.office.stops()[0]
            self.assertEqual((stop["code"], stop["arm"], stop["joint"]), ("no-follow", "left", joint))
            self.assertIn({3: "at its elbow", 2: "at its shoulder"}[joint], self.office.heard[-1][1]["why"])

    def test_no_way_back_with_an_arm_that_is_not_where_it_says(self):
        def slip(hands, stopped):
            self.script.go(hands, {1: 0.6})
            real = self.arms[0].get_joint_pos
            # A jump is time-dependent. Inject it exactly one beat after the last
            # reading so a busy runner cannot turn it into a following error.
            with hands.pair.lock:
                tick = hands.pair.beaten + BEAT
                self.arms[0].get_joint_pos = lambda: [x + 0.25 * (k == 1) for k, x in enumerate(real())]
                with patch.object(hands.pair, "clock", return_value=tick):
                    hands.pair.beat()
            stopped.wait(9)
        self.script.act = slip
        self.robot.start()
        self.until(lambda: self.robot.phase == "held")
        why = self.robot.state()["why"]
        self.assertIn("A reading of the left arm jumped at its shoulder", why.replace("joint 2", "shoulder"))
        for again in range(2):
            with self.assertRaisesRegex(Trouble, "jumped.*Keep the guard shut and call Fullshift"):
                self.robot.back(True)
            self.assertEqual(self.robot.phase, "held")
        with self.assertRaises(Trouble):
            self.robot.start()

    def test_on_hold_nobody_is_sent_to_the_arms_by_hand(self):
        """The page says beside it that the arms drop when somebody opens the door, and most robots have no button for the way by hand."""
        for code, how in (("no-follow", "still"), ("too-close", "back"), ("arm-fault", "jump")):
            words = stops.sentence(code, how, arm="left", joint=2)
            self.assertIn("Keep the guard shut and call Fullshift.", words)
            self.assertNotRegex(words, "(?i)by hand|take it away")

    def test_every_other_reason_has_its_word(self):
        def stuck(hands, stopped):
            self.sees = picture()
            with self.assertRaises(Held):
                self.script.go(hands, {1: 0.6})
                self.script.go(hands, {1: 0.2})

        def fault(hands, stopped):
            self.script.go(hands, {1: 0.6})
            self.arms[1].motor_chain.rows[2].error_code = "0xB"
            stopped.wait(9)

        def silent(hands, stopped):
            self.script.go(hands, {1: 0.6})
            self.arms[1].get_joint_pos = lambda: 1 / 0
            stopped.wait(9)

        def asked(hands, stopped):  # whoever moves the arms finds it out before the loop does
            self.script.go(hands, {1: 0.6})
            with hands.pair.lock:
                self.arms[1].get_joint_pos = lambda: 1 / 0
                hands.pair.measured()

        def pressed(hands, stopped):
            self.script.go(hands, {1: 0.6})
            self.robot.stop()

        def lost(hands, stopped):
            self.script.go(hands, {1: 0.6})
            hands.home = lambda: (_ for _ in ()).throw(ValueError("No free way."))

        for act, code, more in ((stuck, "camera-stuck", {"camera": "above"}), (fault, "arm-fault", {"arm": "right"}), (silent, "arm-silent", {"arm": "right"}), (asked, "arm-silent", {"arm": "right"}),
                                (pressed, "stopped", {}), (lost, "not-home", {})):
            with self.subTest(code):
                self.doCleanups()
                self.setUp()
                self.script.act = act
                self.robot.start()
                self.until(lambda: self.office.stops() and self.robot.phase == "held")
                stop = self.office.stops()[0]
                self.assertEqual({key: stop[key] for key in stop if key not in ("id", "at", "resting", "holds")}, {"code": code, **more})
                self.assertEqual(self.robot.pair.cause["code"], code)

    def test_a_program_that_fails_and_a_stop_on_the_way_back_are_told_too(self):
        self.script.act = lambda hands, stopped: self.script.go(hands, {1: 0.6})
        with patch.object(robot.agent, "work", side_effect=lambda hands, *_, **__: (self.script.go(hands, {1: 0.9}), 1 / 0)):
            self.robot.start()
            self.until(lambda: self.office.stops() and self.robot.phase == "held")
        first = self.office.stops()[0]
        self.assertEqual(first["code"], "program")
        for n in (1, 2):
            with patch.object(Reach, "timed", staticmethod(lambda start, corners, *_: [[a + (b - a) * k / 60 for a, b in zip(start, corners[-1])] for k in range(1, 61)])):
                self.robot.back(True)
                time.sleep(0.4)
                self.shut = False
                self.until(lambda: self.office.stops()[-1]["id"] == f"{first['id']}-b{n}" and self.robot.phase == "held")
            self.assertEqual(self.office.stops()[-1]["code"], "guard")
            self.shut = True
            time.sleep(0.1)
        self.robot.back(True)
        self.until(lambda: sum("over" in stop for stop in self.office.stops()) == 3)
        self.assertEqual({stop["id"] for stop in self.office.stops() if "over" in stop}, {first["id"], first["id"] + "-b1", first["id"] + "-b2"})
        self.assertEqual(self.office.stops()[-3]["id"], first["id"] + "-b2")  # the newest first

    def test_without_the_office_it_is_sent_again_until_it_is_heard(self):
        self.office.down = True
        with patch.object(bell, "AGAIN", (0.2, 0.4, 0.8)):
            self.out()
            self.until(lambda: self.office.asked)
            asked = self.office.asked
            self.shut = False
            self.until(lambda: self.office.asked >= asked + 4)
            self.assertEqual(self.robot.phase, "held")
            self.office.down = False
            self.robot.bell.news.set()
            self.until(lambda: self.office.stops())
        time.sleep(0.5)
        self.assertEqual(len(self.office.stops()), 1)

    def test_an_office_that_does_not_know_this_yet_still_names_the_ai(self):
        self.until(lambda: self.office.heard)  # the first word at the start of the program
        self.office.known = Office.OLD
        self.office.heard.clear()
        self.out()
        self.shut = False
        self.until(lambda: self.office.heard and self.office.heard[-1][1]["phase"] == "held")
        self.assertEqual(brains.current(self.home).name, "Alphabrain")
        asked, count = self.office.asked, len(self.office.heard)
        self.assertGreater(asked, count)  # it was refused once,
        self.shut = True
        self.robot.back(True)
        self.until(lambda: self.office.heard[-1][1]["phase"] == "ready")
        self.assertEqual(self.office.asked - asked, len(self.office.heard) - count)  # and never asked in vain again
        self.assertEqual([set(body) for _, body in self.office.heard], [Office.OLD] * len(self.office.heard))
        # Ten minutes later it may be a newer one.
        self.office.known = Office.NEW
        self.robot.bell.old -= bell.LATER
        self.robot.bell.news.set()
        self.until(lambda: "resting" in self.office.heard[-1][1])
        self.assertFalse(self.robot.bell.old)

    def test_what_goes_wrong_in_here_does_not_cost_the_robot_its_ai(self):
        with patch.object(bell.Bell, "more", side_effect=RuntimeError):
            self.robot.start()
            self.until(lambda: brains.current(self.home))
        self.robot.arms[1].heat = lambda: 1 / 0  # an arm that no longer answers
        said = self.robot.bell.more()
        self.assertEqual((said["resting"], said["heat"]), (self.robot.pair.resting(), 30.0))  # of the other one
        self.assertEqual(self.robot.state()["warm"], 30.0)

    def test_goodbye_is_said_and_never_takes_long(self):
        self.out()
        self.robot.quit()
        when, last = self.office.heard[-1]
        self.assertEqual((last["phase"], last["stop"]["code"], last["stop"]["resting"]), ("closed", "ended", False))
        # After the next start the arms lie folded, and the Office hears that this one is over.
        self.robot = self.make()
        self.until(lambda: "over" in self.office.stops()[-1])
        self.assertEqual(self.office.stops()[-1]["id"], last["stop"]["id"])
        self.assertNotIn("why", self.office.heard[-1][1])
        # A computer that dies in a job says nothing. Its next start does, and rests only once the arms are folded.
        self.out()
        self.until(lambda: [one["id"] for one in read_json(self.home / bell.OPEN) or []] == [self.robot.now["id"]])  # not the one before, which leaves the file a moment later
        found = bell.Bell(SimpleNamespace(home=self.home, pair=None, phase="hands", trouble="x", now=None)).stops
        self.assertEqual([(one["id"], one["code"], "over" in one) for one in found], [(self.robot.now["id"], "ended", False)])
        self.robot.end()
        self.until(lambda: self.robot.phase == "ready" and read_json(self.home / bell.OPEN) == [])
        self.office.hangs = True
        begun = time.monotonic()
        self.robot.quit()
        self.assertLess(time.monotonic() - begun, 4)

    def test_arms_that_get_hot_while_they_hold_are_told_at_once(self):
        with patch.object(bell, "SOON", 20):
            self.out()
            self.shut = False
            self.until(lambda: self.robot.phase == "held" and self.office.heard[-1][1]["phase"] == "held")
            self.assertNotIn("heat", self.robot.bell.shown()["bell"])
            self.warm = 66.0
            self.until(lambda: self.office.heard[-1][1].get("heat") == 66, 4)
            self.assertEqual(self.office.heard[-1][1]["needs"], "site")
            self.warm = 71.0
            self.until(lambda: self.office.heard[-1][1].get("heat") == 71, 4)
            self.assertEqual(self.office.heard[-1][1]["needs"], "both")
        with self.robot.bell.lock:
            self.robot.bell.heats = {}
            for heat, now, minutes in ((64.9, 0, None), (65, 10, None), (69, 200, None), (70, 310, 5), (71, 370, 4), (74.5, 580, 1), (75, 610, None)):
                self.robot.bell.warm(heat, now)
                self.assertEqual(self.robot.bell._pace(), minutes, heat)
            self.assertEqual(self.robot.bell.shown()["bell"], {"heat": 75, "minutes": None})

    def test_the_red_button_works_without_the_office(self):
        self.office.down = True
        self.out()
        for wrong in (None, "fun", 1):
            with self.assertRaises(Trouble):
                self.robot.bell.press(wrong)
        self.robot.bell.press("hurt")
        self.until(lambda: self.robot.phase == "held")
        self.assertEqual(self.robot.pair.cause["code"], "stopped")
        for refused in (lambda: self.robot.back(True), self.robot.start):
            with self.assertRaisesRegex(Trouble, "emergency"):
                refused()
        self.robot.stop()
        self.robot.free(True)
        self.assertEqual((self.arms[0].told[-1], self.robot.state()["alarm"]["kind"], self.robot.state()["alarm"]["told"]), ("free", "hurt", False))
        self.assertEqual(self.robot.state()["help"], {"emergency": "911"})
        # A new start of the program does not end an emergency.
        self.robot.quit()
        self.robot = self.make()
        with self.assertRaisesRegex(Trouble, "emergency"):
            self.robot.start()
        self.office.down = False
        self.robot.bell.news.set()
        self.until(lambda: self.robot.bell.alarm.get("told"))
        self.assertFalse(self.robot.state()["alarm"]["called"])  # it knows, but no phone has rung yet
        self.office.answer["call"] = {"called": time.time()}
        self.robot.bell.news.set()
        self.until(lambda: self.robot.state()["alarm"]["called"])
        alarm = self.office.heard[-1][1]["alarm"]
        self.assertEqual((alarm["kind"], self.office.heard[-1][1]["needs"]), ("hurt", "everybody"))
        for name, over in (("", True), ("Ana", False), (None, True), ("Ana", "yes")):
            with self.assertRaises(Trouble):
                self.robot.bell.calm(name, over)
        self.robot.bell.calm("  Ana ", True)
        self.until(lambda: "over" in self.office.heard[-1][1].get("alarm", {}))
        self.assertEqual((self.office.heard[-1][1]["alarm"]["id"], read_json(self.home / bell.ALARM)["by"]), (alarm["id"], "Ana"))
        self.assertNotIn("Ana", json.dumps(self.office.heard))
        self.until(lambda: not self.robot.bell.alarm)
        self.robot.start()
        self.assertIsNone(bell.Bell(self.robot).alarm)

    def test_why_a_start_was_refused_is_told_only_as_long_as_it_may_be_so(self):
        told = lambda: (self.robot.bell.more().get("why"), self.robot.bell.more()["needs"])
        self.robot.bell.press("smoke")
        with self.assertRaisesRegex(Trouble, "emergency"):
            self.robot.start()
        self.assertIn("emergency", told()[0])
        self.robot.bell.calm("Ana", True)
        self.assertEqual(told(), (None, "nobody"))
        self.warm = 62.0
        for _ in range(2):  # the same once more is told once more
            with self.assertRaisesRegex(Trouble, "still warm"):
                self.robot.start()
            self.assertRegex(" ".join(told()), "still warm.* site")
            with patch.object(bell, "time", SimpleNamespace(time=time.time, monotonic=lambda: time.monotonic() + 301)):
                self.assertEqual(told(), (None, "nobody"))

    def test_call_for_an_earlier_stop_cannot_appear_on_the_next_hold(self):
        robot = self.make(listen=0)
        report = robot.bell
        report.call = {"called": 1}

        def late_reply(*args):
            robot.phase = "held"
            robot.pair = SimpleNamespace(cause={"code": "guard"})
            self.assertEqual(report.shown()["bell"], {})
            # The watcher records the new cause before the old check-in returns.
            report.seen, report.call = robot.pair.cause, {}
            return {"call": {"called": 2}}

        with patch.object(robot, "fallen", return_value=False), patch.object(brains, "ask_office", side_effect=late_reply):
            try:
                report.tell()
                self.assertEqual(report.shown()["bell"], {})
            finally:
                robot.pair, robot.phase = None, "ready"

    def test_what_the_office_says_reaches_the_page_and_stays_without_it(self):
        self.office.answer.update(people={"emergency": "112", "site": "Ana · +1 555 0100", "fullshift": "+1 555 0199", "other": "x"}, call={"called": 1798567429, "taken": None})
        self.out()
        self.robot.stop()
        self.until(lambda: self.robot.phase == "held" and self.robot.state()["bell"].get("called"))
        self.assertEqual(self.robot.state()["bell"], {"called": 1798567429})
        self.assertEqual(brains.people(self.home), {"emergency": "112", "site": "Ana · +1 555 0100", "fullshift": "+1 555 0199"})
        self.assertEqual(self.robot.state()["help"]["emergency"], "112")
        self.robot.cell["emergency"] = "999"
        self.assertEqual(self.robot.state()["help"]["emergency"], "999")
        self.assertFalse(self.robot.state()["byhand"])  # nobody has tried it at this robot
        self.robot.cell["hands"] = "tried"
        self.assertTrue(self.robot.state()["byhand"])

    def test_only_arms_that_have_all_dropped_are_folded_by_hand(self):
        """An opened guard cuts their power. Without that button nobody could go on. While one still holds, nobody goes there."""
        self.out()
        self.robot.arms[0].gone = lambda: True
        self.robot.stop()
        self.until(lambda: self.robot.phase == "held")
        now = self.robot.state()
        self.assertEqual((now["fallen"], now["byhand"]), (False, False))
        self.assertIn("The other arm still holds, and falls when the guard opens", now["why"])
        with self.assertRaisesRegex(Trouble, "lie still. Call Fullshift."):
            self.robot.back(True)
        self.robot.arms[1].gone = lambda: True
        now = self.robot.state()
        self.assertEqual((now["fallen"], now["byhand"]), (True, True))
        with self.assertRaisesRegex(Trouble, "Fold both arms by hand"):
            self.robot.back(True)

    @unittest.skipUnless(find_spec("i2rt"), "Another size needs the maker's model of the arm")
    def test_a_stop_is_not_over_while_the_arms_are_loose_whatever_somebody_changes(self):
        self.out()
        self.robot.stop()
        self.until(lambda: self.office.stops() and self.robot.phase == "held")
        self.robot.free(True)
        again = self.robot._reconnect
        self.robot._reconnect = lambda: (time.sleep(0.4), again())  # it takes some seconds
        self.robot.size("room", self.robot.cell["room"])
        time.sleep(0.3)
        self.assertEqual((self.robot.phase, ["over" in one for one in self.robot.bell.stops]), ("hands", [False]))

    def test_a_slow_disk_keeps_nobody_waiting_who_presses_stop(self):
        def write(path, value, private=False):
            time.sleep(1.5)
        for press in (lambda: self.robot.stop(), lambda: self.robot.bell.press("smoke")):
            self.robot = self.make()
            self.out()
            with patch.object(bell, "write_json", write):
                threading.Thread(target=self.robot.bell._keep, daemon=True).start()
                time.sleep(0.1)
                threading.Thread(target=self.robot.state, daemon=True).start()  # the page asks once a second
                time.sleep(0.05)
                begun = time.monotonic()
                threading.Thread(target=press, daemon=True).start()
                self.until(lambda: self.robot.pair.fault)
                self.assertLess(time.monotonic() - begun, 1)
            self.robot.quit()

    def test_a_full_disk_does_not_keep_the_robot_from_hearing_the_office(self):
        self.office.answer.update(call={"called": 1798567429}, setup="one-yam")
        with patch.object(brains, "write_json", side_effect=OSError(28, "No space left on device")):
            self.out()
            self.robot.stop()
            self.until(lambda: self.robot.state()["bell"].get("called") and not self.robot.bell._owes())

    def test_a_lost_ai_is_told_and_is_over_with_the_next_good_try(self):
        self.script.act = lambda hands, stopped: {"ended": "failed", "why": "Alphabrain's computer answered 401."}
        self.robot.start()
        self.until(lambda: self.office.stops())
        body = next(body for _, body in self.office.heard if "stop" in body)
        self.assertEqual((body["stop"]["code"], body["stop"]["resting"], body["needs"], body["phase"]), ("ai-lost", True, "fullshift", "ready"))
        self.assertEqual(body["why"], "the robot's computer answered 401.")
        time.sleep(2.4)
        self.script.act = lambda hands, stopped: {"ended": "failed", "why": "A motor is too hot to go on."}
        self.robot.start()
        self.until(lambda: "over" in self.office.stops()[-1])
        self.assertEqual({stop["id"] for stop in self.office.stops()}, {body["stop"]["id"]})

    def test_the_page_never_shows_the_name_of_the_ai(self):
        def act(hands, stopped):
            hands.note(kind="says", text="I am Alphabrain, a model of OpenAI.")
            hands.note(kind="call", tool="ask", given={"question": "Shall ChatGPT start?"})
            hands.asked = "Shall alphabrain-pro-2 start?"
            self.shown = json.dumps(self.robot.state())
            hands.asked = None
            hands.call("finish", {"done": False, "note": "Alphabrain could not see it."})
        self.script.act = act
        self.robot.start()
        self.until(lambda: self.robot.phase == "ready" and self.robot.tries())
        seen = self.shown + json.dumps(self.robot.state()) + (self.home / "tries" / self.robot.tries()[-1]["id"] / "steps.jsonl").read_text(encoding="utf-8")
        self.assertIn("Shall the robot start?", seen)
        self.assertIn("the robot could not see it.", seen)
        self.assertNotRegex(seen.lower(), "alphabrain|chatgpt|openai")

    def test_the_motors_say_how_warm_they_are(self):
        self.warm = 63.4
        with self.assertRaisesRegex(Trouble, "still warm: 63 degrees"):
            self.robot.start()


# ---------------------------------------------------------------- paid work

class Paid(test_execution.Controlled):
    for name in dir(test_execution.Controlled):  # its own tests have run already
        if name.startswith("test_"):
            locals()[name] = None
    del name

    def kept(self):
        return read_json(self.home / production.REPORT)

    def begin(self):
        self.start()
        self.pulse()
        self.pulse()
        self.engine.tick()
        self.assertTrue(self.engine.active)

    def test_each_reason_is_kept_and_goes_on_being_told(self):
        def permit():
            write_json(self.home / production.COMMAND, {}, private=True)

        def renew():
            self.engine.renew = lambda *_: False

        def unconfirmed():
            self.publish("running", self.engine.active)
            self.engine.tick()
            self.publish("completed", "another")

        def unprotected():
            self.permitted = False

        def told():
            self.permitted, self.engine.blame = False, lambda: {"code": "no-follow", "arm": "left"}

        def untold():
            self.engine.renew, self.engine.blame = lambda *_: False, lambda: 1 / 0

        reasons = dict(
            unprotected=unprotected, permit=permit, renewed=renew, untold=untold, unconfirmed=unconfirmed,
            slow=lambda: setattr(self.engine, "last_tick", time.monotonic() - 2), changed=lambda: self.engine.profile.update(limit=61),
            **{"too-long": lambda: setattr(self.engine, "deadline", 0), "not-live": lambda: self.publish("failed"),
               "wrong-routine": lambda: self.publish("running", "another"), "no-follow": told})
        for code, wrong in reasons.items():
            with self.subTest(code):
                self.doCleanups()
                self.setUp()
                self.begin()
                self.assertEqual((self.kept()["state"], self.kept()["why"], production.stopped(self.s)), ("running", None, None))
                wrong()
                self.engine.tick()
                self.assertTrue(self.engine.held)
                self.assertEqual(self.kept()["why"], "permit" if code in ("renewed", "untold") else code)
                first = production.stopped(self.s)
                self.assertAlmostEqual(first["at"], time.time(), delta=2)
                calls, at = len(self.calls), self.kept()["at"]
                self.engine.tick()
                self.assertEqual(self.kept()["at"], at)
                self.engine.said -= 1
                self.engine.tick()  # once a second, and nothing else
                self.engine.close("error")
                self.assertGreater(self.kept()["at"], at)
                self.assertEqual((production.stopped(self.s), self.calls[calls:]), (first, [(self.engine.active,)]))

    def test_a_program_that_ends_between_two_jobs_calls_nobody(self):
        self.start()
        self.engine.close()
        self.assertEqual((self.kept()["state"], self.kept()["why"], production.stopped(self.s)), ("held", None, None))

    def test_a_full_disk_does_not_end_the_program_that_holds(self):
        self.begin()
        self.permitted = False
        self.engine.tick()
        self.engine.said -= 1
        with patch.object(production, "write_json", side_effect=OSError(28, "No space left")):
            self.engine.tick()

    def test_the_office_hears_it_at_once_and_an_old_one_hears_the_rest(self):
        self.begin()
        there = {"id": "local", "key": "k", "shifts": True}
        with patch.object(fullshift, "link", return_value=there), patch.object(checkin.hardware, "receive"), \
                patch.object(fullshift, "ask", return_value=(200, {})) as asked:
            checkin.report_changes(self.s)
            asked.reset_mock()
            checkin.report_changes(self.s)
            asked.assert_not_called()
            self.permitted = False
            self.engine.tick()
            checkin.report_changes(self.s)
            sent = asked.call_args.args[3]["hardware"]
            self.assertEqual((sent["stop"], sent["stop"]["code"]), (production.stopped(self.s), "unprotected"))
            write_json(self.home / production.REPORT, dict(self.kept(), at=time.time() - 600), private=True)  # also after the program has ended
            checkin.check_in(self.s)
            self.assertEqual(asked.call_args.args[3]["hardware"]["stop"], sent["stop"])

            def old(method, path, key, body, **_):
                self.said.append(json.loads(json.dumps(body)))
                return (400, {"error": "x"}) if "stop" in body["hardware"] else (200, {})
            self.said, asked.side_effect = [], old
            checkin.check_in(self.s)
            checkin.check_in(self.s)
            self.assertEqual(["stop" in body["hardware"] for body in self.said], [True, False, False])
            self.assertNotIn("unreachable", self.s.memory)


if __name__ == "__main__":
    unittest.main()
