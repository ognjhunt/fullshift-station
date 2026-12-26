"""A check is an observation. No startup path can approve a missing result."""
import os
import time
from unittest.mock import patch

from .bench import Bench, api
from station import hardware, robot_check, vendor_report
from station.files import read_json


class AutomaticChecks(Bench):
    def setUp(self):
        super().setUp()
        env = patch.dict(os.environ, FULLSHIFT_MANAGED_JOB="FS-001122334455")
        env.start()
        self.addCleanup(env.stop)
        self.kit = {"id":"HW-123456ABCDEF", "name":"Work cell", "driver":"vendor",
                    "views":["main"], "armCount":2}
        hardware.assign(self.station, self.kit)

    def answer(self, units, **changes):
        result = dict(connected=True, simulated=False, fault=False, calibrated=all(units),
                      arm_results=units, connection="local")
        result.update(changes)
        vendor_report.publish(self.station.home, self.kit, **result)
        hardware.check_reply(self.station)

    def test_one_read_per_cycle_and_no_new_request_after_a_fault(self):
        request = self.station.home / robot_check.REQUEST
        hardware.check_reply(self.station)
        first = read_json(request)
        self.assertEqual(first["id"], self.kit["id"])
        self.assertFalse(hardware.state(self.station)["verified"])
        self.answer([True, False])
        self.assertFalse(hardware.state(self.station)["verified"])
        self.answer([True, True])
        self.assertTrue(hardware.state(self.station)["verified"])
        self.answer([True, True], fault=True)
        self.assertFalse(hardware.state(self.station)["verified"])
        self.answer([True, True])
        self.assertFalse(hardware.state(self.station)["verified"])
        self.assertEqual(first, read_json(request))
        self.station.memory.update(cycle=1, shift_end=time.time()+60)
        hardware.check_reply(self.station)
        self.assertEqual(first, read_json(request))
        self.station.memory["shift_end"] = 0
        hardware.check_reply(self.station)
        self.assertNotEqual(first["token"], read_json(request)["token"])
        self.assertEqual(1, hardware.state(self.station)["cycle"])

    def test_no_background_or_diagnostic_request(self):
        api.running.pages.clear()
        hardware.check_reply(self.station)
        self.assertFalse(robot_check.current(self.station.memory))
        api.running.pages["one"] = time.monotonic()
        hardware.assign(self.station, dict(self.kit, driver="nexarm", armCount=1, movement="diagnostic"))
        with patch.object(hardware, "local") as local:
            hardware.check_reply(self.station)
            local.assert_not_called()
        self.assertFalse(robot_check.current(self.station.memory))

    def test_timeout_requires_explicit_recheck(self):
        hardware.check_reply(self.station)
        self.station.memory["robot_check"]["started"] -= 60
        self.answer([True, True])
        self.assertFalse(hardware.report(self.station)["verified"])
        self.do("hardware.check", id=self.kit["id"])
        self.assertTrue(hardware.report(self.station)["verified"])
