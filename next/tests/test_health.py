"""What `station.health` finds, and what it must not find. Pretend arms only, and nothing here waits for a clock."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import along, brains, health, robot
from station.arms import YAM
from station.files import Trouble, add_line, read_lines, write_json
from station.yam import Reach

NEXT = Path(__file__).resolve().parent.parent
PICTURES = all(find_spec(name) for name in ("cv2", "numpy"))


def rows(values, key="left.2.drag", **more):
    return [dict(n={key: value}, **more) for value in values]


def play(ways, friction=0.3, tilt=0.0, beat=0.05):
    """Samples of an arm that is led through `ways` = [(seconds, {joint: where to})]. Its motors need `friction`, and `tilt` newton metres more
    for each radian, as when they lift something."""
    pose, samples, t = [0.0] * 14, [], 0.0
    pose[6] = pose[13] = 1.0
    for seconds, there in ways:
        start, count = list(pose), round(seconds / beat)
        for n in range(1, count + 1):
            old = list(pose)
            for k, where in there.items():
                pose[k] = start[k] + (where - start[k]) * n / count
            t += beat
            motors = [(x * (100 if k in (6, 13) else 1), tilt * x + friction * ((x > was) - (x < was)), 30.0) for k, (x, was) in enumerate(zip(pose, old))]
            samples.append((t, tuple(pose), tuple(pose), motors))
    return samples


class Rule(unittest.TestCase):
    USUAL = [1.0, 1.2, 0.9, 1.1, 1.0, 1.3, 1.0, 1.1]

    def test_three_in_a_row_and_far_beyond_all_before(self):
        self.assertEqual(health.different(rows([*self.USUAL, 2.5, 2.5])), {})
        self.assertEqual(health.different(rows([*self.USUAL, 2.5, 1.0, 2.5])), {})
        now, usual = health.different(rows([*self.USUAL, 2.4, 2.5, 2.6]))["left.2.drag"]
        self.assertEqual((now, round(usual, 2)), (2.5, 1.05))

    def test_a_change_that_does_not_matter_is_none(self):
        self.assertEqual(health.different(rows([1.0] * 12 + [1.3] * 3)), {})

    def test_too_few_tries_say_nothing(self):
        self.assertEqual(health.different(rows([1.0] * 7 + [9.0] * 3)), {})
        self.assertEqual(health.different([]), {})

    def test_a_hair_every_day_is_seen_against_the_first_days(self):
        slowly = [1 + 0.05 * n for n in range(60)]
        first = next(n for n in range(1, 60) if health.different(rows(slowly[:n])))
        self.assertLess(slowly[first], 2)
        with patch.object(health, "FIRST", 0), self.assertRaises(Exception):  # the last twenty alone never notice it
            next(n for n in range(1, 60) if health.different(rows(slowly[:n])))

    def test_another_job_and_another_ai_begin_anew(self):
        self.assertEqual(health.different(rows([1.0] * 10, job="a") + rows([9.0] * 3, job="b")), {})
        slow = rows([2.0] * 10, ".answers", job="a", ai="x"), rows([9.0] * 3, ".answers", job="a", ai="y")
        self.assertEqual(health.different(slow[0] + slow[1]), {})
        self.assertTrue(health.different(slow[0] + rows([9.0] * 3, ".answers", job="a", ai="x")))

    def test_what_gets_better_is_no_news(self):
        self.assertEqual(health.different(rows([20.0] * 10 + [2.0] * 3, "above.veil")), {})

    def test_it_says_what_and_how_much_and_never_why(self):
        (what, do), = health.tell({"left.2.drag": (2.5, 1.0)})
        self.assertEqual(what, "The shoulder of the left arm needs more pull than usual for the same way")
        self.assertIn("rubs", do)
        self.assertEqual(health.tell({"above.left.arms": (12, 1)})[0][0], "The camera above sees the left arm 12 mm beside where it was on the first day, usually 1")
        self.assertEqual(health.tell({".seconds": (90, 40)})[0][0], "A try takes 90 seconds, usually 40")
        for words, least, way, _ in health.KINDS.values():
            self.assertTrue(words.format(what="x", side="left", more="more", now=1.0, usual=2.0) and least > 0 and way in (None, "up", "down"))

    def test_a_cold_morning_is_one_line(self):
        moving = [f"{side}.{n}.drag" for side in health.SIDES for n in range(1, 7)]
        lines = health.tell({key: (1.5, 0.3) for key in moving[:10]}, moving)
        self.assertEqual(len(lines), 1)
        self.assertIn("All joints run harder", lines[0][0])
        self.assertEqual(len(health.tell({"left.2.drag": (3, 0.3)}, moving)), 1)


class Arms(unittest.TestCase):
    def test_what_a_joint_needs_is_told_apart_from_what_it_lifts(self):
        there_and_back = [(1, {1: 0.5}), (0.5, {}), (1, {1: 0.0}), (0.5, {})]
        for friction, tilt in ((0.3, 0), (0.3, 8), (2.0, 8)):
            self.assertAlmostEqual(health.felt(play(there_and_back, friction, tilt), 94)["left.2.drag"], friction, delta=0.05)

    def test_a_joint_that_hardly_moved_gives_no_number(self):
        self.assertNotIn("left.2.drag", health.felt(play([(1, {1: 0.1}), (0.5, {})]), 94))
        self.assertEqual(health.felt([], 94), {})

    def test_what_a_hand_closed_on(self):
        grip = play([(1, {}), (0.5, {6: 0.4}), (1, {}), (0.5, {6: 1.0}), (1, {}), (0.5, {6: 0.0}), (1, {}), (0.5, {6: 1.0}), (1, {})])
        told = [(t, pose, (*order[:6], 0.0 if 1 < t <= 2.5 else order[6], *order[7:]), motors) for t, pose, order, motors in grip]
        n = health.felt(told, 100)
        self.assertEqual((round(n["left.7.wide"]), n["left.7.empty"], n["left.7.slips"], round(n["left.7.open"])), (40, 1, 0, 100))

    def test_a_part_that_slips_out(self):
        held = play([(1, {}), (0.5, {6: 0.4}), (1, {}), (0.2, {6: 0.0}), (1, {})])
        told = [(t, pose, (*order[:6], 0.0 if t > 1 else order[6], *order[7:]), motors) for t, pose, order, motors in held]
        self.assertEqual(health.felt(told, 100)["left.7.slips"], 1)

    def test_a_joint_that_stays_behind(self):
        short = [(t, tuple(x * 0.9 for x in pose), order, motors) for t, pose, order, motors in play([(0.5, {}), (1, {2: 1.0}), (1, {})])]
        self.assertAlmostEqual(health.felt(short, 94)["left.3.behind"], 5.7, delta=0.1)

    def test_a_temperature_that_stands_still(self):
        def day(*warm):
            return [dict(degrees={f"left.{n}": 20.0 + (n != 2) * w for n in range(1, 8)}) for w in warm]
        self.assertIn("shoulder of the left arm", health.stands_still(day(0, 2, 5, 9, 12))[0])
        self.assertEqual(health.stands_still(day(0, 1, 1, 2, 2)), [])
        self.assertEqual(health.stands_still(day(0, 9)), [])
        idle = [dict(degrees={**one["degrees"], "left.6": 20.0}) for one in day(0, 2, 5, 9, 12)]  # two that rest are no wonder
        self.assertEqual(health.stands_still(idle), [])


class Said(unittest.TestCase):
    def test_the_same_hold_again(self):
        def held(why, ago):
            return dict(kind="cut", fault=why, at=time.time() - ago)
        self.assertIn("2 times today", health.again([held("A camera is stuck.", 900), dict(kind="try"), held("A camera is stuck.", 60)])[0])
        self.assertEqual(health.again([held("A camera is stuck.", 90_000), held("A camera is stuck.", 60)]), [])
        self.assertEqual(health.again([held("Somebody pressed Stop.", 60)] * 3), [])

    def test_worse_than_before(self):
        def judged(*right):
            return [dict(right=bool(one)) for one in right]
        self.assertIn("1 were right. Before that it was 8 of 8", health.worse(judged(*[1] * 8, 0, 0, 1, 0, 0, 0, 0, 0))[0])
        self.assertEqual(health.worse(judged(1, 1, 0, 1, 1, 1, 0, 1, 1, 1, 0, 1, 1, 0, 1, 1)), [])
        self.assertEqual(health.worse(judged(*[0] * 8)), [])


class While(unittest.TestCase):
    """What the page says while the arms move, and on hold."""

    PLUG = "The camera on the left hand sends only few pictures. Push its plug in firmly, at both ends."

    def line(self, *saw, watcher=None, phase="running"):
        return robot.Robot._line(SimpleNamespace(now={"id": 1}, phase=phase, hands=SimpleNamespace(saw=list(saw)), along=watcher and SimpleNamespace(line=watcher)))

    def test_nobody_is_sent_to_a_plug_while_the_arms_move(self):
        self.assertEqual(self.line(self.PLUG, watcher="The red cube fell down."), "The red cube fell down. I noticed: The camera on the left hand sends only few pictures.")
        held = SimpleNamespace(phase="held", trouble=None, pair=SimpleNamespace(fault="Somebody pressed Stop on the page.", cause=None), _lost=lambda: "", interlock=lambda: True,
                               health=SimpleNamespace(rows=[], moved=[self.PLUG], live=lambda: None))
        self.assertEqual(robot.Robot._why(held), "Somebody pressed Stop on the page. The camera on the left hand sends only few pictures.")

    def test_what_the_watcher_says_comes_before_what_the_program_noticed(self):
        for words in ("Look yourself: the AI that watches along is not sure whether a hand is near the robot.", "The camera above is covered. Nothing moves until it is clear."):
            self.assertTrue(self.line(self.PLUG, watcher=words).startswith(words))
        self.assertEqual(self.line(watcher="The red cube fell down."), "The red cube fell down.")
        self.assertEqual(self.line(), along.NOBODY)
        self.assertEqual(self.line(self.PLUG), "I noticed: The camera on the left hand sends only few pictures. " + along.NOBODY)
        self.assertIsNone(self.line(self.PLUG, phase="held"))


class Arm:
    """Goes where it is told at once, by a motor of which one can say what it does."""

    lag, stuck = (0.3,) * 6, (0.15,) * 6

    def __init__(self):
        self.pose, self.old, self.power, self.friction, self.warm, self.tight = [0.0] * 6 + [1.0], [0.0] * 6 + [1.0], True, [0.3] * 7, 24.0, 0.0

    def read(self):
        return list(self.pose)

    def send(self, pose):
        self.old, self.pose = self.pose, [*pose[:6], max(pose[6], self.tight)]

    def feel(self):
        return [(x * (6.5 if k == 6 else 1), f * ((x > was) - (x < was)), self.warm) for k, (x, was, f) in enumerate(zip(self.pose, self.old, self.friction))]

    def heat(self):
        return self.warm

    def free(self):
        pass

    def state(self):
        return "responding" if self.power else "fault"


class Watched(unittest.TestCase):
    """`Health` beside a robot that only has what it looks at."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.shut, over = Path(folder.name), True, threading.Event()
        over.set()  # nothing listens by itself: the test does it
        self.robot = SimpleNamespace(home=self.home, over=over, arms=(Arm(), Arm()), interlock=lambda: self.shut, tries=lambda: [], practice=None, fixed=None, eyes=SimpleNamespace(views=()))

    def health(self):
        return health.Health(self.robot)

    def test_the_guard_is_seen_to_work(self):
        mine = self.health()
        mine._guarded()
        self.assertIn("Open the guard", mine.before_start())
        mine._guard(9)
        self.shut = False
        mine._guard(10)
        for arm in self.robot.arms:
            arm.power = False
        mine._guard(11.5)
        self.assertIsNone(mine.before_start())
        again = self.health()  # also after a new start of the program
        again._guarded()
        self.assertIsNone(again.before_start())
        with patch.object(health, "today", lambda: "2999-01-01"):
            later = self.health()
            later._keep(checked="2998-12-31")
            later._guarded()
            self.assertIn("Open the guard", later.before_start())

    def opens(self, mine, at, dead=True):
        """Somebody opens the guard, and the arms lose their power by it or not. Then the guard is shut again."""
        self.shut = False
        mine._guard(at)
        for arm in self.robot.arms:
            arm.power = arm.power and not dead
        mine._guard(at + 1.5)
        self.shut = True
        mine._guard(at + 2)

    def test_arms_that_had_no_power_before_prove_nothing(self):
        mine = self.health()
        mine._guard(9)
        self.opens(mine, 10, dead=False)
        self.assertIn("still had power", mine.before_start())
        for arm in self.robot.arms:  # somebody presses the red button, as the page says
            arm.power = False
        mine._guard(13)
        self.opens(mine, 14)  # and opens the guard to fold them
        self.assertIn("still had power", mine.before_start())
        self.assertNotIn("guard", mine.kept)
        for arm in self.robot.arms:
            arm.power = True
        mine._guard(20)
        self.opens(mine, 21)
        self.assertIsNone(mine.before_start())

    def test_the_red_button_is_no_proof_of_the_guards_switch(self):
        class Wires:
            pressed = False
            __call__ = lambda _: self.shut
            code = lambda one: "stop-button" if one.pressed else "guard"
        self.robot.interlock, mine = Wires(), self.health()
        mine._guarded()
        mine._guard(9)
        Wires.pressed = True
        self.opens(mine, 10)
        self.assertIn("Open the guard", mine.before_start())

    def test_an_open_guard_that_leaves_the_power_on(self):
        mine = self.health()
        self.shut = False
        mine._guard(10)
        mine._guard(11.5)
        self.assertIn("still had power", mine.before_start())
        self.assertIn("still had power", self.health().before_start())  # a new start of the program does not wipe it away
        mine.usual()  # and neither does a person who takes it as usual
        for one in (mine, self.health()):
            self.assertIn("still had power", one.state([])["guard"])

    def test_what_the_check_found_is_not_forgotten(self):
        mine = self.health()
        mine._guarded()
        mine._found([("The left hand does not close", "Look between its fingers")])
        for one in (mine, self.health()):  # also after a new start of the program
            self.assertEqual((one.state([])["checked"], one.state([])["guard"], [line["what"] for line in one.state([])["lines"]]),
                             (True, None, ["Station has not seen the guard's switch work yet", "The left hand does not close"]))
        mine.usual()
        self.assertEqual((mine.state([])["checked"], [line["what"] for line in mine.state([])["lines"]]), (False, ["Station has not seen the guard's switch work yet"]))
        mine._keep(guardless=None)
        mine._found([])
        self.assertEqual((self.health().state([])["checked"], self.health().state([])["lines"]), (True, []))
        with patch.object(health, "today", lambda: "2999-01-01"):
            self.assertEqual((self.health().state([])["checked"], self.health().state([])["lines"]), (False, []))

    def test_what_was_left_half_done(self):
        try_ = self.home / "tries" / "20261230-080000-0000"
        add_line(try_ / "steps.jsonl", {})
        self.assertIn("in the middle of a try", self.health().notes[0])
        write_json(try_ / "try.json", {})
        self.assertEqual(self.health().notes, [])

    def test_starts_that_did_not_work(self):
        self.health()
        health.began(self.home)
        self.assertEqual(self.health().notes, [])
        for _ in range(3):
            health.began(self.home)
        self.assertIn("started 3 times", self.health().notes[0])

    def test_take_it_as_usual_begins_anew(self):
        mine = self.health()
        for _ in range(9):
            mine._row(kind="try", n={})
        mine.usual()
        self.assertEqual(mine.rows, [])
        self.assertEqual([row["kind"] for row in self.health().rows], ["up"])

    def test_the_file_does_not_grow_for_ever(self):
        mine = self.health()
        with patch.object(health, "MANY", 50):
            for n in range(1200):
                mine.rows.append(dict(kind="try", job="a", n={}, k=n))
            mine._shorten()
        self.assertEqual([row["k"] for row in read_lines(self.home / "health.jsonl") if row["kind"] == "try"][:11], [*range(10), 200])

    def test_an_office_that_does_not_know_the_word_still_names_the_ai(self):
        asked = []

        def ask(_, path, key, body, timeout):
            asked.append(set(body))
            return (400, {}) if "health" in body else (200, {"ai": None})
        with patch("station.fullshift.ask", ask), patch("station.fullshift.link", lambda _: {"key": "k"}):
            self.assertTrue(brains.ask_office(self.home, "ready", [], {"health": ["Something"]}))
            self.assertTrue(brains.ask_office(self.home, "ready", []))
        self.assertEqual(["health" in one for one in asked], [True, False, False])


class Free:
    settings = None

    def __call__(self, pose, share=1.0):
        return True

    def why(self, pose):
        return "the hand would touch the table" if pose[3] > 0.1 else None


def program(folder, arms, shut, brain=SimpleNamespace(name="x")):
    """The whole program with arms that go anywhere, and a camera that it cannot compare."""
    reach = SimpleNamespace(one=False, opening=0.094, arm=replace(YAM, home=(0,) * 6, step=0.08, name="pretend", feel=""), timed=Reach.timed, hands=lambda pose: [((0.3, 0, 0.5), 90, 0, 0)] * 2,
                            range=[[(0, 3) if n == 1 else (-3, 3) for n in range(6)]] * 2)
    eyes = SimpleNamespace(views=(), words="", cameras={}, alive=lambda: (time.monotonic(), {"above": str(time.monotonic()).encode()}), look=lambda: {"above": b""})
    one = robot.Robot(Path(folder), arms, eyes, Free(), reach, shut, right=(0, -0.6, 0), brain=brain)
    one.health._keep(guard="2999-01-01")
    return one


CHECK = '''
import json, os, sys
from examples.trouble import clock
clock.start()
import time
from station import pair
from tests.test_health import Arm, program

pair.BEAT = 0.03
arms, shut = (Arm(), Arm()), [True]
one = program(sys.argv[1], arms, lambda: shut[0])

def check(name, spoil=lambda: None, later=None):
    kept, begun = list(one.health.rows), time.monotonic()
    spoil()
    one.health.check()
    while one.phase == "back":
        time.sleep(0.2)
        if later and time.monotonic() - begun > 9: later()
    print(json.dumps(dict(name=name, said=[what for what, _ in one.health.lines], took=time.monotonic() - begun, phase=one.phase, pose=arms[0].pose, n=one.health.rows[-1].get("n"))), flush=True)
    if name != "usual": one.health.rows = kept
    arms[0].friction[1], arms[0].tight, arms[0].warm = 0.3, 0.0, 24.0
    time.sleep(3)

for _ in range(3): check("usual")
check("stiff", lambda: arms[0].friction.__setitem__(1, 1.5))
check("tight", lambda: setattr(arms[0], "tight", 0.1))
check("warm", lambda: setattr(arms[0], "warm", 60.0))
check("fine")
check("guard", later=lambda: shut.__setitem__(0, False))
os._exit(0)
'''


class Check(unittest.TestCase):
    def test_the_whole_check(self):
        """With pretend arms and the real loop that moves them, by a clock that does not wait."""
        with tempfile.TemporaryDirectory() as folder:
            done = subprocess.run([sys.executable, "-B", "-c", CHECK, folder], cwd=NEXT, env={**os.environ, "PYTHONPATH": str(NEXT)}, capture_output=True, text=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        rows = [json.loads(line) for line in done.stdout.splitlines()]
        found = {row["name"]: row for row in rows}
        self.assertEqual([row["said"] for row in rows if row["name"] in ("usual", "fine")], [[]] * 4)
        fine = found["fine"]
        self.assertLess(fine["took"], 60)
        self.assertEqual((fine["phase"], [round(x, 3) for x in fine["pose"]]), ("ready", [0] * 6 + [1]))
        self.assertEqual(sum(key.endswith(".drag") for key in fine["n"]), 14)  # every joint and both hands have moved
        self.assertEqual(found["stiff"]["said"], ["The shoulder of the left arm needs more pull than usual for the same way"])
        self.assertIn("The left hand does not close: 9 mm stay open", found["tight"]["said"])
        self.assertTrue(any("warm before work" in line for line in found["warm"]["said"]))
        self.assertEqual((found["guard"]["phase"], found["guard"]["said"]), ("held", ["The check ended before its end. The guard is open or the stop is pressed."]))


class Meanwhile(unittest.TestCase):
    """What a person presses while the check is still busy with something. Pretend arms, and the real loop that moves them."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # After quit, let this test's writers finish before deleting their home.
        # Do not suppress real cleanup errors on any Python version.
        existing = set(threading.enumerate())

        def finish_writes():
            for worker in set(threading.enumerate()) - existing:
                if worker.name in ("check", "try", "health-try"):
                    worker.join(5)
                    self.assertFalse(worker.is_alive(), worker.name)

        self.addCleanup(finish_writes)
        self.arms, self.shut, self.online = (Arm(), Arm()), True, threading.Event()
        away = patch.object(health.Health, "_outside", lambda _: self.online.wait(20) and [("The internet is gone", "Look at the network box")])
        away.start()
        self.addCleanup(away.stop)
        self.robot = program(folder.name, self.arms, lambda: self.shut, SimpleNamespace(name="x", run=lambda hands, prompt, stopped, seconds: stopped.wait(20) and {"ended": "stopped"}))
        self.robot.job.write(title="Tidy", do="Put the cup on the plate.")
        self.addCleanup(self.robot.quit)
        self.addCleanup(self.online.set)

    def until(self, good, seconds=10):
        end = time.monotonic() + seconds
        while not good():
            self.assertLess(time.monotonic(), end, (self.robot.phase, self.robot.pair and self.robot.pair.fault))
            time.sleep(0.01)

    def stopped(self):
        """A check that somebody stops on its way, while the internet does not answer."""
        self.robot.health.check()
        self.until(lambda: self.arms[0].pose[0] > 0.2)
        self.robot.stop()
        self.assertEqual(self.robot.phase, "held")

    def answers(self):
        """The internet answers now, and the check comes to its end."""
        self.online.set()
        time.sleep(0.4)

    def test_stop_holds_the_arms_on_their_way_back_from_a_check(self):
        self.stopped()
        self.until(lambda: self.robot.state()["health"]["lines"], 1)  # nobody waits for the internet to hear this
        held = self.arms[0].pose[0]
        self.robot.back(True)
        self.assertFalse(self.robot.state()["health"]["busy"])
        # Interrupt after the late network result and the first return steps.
        # A fixed sleep can miss the entire return on a busy runner.
        self.online.set()
        self.until(lambda: len(self.robot.health.lines) == 2 and self.arms[0].pose[0] < held)
        self.assertEqual((self.robot.phase, self.arms[0].pose[0] > 0.02), ("back", True))
        self.robot.stop()
        self.assertIn("pressed Stop", self.robot.pair.fault or "")
        self.assertEqual([one["what"] for one in self.robot.state()["health"]["lines"]], ["The check ended before its end. Somebody pressed Stop on the page.", "The internet is gone"])

    def test_the_end_of_a_stopped_check_leaves_a_try_alone(self):
        self.stopped()
        self.robot.back(True)
        self.until(lambda: self.robot.phase == "ready" and not self.robot.pair.attempt)
        self.robot.start()
        through, heard = self.robot.through, self.robot.health.on
        self.answers()
        self.assertEqual((self.robot.phase, through.wait(2.5), self.robot.health.on is heard), ("running", False, True))
        self.robot.stop()
        # Stop signals the attempt. Wait for it to finish recording under the
        # robot lock before the temporary home is removed, including on Windows.
        self.until(lambda: self.robot.state()["phase"] == "held")

    def test_arms_that_somebody_took_by_hand_stay_with_them(self):
        self.stopped()
        self.robot.free(True)
        self.answers()
        self.assertEqual(self.robot.phase, "hands")

    def test_the_check_moves_nothing_where_a_try_may_not_start(self):
        robot = self.robot

        def refused(words):
            for press in (robot.start, robot.health.check):
                with self.assertRaisesRegex(Trouble, words):
                    press()
            self.assertEqual((robot.phase, robot.pair.attempt), ("ready", None))
        with patch.object(robot.desk, "rows", [dict(id="1", state="person", word="Person", words="Somebody reached into the cell", to=(), seen=True, how="", note="", at=0, **{"try": ""})]):
            refused("First somebody has to deal with this: Person")
        self.arms[1].warm = 70.0
        refused("still warm: 70 degrees")
        self.arms[1].warm = 24.0
        robot.health._keep(guardless=health.LIVE)
        refused("still had power")
        robot.health._keep(guardless="Station has not seen the guard's switch work yet.")  # the check may go on without it, and asks for it
        robot.health.check()

    def test_a_program_in_trouble_is_not_closed_while_it_holds_the_arms(self):
        page = robot.Page(self.robot)
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.server_close)
        self.addCleanup(page.server.shutdown)

        def press(path):
            with self.assertRaises(urllib.error.HTTPError) as failed:
                urllib.request.urlopen(urllib.request.Request(page.url + path, b'{"confirmed": true}', {"Content-Type": "application/json"}), timeout=10)
            return failed.exception.code, json.loads(failed.exception.read())["trouble"]
        with patch.object(self.robot.health, "usual", lambda: 1 / 0):
            self.assertIn("close me and open me again", press("usual")[1])  # the arms rest
        self.robot.start()
        self.until(lambda: self.robot.hands)
        self.robot.hands._play([[0.02 * n, *[0] * 5, 1, *[0] * 6, 1] for n in range(1, 21)])
        self.robot.stop()
        self.until(lambda: self.robot.phase == "held")
        self.arms[0].free = lambda: 1 / 0
        code, words = press("free")
        self.assertEqual(code, 500)
        self.assertIn("Leave it open, keep the guard shut", words)
        self.assertNotIn("close me", words)

    def test_a_second_check_is_not_ended_by_the_first(self):
        self.stopped()
        self.robot.back(True)
        self.until(lambda: self.robot.phase == "ready" and not self.robot.pair.attempt)
        self.robot.health.check()
        self.answers()
        self.assertEqual((self.robot.phase, self.robot.state()["health"]), ("back", {**self.robot.state()["health"], "busy": True, "lines": []}))


@unittest.skipUnless(PICTURES, "OpenCV is not installed")
class Pictures(unittest.TestCase):
    """Drawn pictures: a table, things on it and two arms. `examples/trouble/days.py` and its notes say what better drawn ones gave."""

    def draw(self, camera=(0, 0), left=(0, 0), change=lambda picture: picture, things=0):
        import cv2
        import numpy as np

        picture = np.full((480, 640, 3), 70, np.uint8)

        def box(x, y, wide, tall, colour, by=(0, 0)):
            x, y = x + by[0] + camera[0], y + by[1] + camera[1]
            shape = (np.array([[x, y], [x + wide, y], [x + wide, y + tall], [x, y + tall]]) * 16).round().astype(int)
            cv2.fillPoly(picture, [shape], colour, cv2.LINE_AA, 4)
        box(60, 60, 520, 460, (140, 165, 185))
        for n in range(24):
            box(80 + 61 * n % 480, 80 + 97 * n % 180, 9, 7 + n % 5, (60 + 5 * n, 90, 120))
        for n in range(3):
            box(260 + 35 * n + things * 11, 300 - things * 7 * n, 24, 24, (40, 60 + 60 * n, 190))
        for x, by in ((90, left), (430, (0, 0))):
            box(x, 330, 80, 140, (60, 160, 170), by)
            for n in range(14):
                box(x + 6 + 23 * n % 64, 336 + 31 * n % 120, 8, 6, (20, 20, 20 + 12 * n), by)
        self.drawn = getattr(self, "drawn", 0) + 1
        noise = np.random.default_rng(self.drawn).normal(0, 2, picture.shape)
        picture = np.clip(change(picture.astype(float)) + noise, 0, 255).astype(np.uint8)
        return cv2.imencode(".jpg", picture, [1, 85])[1].tobytes()

    def see(self, **how):
        return health.compare(self.draw(**how), self.draw(), dict(left=self.draw(left=(40, -8))))

    def test_light_and_things_that_lie_elsewhere_are_nothing(self):
        for change in (lambda p: p * 0.45, lambda p: p * [0.7, 0.9, 1.05], lambda p: p):
            found = self.see(change=change, things=1)
            self.assertLess(max(abs(v) for way in found["shifts"].values() for v in way), 1.0)
            self.assertLess(abs(found["veil"] - self.see()["veil"]), 6)

    def test_a_camera_that_was_moved_and_an_arm_that_was(self):
        for how, table, left in ((dict(camera=(5, 3)), (5, 3), (5, 3)), (dict(left=(6, 0)), (0, 0), (6, 0))):
            found = self.see(**how)["shifts"]
            for way, right in ((found[""], table), (found["left"], left)):
                self.assertLess(max(abs(a - b) for a, b in zip(way, right)), 0.8, how)

    def test_dust_and_grease_are_seen_and_named_apart_from_the_dark(self):
        import cv2

        self.assertGreater(self.see(change=lambda p: p * 0.6 + 51)["veil"], self.see()["veil"] + 15)
        self.assertLess(self.see(change=lambda p: cv2.GaussianBlur(p, (0, 0), 2))["sharp"], 70)

    def test_another_picture_altogether(self):
        import cv2
        import numpy as np

        other = cv2.imencode(".jpg", np.random.default_rng(1).integers(0, 255, (480, 640, 3), np.uint8))[1].tobytes()
        self.assertEqual(health.compare(other, self.draw(), {})["shifts"], {"": None})
        self.assertEqual(health.compare(b"no picture", self.draw()), {})


if __name__ == "__main__":
    unittest.main()
