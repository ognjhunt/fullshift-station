"""Optional checks with the packages of a controller computer. Local connections only, no real arm or model.

    pip install i2rt==1.4.11 msgpack pillow "websockets>=15"
"""

import io
import logging
import os
import threading
import time
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

from station import intelligence, manufacturer, open_model
from station.pair import Pair
from station.yam import Gap, Yam
from .bench import unittest
from .test_two_arms import HOME, LIMITS, path

PROTOCOL = all(find_spec(name) for name in ("msgpack", "numpy", "PIL", "websockets"))
MAKER = all(find_spec(name) for name in ("i2rt", "mujoco"))


@unittest.skipUnless(PROTOCOL, "Optional packages of the model connection are not installed")
class Connection(unittest.TestCase):
    def serve(self, answer, about=None):
        """The same few messages as openpi's scripts/serve_policy.py."""
        import numpy as np
        from websockets.exceptions import ConnectionClosed
        from websockets.sync.server import serve

        self.asked, self.headers = [], []

        def handle(socket):
            self.headers.append(socket.request.headers.get("Authorization"))
            try:
                socket.send(open_model._pack(about or {"version": "tray-1"}))
                for message in socket:
                    self.asked.append(open_model._unpack(message))
                    # The first question is the warm-up, before any job.
                    first = len(self.asked) == 1
                    reply = {"actions": np.zeros((50, 14))} if first else answer(self.asked[-1])
                    if reply is not None:
                        socket.send(reply if isinstance(reply, str) else open_model._pack(reply))
            except ConnectionClosed:
                pass

        server = serve(handle, "127.0.0.1", 0, compression=None)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return "ws://127.0.0.1:%d" % server.socket.getsockname()[1]

    def sample(self):
        from PIL import Image

        data = io.BytesIO()
        Image.new("RGB", (640, 480), (250, 0, 0)).save(data, "JPEG")
        return intelligence.Observation(time.monotonic(), tuple(HOME), {"cam_high": data.getvalue()}, "Clean the table.", True)

    def test_the_question_and_the_answer(self):
        import numpy as np

        address = self.serve(lambda _: {"actions": np.array([HOME] * 50, dtype=np.float64), "server_timing": {"infer_ms": 9.5}})
        provider = open_model.OpenProvider(address, "test-only", "tray-1", 2, ["cam_high"])
        self.addCleanup(provider.close)
        rows = provider.predict(self.sample()).rows
        self.assertEqual((len(rows), rows[0]), (50, HOME))
        warm, asked = self.asked
        self.assertEqual((warm["images"]["cam_high"].max(), warm["prompt"]), (0, ""))
        self.assertEqual(set(asked), {"images", "state", "prompt"})
        self.assertEqual((asked["prompt"], asked["state"].tolist()), ("Clean the table.", HOME))
        picture = asked["images"]["cam_high"]
        self.assertEqual((picture.shape, picture.dtype.name), ((3, 224, 224), "uint8"))
        self.assertEqual(picture[:, 0, 100].tolist(), [0, 0, 0])
        self.assertGreater(picture[0, 112, 112], 240)
        self.assertEqual(self.headers, ["Api-Key test-only"])

    def test_another_model_gets_no_picture(self):
        address = self.serve(lambda _: None, {"version": "microwave-1"})
        with self.assertRaises(ValueError):
            open_model.OpenProvider(address, None, "tray-1", 1, ["cam_high"])
        self.assertEqual(self.asked, [])

    def test_errors_silence_and_nonsense_are_refused_in_time(self):
        import numpy as np

        for answer in ("Traceback: secret path", None, {"actions": np.full((50, 14), np.nan)}, {"actions": np.zeros(14)}, {}):
            with self.subTest(answer=type(answer).__name__):
                provider = open_model.OpenProvider(self.serve(lambda _, a=answer: a), None, "tray-1", 0.3, ["cam_high"])
                started = time.monotonic()
                with self.assertRaises(Exception) as caught:
                    provider.predict(self.sample())
                self.assertLess(time.monotonic() - started, 2)
                self.assertNotIn("secret", str(caught.exception))
                provider.close()


    def test_neither_a_proxy_nor_a_log_sees_the_key(self):
        address = self.serve(lambda _: None)
        proxies = {name: "http://127.0.0.1:9" for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy")}
        with patch.dict(os.environ, proxies), self.assertLogs(level="DEBUG") as log:
            logging.getLogger("any").debug("so that there is a line")
            open_model.OpenProvider(address, "test-only", "tray-1", 1, ["cam_high"]).close()
        self.assertEqual(self.headers, ["Api-Key test-only"])
        self.assertNotIn("test-only", str([line for line in log.output if "websockets.server" not in line]))


@unittest.skipUnless(MAKER, "The arm maker's SDK and simulator are not installed")
class Simulator(unittest.TestCase):
    """I2RT's own simulated YAMs in MuJoCo. They go exactly where they are told, so nothing here shows a grasp."""

    @classmethod
    def setUpClass(cls):
        cls.gap = Gap(gap=0.05)

    def arms(self):
        from i2rt.robots.get_robot import get_yam_robot

        arms = [get_yam_robot(sim=True) for _ in range(2)]
        for arm in arms:
            arm.command_joint_pos(HOME[:7])
            self.addCleanup(arm.close)
        return arms

    def test_the_makers_model_knows_when_the_arms_are_near(self):
        inward = lambda angle: [-angle, 1.5, 1.2, -0.3, 0, 0, 1, angle, 1.5, 1.2, -0.3, 0, 0, 1]
        self.assertTrue(self.gap(HOME))
        self.assertEqual([self.gap(inward(a)) for a in (0, 0.525, 0.55, 0.575, 1.2)], [True, True, False, False, False])
        self.assertEqual([self.gap(inward(a), 0.5) for a in (0.55, 0.575, 1.2)], [True, False, False])
        self.assertTrue(Gap(gap=0.05, right=(0, -1.2, 0))(inward(0.55)))
        # Across a table, facing each other, both reaching forward: side by side they would be far apart.
        ahead = [0, 1.5, 1.2, -0.3, 0, 0, 1] * 2
        self.assertTrue(self.gap(ahead))
        self.assertFalse(Gap(gap=0.05, right=(0.9, 0, 0), turn=180)(ahead))
        for wrong in (dict(gap=0), dict(gap=0.2), dict(gap=0.05, right=(0, 0, 0)), dict(gap=0.05, turn=200), dict(gap=0.05, gripper="other")):
            with self.assertRaises(ValueError):
                Gap(**wrong)
        real = [Yam(SimpleNamespace(get_robot_info=lambda kind=kind: dict(arm_type=kind, gripper_type="linear_4310")))
                for kind in ("yam", "yam", "big_yam")]
        self.assertTrue(self.gap.fits(real[:2]))
        self.assertFalse(self.gap.fits(real[1:]))

    def test_two_simulated_arms_do_a_job_and_never_count_as_real(self):
        left, right = self.arms()
        pair = Pair(Yam(left), Yam(right), cameras=lambda: (time.monotonic(), {}), interlock=lambda: True, apart=self.gap,
                    home=HOME, limits=LIMITS * 2, step=[0.15] * 14, max_age=0.6, rest=0.5).run()
        self.addCleanup(pair.close)
        self.assertEqual(manufacturer.state(left), "simulation")
        rows = path({1: 0.6, 6: 0.0}, {8: 0.6}, {}, step=0.05)
        time.sleep(0.05)
        self.assertTrue(pair.start("tray", "job-1", 1.8))
        self.assertTrue(pair.submit("job-1", 0, time.monotonic(), 30, rows))
        until, highest = time.monotonic() + 8, 0
        while pair.report()["phase"] == "running" and time.monotonic() < until:
            self.assertTrue(pair.renew("job-1", 1.8))
            highest = max(highest, float(right.get_joint_pos()[1]))
            time.sleep(0.02)
        told = pair.report()
        self.assertEqual((told["phase"], told["simulated"], pair.fault), ("completed", True, None))
        self.assertGreater(highest, 0.55)

    def test_arms_that_would_meet_are_stopped_before_they_move(self):
        left, right = self.arms()
        pair = Pair(Yam(left), Yam(right), cameras=lambda: (time.monotonic(), {}), interlock=lambda: True, apart=self.gap,
                    home=HOME, limits=LIMITS * 2, step=[0.15] * 14, max_age=0.6)
        self.assertTrue(pair.start("tray", "job-1", 1.8))
        meet = path({0: -1.0, 1: 1.5, 2: 1.2, 3: -0.3, 7: 1.0, 8: 1.5, 9: 1.2, 10: -0.3}, step=0.05)
        with patch.object(pair, "_send") as moved:
            self.assertFalse(pair.submit("job-1", 0, time.monotonic(), 30, meet))
        moved.assert_not_called()
        self.assertIn("too close", pair.fault)
        pair.free(confirmed=True)
