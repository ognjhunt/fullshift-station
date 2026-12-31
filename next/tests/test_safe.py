"""Another program on this computer, a folder from somewhere else, a damaged file, a full disk. Each test is something that once worked against Station."""
import errno
import json
import os
import signal
import subprocess
import sys
import threading
import time
import unittest
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from station import api, files, fullshift, place, server
from station.files import Trouble, now, read_json, write_json
from tests.bench import JPEG, ROOT, Bench

SECRET = b"-----BEGIN PRIVATE KEY----- made up for this test"
usage = namedtuple("usage", "total used free")


def no_room(*_):
    raise OSError(errno.ENOSPC, "No space left on device")


class Served(Bench):
    def serve(self, home="mine", port=0):
        box, up = {}, threading.Event()
        thread = threading.Thread(target=server.serve, daemon=True, kwargs=dict(home=self.station.home if home == "mine" else home, port=port, ready=lambda app, base: (box.update(app=app, base=base), up.set())))
        thread.start()
        self.assertTrue(up.wait(10), "Station did not start")
        self.addCleanup(thread.join, 5)
        self.addCleanup(box["app"].server.shutdown)
        return box["app"], box["base"]

    def ask(self, url, data=None, **headers):
        """(status, body) of one request, the way another program on this computer would send it."""
        try:
            with urlopen(Request(url, data, {name.replace("_", "-"): value for name, value in headers.items()}), timeout=10) as answer:
                return answer.status, answer.read()
        except HTTPError as error:
            with error:
                return error.code, error.read()


class OtherPrograms(Served):
    def test_whoever_has_the_old_port_now_hears_nothing(self):
        heard = []

        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                heard.append(self.path + str(self.headers))
                body = json.dumps({"it": "0" * 64, "station": "1", "watched": True}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *words):
                pass
        other = HTTPServer(("127.0.0.1", 0), Other)
        self.addCleanup(other.server_close)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.shutdown)
        write_json(place.app_home() / "app.json", {"port": other.server_address[1], "pid": 1, "since": now()}, private=True)
        self.assertIsNone(server.running(), "it did not show that it is Station")
        self.assertEqual(len(heard), 1)
        key = server._key()
        self.assertNotIn(key, heard[0])
        self.assertNotIn(server.word(key, "page", other.server_address[1]), heard[0])

    def test_a_second_start_finds_the_first(self):
        app, base = self.serve()
        self.assertEqual(server.running(), base)

    def test_the_start_asks_the_network_for_nothing(self):
        """The library wants to know the name of this computer. On some Macs nobody answers that for half a minute."""
        with mock.patch("socket.getfqdn", side_effect=AssertionError("it asked for a name")):
            self.assertTrue(self.serve())

    def test_starts_at_the_same_moment_are_one_station(self):
        """Somebody presses the icon again and again. Two programs on one folder would count the same job twice."""
        programs = [subprocess.Popen([sys.executable, str(ROOT / "desktop.py"), "--serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(3)]
        for one in programs:
            self.addCleanup(one.wait, 10)
            self.addCleanup(one.kill)
        until = time.monotonic() + 20
        while (server.running() is None or [one.poll() for one in programs].count(None) > 1) and time.monotonic() < until:
            time.sleep(0.1)
        self.assertEqual([one.pid for one in programs if one.poll() is None], [read_json(place.app_home() / "app.json")["pid"]])

    def test_the_way_in_is_good_once_for_five_minutes_and_for_one_port(self):
        app, base = self.serve()
        port, way = int(base.rsplit(":", 1)[1]), server.address(base)
        self.assertNotIn(app.key, way)
        self.assertEqual([self.ask(way)[0], self.ask(way)[0]], [200, 401])
        self.assertEqual(self.ask(server.address("http://127.0.0.1:9").replace(":9/", f":{port}/"))[0], 401)
        with mock.patch.object(server.time, "time", return_value=time.time() - 400):
            old = server.address(base)
        for wrong in (old, f"{base}/open?k={app.key}", f"{base}/open?k=", f"{base}/open", f"{base}/open?k=1.2", f"{base}/open?k=%F0%9F%A4%96.x"):
            self.assertEqual(self.ask(wrong)[0], 401, wrong)

    def test_only_the_window_that_station_opened_may_ask(self):
        self.ready()
        run = self.run_once("work")
        app, base = self.serve()
        port, photo = int(base.rsplit(":", 1)[1]), f"runs/{run}/after-side.jpg"
        page, look = server.word(app.key, "page", app.run, port), server.word(app.key, "files", app.run, port)
        self.assertEqual((self.ask(f"{base}/api/state", X_Station=page)[0], self.ask(f"{base}/files/{look}/{photo}")[0]), (200, 200))
        for wrong in ({}, {"X_Station": "1"}, {"X_Station": app.key}, {"X_Station": look}, {"Cookie": f"station_{port}={app.key}"}, {"X_Station": server.word(app.key, "page", app.run, port + 1)}, {"X_Station": server.word(app.key, "page", port)}):
            self.assertEqual(self.ask(f"{base}/api/state", **wrong)[0], 401, wrong)
            self.assertEqual(self.ask(f"{base}/api/station.name", b'{"name": "Taken over"}', **wrong)[0], 401, wrong)
        for wrong in (f"{base}/files/{photo}", f"{base}/files/{page}/{photo}", f"{base}/files/{look}x/{photo}"):
            self.assertEqual(self.ask(wrong)[0], 401, wrong)
        self.assertEqual(self.ask(f"{base}/files/{look}/../../station.json")[0], 404)
        self.assertEqual(self.ask(f"{base}/api/state", X_Station=page, Host="example.com")[0], 403)
        self.assertEqual(self.station.facts["name"], "Bench")

    def test_withheld_frame_is_not_served_with_an_otherwise_valid_picture_address(self):
        from station import runs
        self.ready()
        name = self.run_once("work")
        one = runs.edit(self.station, name, lambda r: r.update(withheld=[r["photos"].pop()]))
        app, base = self.serve()
        token = server.word(app.key, "files", app.run, int(base.rsplit(":", 1)[1]))
        root = f"{base}/files/{token}/runs/{name}/"
        self.assertEqual(self.ask(root+one["withheld"][0]["file"])[0], 404)
        self.assertEqual(self.ask(root+one["photos"][0]["file"])[0], 200)

    def test_windows_can_serve_a_picture_after_a_brief_file_lock(self):
        self.ready()
        name = self.run_once("work")
        self.send()
        app, base = self.serve()
        token = server.word(app.key, "files", app.run, int(base.rsplit(":", 1)[1]))
        url = f"{base}/files/{token}/runs/{name}/after-side.jpg"
        folder = self.station.home / "runs" / name
        expected = self.ask(url)
        self.assertEqual(expected[0], 200)

        for target in ("run.json", "after-side.jpg"):
            calls = []

            def wrap(original):
                def read(path, *args, **kwargs):
                    if not isinstance(path, int) and Path(path) == folder / target:
                        calls.append(target)
                        if len(calls) == 1:
                            error = PermissionError(errno.EACCES, "Being replaced")
                            error.winerror = 32
                            raise error
                    return original(path, *args, **kwargs)
                return read

            with mock.patch.object(server, "sys", platform="win32"), \
                    mock.patch("builtins.open", wrap(open)), mock.patch.object(Path, "read_bytes", wrap(Path.read_bytes)):
                self.assertEqual(self.ask(url), expected, target)
            self.assertEqual(calls, [target, target])

    def test_a_picture_retry_checks_holds_again_and_stops_on_a_persistent_lock(self):
        from station import runs
        self.ready()
        name = self.run_once("work")
        self.send()
        app, base = self.serve()
        token = server.word(app.key, "files", app.run, int(base.rsplit(":", 1)[1]))
        url = f"{base}/files/{token}/runs/{name}/after-side.jpg"
        folder = self.station.home / "runs" / name
        read = Path.read_bytes

        def busy(path):
            if path != folder / "after-side.jpg":
                return read(path)

            def hold(run):
                shot = next(p for p in run["photos"] if p["file"] == path.name)
                run["photos"].remove(shot)
                run["withheld"] = [shot]

            runs.edit(self.station, name, hold)
            raise PermissionError(errno.EACCES, "In use")

        with mock.patch.object(server, "sys", platform="win32"):
            original, reads = open, []

            def locked(path, *args, **kwargs):
                if not isinstance(path, int) and Path(path) == folder / "run.json":
                    reads.append(path)
                    failure = PermissionError(errno.EACCES, "Still in use")
                    failure.winerror = code
                    raise failure
                return original(path, *args, **kwargs)

            for code, attempts in ((None, 2), (33, 2), (5, 1)):
                reads.clear()
                with mock.patch("builtins.open", locked):
                    self.assertEqual(self.ask(url)[0], 404)
                    self.assertEqual(len(reads), attempts)
            self.assertEqual(self.ask(url)[0], 200)
            with mock.patch.object(Path, "read_bytes", busy):
                self.assertEqual(self.ask(url)[0], 404)
            self.assertEqual(self.ask(url)[0], 404)

    def test_the_words_the_browser_gets_are_not_the_key(self):
        app, base = self.serve()
        said = self.ask(server.address(base))[1].decode()
        self.assertNotIn(app.key, said)
        self.assertIn(server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1])), said)


    def test_words_that_another_program_heard_open_nothing_the_next_time(self):
        """Station ends, its window stays open and keeps asking, and another program has the port now."""
        app, base = self.serve()
        port = int(base.rsplit(":", 1)[1])
        heard = server.word(app.key, "page", app.run, port)
        self.assertEqual(self.ask(f"{base}/api/state", X_Station=heard)[0], 200)
        app.server.shutdown()
        time.sleep(0.4)
        again, same = self.serve(port=port)
        self.assertEqual(same, base)
        self.assertEqual((self.ask(f"{base}/api/state", X_Station=heard)[0], self.ask(f"{base}/api/setup.again", b"{}", X_Station=heard)[0]), (401, 401))


@unittest.skipIf(sys.platform == "win32", "The stand-in for a browser is a shell script")
class Opening(Served):
    def test_opening_it_twice_is_one_station_and_two_ways_in(self):
        browser, opened = self.temp / "browser", self.temp / "opened"
        browser.write_text(f'#!/bin/sh\necho "$1" >> "{opened}"\n')
        browser.chmod(0o755)
        env = {**os.environ, "BROWSER": f"{browser} %s"}
        for _ in range(2):
            done = subprocess.run([sys.executable, str(ROOT / "desktop.py")], env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        self.addCleanup(os.kill, read_json(place.app_home() / "app.json")["pid"], signal.SIGTERM)
        ways = opened.read_text().split()
        self.assertEqual((len(set(ways)), len({way.split("/open")[0] for way in ways})), (2, 1))
        self.assertEqual([self.ask(way)[0] for way in ways], [200, 200])


class SomebodyElsesFolder(Served):
    def test_only_stations_of_this_computer_open(self):
        app, base = self.serve()
        home = self.temp / "from a stranger" / "Cell 7"
        write_json(home / "station.json", {"format": "fullshift-station-1", "id": "s-00000000", "name": "Cell 7", "made": now(), "job": None,
                                           "parts": {"camera:above": {"rev": 1, "mount": "fixed", "label": "FaceTime HD Camera", "source": {"kind": "browser", "device": "x"}}}})
        for path in (str(home), "", None, "/", str(self.temp)):
            with self.assertRaises(Trouble):
                api.call("station.open", None, {"path": path})
        self.assertEqual(app.station.home, self.station.home)
        other = place.make("Another one")
        api.call("station.open", None, {"path": str(self.station.home)})
        api.call("station.open", None, {"path": str(other.resolve())})
        self.assertEqual(app.station.home, other.resolve())

    def test_a_name_in_a_run_does_not_lead_out_of_the_folder(self):
        for name, data in (("id_ed25519", SECRET), ("holiday.jpg", JPEG + b" holiday")):
            (self.temp / name).write_bytes(data)
        self.ready()
        run = self.run_once("work")
        path = self.station.home / "runs" / run
        value = read_json(path / "run.json")
        for name in ("id_ed25519", "holiday.jpg"):
            value["photos"].append({"when": "after", "camera": "side", "file": os.path.relpath(self.temp / name, path), "at": now(), "sha256": "0" * 64})
        if sys.platform != "win32":
            (path / "linked.jpg").symlink_to(self.temp / "holiday.jpg")
            value["photos"].append({"when": "after", "camera": "side", "file": "linked.jpg", "at": now(), "sha256": "0" * 64})
        write_json(path / "run.json", value)
        self.send()
        self.assertEqual(len(self.fullshift.jobs[1]["photos"]), 4)
        self.assertEqual(self.look("fullshift")["unsent"], 0, "the job itself still goes")

    @unittest.skipIf(sys.platform == "win32", "Windows keeps a person's folders to that person by itself")
    def test_other_accounts_do_not_see_the_pictures(self):
        for folder in (place.stations_home(), self.station.home, place.app_home()):
            self.assertEqual(folder.stat().st_mode & 0o077, 0, folder)


    def test_no_name_leads_out_of_the_folder(self):
        self.ready()
        outside = self.temp / "outside.json"
        outside.write_text('{"title": "not of this station"}')
        with self.station.edit() as facts:
            facts["parts"]["camera:x/../../../../out"] = {**facts["parts"]["camera:side"]}
        run = self.do("run.start", kind="practice")["run"]
        with self.assertRaises(Trouble):
            self.do("run.photo", run=run, when="after", camera="x/../../../../out", data=JPEG)
        self.assertEqual(list(self.temp.glob("out*.jpg")), [])
        with self.station.edit() as facts:
            facts["job"]["id"] = "../../../outside"
        with self.assertRaises(Trouble):
            self.station.job()


class NotThere(Served):
    """The station that was used last cannot be opened. The page says why, and the others are one press away."""

    def state(self, app, base):
        status, said = self.ask(f"{base}/api/state", X_Station=server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1])))
        self.assertEqual(status, 200)
        return json.loads(said)

    def test_a_damaged_one(self):
        other = place.make("Cell 2")
        for name in ("station.json", "station.json.before"):
            (other / name).write_text("{")
        said = self.state(*self.serve(None))
        self.assertEqual((said["station"], {one["name"] for one in said["app"]["stations"]}), (None, {"Cell-2", "Bench"}))
        self.assertEqual((said["trouble"]["name"], said["trouble"]["path"]), ("Cell-2", str(other.resolve())))
        self.assertIn("damaged", said["trouble"]["why"])

    def test_one_on_a_disk_that_is_not_plugged_in(self):
        home, away = self.station.home, self.temp / "away"
        home.rename(away)
        app, base = self.serve(None)
        self.assertIn("Plug in the disk", self.state(app, base)["trouble"]["why"])
        away.rename(home)
        self.do_open(app, base, home)
        self.assertEqual((self.state(app, base)["station"]["name"], self.state(app, base).get("trouble")), ("Bench", None))

    def do_open(self, app, base, home):
        port = int(base.rsplit(":", 1)[1])
        self.assertEqual(self.ask(f"{base}/api/station.open", json.dumps({"path": str(home)}).encode(), X_Station=server.word(app.key, "page", app.run, port))[0], 200)

    def test_one_that_goes_away_and_comes_back(self):
        app, base = self.serve()
        home, away = self.station.home, self.temp / "away"
        mark = app.mark()
        home.rename(away)
        self.assertNotEqual(app.mark(), mark)
        self.assertIn("Plug in the disk", self.state(app, base)["trouble"]["why"])
        away.rename(home)
        self.assertEqual(self.state(app, base)["station"]["name"], "Bench")

    def test_one_whose_facts_make_no_sense(self):
        facts = read_json(self.station.home / "station.json")
        write_json(self.station.home / "station.json", {**facts, "parts": {"camera:side": 5}})
        self.assertIn("damaged", self.state(*self.serve(None))["trouble"]["why"])


class Damaged(Served):
    def test_one_bad_folder_leaves_the_others_alone(self):
        app, base = self.serve()
        good = app.state()["station"]
        bad = {"a list": "[1]", "nested": "[" * 200_000, "no number": '{"format": "fullshift-station-1", "parts": {}, "name": NaN}',
               "long": '{"format": "fullshift-station-1", "parts": {}, "name": ' + "9" * 400_000 + "}", "no parts": '{"format": "fullshift-station-1", "parts": null}', "nothing in it": '{"format": "fullshift-station-1"}'}
        for what, text in bad.items():
            home = place.make(what).resolve()
            api.call("station.open", None, {"path": str(self.station.home)})
            (home / "station.json").write_text(text, encoding="utf-8")
            with self.subTest(what):
                began = time.monotonic()
                with self.assertRaises(Trouble):
                    api.call("station.open", None, {"path": str(home)})
                self.assertLess(time.monotonic() - began, 3)
                self.assertEqual(json.loads(json.dumps(app.state(), allow_nan=False))["station"], good)
                self.assertEqual(Path(place.home()).resolve(), self.station.home, "and it is not the one that opens the next time")

    def test_station_starts_although_the_last_folder_is_damaged(self):
        (self.station.home / "station.json").write_text('{"format": "fullshift-station-1"}', encoding="utf-8")
        app, base = self.serve(None)
        self.assertEqual((app.station, app.state()["step"]), (None, "cameras"))

    def test_a_list_of_stations_that_nobody_can_read(self):
        for value in ({"open": 5, "stations": [None, "x", {"path": 7}, {}]}, {"open": None, "stations": 3}, []):
            write_json(place.app_home() / "stations.json", value, private=True)
            self.assertEqual((place.known(), place.home()), ([], None))

    def test_a_line_of_the_journal_that_nobody_can_read_is_left_out(self):
        self.station.note("The station was made.")
        with (self.station.home / "journal.jsonl").open("a", encoding="utf-8") as file:
            file.write("[" * 200_000 + "\n" + '{"what": NaN}\n')
        self.assertEqual([one["what"] for one in self.station.history()], ["The station was made."])

    def test_a_run_that_nobody_can_read_leaves_the_others_alone(self):
        self.ready()
        self.run_once("work")
        for name, value in (("20260101-000000", {"run": "20260101-000000"}), ("20260101-000001", {"run": "another"}), ("20260101-000002", [])):
            write_json(self.station.home / "runs" / name / "run.json", value)
        self.send()
        self.assertEqual((self.look("today")["finished"], len(self.look("recent")), self.look("step")), (1, 1, "watch"))

    def test_a_photo_that_changed_on_the_disk_does_not_hold_up_the_rest(self):
        self.ready()
        first = self.run_once("work")
        (self.station.home / "runs" / first / "after-side.jpg").write_bytes(JPEG + b" the disk made something else of it")
        self.run_once("work")
        self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([1, 2], 0))


    def test_a_photo_that_nobody_can_read_does_not_hold_up_the_rest(self):
        """One has a bad spot in the middle, another one's name leads to itself."""
        self.ready()
        bad, loop, _ = [self.run_once("work") for _ in range(3)]
        itself = self.station.home / "runs" / loop / "after-side.jpg"
        itself.unlink()
        if sys.platform != "win32":
            itself.symlink_to(itself.name)
        read = Path.read_bytes

        def spot(path):
            if (path.parent.name, path.name) == (bad, "after-side.jpg"):
                raise OSError(errno.EIO, "Input/output error")
            return read(path)
        with mock.patch.object(Path, "read_bytes", spot):
            self.send()
        self.assertEqual((sorted(self.fullshift.jobs), self.look("fullshift")["unsent"]), ([1, 2, 3], 0))
        self.assertEqual([len(self.fullshift.jobs[n]["photos"]) for n in (1, 2, 3)], [3, 3, 4], "what can be read goes all the same")


    def test_an_odd_run_leaves_the_others_alone(self):
        self.ready()
        good = self.run_once("work")
        self.send()
        app, base = self.serve()
        page, port = {"X_Station": server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1]))}, 0
        value, path = read_json(self.station.home / "runs" / good / "run.json"), self.station.home / "runs" / "20260101-000000" / "run.json"
        path.parent.mkdir()
        for what, more in {"no time": {"started": None}, "a word for a time": {"started": "yesterday"}, "before all time": {"started": "0001-01-01T00:00:00+00:00"}, "no end": {"ended": None},
                           "no job": {"job": None}, "no cameras": {"views": None}, "half a photo": {"photos": [{"when": "after"}]}, "no setup": {"setup": 7}, "an odd number": {"sent": {"to": "x"}},
                           "half a sign": {"because": "\ud83d"}, "no number": {"because": float("inf")}, "another kind": {"kind": "party"}}.items():
            with self.subTest(what):
                path.write_text(json.dumps({**value, "run": path.parent.name, **more}))
                app.touch()
                status, said = self.ask(f"{base}/api/state", **page)
                state = json.loads(said, parse_constant=lambda name: self.fail(f"a browser cannot read {name}"))
                self.assertEqual((status, state["today"]["finished"], [one["run"] for one in state["recent"]]), (200, 1, [good]))
        self.do("run.start", kind="work", tab="one")

    def test_a_word_that_only_a_newer_fullshift_knows(self):
        self.ready()
        self.fullshift.answer = "skipped"
        self.run_once("work")
        self.send()
        self.assertEqual((self.look("today")["can't tell"], self.look("recent")[0]["answer"]), (1, "can't tell"))

    def test_a_job_that_goes_wrong_does_not_hold_up_the_rest(self):
        self.ready()
        first, _ = self.run_once("work"), self.run_once("work")
        real = fullshift._photos

        def photos(station, one, when=None):
            if one["run"] == first:
                raise KeyError("something nobody thought of")
            return real(station, one, when)
        with mock.patch.object(fullshift, "_photos", photos):
            self.send()
            self.assertEqual((len(self.fullshift.jobs), self.look("fullshift")["unsent"], self.look("fullshift")["away"]), (1, 1, None))
        self.assertIn("something nobody thought of", (place.app_home() / "station.log").read_text())
        self.send()
        self.assertEqual((len(self.fullshift.jobs), self.look("fullshift")["unsent"]), (2, 0))


class FullDisk(Served):
    def test_station_opens_all_the_same(self):
        """The page is where it is said, and the icon finds the program although nothing could be written down."""
        server._key()
        with mock.patch.object(files.os, "fsync", no_room):
            app, base = self.serve(None)
            self.assertEqual(app.state()["station"]["name"], "Bench")
            with mock.patch.object(server, "PORT", int(base.rsplit(":", 1)[1])):
                self.assertEqual(server.running(), base)

    def test_it_is_said_before_anything_is_lost(self):
        app, base = self.serve()
        mark = app.mark()
        self.assertFalse(app.state()["full"])
        with mock.patch.object(server.shutil, "disk_usage", lambda path: usage(10**12, 10**12, 60_000_000)):
            self.assertTrue(app.state()["full"])
            self.assertNotEqual(app.mark(), mark, "the page does not hear of it")
        self.assertEqual(app.mark(), mark)

    def test_what_could_not_be_saved_is_said(self):
        app, base = self.serve()
        page = server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1]))
        with mock.patch.object(files.os, "fsync", no_room):
            status, said = self.ask(f"{base}/api/station.name", b'{"name": "Cell 3"}', X_Station=page)
        self.assertEqual((status, json.loads(said)["error"]), (400, "This computer's disk is full. Make some room, and Station goes on by itself."))
        self.assertEqual(self.ask(f"{base}/api/station.name", b'{"name": "Cell 3"}', X_Station=page)[0], 200)


class Answers(Served):
    def test_the_page_can_tell_which_of_two_answers_is_the_newer_one(self):
        app, base = self.serve()
        first, second = app.state()["read"], app.state()["read"]
        self.assertEqual(first[0], second[0])
        self.assertLess(first[1], second[1])
        self.assertNotEqual(server.App().run, app.run, "another start of the program begins to count anew")

    def test_background_work_and_waiters_leave_immediately_on_shutdown(self):
        app = api.running
        with ThreadPoolExecutor(max_workers=3) as pool:
            workers = (pool.submit(server._housekeeping, app), pool.submit(server._again, app, 600, lambda station: None),
                       pool.submit(app.wait, app.mark(), 25))
            app.close()
            for future in workers:
                self.assertIsNone(future.result(timeout=3))
        live, _ = self.serve()
        live.server.shutdown()
        self.assertTrue(live.done.wait(3))

    def test_closed_tab_expires_after_its_watch_lease(self):
        app = api.running
        app.pages.update(old=time.monotonic()-41, active=time.monotonic()-31)
        app.forget_closed_tabs()
        self.assertIn("active", app.pages)
        self.assertNotIn("old", app.pages)

    def test_change_between_check_and_wait_is_not_missed(self):
        app = api.running
        mark = app.mark()
        def update():
            result = original()
            app.touch()
            return result
        original = app.mark
        with mock.patch.object(app, "mark", side_effect=update), mock.patch.object(app.changed, "wait", side_effect=AssertionError("missed wakeup")):
            self.assertNotEqual(app.wait(mark, 5), mark)

    def test_old_clients_get_the_full_state_and_new_clients_skip_unchanged_history(self):
        app, base = self.serve()
        page = server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1]))
        mark = app.mark()
        with mock.patch.object(app, "wait", return_value=mark):
            route = f"{base}/api/state?after={mark}"
            self.assertIn("today", json.loads(self.ask(route, X_Station=page)[1]))
            with mock.patch.object(app, "state", side_effect=AssertionError("unnecessary history")):
                self.assertEqual(json.loads(self.ask(route+"&unchanged=1", X_Station=page)[1]), {"unchanged": True, "n": mark})

    def test_photo_is_saved_before_reply_but_only_finished_work_wakes_the_page(self):
        self.ready()
        app, base = self.serve()
        app.pages["one"] = time.monotonic()
        headers = dict(X_Station=server.word(app.key, "page", app.run, int(base.rsplit(":", 1)[1])))
        name = api.call("run.start", app.station, {"kind": "work", "tab": "one"})["run"]
        mark = app.mark()
        url = f"{base}/api/run.photo?run={name}&camera=side&when=after"
        self.assertEqual(self.ask(url, JPEG, **headers, Content_Type="application/octet-stream")[0], 200)
        self.assertEqual((app.station.home / "runs" / name / "after-side.jpg").read_bytes(), JPEG)
        self.assertEqual(app.mark(), mark)
        self.assertEqual(self.ask(base+"/api/run.finish", json.dumps({"run": name}).encode(), **headers)[0], 200)
        self.assertNotEqual(app.mark(), mark)
        self.assertEqual(app.state()["recent"][0]["run"], name)

    def test_nothing_goes_on_after_the_program_has_ended(self):
        before = threading.active_count()
        with mock.patch.object(api, "BACKGROUND", [(0.05, lambda station: None)]):
            app, base = self.serve()
        app.server.shutdown()
        until = time.monotonic() + 5
        while threading.active_count() > before + 1 and time.monotonic() < until:       # one of them is the housekeeper, who looks every five seconds
            time.sleep(0.05)
        self.assertLessEqual(threading.active_count(), before + 1)


assert fullshift


if __name__ == "__main__":
    unittest.main()
