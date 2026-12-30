"""An agent's tools with the maker's arm model and simulated physics. Needs i2rt and mujoco, draws nothing.

The AI here is a list of calls.
"""

import http.client
import json
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

try:
    import i2rt  # noqa: F401
    import mujoco  # noqa: F401
except ImportError:
    raise unittest.SkipTest("Needs the maker's SDK")

from station import agent, robot
from station.arms import YAM
from station.files import Trouble
from station.practice import Cell
from station.pair import Moved
from station.yam import Gap, Reach

ROOM = YAM.room
THINGS = {"red block": dict(kind="block", colour="red", at=(0.35, -0.1)), "tray": dict(kind="tray", colour="white", at=(0.36, -0.32), size=0.24)}
PICK = [{"left": {"x": 0.35, "y": -0.1, "z": 0.12, "down": 90}}, {"left": {"z": 0.02}}, {"left": {"open": 0}}, {"left": {"z": 0.15}}]
PLACE = [{"left": {"x": 0.36, "y": -0.32, "z": 0.15, "down": 60}}, {"left": {"z": 0.05}}, {"left": {"open": 94}}, {"left": {"z": 0.17}}]


class Blind(Cell):
    """The practice cell without a graphics card."""

    def look(self):
        return {view: b"\xff\xd8%d\xff\xd9" % time.monotonic_ns() for view in self.views}

    def peek(self, view):
        return self.look()[view]

    def spot(self, view, x, y):
        return self.where("red block") if (x, y) == (1, 1) else None


class Script:
    """In place of an AI: calls the tools one after the other. What goes wrong in it is kept for the test."""

    name = "script"

    def __init__(self, act):
        self.act, self.wrong = act, None

    def run(self, hands, prompt, stopped, seconds):
        self.prompt = prompt

        def call(name, **given):
            return " ".join(a if isinstance(a, str) else "<picture>" for a in hands.call(name, given)[0])
        try:
            self.act(call, stopped)
        except Exception as problem:
            self.wrong = problem
        return {"ended": "stopped" if stopped.is_set() else "ended", "tokens": [0, 0]}


class Whole(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.04, room=ROOM)
        cls.reach = Reach(cls.gap)

    def make(self, act):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cell = Blind(self.gap, THINGS)
        self.script = Script(act)
        self.robot = robot.Robot(folder.name, self.cell.run().arms, self.cell, self.gap, self.reach, lambda: self.cell.shut,
                                 right=(0, -0.61, 0), brain=self.script, practice=self.cell)
        self.addCleanup(self.robot.quit)
        self.robot.job.write(title="Tidy", do="Put the red block in the tray.")
        return self.robot

    def until(self, *phases, seconds=40):
        end = time.monotonic() + seconds
        while self.robot.phase not in phases:
            self.assertLess(time.monotonic(), end, (self.robot.phase, self.robot.pair.fault))
            if self.script.wrong:
                raise self.script.wrong
            time.sleep(0.02)

    def test_a_place_that_does_not_fit_its_map_ends_the_try_without_a_hold(self):
        def know(*_):
            raise Moved("Check that the camera sits tight.")

        robot = self.make(lambda call, stopped: None)
        robot.around = SimpleNamespace(know=know, known=False, state=lambda: None)
        robot.start()
        self.until("ready", "held")
        last = robot.tries()[-1]
        self.assertEqual((robot.phase, last["done"], last["note"], last["fault"]), ("ready", False, "Check that the camera sits tight.", None))

    def test_a_whole_job(self):
        def act(call, stopped):
            call("job")
            self.assertIn("x 0.350, y -0.100", call("where", view="above", points=[[1, 1]]))
            self.assertIn("it holds something", call("move", steps=PICK))
            self.assertIn("still holds something", call("finish", done=True, note="Not yet"))
            self.assertIn("left hand: x 0.36", call("move", steps=PLACE))
            self.assertIn("back in their start pose", call("finish", done=True, note="It lies in the tray."))
            self.assertIn("over", call("look"))
        robot = self.make(act)
        robot.start()
        for busy in (robot.start, robot.ready):
            with self.assertRaises(Trouble):
                busy()
        self.until("ready")
        last = robot.tries()[-1]
        self.assertEqual((last["done"], last["ended"], last["fault"], last["truth"]), (True, "finished", None, {"red block": True}))
        self.assertIn("Put the red block in the tray.", self.script.prompt)
        self.assertTrue(robot.pair.resting())

        # Only a person's word counts, and a lesson starts the count again.
        robot.judge(last["id"], True)
        self.assertEqual(robot.state()["count"], dict(same=1, right=1, all=1, allright=1))
        robot.judge(last["id"], False, "Gentler")
        self.assertEqual(robot.state()["count"], dict(same=0, right=0, all=1, allright=0))
        self.assertEqual(robot.job.read()["lessons"], ["Gentler"])
        time.sleep(2.5)
        self.script.act = lambda call, stopped: None  # it says nothing at all
        robot.start()
        self.until("ready")
        self.assertIn("without saying", robot.tries()[-1]["note"])

    def test_what_cannot_be_done_moves_nothing_and_says_why(self):
        wrong = [
            ([PICK[0], {"left": {"z": -0.05}}], "would touch the table"),
            ([{"left": {"x": 0.7, "y": 0.35, "z": 0.05}}], "cannot get to"),
            ([{"right": {"x": 0.38, "y": -0.32, "z": 0.1, "down": 90}}], "It can with down 70"),
            ([{"left": {"x": 0.3, "y": -0.3, "z": 0.1, "down": 60}, "right": {"x": 0.3, "y": -0.31, "z": 0.1, "down": 60}}], "the two arms would come too close"),
            ([*PICK, {"left": {"z": -1}}], "Step 5"), ([], "1 to 12"), ([{}] * 13, "1 to 12"), ([{"middle": {}}], "left"),
            ([{"left": {"up": 1}}], "you can give"), ([{"left": {"x": "0.3"}}], "must be a number"), ([{"left": {"x": True}}], "must be a number"),
            ([{"left": {"open": 500}}], "from 0 to 94"), ("up", "1 to 12"), ([None], "left"),
        ]

        def act(call, stopped):
            before = self.robot.pair.target
            for steps, why in wrong:
                self.assertIn(why, call("move", steps=steps), steps)
            self.assertIn("not known here", call("move", stairs=[]))
            self.assertIn("no such tool", call("plan"))
            self.assertIn("Name one of", call("where", view="door", points=[[1, 1]]))
            self.assertIn("cannot tell how far", call("where", view="above", points=[[5, 5]]))
            self.assertEqual(self.robot.pair.target, before)
            call("finish", done=False, note="Only tried")
        self.make(act).start()
        self.until("ready")
        self.assertEqual((self.robot.tries()[-1]["note"], self.robot.pair.fault), ("Only tried", None))

    def test_a_person_can_break_in_and_answer(self):
        def act(call, stopped):
            threading.Timer(0.6, self.robot.tell, ["Not that one"]).start()
            answer = call("move", steps=PICK, slow=True)
            self.assertTrue(answer.startswith("The person says: Not that one"), answer)
            self.assertIn("stopped on the way", answer)
            threading.Timer(0.6, self.robot.tell, ["The blue one"]).start()
            self.assertEqual(call("ask", question="Which one?"), "The person answers: The blue one")
            call("finish", done=False, note="Asked")
        self.make(act).start()
        self.until("ready")
        self.assertEqual(self.robot.tries()[-1]["note"], "Asked")

    def test_an_open_guard_holds_and_the_way_back_needs_nobodys_hands(self):
        def act(call, stopped):
            threading.Timer(1.0, setattr, [self.cell, "shut", False]).start()
            self.assertIn("on hold", call("move", steps=PICK, slow=True))
            self.assertIn("on hold", call("move", steps=[{"left": {"z": 0.2}}]))
        robot = self.make(act)
        robot.start()
        self.until("held")
        self.assertIn("guard is open", robot.tries()[-1]["note"])
        for wrong in (None, "yes", 1):
            with self.assertRaises(ValueError):
                robot.back(wrong)
        with self.assertRaisesRegex(Trouble, "guard is open"):
            robot.back(True)
        self.cell.shut = True
        robot.back(True)
        time.sleep(0.4)
        self.cell.shut = False  # and once more on the way back
        self.until("held")
        self.cell.shut = True
        time.sleep(0.5)
        robot.back(True)
        self.until("ready")
        self.assertTrue(robot.pair.resting())
        time.sleep(2.5)
        self.script.act = lambda call, stopped: call("finish", done=False, note="Again")
        robot.start()
        self.until("ready")
        self.assertEqual(robot.tries()[-1]["note"], "Again")

    def test_folded_arms_with_a_hanging_wrist_are_in_their_start_pose(self):
        """Without power the maker's model of a folded arm comes to rest with its fourth joint at -0.25."""
        self.make(None)
        self.robot.pair.close()
        for side in (0, 1):
            self.cell.send(side, [0, 0, 0, -0.4, 0, 0, 1.0])  # held up by the upper arm
        time.sleep(1.5)
        self.robot.ready()
        self.assertEqual((self.robot.phase, self.robot.trouble), ("ready", None))

    def test_stop_holds_and_end_goes_back(self):
        def act(call, stopped):
            call("move", steps=PICK[:1])
            stopped.wait(20)
        robot = self.make(act)
        for press, phase in ((robot.end, "ready"), (robot.stop, "held")):
            robot.start()
            while len(robot.events) < 2:
                time.sleep(0.02)
            press()
            self.until(phase)
            self.assertEqual(robot.pair.resting(), phase == "ready")
            time.sleep(2.5)
        robot.free(True)
        self.cell.data.qpos[[k for side in self.cell.joints for k in side[:6]]] = 0
        robot.ready()
        self.assertEqual(robot.phase, "ready")

    def test_a_start_with_the_guard_open_leaves_no_trap(self):
        robot = self.make(lambda call, stopped: call("finish", done=False, note="Fine"))
        self.cell.shut = False
        for _ in range(2):
            with self.assertRaisesRegex(Trouble, "guard is open"):
                robot.start()
        self.cell.shut = True
        time.sleep(0.05)
        robot.start()
        self.until("ready")
        self.assertEqual(robot.tries()[-1]["note"], "Fine")

    def test_the_one_press_on_a_robot_behind_a_guard(self):
        robot = self.make(lambda call, stopped: call("move", say="Going over the red block", steps=PICK[:1]) and stopped.wait(20))
        with self.assertRaisesRegex(Trouble, "Look first"):
            robot.front.start("Put the red block into the tray.")
        robot.front.start("Put the red block into the tray.", clear=True)
        until = time.monotonic() + 10
        while robot.state()["simple"]["line"] != "Going over the red block" and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(robot.state()["simple"]["line"], "Going over the red block")
        robot.stop()
        self.until("held")
        self.assertIsNone(robot.state()["simple"]["over"])
        robot.back(True)
        self.until("ready")
        self.assertEqual(robot.state()["simple"]["over"]["how"], "stopped")

    def test_arms_that_find_no_way_home_are_on_hold_and_not_ready(self):
        def act(call, stopped):
            call("move", steps=PICK[:1])
        robot = self.make(act)
        with unittest.mock.patch.object(agent.Hands, "home", side_effect=ValueError("no free way")):
            robot.start()
            self.until("held")
        robot.back(True)
        self.until("ready")
        self.assertTrue(robot.pair.resting())

    def test_a_disk_that_is_full_or_a_note_that_cannot_be_written_ends_the_try_all_the_same(self):
        robot = self.make(lambda call, stopped: call("finish", done=False, note="Half \ud83d"))
        robot.start()
        self.until("ready")
        time.sleep(2.5)
        with unittest.mock.patch("station.robot.write_json", side_effect=OSError(28, "No space left")):
            robot.start()
            self.until("ready")

    def test_the_end_of_a_try_does_not_wait_for_a_long_movement(self):
        there = {"x": 0.35, "y": -0.1, "z": 0.12, "down": 90}
        robot = self.make(lambda call, stopped: call("move", steps=[{"left": there}, {"left": {**there, "y": 0.1}}] * 6, slow=True))
        robot.start()
        time.sleep(1.5)
        robot.end()
        self.assertTrue(robot.state()["ending"])
        begun = time.monotonic()
        self.until("ready")
        self.assertLess(time.monotonic() - begun, 9)

    def test_the_site_never_sees_which_ai_it_is_or_what_its_maker_says(self):
        def act(call, stopped):
            raise RuntimeError("SECRETNAME-7 costs $15, see vendor.example")
        robot = self.make(act)
        self.script.name, self.script.run = "SECRETNAME-7", lambda *_: act(None, None)
        robot.start()
        seen = json.dumps(robot.state())
        self.until("ready")
        seen += json.dumps(robot.state())
        self.assertNotIn("SECRETNAME", seen)
        self.assertNotIn("vendor", seen)
        self.assertIn("The AI did not work", seen)
        path = Path(robot.home) / "tries" / robot.tries()[-1]["id"] / "try.json"
        self.assertIn("vendor", path.read_text())
        self.assertEqual(path.stat().st_mode & 0o77, 0)

    def test_a_job_file_that_cannot_be_read_does_not_take_the_page_away(self):
        robot = self.make(lambda call, stopped: None)
        robot.job.path.write_bytes(b"\xff\xfe\x00")
        self.assertIn("cannot be read", robot.state()["why"])

    def test_names_go_forward_when_the_clock_goes_back(self):
        robot = self.make(lambda call, stopped: None)
        (robot.home / "tries" / "20991231-235959-abcd").mkdir(parents=True)
        self.assertRegex(robot._name(), "21000101-000000-[0-9a-f]{4}")

    def test_only_one_program_and_no_end_that_drops_the_arms(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        only = robot.hold(Path(folder.name) / ".robot.lock", 0)
        with self.assertRaisesRegex(SystemExit, "already running"):
            robot.main([folder.name, "--practice", "--no-browser"])
        only.close()
        here = self.make(lambda call, stopped: call("move", steps=PICK[:1]) and stopped.wait(20))
        here.practice, kept = None, here.practice
        self.assertTrue(here.safe())
        here.start()
        while len(here.events) < 2:
            time.sleep(0.02)
        self.assertFalse(here.safe())
        here.stopped.set()
        self.until("ready")
        self.assertTrue(here.safe())
        here.practice = kept

    def test_slow_is_slow_for_turning_and_closing_too_and_a_light_grip_holds(self):
        took = {}

        def act(call, stopped):
            call("move", steps=PICK[:2])
            for slow in (False, True):
                begun = time.monotonic()
                call("move", steps=[{"left": {"turn": 60 if slow else 0}}, {"left": {"open": 94 if slow else 60}}], slow=slow)
                took[slow] = time.monotonic() - begun
            self.assertIn("true or false", call("move", steps=PICK[:1], slow="yes"))
            self.assertIn("it holds something", call("move", steps=[{"left": {"turn": 0}}, {"left": {"open": 37}}, {"left": {"z": 0.12}}]))
            self.assertIn("still holds", call("finish", done=True, note="It is not down yet"))
            call("finish", done=False, note="Done with it")
        self.make(act).start()
        self.until("ready")
        self.assertGreater(took[True], 1.8 * took[False])

    def test_one_arm_alone_does_a_whole_job(self):
        def act(call, stopped):
            self.assertNotIn("right hand", call("look"))
            self.assertIn("only this one arm", call("move", steps=[{"right": {"z": 0.2}}]))
            call("move", steps=PICK)
            call("move", steps=PLACE)
            call("finish", done=True, note="Alone")
        both = self.gap, self.reach
        self.gap = Gap(gap=0.04, room=ROOM, one=True)
        self.reach = Reach(self.gap)
        self.assertNotEqual(self.gap.settings, both[0].settings)
        robot = self.make(act)
        robot.start()
        self.until("ready")
        self.assertEqual((robot.tries()[-1]["done"], robot.tries()[-1]["truth"]), (True, {"red block": True}))
        self.assertIn("one robot arm", self.script.prompt)
        self.assertNotIn("right arm", self.script.prompt)

    def test_arms_do_not_stand_stretched_out_while_an_ai_thinks(self):
        def act(call, stopped):
            call("move", steps=PICK[:1])
            time.sleep(4)
            self.assertTrue(self.robot.pair.resting())
            self.assertIn("while you were thinking", call("look"))
            call("finish", done=False, note="Slow")
        with unittest.mock.patch.object(robot, "QUIET", 1):
            self.make(act).start()
            self.until("ready")
        self.assertEqual(self.robot.tries()[-1]["note"], "Slow")

    def test_hot_motors_end_the_job(self):
        def act(call, stopped):
            self.cell.arms[1].heat = lambda: 66
            self.assertIn("too hot", call("move", steps=PICK[:1]))
            self.cell.arms[1].heat = lambda: 80
            self.assertIn("Call finish now", call("move", steps=PICK[1:]))
            call("finish", done=False, note="Too hot")
        robot = self.make(act)
        robot.start()
        self.until("ready")
        with self.assertRaisesRegex(Trouble, "still warm"):
            time.sleep(2.5)
            robot.start()

    def test_the_page_answers_only_this_computer_and_its_own_address(self):
        page = robot.Page(self.make(lambda call, stopped: None))
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.shutdown)

        def ask(path, body=None, **headers):
            line = http.client.HTTPConnection("127.0.0.1", page.server.server_port, timeout=10)
            self.addCleanup(line.close)
            line.request("GET" if body is None else "POST", path, body, headers)
            reply = line.getresponse()
            return reply.status, reply.read()
        word = "/" + page.word + "/"
        self.assertEqual([ask(word + path)[0] for path in ("", "robot.js", "ui.js", "state", "view/above", "job.zip")], [200] * 6)
        self.assertEqual([ask(path)[0] for path in ("/", "/state", "/wrong/state", "//state")], [403] * 4)
        self.assertEqual(ask(word + "state", Host="evil.example")[0], 403)
        self.assertEqual(ask(word + "start", b"{}", Origin="http://evil.example")[0], 403)
        for path in ("../station/robot.py", "photo/../job.md", "try/../../cell.json", "view/none", "cell.json"):
            self.assertIn(ask(word + path)[0], (400, 404), path)
        self.assertEqual(ask(word + "start", b"[]")[0], 400)
        self.assertEqual(ask(word + "nothing", b"{}")[0], 404)
        self.assertEqual(json.loads(ask(word + "job", b'{"do": "Something else"}')[1])["job"]["do"], "Something else")
        self.assertEqual(ask(word + "snap/right", b"{}")[0], 200)
        self.assertEqual(ask(word + "photo/right-1.jpg")[1][:2], b"\xff\xd8")


class Cells(unittest.TestCase):
    def test_an_arm_does_not_run_into_itself(self):
        gap = Gap(gap=0.04, room=ROOM)
        reach, home, refused = Reach(gap), ([0.0] * 6 + [1.0]) * 2, 0
        for x in (-0.05, 0.0, 0.05, 0.1, 0.15):
            for y in (-0.15, -0.05, 0.05, 0.15):
                for down in (90, 60):
                    try:
                        rows, _ = reach.path(home, {0: ((x, y, 0.05), down, reach.bearing(0, (x, y)) if down < 85 else 0, 0)})
                    except ValueError:
                        continue
                    why = next(filter(None, map(gap.why, rows)), None)
                    refused += "touch itself" in (why or "")
                    if why:
                        continue
                    for row in rows:  # by the maker's own shapes, with nothing of ours in between
                        reach._place(row)
                        reach.mujoco.mj_collision(reach.model, reach.data)
                        near = [d for d, pair in zip(reach.data.contact.dist, reach.data.contact.geom) if gap.side[pair[0]] == gap.side[pair[1]]]
                        self.assertGreater(min(near, default=0), -0.003, (x, y, down))
        self.assertGreater(refused, 3)

    def test_nothing_goes_through_the_table_a_wall_or_a_post(self):
        post = ("camera post", (-0.02, 0.02), (-0.33, -0.28), (0.0, 0.7))
        gap = Gap(gap=0.04, room=ROOM, blocks=[post])
        reach, rest = Reach(gap), [0.0] * 6 + [1.0]
        self.assertIsNone(gap.why(rest * 2))
        seen = {}
        for turn in range(-26, 32):  # one arm after the other, stretched out low and high, all the way round
            for lift, bend in ((1.6, 0.4), (1.2, 0.9), (0.9, 0.2)):
                for arm in (0, 1):
                    pose = rest * 2
                    pose[7 * arm : 7 * arm + 3] = [turn / 10, lift, bend]
                    why = gap.why(pose)
                    if why:
                        seen.setdefault(why.split("touch the ")[-1], set()).add(arm)
                    tip = reach.hands(pose)[arm][0]
                    if not all(lo - 0.01 <= x <= hi + 0.01 for x, (lo, hi) in zip(tip, ROOM)):
                        self.assertTrue(why, (arm, pose))
        self.assertEqual({k: v for k, v in seen.items() if k == "camera post"}, {"camera post": {0, 1}}, seen)
        self.assertTrue({"back wall", "table"} <= set(seen), seen)
        self.assertNotEqual(gap.settings, Gap(gap=0.04, room=ROOM).settings)
        for wrong in ([("post", (0, 1), (0, 1))], [("post", (1, 0), (0, 1), (0, 1))], [("", (0, 1), (0, 1), (0, 1))]):
            with self.assertRaises(ValueError):
                Gap(gap=0.04, blocks=wrong)

    def test_a_pulled_guard_plug_reads_as_open_until_it_is_back(self):
        plugs = []

        class Serial:
            here, open = True, True

            def __init__(self, port):
                if not Serial.here or plugs and plugs[-1].open:  # the kernel gives a plug another name while the old one is held
                    raise OSError(2, "could not open port")
                self.shut = True
                plugs.append(self)

            @property
            def cts(self):
                if not Serial.here or self is not plugs[-1]:
                    raise OSError(5, "Input/output error")
                return self.shut and self.rts

            def close(self):
                self.open = False
        with unittest.mock.patch.dict("sys.modules", serial=SimpleNamespace(Serial=Serial)):
            guard = robot.Line("/dev/ttyUSB0")
            self.assertTrue(guard())
            plugs[0].shut = False
            self.assertFalse(guard())
            plugs[0].shut, Serial.here = True, False
            self.assertFalse(guard())
            self.assertFalse(guard())
            Serial.here = True
            self.assertFalse(guard())  # it asks once a second, so that the arms never wait for it
            guard.again = 0
            self.assertTrue(guard())
            Serial.here = False
            with self.assertRaises(OSError):
                robot.Line("/dev/ttyUSB0")


if __name__ == "__main__":
    unittest.main()
