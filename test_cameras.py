import errno
import json
import os
import random
import subprocess
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path, PureWindowsPath
from unittest import mock

import cameras
import common
import view
from cameras import Unseen
from picture import write_png
from test_picture import JPEG
from test_view import HIGH, WIDE, scene

START = datetime(2026, 12, 24, 1, 0, tzinfo=timezone.utc)
FILE = {"from": "file", "path": "cam/latest.png"}


def camera(name="overhead", mount="fixed", **more):
    return {"id": name, "view": name, "mount": mount, "picture": FILE, **more}


def png(rows):
    with tempfile.TemporaryDirectory() as folder:
        write_png(Path(folder) / "a.png", len(rows[0]), len(rows), rows)
        return (Path(folder) / "a.png").read_bytes()


def carried(room, right=0, down=0):
    """What a camera on the arm sees: a room that is somewhere else each time, and the gripper that is always in the same place."""
    draw = random.Random(room)
    shades = [[draw.randrange(20, 236) for _ in range(12)] for _ in range(9)]
    over, under = draw.randrange(7), draw.randrange(7)
    tool, top = scene(seed=77, right=right, down=down), HIGH // 2 + down
    return [[shades[(y + under) // 7][(x + over) // 7] for x in range(WIDE)] for y in range(top)] + tool[top:]


find, landmarks, chosen = view.find, view.landmarks, {}


def few_landmarks(pictures, least=None):
    """The real choice of landmarks, one from each part of the picture, made once for each set of pictures."""
    which = least, *(one.data.tobytes() for one in pictures)
    if which not in chosen:
        chosen[which] = landmarks(pictures, per_cell=1, least=least)
    return chosen[which]


class Cell(unittest.TestCase):
    def setUp(self):
        kept = tempfile.TemporaryDirectory()
        self.addCleanup(kept.cleanup)
        self.root, self.now = Path(kept.name), START
        for quicker in (mock.patch.object(view, "landmarks", few_landmarks), mock.patch.object(view, "find", partial(find, reach=5)),
                        mock.patch.object(view, "GRID", (8, 5))):
            quicker.start()                                  # these pictures are small, and nothing in them moves far
            self.addCleanup(quicker.stop)

    def save(self, *listed):
        cameras.save(self.root, listed)
        return cameras.load(self.root)

    def approve(self, name="overhead", seed=1, **more):
        return cameras.approve(self.root, name, [png(scene(seed=seed, arm=at)) for at in (0, 17, 34, 51)], self.now, "Alex", **more)

    def look(self, one, rows=None, robot=None, minutes=1, taken=None, kind="url", data=None):
        self.now += timedelta(minutes=minutes)
        shot = {"data": data or png(rows), "taken": taken and common.stamp(taken), "from": kind}
        result = cameras.look(self.root, one, self.now, robot, taker=lambda *_: shot)
        self.assertEqual([each["kind"] for each in result["signals"]], list(cameras.KINDS))   # every kind is answered, every time
        self.assertTrue(all(each["last_good"] is None or common.moment(each["last_good"]) <= self.now for each in result["signals"]))
        return result

    def on(self, result):
        return {each["kind"][7:]: each["on"] for each in result["signals"]}

    def signal(self, result, kind):
        return next(each for each in result["signals"] if each["kind"] == "camera_" + kind)


class SettingsTest(Cell):
    def test_settings_are_checked_and_filled_in(self):
        self.assertEqual(cameras.load(self.root), [])
        one, = self.save({"id": "Side-1", "view": " left  side ", "picture": FILE})
        self.assertEqual((one["view"], one["mount"], one["late_s"], one["limit"], one["needed"], one["approved"], one["marks"]),
                         ("left side", "unknown", 120, 0.0075, True, None, 0))
        cameras.save(self.root, cameras.load(self.root))                      # what load adds is not written back
        self.assertNotIn("marks", (self.root / "watch/cameras.json").read_text())

    def test_what_is_refused(self):
        web = lambda address: {"from": "url", "address": address}
        for change in ({"id": "../x"}, {"id": "con"}, {"mount": "ceiling"}, {"late_s": True}, {"limit": float("nan")},
                       {"area": [0.5, 0, 0.4, 1]}, {"colour": "red"}, {"picture": {"from": "command", "path": "x"}}, {"picture": {"from": "file", "path": "../x.jpg"}},
                       {"picture": {"from": "file", "path": "//server/share/x.jpg"}}, {"picture": {**FILE, "command": "rm"}},
                       {"picture": {"from": "newest", "folder": "cam", "match": "../*.jpg"}}, {"picture": web("file:///etc/passwd")},
                       {"picture": web("http://user:pass@cam/a.jpg")}, {"picture": web("http://cam/a.jpg?user=a&pwd=b")},
                       {"picture": web("http://robot:30002/a.jpg")}, {"picture": web("http://cam/a.jpg\nHost: b")},
                       {"picture": {"from": "stream", "address": "rtsp://cam/a' -i b"}}, {"picture": {"from": "device", "device": "-i x"}},
                       {"picture": {"from": "device", "device": "cam:audio=mic"}}):
            with self.assertRaises(ValueError, msg=change):
                cameras.save(self.root, [{**camera(), **change}])
        with self.assertRaises(ValueError):
            cameras.save(self.root, [camera("side"), camera("Side")])         # one folder on Windows
        self.assertFalse((self.root / "watch/cameras.json").exists())

    def test_two_cameras_of_one_make_are_not_one_camera_twice(self):
        usb = lambda name, device: camera(name, picture={"from": "device", "device": device})
        with self.assertRaisesRegex(ValueError, "both USB Camera.*@device_pnp_.*by-path"):
            cameras.save(self.root, [usb("top", "USB Camera"), usb("side", "USB Camera")])
        long = r"@device_pnp_\\?\usb#vid_046d&pid_0825&mi_00#7&1a2b3c4d&%d&0000#{65e8773d-8f56-11d0-a3b9-00a0c9223196}\global"
        self.assertEqual(len(self.save(usb("top", long % 0), usb("side", long % 1))), 2)

    def test_windows_paths(self):
        for good in (r"C:\cam\latest.jpg", r"cam\latest.jpg"):
            cameras._checked_path(good, PureWindowsPath)
        for bad in (r"\cam\latest.jpg", r"C:latest.jpg", r"\\server\share\a.jpg", r"cam\..\..\a.jpg"):
            with self.assertRaises(ValueError):
                cameras._checked_path(bad, PureWindowsPath)

    def test_one_wrong_entry_does_not_blind_the_others(self):
        common.write(self.root / "watch/cameras.json", [camera(), {"id": "side", "view": "side", "mount": "wall", "picture": FILE}, "x"])
        fine, side, third = cameras.load(self.root)
        self.assertEqual((fine.get("broken"), side["id"], third["id"]), (None, "side", "camera-3"))
        result = cameras.look(self.root, side, self.now)
        self.assertTrue(self.on(result)["missing"])
        self.assertIn('"mount" is fixed', self.signal(result, "missing")["seen"])


class TakeTest(Cell):
    def setUp(self):
        super().setUp()
        self.folder = self.root / "cam"
        self.folder.mkdir()
        self.waits = []

    def take(self, way, **more):
        return cameras.take({"id": "a", "picture": cameras._checked_way(way)}, self.root, self.now, wait=self.waits.append, **more)

    def put(self, name, data, ago=0):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, (self.now.timestamp() - ago,) * 2)

    def test_a_file_and_the_time_it_was_made(self):
        self.put("latest.png", JPEG, ago=90)
        shot = self.take(FILE)
        self.assertEqual((shot["data"], shot["taken"]), (JPEG, common.stamp(self.now - timedelta(seconds=90))))
        full = self.take({"from": "file", "path": str(self.folder / "latest.png")})
        self.assertEqual(full["data"], JPEG)

    def test_still_reads_are_sized_to_the_file_and_change_is_not_a_finished_image(self):
        from contextlib import nullcontext
        self.put("latest.jpg", JPEG)
        path = self.folder / "latest.jpg"
        with path.open("rb") as actual:
            observed = mock.Mock(wraps=actual)
            with mock.patch.object(Path, "open", return_value=nullcontext(observed)):
                self.assertEqual(cameras._file(path)[::2], (JPEG, True))
            self.assertLessEqual(observed.read.call_args[0][0], len(JPEG)+1)
        smaller = mock.Mock(st_size=10, st_mtime_ns=0)
        with mock.patch("os.fstat", side_effect=[smaller, path.stat()]):
            self.assertEqual(cameras._file(path)[::2], (JPEG, False))
        with mock.patch.object(cameras, "LARGE", 80), mock.patch("os.fstat", side_effect=[smaller, path.stat()]):
            with self.assertRaises(Unseen):
                cameras._file(path)

    def test_newest_preserves_ties_patterns_and_folder_order(self):
        import fnmatch
        names = ["third", "last", "first", ".hidden", "also", "missing"]
        for index, name in enumerate(names):
            for stem in ("A", "b", "c", "d", ".newer", "z"):
                self.put(f"{name}/{stem}.jpg", JPEG, ago=2 if stem == "z" else 0)
            os.utime(self.folder / name, (1000000000-index,)*2)
        for pattern in ("*.jpg", "[a-d]?.jpg", "[a-d].jpg", "?*jpg", "no-such-file*"):
            candidates = [p for name in names[:3] for p in (self.folder / name).iterdir()
                          if not p.name.startswith(".") and fnmatch.fnmatch(p.name, pattern)]
            expected = sorted(candidates, key=lambda p: (p.stat().st_mtime, str(p)), reverse=True)[:3]
            self.assertEqual(cameras._newest(self.folder, "*/"+pattern), expected)

    def test_repeated_pattern_is_compiled_once_but_always_finds_new_photos(self):
        import fnmatch
        pattern = "mixed-?-[AB].JpG"
        self.put("mixed-1-B.JpG", JPEG, ago=1)
        self.put("mixed-2-B.jpg", JPEG)
        names = ["mixed-1-B.JpG", "mixed-2-B.jpg"]
        expected = [self.folder / n for n in reversed(names) if fnmatch.fnmatch(n, pattern)]
        with mock.patch.object(fnmatch, "translate", wraps=fnmatch.translate) as translate:
            self.assertEqual(cameras._newest(self.folder, pattern), expected)
            self.put("mixed-3-A.JpG", JPEG, ago=-1)
            self.assertEqual(cameras._newest(self.folder, pattern), [self.folder / "mixed-3-A.JpG", *expected])
            self.assertLessEqual(translate.call_count, 1)

    def test_folder_lookup_also_works_without_descriptor_support(self):
        self.put("frames/a.jpg", JPEG, ago=1)
        self.put("frames/b.jpg", JPEG)
        self.put("frames/.ignored.jpg", JPEG)
        with mock.patch.object(os, "supports_fd", set()), mock.patch("os.open", side_effect=AssertionError):
            paths = cameras._newest(self.folder, "f*/*.jpg")
        self.assertEqual(paths, [self.folder / "frames" / name for name in ("b.jpg", "a.jpg")])

    @unittest.skipUnless(os.scandir in os.supports_fd and hasattr(os, "O_DIRECTORY"), "No folder handles")
    def test_switching_the_picture_folder_mid_search_must_not_mix_views(self):
        self.put("above/a.jpg", JPEG)
        above = self.folder / "above"
        def swapped(entry):
            above.rename(self.folder / "old")
            self.put("above/a.jpg", b"another scene")
            return entry.is_file()
        with self.assertRaisesRegex(Unseen, "folder changed"):
            cameras._latest([above], "*.jpg", swapped)

    @unittest.skipUnless(os.scandir in os.supports_fd and hasattr(os, "O_DIRECTORY"), "No folder handles")
    def test_broken_folder_search_closes_its_handle(self):
        self.put("test.jpg", JPEG)
        opened = []
        original = os.open
        def remember(*args, **kwargs):
            opened.append(original(*args, **kwargs))
            return opened[-1]
        with mock.patch("os.open", remember), self.assertRaises(PermissionError):
            cameras._latest([self.folder], "*", mock.Mock(side_effect=PermissionError))
        self.assertEqual(len(opened), 1)
        with self.assertRaises(OSError):
            os.fstat(opened[0])

    @unittest.skipUnless(os.scandir in os.supports_fd and hasattr(os, "O_DIRECTORY"), "No folder handles")
    def test_one_available_handle_is_still_enough(self):
        self.put("test.jpg", JPEG)
        original, paths = os.scandir, []
        def limited(path):
            paths.append(path)
            if isinstance(path, int):
                raise OSError(errno.EMFILE, "No spare file handles")
            return original(path)
        with mock.patch("os.scandir", limited), mock.patch.object(os, "supports_fd", {limited}):
            self.assertEqual(cameras._newest(self.folder, "*.jpg"), [self.folder / "test.jpg"])
        self.assertIsInstance(paths[0], int)
        self.assertEqual(paths[1:], [self.folder])

    def test_what_to_look_at_when_there_is_no_file(self):
        with self.assertRaisesRegex(Unseen, "still saving"):
            self.take(FILE)
        self.assertEqual(len(self.waits), 3)                 # it may be in the middle of being replaced
        self.put("latest.png", b"")
        with self.assertRaisesRegex(Unseen, "disk full"):
            self.take(FILE)
        (self.folder / "large.png").touch()
        os.truncate(self.folder / "large.png", 40 << 20)
        with self.assertRaisesRegex(Unseen, "40 MB"):
            self.take({"from": "file", "path": "cam/large.png"})
        with self.assertRaisesRegex(Unseen, "ordinary file"):
            self.take({"from": "file", "path": "cam"})

    def test_the_newest_picture_that_is_finished(self):
        self.put("1.jpg", JPEG, ago=60)
        self.put("2.jpg", JPEG[:700], ago=1)                 # still being written
        self.put(".3.jpg", JPEG)
        self.put("4.txt", JPEG)
        shot = self.take({"from": "newest", "folder": "cam", "match": "*.jpg"})
        self.assertEqual(shot["taken"], common.stamp(self.now - timedelta(seconds=60)))
        self.put("run-9/side/7.jpg", JPEG, ago=5)
        shot = self.take({"from": "newest", "folder": "cam", "match": "run-*/side/*.jpg"})
        self.assertEqual(shot["taken"], common.stamp(self.now - timedelta(seconds=5)))
        for folder, match, says in (("cam", "*.bmp", "no picture yet"), ("cam", "walk-*/*.jpg", "no picture yet"),
                                    ("gone", "*.jpg", "not there")):
            with self.assertRaisesRegex(Unseen, says):
                self.take({"from": "newest", "folder": folder, "match": match})

    def test_a_drive_that_never_answers_is_waited_for_once(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        with self.assertRaisesRegex(Unseen, "No answer within"):
            cameras._within(0.05, "x", hold.wait)
        with self.assertRaisesRegex(Unseen, "still not come back"):
            cameras._within(5, "x", hold.wait)

    def test_two_looks_at_the_same_moment_wait_for_each_other(self):
        at_once, most = [], []

        def slow(line, **how):
            at_once.append(line)
            most.append(len(at_once))
            time.sleep(0.05)
            at_once.pop()
            return subprocess.CompletedProcess(line, 0, stdout=JPEG, stderr=b"")
        way = {"from": "stream", "address": "rtsp://10.0.0.5/live"}
        with mock.patch("picture.ffmpeg", return_value="/usr/bin/ffmpeg"), ThreadPoolExecutor(4) as several:
            seen = list(several.map(lambda _: self.take(way, run=slow)["data"], range(4)))
        self.assertEqual((seen, max(most)), ([JPEG] * 4, 1))

    def test_a_single_rtsp_picture_skips_the_frame_rate_estimate_but_still_waits_for_a_key_frame(self):
        def run(line, input, **how):
            self.assertIn(b"option fpsprobesize 0\n", input)
            self.assertIn(b"option rtsp_transport tcp\n", input)
            self.assertEqual(line[line.index("-skip_frame") + 1], "nokey")
            self.assertLess(line.index("-thread_type:v"), line.index("-i"))  # Input only. The encoder stays unchanged.
            self.assertEqual(line[line.index("-thread_type:v") + 1], "slice")
            self.assertEqual(line[line.index("-frames:v") + 1], "1")
            self.assertEqual(line[line.index("-q:v") + 1], "3")
            self.assertEqual(how["timeout"], 15)
            self.assertNotIn("10.0.0.5", " ".join(line))
            return subprocess.CompletedProcess(line, 0, stdout=JPEG, stderr=b"")

        with mock.patch("picture.ffmpeg", return_value="/usr/bin/ffmpeg"):
            way = {"from": "stream", "address": "rtsp://10.0.0.5/live"}
            self.assertEqual(self.take(way, run=run)["data"], JPEG)

    def test_an_ffmpeg_that_is_too_old_for_options_in_its_list(self):
        fed = []

        def run(line, input, **how):                         # Ubuntu 22.04 installs 4.4, and "option" came with 5.0
            fed.append(input)
            old = b"option" in input
            return subprocess.CompletedProcess(line, int(old), stdout=b"" if old else JPEG, stderr=b"Line 3: unknown keyword 'option'")
        with mock.patch("picture.ffmpeg", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(self.take({"from": "stream", "address": "rtsp://10.0.0.5/live"}, run=run)["data"], JPEG)
        self.assertEqual(fed, [b"ffconcat version 1.0\nfile 'rtsp://10.0.0.5/live'\noption rtsp_transport tcp\noption fpsprobesize 0\n",
                               b"ffconcat version 1.0\nfile 'rtsp://10.0.0.5/live'\n"])

    def test_ffmpeg_gets_a_fixed_line_and_its_words_are_never_shown(self):
        common.write(self.root / "watch/secrets.json", {"side-cam": "me:p'w d", "side-cam@": "10.0.0.5"})
        asked = []

        def run(line, **how):
            asked.append((line, how))
            return subprocess.CompletedProcess(line, self.code, stdout=b"" if self.code else JPEG, stderr=self.says)
        way = {"from": "stream", "address": "rtsp://10.0.0.5/live", "secret": "side-cam"}
        with mock.patch("picture.ffmpeg", return_value="/usr/bin/ffmpeg"):
            self.code, self.says = 0, b""
            self.assertEqual(self.take(way, run=run)["data"], JPEG)
            line, how = asked[-1]
            self.assertNotIn("10.0.0.5", " ".join(line))     # any program on the computer can read a command line
            self.assertIn(b"file 'rtsp://me:p%27w%20d@10.0.0.5/live'\n", how["input"])
            self.assertTrue(how["timeout"] and "shell" not in how)
            self.code, self.says = 1, b"rtsp://me:p%27w%20d@10.0.0.5/live: 401 Unauthorized"
            with self.assertRaisesRegex(Unseen, "name and password") as told:
                self.take(way, run=run)
            self.assertNotIn("p%27", str(told.exception))
            for system, device, says, tell in (("linux", "/dev/video2", b"Device or resource busy", "only one program"),
                                               ("darwin", "0", b"not authorized to capture video", "privacy settings"),
                                               ("win32", "USB Camera", b"Could not find video device with name", "cable and plug")):
                self.says = says
                with self.assertRaisesRegex(Unseen, tell):
                    self.take({"from": "device", "device": device}, run=run, system=system)
                self.assertEqual(asked[-1][1]["stdin"], subprocess.DEVNULL)
            with self.assertRaisesRegex(Unseen, "15 seconds"):
                self.take(way, run=mock.Mock(side_effect=subprocess.TimeoutExpired("ffmpeg", 15)))
        with mock.patch("picture.ffmpeg", return_value=None), self.assertRaisesRegex(Unseen, "Install it"):
            self.take(way)


class WebCamera(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append((self.path, self.headers.get("Authorization")))
        if self.path == "/locked.jpg" and self.headers.get("Authorization") != "Basic bWU6cHc=":
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="cam"')
            self.end_headers()
        elif self.path == "/moved.jpg":
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{self.server.server_port}/snap.jpg")
            self.end_headers()
        elif self.path == "/video":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=x")
            self.end_headers()
            for part in (b"--x\r\n\r\n" + JPEG[:300], JPEG[300:] + b"\r\n--x\r\n\r\n" + JPEG[:100]):
                self.wfile.write(part)
            self.server.hold.wait(5)                         # a feed that never closes
        else:
            page = self.path == "/index.html"
            self.send_response(200 if page or self.path in ("/snap.jpg", "/locked.jpg") else 404)
            self.send_header("Content-Type", "text/html" if page else "image/jpeg")
            self.end_headers()
            self.wfile.write(b"<html>" if page else JPEG)

    def log_message(self, *_):
        pass


class MultipartTest(unittest.TestCase):
    @staticmethod
    def picture(pieces, timer=lambda: 0.):
        chunks = iter(pieces)
        with mock.MagicMock() as feed:
            feed.headers.get_content_type.return_value = "multipart/x-mixed-replace"
            feed.read1.side_effect = lambda limit: next(chunks, b"")
            feed.__enter__.return_value = feed
            return cameras._fetch(None, "http://127.0.0.1:9/test", None, lambda *a, **k: feed, timer)

    def test_first_complete_picture_even_when_markers_straddle_reads(self):
        first = b"\xff\xd8\xff\xe0" + b"abc\xff\x00"*5 + b"\xff\xd9"
        stream = b"--frame\xff\xd9\r\n" + first + b"\r\n--frame\r\n" + JPEG
        for offset in range(1, 10+len(first)+4):
            self.assertEqual(self.picture([stream[:offset], stream[offset:]]), first)
        self.assertEqual(self.picture(bytes([x]) for x in stream), first)
        for partial in ([], [b"\xff"], [b"\xff\xd8"], [first[:-1]], [b"\xff\xd9"]):
            with self.assertRaises(Unseen):
                self.picture(partial)

    def test_work_stays_linear_and_a_slow_or_oversized_stream_still_stops(self):
        scans = []
        class Count(bytearray):
            def find(self, value, start=0):
                scans.append(len(self)-start)
                return super().find(value, start)
        frame = b"\xff\xd8\xff" + b"X"*32000 + b"\xff\xd9"
        data = b"-"*4096 + frame
        chunks = [data[i:i+127] for i in range(0, len(data), 127)]
        with mock.patch.object(cameras, "bytearray", Count, create=True):
            self.assertEqual(self.picture(chunks), frame)
        self.assertLess(sum(scans), 3*len(data))
        with mock.patch.object(cameras, "LARGE", 8192), self.assertRaises(Unseen):
            self.picture(chunks)
        with self.assertRaises(Unseen):
            self.picture(chunks, timer=iter(range(1000)).__next__)


class WebTest(Cell):
    def setUp(self):
        super().setUp()
        self.server = HTTPServer(("127.0.0.1", 0), WebCamera)
        self.server.asked, self.server.hold = [], threading.Event()
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.hold.set)

    def take(self, page, kind="url", **more):
        way = {"from": kind, "address": f"http://127.0.0.1:{self.server.server_port}{page}", **more}
        return cameras.take({"id": "a", "picture": cameras._checked_way(way)}, self.root, self.now)

    def test_a_snapshot_and_the_first_picture_of_a_feed_that_never_ends(self):
        self.assertEqual(self.take("/snap.jpg")["data"], JPEG)
        for kind in ("url", "stream"):
            self.assertEqual(self.take("/video", kind)["data"], JPEG)
            self.server.hold.set()

    def test_the_password_comes_from_the_secrets_and_goes_only_when_asked_for(self):
        with self.assertRaisesRegex(Unseen, "wants a name and password"):
            self.take("/locked.jpg")
        with self.assertRaisesRegex(Unseen, "fullshift secret side 127.0.0.1 "):
            self.take("/locked.jpg", secret="side")
        common.write(self.root / "watch/secrets.json", {"side": "me:pw", "side@": "10.0.0.9"})
        with self.assertRaisesRegex(Unseen, "not kept for 127.0.0.1"):       # an agent changed the address, not the person with the login
            self.take("/locked.jpg", secret="side")
        common.write(self.root / "watch/secrets.json", {"side": "me:pw", "side@": "127.0.0.1", "old": "me:old", "old@": "127.0.0.1"})
        self.assertEqual(self.take("/locked.jpg", secret="side")["data"], JPEG)
        self.assertEqual(self.take("/snap.jpg", secret="side")["data"], JPEG)
        self.assertIsNone(self.server.asked[-1][1])
        with self.assertRaisesRegex(Unseen, "does not accept") as told:
            self.take("/locked.jpg", secret="old")
        self.assertNotIn("me", str(told.exception).split())

    def test_each_camera_challenge_closes_even_if_the_saved_login_fails(self):
        import http.client
        original, answers = http.client.HTTPConnection.getresponse, []
        def observed(client):
            response = original(client)
            answers.append(response)
            return response
        common.write(self.root / "watch/secrets.json", {
            "side": "me:pw", "side@": "127.0.0.1", "old": "me:old", "old@": "127.0.0.1"})
        try:
            with mock.patch.object(http.client.HTTPConnection, "getresponse", observed):
                with self.assertRaisesRegex(Unseen, "does not accept"):
                    self.take("/locked.jpg", secret="old")
                self.assertEqual(self.take("/locked.jpg", secret="side")["data"], JPEG)
            self.assertEqual([r.status for r in answers], [401, 401, 401, 200])
            self.assertTrue(all(r.isclosed() for r in answers))
        finally:
            for response in answers:
                response.close()

    def test_it_is_never_sent_on_to_another_place(self):
        with self.assertRaisesRegex(Unseen, "another address"):
            self.take("/moved.jpg")
        self.assertEqual([page for page, _ in self.server.asked], ["/moved.jpg"])

    def test_what_is_no_picture(self):
        for page, says in (("/index.html", "a page and not"), ("/none.jpg", "404")):
            with self.assertRaisesRegex(Unseen, says):
                self.take(page)
        dead = {"from": "url", "address": "http://127.0.0.1:9/a.jpg"}
        with self.assertRaisesRegex(Unseen, "Nothing answers"):
            cameras.take({"id": "a", "picture": dead}, self.root, self.now)

    def test_a_robots_own_controller_is_never_asked_for_a_page(self):
        common.write(self.root / "watch/sources.json", [{"id": "arm", "from": "ur", "host": "192.168.1.20"}])
        never = mock.Mock(side_effect=AssertionError)
        for host in ("192.168.1.20", "192.168.1.20.", "3232235796", "0xC0A80114", "192.168.276", "[::ffff:192.168.1.20]"):
            for way in ({"from": "url", "address": f"http://{host}/KCL/run"}, {"from": "stream", "address": f"rtsp://{host}/live"}):
                with self.assertRaisesRegex(Unseen, "own controller", msg=way):
                    cameras.take({"id": "a", "picture": way}, self.root, self.now, opener=never, run=never)
        never.assert_not_called()
        with mock.patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("192.168.1.20", 0))]) as network:
            self.assertIsNone(cameras.controller(self.root, "http://arm.local/KCL/run"))       # a look each minute never waits for a name
            network.assert_not_called()
            self.assertIn("own controller", cameras.controller(self.root, "http://arm.local/KCL/run", True))
        self.assertIsNone(cameras.controller(self.root, "http://192.168.1.20:4242/current.jpg"))
        self.assertIsNone(cameras.controller(self.root, "http://192.168.1.21/snapshot.jpg"))


class ApproveTest(Cell):
    def test_a_person_accepts_a_view_and_every_earlier_one_is_kept(self):
        self.save(camera())
        for nobody in ("", "Station", "AI agent", None):
            with self.assertRaisesRegex(ValueError, "person"):
                cameras.approve(self.root, "overhead", [png(scene())], self.now, nobody)
        first = self.approve()
        self.assertTrue(first["can_see_movement"])
        self.assertGreaterEqual(first["marks"], view.ENOUGH)
        self.now -= timedelta(days=400)                      # the computer's clock was put back
        second = cameras.approve(self.root, "overhead", [png(scene())], self.now, "Alex")
        self.assertIn("few pictures", second["hint"])
        self.assertEqual(len(list((self.root / "watch/views/overhead").iterdir())), 2)
        one, = cameras.load(self.root)
        self.assertEqual((one["approved"], one["marks"]), (common.stamp(self.now), second["marks"]))
        with self.assertRaisesRegex(ValueError, "Picture 2 cannot be used"):
            cameras.approve(self.root, "overhead", [png(scene()), JPEG[:400]], self.now, "Alex")
        self.assertEqual(len(list((self.root / "watch/views/overhead").iterdir())), 2)

    def test_hints_say_what_would_help(self):
        self.save(camera(), camera("wrist", "arm"), camera("other", "unknown"))
        plain = [[120 + y // 9] * WIDE for y in range(HIGH)]
        night = [[value // 6 for value in row] for row in scene()]
        for name, pictures, says in (("overhead", [plain] * 4, "corners of the bench"), ("overhead", [night], "dark"),
                                     ("overhead", [scene(seed=n) for n in (1, 2)], "in one go"),
                                     ("wrist", [carried(3)] * 4, "clearly different places"), ("other", [scene()], "fixed, on the arm")):
            told = cameras.approve(self.root, name, [png(one) for one in pictures], self.now, "Alex")
            self.assertRegex(told["hint"], says)
            self.assertEqual(told["can_see_movement"], says == "dark")


class LookTest(Cell):
    def test_a_fixed_camera_through_a_night(self):
        one, = self.save(camera())
        self.approve()
        fine = self.look(one, scene(arm=9))
        self.assertEqual((fine["answer"], self.on(fine)), ("in place", dict.fromkeys((kind[7:] for kind in cameras.KINDS), False)))
        good = common.stamp(self.now)

        knocked = self.look(one, scene(right=2, arm=30))
        moved = self.signal(knocked, "moved")
        self.assertEqual((knocked["answer"], moved["on"], moved["last_good"]), ("moved", True, good))
        self.assertAlmostEqual(knocked["shift"], 2 / WIDE, delta=0.01)
        self.assertEqual([(self.root / path).is_file() for path in moved["evidence"]], [True, True])
        self.assertEqual(moved["evidence"][0], fine["picture"])

        dark = self.look(one, [[2 + (x + y) % 2 for x in range(WIDE)] for y in range(HIGH)])
        self.assertEqual((dark["answer"], self.on(dark)["moved"]), ("dark", None))
        covered = scene()
        covered[:40] = [[140] * WIDE] * 40
        self.assertEqual(self.on(self.look(one, covered))["blocked"], True)
        soft = scene(noise=0)
        for _ in range(12):
            soft = [[(a + b + c) // 3 for a, b, c in zip([row[0]] + row, row, row[1:] + [row[-1]])] for row in soft]
        self.assertTrue(self.on(self.look(one, soft))["blurred"])
        smaller = self.look(one, [row[:50] for row in scene()])                    # another picture size: moved, and by nothing measured
        self.assertEqual((smaller["answer"], self.signal(smaller, "moved")["numbers"]), ("moved", {"wide": 50, "high": HIGH}))
        self.assertEqual(self.signal(self.look(one, scene(arm=20)), "moved")["on"], False)

        lines = common.lines(self.root / "watch/looks/overhead.jsonl")
        self.assertEqual([line["answer"] for line in lines][:3], ["in place", "moved", "dark"])
        self.assertEqual((lines[1]["on"], lines[2]["cannot"][0]), (["camera_moved"], "camera_swapped"))

    def test_a_camera_that_gives_nothing(self):
        one, = self.save(camera())
        self.look(one, scene())
        good = common.stamp(self.now)
        self.now += timedelta(minutes=1)
        lost = cameras.look(self.root, one, self.now)        # the real way of taking it, and there is no such file
        missing = self.signal(lost, "missing")
        self.assertEqual((lost["answer"], missing["on"], missing["last_good"]), ("missing", True, good))
        self.assertEqual(set(self.on(lost).values()), {True, None})
        self.assertIn("not a whole picture", self.signal(self.look(one, data=JPEG[:600]), "missing")["seen"])

    def test_without_an_approved_view_it_says_what_it_cannot_tell(self):
        one, = self.save(camera())
        result = self.look(one, scene())
        on = self.on(result)
        self.assertEqual((result["answer"], on["missing"], on["dark"], on["moved"]), ("cannot tell", False, False, None))
        self.assertIn("Nobody has approved", self.signal(result, "moved")["seen"])

    def test_stuck_and_late(self):
        one, = self.save(camera())
        self.look(one, scene())
        began, same = self.now, png(scene())
        self.assertFalse(self.on(self.look(one, data=same))["frozen"])       # one minute may only be a slow camera
        stuck = self.look(one, data=same, robot={"state": "running"}, minutes=2)
        self.assertEqual((stuck["answer"], self.signal(stuck, "frozen")["last_good"]), ("frozen", common.stamp(began)))
        self.assertIsNone(self.on(stuck)["dark"])            # an old picture says nothing about now
        self.assertEqual(len(list((self.root / "watch/looks/overhead").glob("2026*"))), 1)
        self.assertFalse(self.on(self.look(one, scene(noise=2)))["frozen"])

        old = self.now - timedelta(minutes=9)
        for robot, on in (({"state": "running"}, True), (None, True), ({"state": "idle"}, None), ({"state": "idle", "fresh": False}, True)):
            result = self.look(one, scene(noise=3), robot, taken=old, kind="newest")
            self.assertEqual(self.on(result)["frozen"], on, robot)
        self.assertGreater(result["age_s"], 540)
        ahead = self.look(one, scene(noise=4), taken=self.now + timedelta(hours=2), kind="newest")
        self.assertEqual((ahead["age_s"], self.on(ahead)["frozen"]), (None, False))

        self.now -= timedelta(hours=3)                       # the clock is put back in the night
        self.assertFalse(self.on(self.look(one, scene(noise=4)))["frozen"])
        black = png([[0] * WIDE] * HIGH)
        self.look(one, data=black)
        result = self.look(one, data=black, minutes=5)
        self.assertEqual((self.on(result)["dark"], self.on(result)["frozen"]), (True, None))

    def test_a_picture_that_sticks_was_last_alive_at_the_look_before_it(self):
        one, = self.save(camera())
        self.look(one, scene())
        alive, same = self.now, png(scene(noise=2))
        for _ in range(4):
            stuck = self.look(one, data=same, robot={"state": "running"})
        self.assertEqual(self.signal(stuck, "frozen")["last_good"], common.stamp(alive))     # it may have stuck a second after that look

    def test_a_dark_hall_with_one_lit_window_is_dark(self):
        one, = self.save(camera())
        self.approve()
        night = [[250 if x < WIDE // 8 and y < HIGH // 4 else shade // 12 for x, shade in enumerate(row)] for y, row in enumerate(scene())]
        self.assertTrue(self.on(self.look(one, night))["dark"])
        self.assertFalse(self.on(self.look(one, [[shade * 2 // 3 for shade in row] for row in scene()]))["dark"])       # some lamps off

    def test_a_clock_that_runs_on_over_a_stuck_picture(self):
        one, = self.save(camera())
        self.approve()
        def with_a_clock(rows):
            return [[(self.now.minute * 37 + x * y) % 256 if y < 5 and 4 <= x < 24 else value for x, value in enumerate(row)]
                    for y, row in enumerate(rows)]
        for number in range(6):                              # a live one: the arm moves
            self.assertFalse(self.on(self.look(one, with_a_clock(scene(arm=number * 7)), {"state": "running"}))["frozen"])
        began = self.now
        for robot, on in (({"state": "running"}, True), ({"state": "idle"}, None), ({}, None)):
            for _ in range(3):
                result = self.look(one, with_a_clock(scene(arm=35)), robot)
            self.assertEqual((self.on(result)["frozen"], self.on(result)["moved"]), (on, None if on else False), robot)
            self.assertEqual(self.signal(result, "frozen")["last_good"] <= common.stamp(began + timedelta(minutes=1)), True)
        self.assertFalse(self.on(self.look(one, with_a_clock(scene(arm=2)), {"state": "running"}))["frozen"])

    def test_pictures_from_a_computer_whose_clock_is_behind(self):
        one, = self.save(camera())
        self.approve()
        def look(noise, ago):
            return self.look(one, scene(noise=noise), {"state": "running"}, taken=self.now - timedelta(seconds=ago), kind="file")
        seen = [look(number, 120 + number * 7) for number in range(5)]
        self.assertEqual([self.on(result)["frozen"] for result in seen], [True, True, None, False, False])        # two alone open nothing
        self.assertEqual(([self.on(result)["moved"] for result in seen[3:]], [result.get("behind") for result in seen]),
                         ([False] * 2, [None, None, None, 187, 187]))
        self.assertTrue(self.on(look(4, 180))["frozen"])     # and now its software has really stopped
        for number in range(5):                              # it saves one now and then, each of another age: that is no clock
            self.assertTrue(self.on(look(number, 120 + number % 2 * 90))["frozen"])

    def test_no_picture_at_all_while_the_robot_rests(self):
        """Some software keeps its pictures only while a unit is made."""
        for way in (FILE, {"from": "newest", "folder": "cam", "match": "*.png"}):
            one, = self.save(camera(picture=way))
            for robot, on in (({"state": "idle"}, None), ({"state": "running"}, True), ({"state": "unknown"}, True), ({}, True)):
                with self.subTest(way["from"], robot=robot):
                    self.assertEqual(self.on(cameras.look(self.root, one, self.now, robot))["missing"], on)
        (self.root / "cam").mkdir()
        (self.root / "cam/latest.png").mkdir()               # there is something, and it is no picture
        self.assertTrue(self.on(cameras.look(self.root, self.save(camera())[0], self.now, {"state": "idle"}))["missing"])

    def test_two_cameras_that_changed_places(self):
        top, side = self.save(camera(), camera("side"))
        self.approve()
        self.approve("side", seed=5)
        result = self.look(top, scene(seed=5, arm=8))
        self.assertEqual((result["answer"], self.on(result)["moved"]), ("swapped", None))
        self.assertIn("side", self.signal(result, "swapped")["seen"])
        self.assertEqual(self.look(side, scene(seed=8))["answer"] in ("blocked", "cannot tell"), True)

    def test_a_mount_that_works_loose_is_found_before_it_is_too_far(self):
        def hours(shifts):
            memory, now, out = {}, START, []
            for shift in shifts:
                for minute in (0, 20, 40):
                    out.append(cameras._creeping("side", shift + 0.0002 * (minute == 20), 0.0075, memory, now + timedelta(minutes=minute))[0])
                now += timedelta(hours=1)
            return out
        self.assertFalse(any(hours([0.0012, 0.0008, 0.0015, 0.0011, 0.0009, 0.0013] * 8)))
        self.assertFalse(any(hours([0.001] * 9 + [0.0045] * 30)))            # the lamps were switched on: one step, and then it stays
        self.assertTrue(hours([0.001 + 0.0004 * hour for hour in range(9)])[-1])
        self.assertLess(0.001 + 0.0004 * 8, 0.0075)

    def test_the_makers_own_number_stands_until_it_is_measured_again(self):
        one, = self.save(camera())
        self.approve()
        result = cameras.measured(self.root, one, self.now, 4.2, 2, "mm", "Arm maker's check")
        self.assertEqual((result["signals"][0]["on"], result["signals"][0]["numbers"]["by"]), (True, "Arm maker's check"))
        self.assertIn("Arm maker's check", self.signal(self.look(one, scene()), "moved")["seen"])
        self.assertFalse(cameras.measured(self.root, one, self.now, 0.4, 2, "mm", "Arm maker's check")["signals"][0]["on"])
        self.assertEqual(self.look(one, scene(arm=3))["answer"], "in place")
        for wrong in ((float("nan"), 2, "mm", "x"), (1, 0, "mm", "x"), (1, 2, "mm", "")):
            with self.assertRaises(ValueError):
                cameras.measured(self.root, one, self.now, *wrong)

    def test_the_disk_does_not_fill_and_the_last_good_picture_stays(self):
        one, = self.save(camera())
        self.approve()
        good = self.look(one, scene(arm=4))["picture"]
        with mock.patch.object(cameras, "_where", lambda found, *_: found.update(camera_moved=(True, "", {})) or {}):
            for turn in range(9):
                self.look(one, data=png(scene(seed=20 + turn)))
        kept = sorted(path.name for path in (self.root / "watch/looks/overhead").glob("2026*"))
        self.assertEqual((len(kept), kept[0]), (cameras.KEPT + 1, Path(good).name))
        self.assertEqual((self.root / "watch/looks/overhead/before.png").read_bytes(), (self.root / good).read_bytes())
        incident = {"kind": "camera_moved", "part": "overhead", "last_good": common.stamp(START + timedelta(minutes=1))}
        shown = cameras.evidence(self.root, one, incident, self.now)
        self.assertEqual([path.name for _, path in shown], ["1.png", kept[0], kept[-1]])
        self.assertEqual(cameras.evidence(self.root, one, {"kind": "camera_moved", "part": "side"}, self.now), [])

    def test_only_its_own_pictures_are_ever_given_to_an_agent(self):
        one, = self.save(camera())
        self.approve()
        private = self.root.parent / f"{self.root.name}-private"
        private.write_text("not for anybody")
        self.addCleanup(private.unlink)
        common.write(self.root / "watch/secrets.json", {"mail": "me:pw"})
        written = next((self.root / "watch/views/overhead").glob("*/view.json"))
        held = common.read(written)
        incident = {"kind": "camera_moved", "part": "overhead"}
        self.assertEqual(len(cameras.evidence(self.root, one, incident, self.now)), 1)
        for path in (str(private), f"../../../../../{private.name}", "../../../secrets.json", "view.json"):
            common.write(written, {**held, "pictures": [path, *held["pictures"][1:]]})
            self.assertEqual(cameras.evidence(self.root, one, incident, self.now), [], path)

    def test_a_full_disk_and_a_damaged_memory_do_not_stop_the_watch(self):
        one, = self.save(camera())
        self.approve()
        self.look(one, scene())
        (self.root / "watch/looks/overhead/memory.json").write_text('{"off": ')
        with mock.patch("common.write", side_effect=OSError(28, "No space left")), \
                mock.patch.object(Path, "write_bytes", side_effect=OSError(28, "No space left")):
            result = self.look(one, data=self.moved)
        self.assertEqual((result["answer"], result["picture"]), ("moved", None))
        self.assertIn("No space left", result["unsaved"])

    moved = png(scene(right=2))


class CarriedTest(Cell):
    def night(self, one, rooms, minutes=1, **how):
        return [self.look(one, carried(room, **how), minutes=minutes) for room in rooms]

    def test_the_gripper_shows_whether_a_wrist_camera_turned_wherever_the_arm_is(self):
        self.save(camera("wrist", "arm"))
        told = cameras.approve(self.root, "wrist", [png(carried(room)) for room in (1, 2, 3, 4)], self.now, "Alex")
        self.assertTrue(told["can_see_movement"], told)
        one, = cameras.load(self.root)
        self.assertEqual({self.on(result)["moved"] for result in self.night(one, (5, 6))}, {False})

        away = self.night(one, [7, 8, 9] * 5, minutes=2, down=2)        # as if the gripper were open, or the camera had turned
        first = next(turn for turn, result in enumerate(away) if self.on(result)["moved"])
        self.assertGreaterEqual(first, 9)                    # not before many looks, all the same and none in place
        self.assertIsNone(self.on(away[0])["moved"])
        self.assertIsNone(self.on(self.look(one, carried(5), minutes=1))["drifting"])
        self.assertIsNone(self.on(self.night(one, [8], down=2)[0])["moved"])                        # it was back: the count starts again

    def test_a_wrist_camera_that_turned_so_far_that_it_no_longer_sees_the_gripper(self):
        self.save(camera("wrist", "arm"))
        cameras.approve(self.root, "wrist", [png(carried(room)) for room in (1, 2, 3, 4)], self.now, "Alex")
        one, = cameras.load(self.root)
        gone, carrying = {"answer": "blocked"}, {"answer": "placed", "shift": 0.0, "right": 0, "down": 0}
        def night(answers):
            out = []
            for turn, answer in enumerate(answers):
                with mock.patch.object(view, "compare", return_value=dict(answer)):
                    out.append(self.look(one, carried(5 + turn % 9)))
            return [self.on(result)["moved"] for result in out], out[-1]
        self.assertNotIn(True, night(([gone] * 8 + [carrying]) * 8)[0])                     # what it carries hides them, for eight looks at a time
        moved, last = night([gone] * 40)
        self.assertEqual(moved.index(True), 23)                                             # three times as long as it ever was
        self.assertIn("own parts have not been seen in the last 40 different pictures", self.signal(last, "moved")["seen"])
        self.assertFalse(night([carrying])[0][0])

    def test_a_fixed_camera_that_shows_what_the_one_on_the_arm_sees(self):
        top, wrist = self.save(camera(), camera("wrist", "arm"))
        self.approve()
        cameras.approve(self.root, "wrist", [png(carried(room)) for room in (1, 2, 3, 4)], self.now, "Alex")
        result = self.look(top, carried(5))
        self.assertEqual((result["answer"], self.on(result)["blocked"]), ("swapped", None))
        self.assertIn("view of the wrist camera", self.signal(result, "swapped")["seen"])
        self.assertEqual(self.look(wrist, scene(arm=8))["answer"], "swapped")
        self.assertFalse(self.on(self.look(top, carried(5, down=9)))["swapped"])
        left = self.save(camera("left", "arm"), camera("wrist", "arm"))[0]                  # two grippers of one make look the same
        cameras.approve(self.root, "left", [png(carried(room, down=6)) for room in (1, 2, 3, 4)], self.now, "Alex")
        self.assertIsNot(self.on(self.look(left, carried(5)))["swapped"], True)

    def test_a_robot_that_stands_still_with_its_gripper_open_is_not_a_moved_camera(self):
        self.save(camera("wrist", "arm"))
        cameras.approve(self.root, "wrist", [png(carried(room)) for room in (1, 2, 3, 4)], self.now, "Alex")
        one, = cameras.load(self.root)
        with mock.patch.object(view, "compare", return_value={"answer": "placed", "shift": 0.06, "right": 0.05, "down": 0.01}):
            looks = [self.look(one, scene(seed=5, light=1 + turn / 999), minutes=2) for turn in range(20)]
        self.assertEqual({self.on(result)["moved"] for result in looks}, {None})

    def test_at_a_named_pose_and_only_there(self):
        self.save(camera("wrist", "arm"))
        self.assertTrue(cameras.approve(self.root, "wrist", [png(scene(seed=3))] * 2, self.now, "Alex", pose="Home")["can_see_movement"])
        one, = cameras.load(self.root)
        self.assertEqual(one["pose"], "Home")
        for robot, seed, moved in (({"pose": "home"}, 3, False), ({"pose": "over the bin"}, 6, None), (None, 6, None),
                                   ({"pose": "home", "fresh": False}, 6, None)):
            self.assertEqual(self.on(self.look(one, scene(seed=seed), robot))["moved"], moved, robot)
        self.assertTrue(self.on(self.look(one, scene(seed=3, right=2), {"pose": "home"}))["moved"])
        at = lambda ago: common.stamp(self.now + timedelta(minutes=1) - timedelta(seconds=ago))
        for state, said, seed, moved in (("running", (2, 2), 3, False), ("running", (20, 20), 6, None), ("running", (40, 2), 3, False),
                                         ("idle", (50, 50), 3, False)):
            result = self.look(one, scene(seed=seed, noise=2), {"pose": "home", "state": state, "posed": [at(ago) for ago in said]})
            self.assertEqual((self.on(result)["moved"], self.on(result)["blocked"]), (moved, moved), (state, said))
        result = self.look(one, scene(seed=6), {"pose": "home", "state": "idle", "posed": [at(8), at(8)]}, taken=self.now, kind="newest")
        self.assertIsNone(self.on(result)["blocked"])        # the robot came there after this picture was made


class LayoutTest(unittest.TestCase):
    top, side, wrist, head = (cameras.checked(one) for one in (
        camera(), camera("left-side"), camera("wrist", "arm"), camera("face", "moving")))

    def test_what_each_kind_of_camera_shows(self):
        rows = {one["need"]: one for one in cameras.shows([self.top, self.wrist], ["count", "height", "close-up", "weight"])}
        self.assertEqual((rows["count"]["cameras"], rows["close-up"]["cameras"], rows["height"]["cameras"]), (["overhead"], ["wrist"], []))
        self.assertIn("looks back", rows["height"]["partly"][0]["if"])
        self.assertIn("scale", rows["weight"]["otherwise"])
        self.assertIsNone(rows["count"]["otherwise"])
        with self.assertRaisesRegex(ValueError, "count, place"):
            cameras.shows([], ["quality"])

    def test_no_camera_at_all_is_allowed_and_says_what_is_not_known(self):
        for one in cameras.shows([], cameras.NEEDS):
            self.assertEqual((one["cameras"], one["partly"]), ([], []))
            self.assertIn("Station cannot know", one["otherwise"])

    def test_the_smallest_set_and_the_one_to_add_first(self):
        told = cameras.recommend(["count", "place", "let go", "height"])
        self.assertEqual([one["view"] for one in told["views"] if one["needed"]], ["overhead", "side"])
        self.assertEqual((told["add_first"]["view"], told["proven"]), ("overhead", False))
        self.assertEqual([one["view"] for one in cameras.recommend(["count"])["views"] if one["needed"]], ["overhead"])
        told = cameras.recommend(["count", "height"], [self.top])
        self.assertEqual((told["views"][0]["have"], told["add_first"]["view"]), ("overhead", "side"))
        self.assertIsNone(cameras.recommend(["height"], [self.side])["add_first"])
        self.assertEqual(cameras.recommend(["weight"], [self.side])["views"], [])

    def test_a_wrist_camera_alone_is_tried_before_anything_is_bought(self):
        told = cameras.recommend(["count", "place"], [self.wrist])
        self.assertEqual(told["add_first"]["view"], "overhead")
        self.assertIn("looks back at the finished work", told["try_first"][0])
        self.assertIn("no camera has to be added", told["try_first"][-1])
        shots = [{"view": "wrist"}]
        normal = [{"kind": "rehearsal", "verdict": "delivered", "pictures": shots}]
        told = cameras.recommend(["count", "place"], [self.wrist], normal)
        self.assertEqual((told["proven"], told["add_first"]), (True, None))
        self.assertFalse(cameras.recommend(["count"], [self.wrist, self.side], normal)["proven"])

    def test_what_the_watch_can_notice(self):
        told = {one["camera"]: one for one in cameras.watchable([
            dict(self.top, approved="x", marks=30), dict(self.wrist, approved="x", marks=20, pose=None),
            dict(self.head, approved="x", marks=9, pose="dock"),
            dict(self.side, approved=None, marks=0), dict(camera("x"), broken="No.")])}
        self.assertIn("knocked", told["overhead"]["can"])
        self.assertIn("open gripper", told["wrist"]["cannot"])
        self.assertIn("anywhere but at dock", told["face"]["cannot"])
        self.assertIn("until a person approves", told["left-side"]["cannot"])
        self.assertEqual(told["x"]["cannot"], "No.")
        json.dumps(told)


if __name__ == "__main__":
    unittest.main()
