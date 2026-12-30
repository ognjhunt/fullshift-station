"""Connecting this computer without a typed code: what stays secret, and what happens when something goes wrong in the middle."""
import json
import os
import ssl
import stat
import sys
import threading
import time
from http.client import HTTPConnection
from unittest.mock import patch

from .bench import Bench, fullshift, server
from station import api, brains, join, place, robot
from station.facts import Station
from station.files import Trouble, hold, let_go, read_json, write_json

JOB, ID = "FS-123456ABCDEF", "a" * 64
OFFICE = "https://office.example.test/api/fleet"
CODE, RECEIPT = "c" * 22, "r" * 43
WAIT = dict(waiting=True, code=CODE, words="blue lamp", left=600)
YES = dict(connected=True, shifts=True, id=ID, job=JOB, where="Packing table 3, Alder Goods", title="Pack jars", criteria="Every jar is in the box.",
           retention=30, setup="two-yams")


class Office:
    """Stands in for `fullshift.ask`: gives the next answer, the last one again and again, and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, method, path, key, body=None, timeout=90):
        self.asked.append((path, key, body))
        one = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(one, Exception):
            raise one
        return one if isinstance(one, tuple) else (200, {"now": time.time(), **one})


class Joining(Bench):
    def setUp(self):
        super().setUp()
        for mock in (patch.object(fullshift, "ADDRESS", OFFICE), patch.object(fullshift, "GIVEN", OFFICE), patch.dict(os.environ)):
            mock.start()
            self.addCleanup(mock.stop)
        self.folder = self.temp / "robot"
        self.folder.mkdir()

    def office(self, *answers):
        office = Office(*answers)
        mock = patch.object(fullshift, "ask", office)
        mock.start()
        self.addCleanup(mock.stop)
        return office

    def test_a_person_starts_it_and_the_key_is_on_no_page(self):
        office, it = self.office(WAIT, WAIT, YES), join.of_robot(self.folder)
        self.assertEqual(it.look(), {"off": True})
        over = threading.Event()
        threading.Thread(target=it.listen, args=(over,), daemon=True).start()
        time.sleep(0.2)
        self.assertEqual(office.asked, [], "nobody has pressed anything")
        with patch.object(join, "EVERY", 0.05):
            it.press("start")
            for _ in range(100):
                if it.linked():
                    break
                time.sleep(0.05)
            over.set()
        keys = {key for _, key, _ in office.asked}
        self.assertEqual(len(keys), 1)
        key = keys.pop()
        self.assertRegex(key, r"^[\w-]{43}$")
        self.assertEqual(it.look(), {"where": "Packing table 3, Alder Goods"})
        it.press("right")
        self.assertIsNone(it.look())
        kept = self.folder / ".fullshift.json"
        self.assertEqual(read_json(kept), dict(key=key, id=ID, shifts=True, job=JOB, office=OFFICE))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(kept.stat().st_mode), 0o600)
        self.assertFalse(it.path.exists())
        self.assertEqual(brains.told(self.folder), "two-yams")

    def test_the_page_shows_words_and_address_only_while_they_are_good(self):
        self.office(WAIT, WAIT, dict(WAIT, code="d" * 22, words="old boat"))
        it = join.of_robot(self.folder)
        it.press("start")
        clock = [1000.0]
        with patch.object(join.time, "monotonic", lambda: clock[0]):
            it.ask()
            shown = it.look()
            self.assertEqual((shown["words"], shown["code"], shown["office"]), ("blue lamp", CODE, "https://office.example.test"))
            self.assertNotIn(read_json(it.path)["key"], json.dumps(shown))
            with patch.object(join.time, "time", lambda: 0.0):  # the date of this computer jumps back to 1970
                self.assertEqual(it.look()["words"], "blue lamp")
            clock[0] += 601  # no internet meanwhile, so nobody has said that it is over
            self.assertIsNone(it.look()["words"])
            it.ask()
            it.ask()
            self.assertEqual(it.look()["words"], "old boat")

    def test_a_lost_answer_and_a_new_start_go_on_with_the_same_key(self):
        office, it = self.office(WAIT, fullshift.Away("reset"), YES), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        it.ask()  # somebody said yes, and the answer got lost
        self.assertIn("internet", it.look()["why"])
        self.assertEqual(it.look()["words"], "blue lamp", "the phone may have its own internet")
        again = join.of_robot(self.folder)  # the program was closed and opened
        self.assertTrue(again.on, "nobody has to press again")
        again.ask()
        self.assertEqual(again.look()["where"], YES["where"])
        self.assertEqual(len({key for _, key, _ in office.asked}), 1)

    def test_a_key_that_was_cut_off_is_never_used_again(self):
        office, it = self.office((401, {"connected": False}), WAIT), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        it.ask()
        self.assertEqual(len({key for _, key, _ in office.asked}), 2)
        self.assertEqual(it.look()["words"], "blue lamp")

    def test_a_wrong_clock_is_said_and_stops_nothing(self):
        problem = ssl.SSLCertVerificationError(1, "certificate is not yet valid")
        problem.verify_code = 9
        it = join.of_robot(self.folder)
        it.press("start")
        with patch.object(fullshift.http.client.HTTPSConnection, "request", side_effect=problem):
            it.ask()
        self.assertRegex(it.look()["why"], r"^This computer thinks that it is \w+ \d\d, \d{4}\. Set its date and time\.")
        with patch.object(fullshift.http.client.HTTPSConnection, "request", side_effect=OSError("no route")):
            it.ask()
        self.assertIn("internet", it.look()["why"])
        self.office(dict(WAIT, now=time.time() + 3 * 3600))
        it.ask()
        self.assertEqual((it.look()["words"], it.look()["why"]), ("blue lamp", "This computer's clock is wrong by 3 hours. Set it, or its records get wrong times."))

    def test_somebody_else_who_answers_puts_nothing_on_the_page(self):
        for answer in ({"waiting": True, "words": "<b>blue lamp", "code": CODE}, {"words": "blue lamp", "code": "../../x"}, {"connected": True}, {"connected": True, "id": "x"}):
            it = join.of_robot(self.folder)
            it.press("start")
            self.office(answer)
            it.ask()
            self.assertIsNone(it.look()["words"], answer)
            self.assertIsNone(it.linked(), answer)

    def test_the_key_goes_to_no_other_office(self):
        office, it = self.office(WAIT, WAIT, YES), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        with patch.object(fullshift, "ADDRESS", "https://another.example.test/api/fleet"):
            it.ask()
        self.assertEqual(len({key for _, key, _ in office.asked}), 2)
        it.ask()
        self.assertTrue(it.linked())
        with patch.object(fullshift, "ADDRESS", "https://another.example.test/api/fleet"):
            self.assertIsNone(it.linked())

    def test_a_receipt_comes_from_the_browser_on_this_computer(self):
        office, it = self.office(WAIT, WAIT, YES), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        it.receive("none")
        self.assertIn("not open in this browser", it.look()["note"])
        it.receive(RECEIPT)
        self.assertIsNone(it.look()["note"])
        it.ask()
        self.assertEqual([body.get("receipt") for _, _, body in office.asked], [None, RECEIPT])
        it.receive("x" * 44 + "\n")
        self.assertEqual(it.receipt, RECEIPT)

    def test_not_our_robot_forgets_the_ai_and_the_connection(self):
        office, it = self.office(YES), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        brains.keep(self.folder, dict(name="Testbrain", kind="chat", url="https://ai.example.test/v1", model="m", key="secret"))
        office.answers = [fullshift.Away("reset")]
        with self.assertRaisesRegex(Trouble, "nothing was changed"):
            it.press("leave")
        self.assertTrue(it.linked())
        office.answers = [{"ai": None, "connected": False}]
        it.press("leave")
        self.assertEqual(office.asked[-1][:2], ("/leave", office.asked[0][1]))
        self.assertIsNone(it.linked())
        self.assertIsNone(brains.current(self.folder))

    def test_a_robot_that_was_cut_off_hears_it_at_its_next_check_in(self):
        office, it = self.office(YES), join.of_robot(self.folder)
        it.press("start")
        it.ask()
        brains.keep(self.folder, dict(name="Testbrain", kind="chat", url="https://ai.example.test/v1", model="m", key="secret"))
        office.answers = [(401, {"connected": False})]
        self.assertFalse(brains.ask_office(self.folder, "ready", []))
        self.assertTrue(it.linked() and brains.current(self.folder), "an Office that lost its records stops no robot")
        office.answers = [{"ai": None, "connected": False}]
        self.assertFalse(brains.ask_office(self.folder, "ready", []))
        self.assertIsNone(it.linked())
        self.assertIsNone(brains.current(self.folder))

    def test_the_next_robot_finds_nothing_of_the_one_before(self):
        it = join.of_app(self.folder)
        write_json(self.folder / "cell.json", {"setup": "two-yams"})  # written before it was connected for the first time
        self.office(YES)
        it.press("start")
        it.ask()
        self.assertTrue((self.folder / "cell.json").is_file())
        secret = {"job/job.md": "ALDER: pack Zelorin", "job/right-1.jpg": "photo", "tries/20261230-010101-abcd/try.json": "{}", "runs/one/before-1.jpg": "photo", ".people.json": "{}"}
        for name, text in secret.items():
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_text(text)
        brains.forget(self.folder)
        self.office(YES)
        it.ask()  # the same robot again, after a wrong press
        self.assertEqual((self.folder / "job/job.md").read_text(), "ALDER: pack Zelorin")

        brains.forget(self.folder)
        it.press("start")
        self.office(dict(YES, id="b" * 64, job="FS-BBBBBBBBBBBB", where="Birch Foods", title="Fold boxes"))
        only = hold(self.folder / ".robot.lock", 0)
        with patch.object(api, "running", None):
            it.ask()
            self.assertIn("still open", it.why)
        let_go(only)
        it.ask()  # the program that watches is still open
        self.assertIn("still open", it.why)
        self.assertIsNone(it.linked())
        api.running = None
        it.ask()
        self.assertIsNone(it.why)
        self.assertEqual(it.linked()["job"], "FS-BBBBBBBBBBBB")
        station = Station(self.folder)
        self.assertEqual((station.facts["name"], station.job()["title"], fullshift.unsent(station)), ("FS-BBBBBBBBBBBB", "Fold boxes", []))
        text = b"".join(one.read_bytes() for one in self.folder.rglob("*") if one.is_file())
        for word in (b"ALDER", b"Pack jars", b"photo", JOB.encode()):
            self.assertNotIn(word, text)
        for name in (*secret, "cell.json"):
            self.assertFalse((self.folder / name).exists(), name)
        (kept,) = (self.folder.parent / "before").iterdir()
        self.assertRegex(kept.name, r"^\d{4}-\d\d-\d\d \d{6} " + JOB + "$")
        self.assertEqual({name: (kept / name).read_text() for name in secret}, secret)
        if sys.platform != "win32":
            self.assertEqual([stat.S_IMODE(one.stat().st_mode) for one in (kept, kept.parent)], [0o700] * 2)
        self.assertNotIn(str(kept), json.dumps(place.known()))

    def test_a_power_cut_in_the_middle_of_putting_away_leaves_nothing_behind(self):
        it = join.of_app(self.folder)
        self.office(YES)
        it.press("start")
        it.ask()
        (self.folder / "job").mkdir()
        (self.folder / "zz").write_text("ALDER")
        brains.forget(self.folder)
        self.office(dict(YES, job="FS-BBBBBBBBBBBB"))
        rename = join.Path.rename

        def cut(one, there):
            if one.name == "zz":
                raise OSError("the power is gone")
            return rename(one, there)
        it.press("start")
        api.running = None
        with patch.object(join.Path, "rename", cut):
            it.ask()
        self.assertIsNone(it.linked())
        self.assertEqual(join.whose(self.folder), JOB)
        time.sleep(1)  # the folder is named by the second
        it.ask()
        self.assertTrue(it.linked())
        self.assertFalse((self.folder / "zz").exists())

    def test_the_robots_own_program_takes_no_other_robot_into_its_folder(self):
        it = join.of_robot(self.folder)
        self.office(YES)
        it.press("start")
        it.ask()
        brains.forget(self.folder)
        self.office(dict(YES, job="FS-BBBBBBBBBBBB"))
        it.press("start")
        it.ask()
        self.assertIn("new folder", it.why)
        self.assertIsNone(it.linked())

    # ------------------------------------------------------------ the program whose stations are folders

    def test_the_station_gets_the_job_that_the_office_knows(self):
        kit = dict(id="HW-123456ABCDEF", name="Station webcam", driver="vendor", views=["main"])
        app = server.App()
        app.join = it = join.of_station(app)
        self.assertEqual(app.state()["join"]["words"], None, "it asks by itself, because it came from the Office")
        self.office(WAIT, dict(YES, hardware=kit))
        it.ask()
        self.assertEqual(app.state()["join"]["words"], "blue lamp")
        before = app.mark()
        it.ask()
        self.assertNotEqual(app.mark(), before, "the page hears of it at once")
        state = app.state()
        self.assertEqual(state["join"], {"where": YES["where"]})
        self.assertEqual((state["station"]["name"], state["station"]["v2_retention"], state["job"]["title"]), (JOB, 30, "Pack jars"))
        self.assertTrue(state["fullshift"]["managed"])
        self.assertEqual(state["hardware"]["id"], kit["id"])
        self.assertNotIn(fullshift.link(app.station)["key"], json.dumps(state))
        # Connected again after it was cut off: the same folder, with everything that lies in it.
        home = app.station.home
        write_json(fullshift._file(app.station), {}, private=True)
        self.assertIn("words", app.state()["join"])
        it.ask()
        self.assertEqual(app.station.home, home)
        os.environ.pop("FULLSHIFT_MANAGED_JOB")
        join.resume(home)
        self.assertEqual(os.environ["FULLSHIFT_MANAGED_JOB"], JOB, "after a new start it is still the computer of that robot")

    def test_the_browser_goes_to_the_private_link_first_and_only_once(self):
        app = server.App()
        app.join = it = join.of_station(app)
        self.office(WAIT)
        it.ask()
        self.assertEqual(it.visit(8757), f"https://office.example.test/join/{CODE}/8757")
        self.assertIsNone(it.visit(8757))
        self.assertTrue(it.receive("none"), "the browser still needs the page of this program")
        self.assertIsNone(it.look()["note"], "nobody has asked for it yet")
        self.assertFalse(it.receive("none"))
        self.assertIn("not open in this browser", it.look()["note"])
        it.quietly = time.monotonic() - 61
        self.assertFalse(it.receive("none"), "a browser that comes a minute later is another one")

    # ------------------------------------------------------------ the robot's own program

    def test_coming_back_from_the_office_says_nothing_about_the_page(self):
        here = join.SimpleNamespace(join=join.of_robot(self.folder))
        here.join.press("start")
        page = robot.Page(here)
        threading.Thread(target=page.server.serve_forever, daemon=True).start()
        self.addCleanup(page.server.shutdown)
        line = HTTPConnection("127.0.0.1", page.server.server_port, timeout=5)
        line.request("GET", "/joined/" + RECEIPT)
        answer = line.getresponse()
        text = answer.read().decode()
        self.assertEqual(answer.status, 200)
        self.assertNotIn(page.word, text + str(answer.headers))
        here.join.quietly = time.monotonic()  # its own window is at Fullshift now, and another account on this computer is quicker
        line.request("GET", "/joined/none")
        answer = line.getresponse()
        self.assertNotIn(page.word, answer.read().decode() + str(answer.headers))
        self.assertEqual(here.join.receipt, RECEIPT)
        line.request("GET", "/state")
        self.assertEqual(line.getresponse().status, 403)
