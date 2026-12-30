"""Robot models in place of a chat AI, against pretend servers that answer as the real ones are written. No arm, no model."""

import base64
import io
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import patch

from station import brains
from station.arms import YAM
from .bench import unittest
from .test_two_arms import HOME, LIMITS, picture, yam
from station.pair import Pair
from station.yam import Yam

try:
    import numpy as np
    from PIL import Image
except ImportError:
    raise unittest.SkipTest("Needs numpy and pillow")


class Models(unittest.TestCase):
    def setUp(self):
        self.pair = Pair(Yam(yam()), Yam(yam()), cameras=self.see, interlock=lambda: True, apart=lambda pose, share: True, home=HOME,
                         limits=LIMITS * 2, step=([0.08] * 6 + [0.15]) * 2, max_age=0.8).run()
        self.pair.apart.gripper = "linear_4310"
        self.addCleanup(self.pair.close)
        self.assertTrue(self.pair.start("job", "one", 1.8))
        going = threading.Event()
        self.addCleanup(going.set)
        threading.Thread(target=lambda: [self.pair.renew("one", 1.8) for _ in iter(lambda: going.wait(0.3), True)], daemon=True).start()
        self.hands = SimpleNamespace(pair=self.pair, attempt="one", sequence=0, result=None, last=0, job=SimpleNamespace(
            read=lambda: {"do": "Put  the cup\non the plate."}), _heat=lambda: self.heat, reach=SimpleNamespace(one=False, arm=YAM),
            eyes=SimpleNamespace(views=("above", "wrist", "wrist2")), said=SimpleNamespace(empty=lambda: True), home=self.back)

    heat = 0

    def see(self):
        return time.monotonic(), {view: picture() for view in ("above", "wrist", "wrist2")}

    def back(self):
        rows = [[a + (b - a) * n / 30 for a, b in zip(self.pair.target, HOME)] for n in range(1, 31)]
        self.pair.submit("one", self.hands.sequence, time.monotonic(), 30, rows)
        while not self.pair.needs_chunk("one"):
            time.sleep(0.01)
        time.sleep(0.2)

    def serve(self, answer):
        test, self.got = self, []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.got.append((self.path, self.headers.get("Authorization"), body))
                status, reply = (200, {"status": "ok"}) if self.path == "/reset" else answer(body)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    @staticmethod
    def rows(array):
        array = np.asarray(array, np.float32)
        return {"__numpy__": base64.b64encode(array.tobytes()).decode(), "dtype": array.dtype.str, "shape": list(array.shape)}

    def test_ora_moves_without_a_break_and_says_when_it_is_done(self):
        plan, asked = [list(HOME) for _ in range(60)], []
        for n, row in enumerate(plan):
            row[0], row[7], row[6] = 0.01 * (n + 1), -0.01 * (n + 1), 1 - n / 60

        def answer(body):
            asked.append(time.monotonic())
            n = 5 * (len(asked) - 1)
            return (200, {"done": True, "actions": self.rows(np.zeros((1, 14)))}) if n >= 60 else (200, {"done": False, "actions": self.rows(plan[n : n + 5])})
        brain = brains._make(dict(kind="act", name="Ours", url=self.serve(answer), model="ora", key="word"))
        begun = time.monotonic()
        found = brain.run(self.hands, "", threading.Event(), 20)
        self.assertEqual((found["ended"], found["calls"], self.hands.result["done"], self.pair.fault), ("finished", 12, True, None))
        self.assertLess(asked[-1] - begun, 60 / 30 + 0.6)  # two seconds of movement take about two seconds
        path, key, body = self.got[0]
        self.assertEqual((path, key, body), ("/reset", "Bearer word", {"instruction": "Put the cup on the plate."}))
        path, _, body = self.got[1]
        self.assertEqual((path, set(body), body["execution"]), ("/act", {"top_cam", "left_cam", "right_cam", "state", "instruction", "execution"}, "client_pipelined"))
        self.assertEqual((len(body["state"]), body["state"][6]), (14, 1.0))
        self.assertTrue(base64.b64decode(body["top_cam"]["__jpeg__"]).startswith(b"\xff\xd8"))
        self.assertGreater(max(goal[0] for goal in self.pair.arms[0].arm.told if goal != "free"), 0.55)  # the left arm first
        self.assertLess(min(goal[0] for goal in self.pair.arms[1].arm.told if goal != "free"), -0.55)

    def test_a_broken_or_wild_model_moves_nothing_further(self):
        wild = [[2.0] + HOME[1:]] * 5
        for answer, why in ((lambda body: (500, {}), "500"), (lambda body: (200, []), "usual form"), (lambda body: (200, {"done": False}), "KeyError"),
                            (lambda body: (200, {"actions": self.rows(np.zeros((5, 7)))}), "two arms"), (lambda body: (200, {"actions": self.rows(wild)}), "limits"),
                            (lambda body: (200, {"actions": self.rows([[float("nan")] * 14] * 5)}), "limits")):
            brain = brains._make(dict(kind="act", name="Ours", url=self.serve(answer), model="ora", key=""))
            found = brain.run(self.hands, "", threading.Event(), 5)
            self.assertEqual(found["ended"], "failed")
            self.assertIn(why, found["why"])
            self.assertLess(max(abs(a - b) for a, b in zip(self.pair.target, HOME)), 1e-6)

    def test_a_hot_motor_or_a_missing_camera_ends_it(self):
        brain = brains._make(dict(kind="act", name="Ours", url=self.serve(lambda body: (200, {"done": False, "actions": self.rows([HOME] * 5)})), model="ora", key=""))
        self.heat = 80
        self.assertIn("too hot", brain.run(self.hands, "", threading.Event(), 5)["why"])
        self.hands.eyes.views = ("above",)
        self.assertIn("needs two arms", brain.run(self.hands, "", threading.Event(), 5)["why"])

    def test_dream_gets_its_own_order_and_gives_ours(self):
        class Trouble(Exception):
            retryable, retry_after_s, reason = True, 0.01, "pool_warming"
        client = SimpleNamespace(told=[], calls=0, reset_episode=lambda: None, close=lambda: None)
        client.policy = lambda config: setattr(client, "config", config)
        client.set_observation = lambda frames, state: client.told.append((frames, state))

        def act():
            client.calls += 1
            if client.calls == 1:
                raise Trouble
            share = lambda n: min(n, 48 - n) / 48 if client.calls > 2 else 0
            return {"q_l_chunk": [[share(n)] + HOME[1:7] for n in range(48)], "q_r_chunk": [[-share(n)] + HOME[1:7] for n in range(48)]}
        client.get_action = act
        out = io.BytesIO()
        Image.new("RGB", (640, 480), "red").save(out, "JPEG")
        self.see = None
        self.pair.cameras = lambda: (time.monotonic(), {v: out.getvalue()[:-2] + b"%d\xff\xd9" % time.monotonic_ns() for v in ("above", "wrist", "wrist2")})
        with patch.dict(sys.modules, dream=SimpleNamespace(__version__="1.1.35", DreamClient=lambda api_key: client, DreamServerError=Trouble)):
            brain = brains._make(dict(kind="dream", name="Dream", url="https://dreamlabs.example", model="dreamlabs/dream-1-beta", key="word"))
            stopped = threading.Event()
            threading.Timer(1.2, stopped.set).start()
            self.assertEqual(brain.run(self.hands, "", stopped, 20)["ended"], "stopped")
        self.assertEqual(client.config["embodiment"]["state"], {"right_arm": [0, 6], "right_gripper": [6, 7], "left_arm": [7, 13], "left_gripper": [13, 14]})
        frames, state = client.told[-1]
        self.assertEqual(set(frames), {"video.overhead", "video.wrist_l", "video.wrist_r"})
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(frames["video.overhead"]))).size, (640, 360))
        self.assertGreater(state["state.left_arm"][0], 0.05)
        self.assertLess(state["state.right_arm"][0], -0.05)
        self.assertGreater(len(client.told), 4)  # it goes on seeing while the arms move


if __name__ == "__main__":
    unittest.main()
