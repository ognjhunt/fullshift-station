"""Optional offline contract with the installed, pinned SDK. No credentials, requests, devices or real actions."""

import socket
import time
import unittest
from importlib.metadata import PackageNotFoundError, version
from types import SimpleNamespace
from unittest.mock import patch

from station import dream_control, intelligence

try:
    AVAILABLE = version("dreamlabs-client") == dream_control.SDK
except PackageNotFoundError:
    AVAILABLE = False


@unittest.skipUnless(AVAILABLE, "Optional Dream Labs controller SDK is not installed")
class Adapter(unittest.TestCase):
    def test_one_arm_request_through_installed_sdk_with_transport_replaced(self):
        self.check_policy(1)

    def test_one_request_for_a_coordinated_pair(self):
        self.check_policy(2)

    def check_policy(self, arms):
        import dream
        from dream import facade
        from dream.client import PolicyClient

        schema = dict(
            state={"right_arm": {"shape": [6]}, "right_gripper": {"shape": [1]}},
            video={"overhead": {}},
            action={"q_r_chunk": {"shape": [8, 7]}},
        )
        if arms == 2:
            schema["state"].update(left_arm={"shape": [6]}, left_gripper={"shape": [1]})
            schema["action"]["q_l_chunk"] = {"shape": [8, 7]}
        profile = SimpleNamespace(
            api_key=None, platform_url="https://platform.invalid", gateway_url="https://gateway.invalid"
        )
        with (
            patch.object(socket.socket, "connect", side_effect=AssertionError("Network prohibited")) as network,
            patch.object(facade._credentials, "load", return_value=profile),
            patch.object(dream.DreamClient, "_embodiment_config_for", return_value=schema),
            patch.object(dream.DreamClient, "_trained_inputs_for", return_value=None),
            patch.object(
                dream.DreamClient, "_new_recording", side_effect=AssertionError("No recording")
            ) as recorder,
            patch.object(
                PolicyClient, "_post", return_value={"q_r_chunk": [[0.001] * 7 for i in range(8)]}
            ) as transport,
        ):
            client = dream_control._open("offline-fixture", "example/sort-v1", 20, 5, 0.6)
            if arms == 2:
                transport.return_value["q_l_chunk"] = [[0.011] * 7 for _ in range(8)]
            provider = dream_control.DreamProvider(client, arms)
            try:
                sample = intelligence.Observation(
                    time.monotonic(),
                    (0.01,) * 7 * (arms-1) + (0,) * 7,
                    {"overhead": b"\xff\xd8sample\xff\xd9"},
                    "Sort one red piece.",
                    True,
                )
                prediction = provider.predict(sample)
                rows = intelligence.bounded(prediction.rows, sample.state, [(-1, 1)] * 7 * arms, [0.1] * 7 * arms, 5)
                self.assertEqual((len(rows), len(rows[0])), (5, 7 * arms))
                self.assertIsNone(prediction.micro_usd)
                sent = transport.call_args.args[0]
                keys = {"state.right_arm", "state.right_gripper", "video.overhead", "prompt"}
                if arms == 2:
                    keys.update({"state.left_arm", "state.left_gripper"})
                    self.assertAlmostEqual(rows[0][0], 0.011)
                    self.assertAlmostEqual(rows[0][-1], 0.001)
                self.assertEqual(set(sent), keys)
                transport.assert_called_once()
                self.assertEqual(sent["prompt"], sample.instruction)
                self.assertEqual(len(sent["video.overhead"]), 1)
                transport.return_value = {"q_r_chunk": [[0] * 6]}
                with self.assertRaises(dream.DreamActionError):
                    provider.predict(sample)
            finally:
                provider.close()
            recorder.assert_not_called()
            network.assert_not_called()
