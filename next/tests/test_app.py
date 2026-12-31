"""The app: one program, which page it opens to, and that ending it never lets an arm fall."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from station import app, autostart
from station.files import Trouble, hold, let_go, read_json, write_json

ROOT = Path(__file__).resolve().parent.parent


class Robot:
    """A robot whose arm the test can put out there."""

    def __init__(self):
        self.fine, self.phase, self.ended, self.stopped, self.heard = True, "ready", 0, threading.Event(), 0
        self.front, self.pressed = SimpleNamespace(now=False, hangs=lambda: False), 0

    def safe(self):
        return self.fine

    def quit(self):
        assert self.fine, "The arm fell."
        self.ended += 1

    def listen(self):
        self.heard += 1

    def stop(self):
        self.stopped.set()

    def press(self):
        self.pressed += 1

    def state(self):
        return {"phase": self.phase}


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        change = mock.patch.dict(os.environ, {"FULLSHIFT_DATA": str(self.home / "fullshift"), "HOME": folder.name, "USERPROFILE": folder.name, "FULLSHIFT_APP_HOME": str(self.home / "older"),
                                              "FULLSHIFT_STATIONS": str(self.home / "stations"), "XDG_CONFIG_HOME": str(self.home / "config")})
        change.start()
        self.addCleanup(change.stop)
        (self.home / "fullshift").mkdir()
        self.robot = Robot()

    def until(self, there, seconds=8):
        end = time.monotonic() + seconds
        while not there():
            self.assertLess(time.monotonic(), end, "That took too long.")
            time.sleep(0.02)

    def run_app(self, make=None):
        """The app with one robot to choose, in a thread of its own."""
        kinds = {"one": app.Kind("one", "One arm", "", make or (lambda app_, folder: self.robot)), "fullshift": app.Kind("fullshift", "A site's", "", make or (lambda app_, folder: self.robot))}
        with mock.patch.object(app, "kinds", lambda: kinds):
            self.app = app.App()
        self.main = threading.Thread(target=self.app.run, daemon=True)
        self.main.start()
        self.addCleanup(self.app.page.server.server_close)
        self.addCleanup(lambda: (setattr(self.robot, "fine", True), self.app.leave(), self.main.join(5)))

    def saved(self):
        return read_json(app.data() / "app.json")


@unittest.skipUnless(importlib.util.find_spec("certifi"), "certifi comes with the packed app")
class Trusts(unittest.TestCase):
    def test_a_computer_whose_python_knows_no_authority_can_still_ask_an_ai(self):
        """As the packed app on a Mac without Homebrew. What asks the AIs is made before the app says whom to trust."""
        code = ("import ssl; from station import app, brains; app.certificates(); "
                "print(*[(way._context or ssl.create_default_context()).cert_store_stats()['x509_ca'] for way in brains.OPENER.handlers if hasattr(way, '_context')])")
        said = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "SSL_CERT_FILE": os.devnull, "SSL_CERT_DIR": os.devnull}, capture_output=True, text=True, timeout=60)
        self.assertGreater(int(said.stdout or 0), 50, said.stderr)


class Opens(Case):
    def test_an_empty_computer_asks_which_robot_and_remembers_the_answer(self):
        self.run_app()
        self.assertEqual((self.app.state()["on"], self.app.state()["chosen"]), ("home", None))
        self.assertEqual([one["name"] for one in self.app.state()["choices"]], ["one"])  # no site's robot before it is connected
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.state()["on"] == "robot")
        self.assertEqual((self.saved()["open"], self.robot.heard), ("one", 1))
        self.app.leave()
        self.main.join(5)
        self.assertEqual(self.robot.ended, 1)
        self.robot = Robot()
        self.run_app()  # as after a power cut
        self.until(lambda: self.app.state()["on"] == "robot")

    def test_a_drawn_robot_does_not_come_back_in_the_place_of_a_real_one(self):
        """Their pages look the same, and somebody would wait for a real arm that nobody moves."""
        cable, folder = [], self.home / "arm"
        kinds = {"real": app.Kind("real", "The arm", "", None, folder=folder, there=lambda: cable), "drawn": app.Kind("drawn", "Drawn", "", None, drawn=True)}

        def opens(last):
            write_json(app.data() / "app.json", {"open": last})
            with mock.patch.object(app, "kinds", lambda: kinds):
                made = app.App()
            made.page.server.server_close()
            return made.wanted
        self.assertEqual((opens(None), opens("drawn")), (None, "drawn"))
        cable.append(1)
        self.assertEqual((opens("drawn"), opens("real")), (None, "real"))  # none: whatever is plugged in opens by itself
        cable.clear()
        folder.mkdir()
        (folder / "cell.json").touch()  # it was used here before, so its page shows what to plug in
        self.assertEqual((opens(None), opens("drawn")), ("real", "real"))

    def test_what_is_missing_comes_first_and_is_looked_at_again(self):
        there = []

        def make(app_, folder):
            app_.step("The arm", lambda: ((None, "It answers.") if there else app_.nothing()), (AttributeError,))
            return self.robot
        self.run_app(make)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.state()["ask"])
        self.assertEqual((self.app.state()["on"], self.app.state()["steps"][0]["how"]), ("home", "missing"))
        there.append(1)
        self.app.post("answer", {"id": self.app.ask["id"]})
        self.until(lambda: self.app.state()["on"] == "robot")

    def test_an_answer_to_an_older_question_counts_for_nothing(self):
        given = []
        self.run_app(lambda app_, folder: given.append(app_.person(yes="Yes")) or given.append(app_.person(yes="Move the arm")) or self.robot)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.ask)
        first = self.app.ask["id"]
        self.app.post("answer", {"id": first})
        self.until(lambda: self.app.ask and self.app.ask["id"] != first)
        self.app.post("answer", {"id": first})  # pressed twice
        time.sleep(0.5)
        self.assertEqual((given, self.app.state()["on"]), ([True], "home"))

    def test_what_comes_back_by_itself_needs_nobody(self):
        looks = []

        def look():
            looks.append(1)
            if len(looks) < 3:
                raise Trouble("No internet.")
            return None, "Here."
        self.run_app(lambda app_, folder: app_.step("Fullshift", look, again=0.1) or self.robot)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.state()["on"] == "robot")

    def test_what_a_look_would_disturb_waits_for_a_person_as_soon_as_it_is_there(self):
        cable, looks = [], []

        def look():
            looks.append(1)
            raise Trouble("It does not answer." if cable else "I see no arm.")
        self.run_app(lambda app_, folder: app_.step("The arm", look, again=lambda: None if cable else 0.1))
        self.app.post("choose", {"name": "one"})
        self.until(lambda: len(looks) > 3)
        cable.append(1)
        self.until(lambda: self.app.state()["steps"][0]["words"] == "It does not answer.")
        before = len(looks)
        time.sleep(0.6)
        self.assertEqual(len(looks), before)

    def test_a_robot_that_does_not_open_leaves_the_question_with_the_reason(self):
        def make(app_, folder):
            raise SystemExit("cell.json is wrong.")
        self.run_app(make)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.state()["trouble"])
        self.assertEqual((self.app.state()["trouble"], self.app.state()["chosen"]), ("cell.json is wrong.", None))
        self.app.post("choose", {"name": "one"})  # and the arm's lock is free again

    def test_two_programs_never_hold_the_same_arm(self):
        folder = app.data() / "robots/one"
        folder.mkdir(parents=True)
        other = hold(folder / ".robot.lock", 0)  # `python -m station.robot FOLDER` takes the same one
        self.addCleanup(let_go, other)
        self.run_app()
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.state()["trouble"])
        self.assertIn("has this robot open", self.app.state()["trouble"])
        self.assertEqual([one["name"] for one in self.app.state()["choices"]], ["one"])  # the words say "press Open"
        self.assertEqual(self.robot.heard, 0)

    def test_a_computer_that_was_just_connected_opens_its_robot_and_from_now_on_by_itself(self):
        self.run_app()
        time.sleep(0.4)
        self.assertEqual(self.app.state()["on"], "home")
        folder = app.data() / "robots/fullshift"
        folder.mkdir(parents=True)
        write_json(folder / ".fullshift.json", {"key": "a.b"})
        self.until(lambda: self.app.state()["on"] == "robot")
        self.assertEqual((self.saved()["open"], autostart.on()), ("fullshift", True))
        autostart.turn(False)  # a no in the computer's own settings stays a no
        self.app.leave()
        self.main.join(5)
        self.robot = Robot()
        self.run_app()
        self.until(lambda: self.app.state()["on"] == "robot")
        self.assertFalse(autostart.on())

    def test_a_robot_that_is_plugged_in_opens_by_itself_and_stays_closed_when_somebody_closes_it(self):
        cable = []
        kind = app.Kind("one", "One arm", "", lambda app_, folder: self.robot, there=lambda: cable)
        self.run_app()
        self.app.kinds["one"] = kind
        time.sleep(1.5)
        self.assertIsNone(self.app.robot)
        cable.append(1)
        self.until(lambda: self.app.robot)
        self.app.post("other", {})
        self.until(lambda: not self.app.robot)
        time.sleep(1.5)
        self.assertIsNone(self.app.robot)
        cable.clear()
        time.sleep(1.5)
        cable.append(1)
        self.until(lambda: self.app.robot)

    def test_two_robots_that_are_plugged_in_are_a_question(self):
        self.run_app()
        for name in ("one", "two"):
            self.app.kinds[name] = app.Kind(name, name, "", lambda app_, folder: self.robot, there=lambda: True)
        time.sleep(1.5)
        self.assertIsNone(self.app.wanted)

    def test_a_computer_that_is_cut_off_does_not_go_on_waiting_for_a_person(self):
        folder = app.data() / "robots/fullshift"
        folder.mkdir(parents=True)
        write_json(folder / ".fullshift.json", {"key": "a.b"})
        with mock.patch.object(app, "AGAIN", 0.2), mock.patch.object(app.brains, "ask_office", lambda there, *_: write_json(there / ".fullshift.json", {}) if self.app.ask else None):
            self.run_app(lambda app_, _: app_.person(yes="Connect the arms") and self.robot)
            self.until(lambda: self.app.joined)
            self.until(lambda: not self.app.wanted and not self.app.joined)
        self.assertIsNone(self.app.robot)

    def test_a_robot_that_was_cut_off_is_closed_with_its_records_as_soon_as_its_arm_is_home(self):
        folder = app.data() / "robots/fullshift"
        folder.mkdir(parents=True)
        write_json(folder / ".fullshift.json", {"key": "a.b"})
        self.run_app()
        self.until(lambda: self.app.robot)
        self.robot.fine = False
        ended = threading.Event()
        watch = mock.Mock(done=ended, server=mock.Mock(shutdown=ended.set))
        with mock.patch.object(app.api, "running", watch):
            write_json(folder / ".fullshift.json", {})
            self.until(ended.is_set)
            time.sleep(0.5)
            self.assertTrue(self.app.robot)  # its arm is still out there
            self.robot.fine = True
            self.until(lambda: not self.app.robot and not self.app.wanted)
        let_go(hold(folder / ".robot.lock", 0))

    def test_a_sites_robot_waits_for_fullshift_by_itself_and_then_for_a_person(self):
        folder, answers = self.home / "robot", []
        folder.mkdir()
        write_json(folder / ".fullshift.json", {"key": "a.b"})

        def office(there, phase, tries):
            if answers:
                write_json(there / ".setup.json", {"setup": "two-yams"})
            return bool(answers)
        with mock.patch.object(app.brains, "ask_office", office), mock.patch.object(app, "AGAIN", 0.1), mock.patch.object(app.robot, "real", lambda there: self.robot):
            self.run_app(lambda app_, _: app._fullshift(app_, folder))
            self.app.post("choose", {"name": "fullshift"})
            said = lambda: " ".join(one["words"] for one in self.app.state()["steps"])
            self.until(lambda: "on the internet" in said())
            answers.append(1)
            self.until(lambda: self.app.ask and "connect the arms" in self.app.ask["yes"])  # it never connects arms whose hands move by itself
            self.assertIsNone(self.app.robot)
            self.app.post("answer", {"id": self.app.ask["id"]})
            self.until(lambda: self.app.robot)
            self.app.post("other", {})
            self.until(lambda: not self.app.robot and not self.app.wanted)
            write_json(folder / ".fullshift.json", {})  # cut off in the Office
            self.app.post("choose", {"name": "fullshift"})
            self.until(lambda: not self.app.wanted)  # and its first page shows a new picture
            self.assertIsNone(self.app.state()["trouble"])


class Ends(Case):
    def test_an_arm_that_stands_out_there_is_never_let_go(self):
        self.run_app()
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.robot)
        self.robot.fine = False
        for path in ("quit", "other"):
            with self.assertRaises(Trouble):
                self.app.post(path, {})
        time.sleep(0.5)
        self.assertFalse(self.robot.stopped.is_set())  # a refused press changes nothing
        for _ in range(3):  # the computer shuts down, and is impatient
            self.app.leave()
        self.until(self.robot.stopped.is_set)  # the try ends, and the arms go home
        time.sleep(0.5)
        self.assertTrue(self.main.is_alive())
        self.robot.fine = True
        self.main.join(5)
        self.assertFalse(self.main.is_alive())
        self.assertEqual(self.robot.ended, 1)

    def test_it_ends_when_nobody_looks_but_not_with_an_arm_out_there_and_not_on_a_robot_computer(self):
        self.run_app()
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.robot)
        self.robot.fine = False
        with mock.patch.object(app, "QUIET", 0.3):
            time.sleep(1)
            self.assertTrue(self.main.is_alive())
            autostart.turn(True)
            self.robot.fine = True
            time.sleep(1)
            self.assertTrue(self.main.is_alive())
            self.robot.phase = "held"  # an arm on a desk that holds itself out there
            autostart.turn(False)
            time.sleep(1)
            self.assertTrue(self.main.is_alive())
            self.robot.phase = "ready"
            self.main.join(5)
        self.assertFalse(self.main.is_alive())

    def test_it_ends_while_it_waits_for_a_person(self):
        self.run_app(lambda app_, folder: app_.person(yes="Go") and self.robot)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.ask)
        self.app.post("quit", {})
        self.main.join(5)
        self.assertFalse(self.main.is_alive())
        self.assertEqual(self.saved()["open"], "one")  # it opens there again next time

    @unittest.skipUnless(sys.platform == "linux", "The tool for this is Linux's own")
    def test_the_computer_stays_awake_only_while_an_arm_is_out_there_and_only_as_long_as_the_program_lives(self):
        tools = self.home / "bin"
        tools.mkdir()
        (tools / "systemd-inhibit").write_text(f'#!/bin/sh\nwhile [ "${{1#--}}" != "$1" ]; do shift; done\necho held >> {self.home}/held\nexec "$@"\n')
        (tools / "systemd-inhibit").chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}"):
            self.run_app()
            self.app.post("choose", {"name": "one"})
            self.until(lambda: self.app.robot)
            self.assertIsNone(self.app.awake)
            self.robot.fine = False
            self.until((self.home / "held").exists)
            holder = self.app.awake
            self.assertIn(f"--pid={os.getpid()}", holder.args)
            self.robot.fine = True
            self.until(lambda: self.app.awake is None)
            self.assertIsNotNone(holder.returncode)


class Getting(Case):
    """A robot with a page of its own until it is ready."""

    def test_its_page_comes_until_it_is_ready_and_again_when_its_plug_was_pulled_out(self):
        there = threading.Event()
        own = SimpleNamespace(get={"": ("text/html", b"<head></head>Plug me in"), "state": ("application/json", b"{}")}.get, post=lambda path, body: [path, body])

        def make(app_, folder):
            app_.getting = own
            while not there.is_set():
                app_.stay(0.05)
            return self.robot
        self.run_app(make)
        page = self.app.page
        self.assertIn(b"home.js", page.get("", b"")[1])
        self.app.post("choose", {"name": "one"})
        for _ in range(2):
            self.until(lambda: self.app.state()["on"] == "setup")
            self.assertIn(b"foot.js", page.get("", b"")[1])
            self.assertIn(b"Plug me in", page.get("", b"")[1])
            self.assertEqual((page.get("state", b"")[1], page.get("mark.svg", b"")[0]), (b"{}", "image/svg+xml"))
            self.assertEqual(json.loads(page.post("key", b'{"key": 1}')[1]), ["key", {"key": 1}])
            there.set()
            self.until(lambda: self.app.state()["on"] == "robot")
            there.clear()
            self.app.again = True
        self.until(lambda: self.app.state()["on"] == "setup")
        self.app.post("other", {})
        self.until(lambda: self.app.state()["on"] == "home")
        self.assertEqual(self.robot.ended, 2)


class InWindow(Case):
    """A window of its own around the program."""

    def test_the_four_words_for_how_the_arm_is(self):
        self.run_app()
        self.assertEqual(self.app.arm(), "rests")
        for word, robot in (("rests", {}), ("moves", dict(phase="running")), ("moves", dict(phase="something new")), ("out", dict(phase="held")), ("out", dict(phase="hands")),
                            ("rests", dict(phase="held", hangs=True)),  # it lay there before the program began
                            ("moves", dict(now=True)),  # the AI still reads
                            ("lost", dict(phase="running", fault="no answer")), ("lost", dict(phase="held", fault="no answer", broken="lost")),
                            ("out", dict(phase="held", fault="no answer", broken="motor")), ("out", dict(phase="held", fault="no word taken", broken="disk")),
                            ("out", dict(phase="held", fault="no answer", fresh=True))):
            with self.subTest(robot):
                self.app.page.robot = SimpleNamespace(phase=robot.get("phase", "ready"), fresh=robot.get("fresh", False), broken=robot.get("broken"), arm=SimpleNamespace(fault=robot.get("fault")),
                                                      front=SimpleNamespace(now=robot.get("now", False), hangs=lambda: robot.get("hangs", False)), safe=lambda: True, quit=lambda: None)
                self.assertEqual(self.app.arm(), word)

    def test_a_press_is_heard_and_one_that_comes_after_the_window_is_gone_moves_nothing(self):
        self.run_app()
        self.app.page.robot = self.robot
        with mock.patch.object(app.Page, "post", lambda page, path, data: path):
            self.assertEqual((self.app.page._post("start", b"{}"), self.app.page._post("stop", b"{}"), self.robot.pressed), ("start", "stop", 1))
            self.robot.fine = False
            self.app.leave()
            for path in ("start", "first", "show", "batch"):
                with self.assertRaisesRegex(Trouble, "open me again"):
                    self.app.page._post(path, b"{}")
            self.assertEqual(self.app.page._post("back", b"{}"), "back")  # what is on hold still waits for a person

    def test_a_window_counts_as_somebody_who_looks(self):
        self.run_app()
        with mock.patch.object(app, "QUIET", -1):
            self.assertTrue(self.app._alone())
            self.app.window = SimpleNamespace(bye=lambda: None)
            self.assertFalse(self.app._alone())


class Program(Case):
    """The real program in a process of its own, with practice as far as it goes without an AI."""

    def start(self, *words):
        program = subprocess.Popen([sys.executable, str(ROOT / "app.py"), *words], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, "BROWSER": "true"})
        self.addCleanup(program.wait)
        self.addCleanup(program.kill)
        return program

    def test_there_is_one_program_and_the_icon_finds_it(self):
        first = self.start("--serve")
        self.until(app.running, 30)
        url = app.running()
        self.assertEqual(self.start("--serve").wait(30), 0)
        self.assertEqual(self.start().wait(30), 0)  # the icon
        self.assertEqual((app.running(), first.poll()), (url, None))
        with self.assertRaises(urllib.error.HTTPError):  # nobody else on this computer finds the way in
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url.rsplit("/", 2)[0] + "/app", timeout=5)
        if os.name != "nt":
            first.send_signal(signal.SIGTERM)
            self.assertEqual(first.wait(20), 0)
            self.assertIsNone(app.running())
            self.assertEqual((app.data() / ".here.json").exists(), False)

    @unittest.skipIf(os.name == "nt", "The pretend browser is a shell script")
    def test_the_browsers_command_line_opens_the_page_once_and_never_again(self):
        """Every account on this computer can read the command line of a browser."""
        told, browser = self.home / "told", self.home / "browser"
        browser.write_text(f'#!/bin/sh\necho "$@" >> {told}\n')
        browser.chmod(0o755)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with mock.patch.dict(os.environ, BROWSER=f"{browser} %s"):
            said = lambda: told.read_text().split() if told.exists() else []
            program = subprocess.Popen([sys.executable, str(ROOT / "app.py"), "--serve", "--open"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(program.wait)
            self.addCleanup(program.kill)
            self.until(said, 30)
            url = app.running()
            for words in ((), ("--serve", "--open")):  # a second click on the icon, and a second start after signing in
                before = len(said())
                subprocess.run([sys.executable, str(ROOT / "app.py"), *words], timeout=40, check=True)
                self.until(lambda: len(said()) > before)
        self.assertEqual(len(set(said())), 3)
        for way in said():
            self.assertNotIn(url.split("/")[3], way)
            with opener.open(way, timeout=5) as answer:
                self.assertEqual(answer.geturl(), url)
            with self.assertRaises(urllib.error.HTTPError) as again:
                opener.open(way, timeout=5)
            self.assertEqual(again.exception.code, 403)
            self.assertNotIn(url.split("/")[3], again.exception.read().decode())

    def test_a_window_takes_the_place_of_a_program_without_one_and_ends_it_when_it_closes(self):
        first = self.start("--serve")
        self.until(app.running, 30)
        url = app.running()
        window = subprocess.Popen([sys.executable, str(ROOT / "app.py"), "--app"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (window.kill(), window.wait(), window.stdin.close(), window.stdout.close()))
        self.assertRegex(window.stdout.readline(), r"^The page: http://127\.0\.0\.1:\d+/[\w-]{20,}/\n$")
        self.assertEqual((first.wait(20), window.stdout.readline()), (0, "Arm: rests\n"))
        self.assertNotEqual(app.running(), url)
        window.stdin.close()
        self.assertEqual(window.wait(20), 0)
        self.assertIsNone(app.running())

    def test_a_window_waits_while_the_program_without_one_has_an_arm_out_there(self):
        only, shown = hold(app.data() / ".app.lock", 0), []
        self.addCleanup(let_go, only)
        no = urllib.error.HTTPError("", 400, "", {}, None)
        window = SimpleNamespace(gone=threading.Event())
        with mock.patch.object(app, "running", lambda: "http://127.0.0.1:1/x/"), mock.patch.object(app.brains.HERE, "open", side_effect=no) as asked, \
                mock.patch.object(app, "show", lambda there: shown.append(there) or True):
            waits = threading.Thread(target=lambda: found.append(app.alone(False, window)), daemon=True)
            found = []
            waits.start()
            self.until(lambda: asked.call_count == 2)
            self.assertEqual((shown, found), (["http://127.0.0.1:1/x/"], []))  # its page has the Stop, and comes once
            window.gone.set()
            waits.join(5)
        self.assertEqual(found, [None])

    def test_a_way_in_that_nobody_used_ends_by_itself(self):
        page = app.robot.Page(None)
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.server_close)
        self.addCleanup(page.server.shutdown)
        way, now = page.way_in(), time.monotonic()
        with mock.patch.object(app.robot.time, "monotonic", lambda: now + 301), self.assertRaises(urllib.error.HTTPError):
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open(way, timeout=5)

    def test_the_older_program_that_watches_runs_inside_and_is_not_closed_while_somebody_watches(self):
        program = self.start("--serve")
        self.until(app.running, 30)
        opener, url = urllib.request.build_opener(urllib.request.ProxyHandler({})), app.running()

        def post(path):
            with opener.open(urllib.request.Request(url + path, b"{}"), timeout=30) as answer:
                return json.loads(answer.read())
        there = post("app/watch")["open"]
        with opener.open(there, timeout=10) as answer:
            page = answer.read().decode()
        self.assertIn("Fullshift Station", page)
        self.assertEqual(post("app/watch")["open"].split("/open")[0], there.split("/open")[0])  # one, not two
        word, base = page.split("content=", 1)[1].split()[0], there.split("/open")[0]
        with opener.open(urllib.request.Request(base + "/api/state?tab=me", headers={"X-Station": word}), timeout=30) as answer:
            self.assertEqual(answer.status, 200)  # a page of it is open now
        with self.assertRaises(urllib.error.HTTPError) as problem:
            post("app/quit")
        self.assertIn("another window", problem.exception.read().decode())
        opener.open(urllib.request.Request(base + "/api/page.bye", b'{"tab": "me"}', {"X-Station": word}), timeout=10).close()
        post("app/quit")
        self.assertEqual(program.wait(20), 0)

    def test_the_icon_starts_it(self):
        self.assertEqual(self.start().wait(40), 0)
        url = app.running()
        self.assertTrue(url)
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(url + "app/quit", b"{}"), timeout=5).close()
        self.until(lambda: not app.running(), 20)

        def gone():  # Windows keeps the lock of a program until it has really ended, and it takes its time after its last answer
            try:
                (app.data() / ".app.lock").unlink(missing_ok=True)
                return True
            except OSError:
                return False
        self.until(gone, 20)


class Google(ThreadingHTTPServer):
    """Knows one key."""

    def __init__(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.headers["x-goog-api-key"] == "right" else 400)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}/v1beta"


class Key(Case):
    def setUp(self):
        super().setUp()
        self.google = Google()
        threading.Thread(target=self.google.serve_forever, daemon=True).start()
        self.addCleanup(self.google.server_close)
        self.addCleanup(self.google.shutdown)
        change = mock.patch.dict(app.AI, url=self.google.url)
        change.start()
        self.addCleanup(change.stop)

    def say(self, value, field=None):
        self.until(lambda: self.app.ask and self.app.ask.get("field") == field)
        self.app.post("answer", {"id": self.app.ask["id"], "value": value})
        self.until(lambda: not self.app.ask or self.app.ask.get("field") != field)

    def test_a_robot_with_another_ai_keeps_it(self):
        folder = app.data() / "robots/one"
        app.brains.keep(folder, dict(name="Ours", kind="chat", url="http://127.0.0.1:9/v1", model="ours"))
        self.run_app(lambda app_, there: app.ai(app_, there) or self.robot)
        self.app.post("choose", {"name": "one"})
        self.until(lambda: self.app.robot)
        self.assertEqual(app.brains.current(folder).name, "Ours")

    def test_a_key_is_typed_once_and_again_only_when_google_refuses_it(self):
        def make(app_, folder):
            app.ai(app_, folder)
            return self.robot
        self.run_app(make)
        self.app.post("choose", {"name": "one"})
        self.say("wrong", "Paste the key")
        self.until(lambda: self.app.ask)
        self.assertIn("does not take this key", self.app.state()["steps"][0]["words"])
        self.assertFalse((app.data() / app.KEY).exists())
        self.say(True)
        self.say("right", "Paste the key")
        self.until(lambda: self.app.robot)
        self.assertNotIn("right", json.dumps(self.app.state()))
        kept = app.data() / "robots/one/.ai.json"
        self.assertEqual(read_json(kept)["key"], "right")
        if os.name != "nt":
            self.assertEqual([one.stat().st_mode & 0o077 for one in (kept, app.data() / app.KEY)], [0, 0])
        self.app.leave()
        self.main.join(5)
        self.google.shutdown()
        self.google.server_close()  # no internet
        self.robot = Robot()
        self.run_app(make)
        self.until(lambda: self.app.robot)


class Office(Case):
    def test_it_knows_when_nobody_answers_and_when_somebody_does_again(self):
        google = Google()  # any server on this computer that answers with words that are not Fullshift's
        threading.Thread(target=google.serve_forever, daemon=True).start()
        for port, silent in ((9, True), (google.server_port, False)):
            with mock.patch.object(app.fullshift, "ADDRESS", f"http://127.0.0.1:{port}"), self.assertRaises(app.fullshift.Away):
                app.fullshift.ask("GET", "/robot", "key", timeout=5)
            self.assertEqual(app.fullshift.silent, silent)
        google.shutdown()
        google.server_close()

    def test_the_office_is_only_linked_where_somebody_set_it_up(self):
        self.assertIsNone(app.office())
        write_json(self.home / ".config/fullshift-v2/remote-office.json", {"origin": "https://office.example", "key": "secret"})
        self.run_app()
        self.assertEqual(self.app.state()["office"], "https://office.example")
        self.assertNotIn("secret", json.dumps(self.app.state()))


class Site(Case):
    """The app that Fullshift gives to a site."""

    def setUp(self):
        super().setUp()
        change = mock.patch.object(app.fullshift, "GIVEN", "https://office.example/api/fleet")
        change.start()
        self.addCleanup(change.stop)

    def test_its_page_has_no_list_of_robots_and_only_an_arm_that_somebody_closed(self):
        with mock.patch.object(app.fullshift, "ask", side_effect=app.fullshift.Away("no")):
            self.run_app()
            self.app.kinds["two"] = app.Kind("two", "Two", "", lambda app_, folder: self.robot, there=lambda: True)
            self.until(lambda: self.app.robot)
            self.assertEqual(self.app.state()["choices"], [])
            self.app.post("other", {})
            # _close clears the robot before the app finishes releasing its lock
            # and publishing which arm was put aside.
            self.until(lambda: not self.app.robot and not self.app.other)
            self.assertEqual([one["name"] for one in self.app.state()["choices"]], ["two"])

    def test_every_page_that_says_call_says_the_number(self):
        with mock.patch.object(app.fullshift, "ask", side_effect=app.fullshift.Away("no")):
            self.run_app()
            write_json(self.app.site / ".people.json", {"fullshift": "512 555 0199"})
            self.app.page.robot = self.robot
            self.robot.state = lambda: {"why": "Please call Fullshift.", "job": {"do": "Call Fullshift when the box is full."}, "steps": [{"words": "If that does not help, call Fullshift."}]}
            _, found = self.app.page.get("state", b"")
        said = json.loads(found)
        self.assertEqual((said["why"], said["steps"][0]["words"]), ("Please call Fullshift (512 555 0199).", "If that does not help, call Fullshift (512 555 0199)."))
        self.assertEqual(said["job"]["do"], "Call Fullshift when the box is full.")  # what a person typed is not changed


class Mac(Case):
    def test_a_new_build_asks_for_the_cameras_again_and_the_same_one_does_not(self):
        program, asked = self.home / "Fullshift Station", []
        write_json(app.data() / "app.json", {"open": "one"})
        with mock.patch.object(app.sys, "executable", str(program)), mock.patch.object(app.subprocess, "run", lambda words, **_: asked.append(words)):
            for build in (1000, 1000, 2000):
                program.touch()
                os.utime(program, (build, build))
                app.ask_for_cameras_anew()
        self.assertEqual(asked, [["/usr/bin/tccutil", "reset", "Camera", "io.fullshift.station"]] * 2)
        self.assertEqual(self.saved()["open"], "one")


class Autostart(Case):
    def test_mac_and_linux_get_the_file_that_they_understand(self):
        import plistlib

        words = ["/Applications/Fullshift Station.app/Contents/MacOS/Fullshift", "--serve", "--open"]
        for platform in ("darwin", "linux"):
            self.assertFalse(autostart.on(platform))
            autostart.turn(True, platform, words)
            self.assertTrue(autostart.on(platform))
        made = plistlib.loads((self.home / "Library/LaunchAgents/io.fullshift.station.plist").read_bytes())
        self.assertEqual((made["ProgramArguments"], made["RunAtLoad"]), (words, True))
        text = (self.home / "config/autostart/io.fullshift.station.desktop").read_text()
        self.assertIn('Exec="/Applications/Fullshift Station.app/Contents/MacOS/Fullshift" "--serve" "--open"\n', text)
        for platform in ("darwin", "linux"):
            autostart.turn(False, platform, words)
            self.assertFalse(autostart.on(platform))

    def test_inside_a_window_it_is_the_window_that_opens(self):
        with mock.patch.dict(os.environ, FULLSHIFT_WINDOW="/Applications/Fullshift Station.app/Contents/MacOS/Station"):
            autostart.turn(True, "darwin")
        import plistlib

        made = plistlib.loads((self.home / "Library/LaunchAgents/io.fullshift.station.plist").read_bytes())
        self.assertEqual(made["ProgramArguments"], ["/Applications/Fullshift Station.app/Contents/MacOS/Station"])

    def test_a_linux_app_stands_in_the_menu_where_it_lies_now(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.home / "share")}):
            for place in ("/home/a/Fullshift Station/Fullshift Station", "/opt/Fullshift Station/Fullshift Station"):
                with mock.patch.object(autostart, "command", lambda: [place, "--serve", "--open"]):
                    autostart.menu()
                self.assertIn(f'Exec="{place}"\n', (self.home / "share/applications/io.fullshift.station.desktop").read_text())

    @unittest.skipIf(os.name == "nt", "Only a Linux app moves, and its lock is one of Linux")
    def test_a_linux_download_moves_to_a_place_where_nobody_tidies_up(self):
        def unpacked(version, at):
            folder = self.home / "Downloads" / version / "Fullshift Station"
            (folder / "_internal").mkdir(parents=True)
            (folder / "_internal/lib").write_text(version)
            (folder / "Fullshift Station").write_text("#!/bin/sh")
            (folder / "Fullshift Station").chmod(0o755)
            os.utime(folder / "Fullshift Station", (at, at))
            return str(folder / "Fullshift Station")
        first, second = unpacked("1", 1000), unpacked("2", 2000)
        place = app.data() / "program"
        lib = lambda: (place / "_internal/lib").read_text()
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(sys, "platform", "linux"), mock.patch.object(app.subprocess, "Popen") as started, \
                mock.patch.object(app, "launch") as shown, mock.patch.object(autostart, "menu"):
            with mock.patch.object(sys, "executable", first):
                app.main([])
            self.assertEqual(started.call_args.args[0], [str(place / "Fullshift Station")])
            self.assertTrue(os.access(place / "Fullshift Station", os.X_OK))
            shown.assert_not_called()
            with mock.patch.object(sys, "executable", str(place / "Fullshift Station")):  # what the first one started
                app.main([])
            shown.assert_called_once()
            self.assertEqual(started.call_count, 1)
            with mock.patch.object(sys, "executable", second):
                with mock.patch.object(autostart.shutil, "copytree", side_effect=OSError("the disk is full")):
                    app.main([])  # it runs from where it is
                self.assertEqual((shown.call_count, lib()), (2, "1"))
                with mock.patch.object(app, "running", lambda: "http://127.0.0.1:1/x/"):
                    app.main([])  # nothing is taken away under a program that runs
                self.assertEqual((shown.call_count, lib()), (3, "1"))
                app.main([])
                self.assertEqual((started.call_count, lib()), (2, "2"))
        self.assertEqual(sorted(one.name for one in app.data().iterdir() if one.name.startswith("program")), ["program"])

    @unittest.skipUnless(sys.platform == "linux", "The other systems have a window of their own for it")
    def test_a_linux_app_says_on_the_screen_why_it_did_not_open(self):
        import desktop

        tools = self.home / "bin"
        tools.mkdir()
        (tools / "zenity").write_text(f'#!/bin/sh\necho "$@" > {self.home}/said\n')
        (tools / "zenity").chmod(0o755)
        with mock.patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}"), mock.patch.object(sys, "frozen", True, create=True):
            desktop.tell("This computer's disk is full.", app.note)
        self.assertIn("--text=This computer's disk is full.", (self.home / "said").read_text())
        self.assertIn("This computer's disk is full.", (app.data() / "app.log").read_text())

    def test_a_mac_download_that_was_not_put_away_yet_is_refused(self):
        with self.assertRaisesRegex(Trouble, "Applications"):
            autostart.turn(True, "darwin", ["/private/var/folders/x/AppTranslocation/1/d/Fullshift Station.app/Contents/MacOS/Fullshift"])


if __name__ == "__main__":
    unittest.main()
