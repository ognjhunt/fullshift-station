"""No real device, web service, operator or motion. The SDK is replaced with timestamped fixture packets."""

import base64
import os
from importlib.util import find_spec
from unittest import TestCase, skipUnless
from unittest.mock import patch
from types import SimpleNamespace
import time

from . import test_workcell as fixtures
from station import files, hardware, production, qualification, checkin, fullshift
from station.files import Trouble, read_json, write_json


class Qualification(fixtures.Installation):
    def program(self):
        self.cameras("main")
        self.station.live["main"] = "on"
        with self.station.edit() as facts:
            facts["job"] = {"title": "Pack", "finished": "One part in the tray"}
        self.tick()
        self.parts = {
            "parts": {"tool": "tool A"},
            "limits": {"controller revision": "A"},
            "settings": {"program": "small tray"},
        }
        from .field_fixtures import commission
        commission(self.runner)
        self.device = production.Executor(
            self.runner,
            asset="Workcell-A",
            revision="v2",
            camera="main",
            crop=[0, 0, 1, 1],
            classes={"idle": [0, 0, 0], "pack": [225, 0, 0]},
            margin=30,
            tolerance=30,
            protected=lambda: True,
            read_setup=lambda: self.parts,
            start=self.fail,
            renew=self.fail,
            stop=self.fail,
        )
        self.device.tick()
        self.there = {"id": "local", "shifts": True, "key": "local-key"}
        self.wire = {"hardware": self.p["id"], "recipe": production.recipe(self.device.profile)}
        self.link = patch.object(fullshift, "link", return_value=self.there)
        self.link.start()
        self.addCleanup(self.link.stop)
        qualification.assign(self.station, self.there, {"inspectSetup": self.wire})

    def test_readbacks_and_motion_limits_are_bound_independent_of_serial(self):
        write_json(self.home / qualification.VIEWS, {"features": {"main": {"a": 123}}})
        self.program()
        self.assertEqual(
            production.recipe(dict(self.device.profile, asset="different", job="second")), self.wire["recipe"]
        )
        self.assertEqual(production.report(self.station)["asset"], "Workcell-A")
        self.assertTrue(production.report(self.station)["qualified"])
        self.assertFalse(self.station.memory.get("execution"))
        self.assertFalse(fullshift.setup(self.station)["sent"])
        self.parts["limits"]["controller revision"] = "B"
        self.device.tick()
        self.assertTrue(self.device.held)
        self.assertEqual(production.report(self.station)["state"], "held")
        self.assertEqual(self.device.count, 0)
        self.assertEqual(hardware.report(self.station)["problem"], "calibration")
        with self.assertRaises(Trouble):
            hardware.verify(self.station, {"id": self.p["id"], "confirmed": True})
        with self.assertRaises(Trouble):
            hardware.review_trial(self.station, {"id": self.p["id"]})

    def test_a_reference_edit_with_the_same_size_and_time_cannot_keep_the_old_layout(self):
        path = self.home / qualification.VIEWS
        write_json(path, {"features": {"main": {"a": 123}}})
        self.program()
        original = path.stat()
        received = hardware.reference(self.station)
        self.assertEqual(received["features"]["main"]["a"], 123)
        received["features"]["main"]["a"] = 456
        self.assertEqual(hardware.reference(self.station)["features"]["main"]["a"], 123)
        path.write_bytes(path.read_bytes().replace(b"123", b"321"))
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(hardware.reference(self.station), {})
        self.assertFalse(hardware.state(self.station)["saved"])
        self.assertFalse(hardware.state(self.station)["aligned"])
        self.assertFalse(production.setup_current(self.station))

    def test_replaced_reference_cannot_take_another_file_identity(self):
        self.replaced_reference()

    def test_replaced_reference_with_no_file_id_is_checked_again(self):
        metadata = files.metadata
        def anonymous(info):
            dev, _, *other = metadata(info)
            return dev, 0, *other
        with patch.object(files, "metadata", anonymous):
            self.replaced_reference()

    def replaced_reference(self):
        path = self.home / qualification.VIEWS
        write_json(path, {"features": {"main": {"a": 123}}})
        self.program()
        approved = self.home / "previous-views.json"
        path.replace(approved)
        write_json(path, {"features": {"main": {"a": 321}}})
        self.station.memory.pop("reference_cache", None)
        # Simulate a directory switch between the path check and opening it.
        # The earlier file is visible just at open, then the new file is back.
        first = True
        def previous(item, *args, **kwargs):
            nonlocal first
            if item == path and first:
                first = False
                item = approved
            return open(item, *args, **kwargs)
        with patch.object(files, "open", previous, create=True):
            self.assertEqual(hardware.reference(self.station), {})
        self.assertFalse(hardware.state(self.station)["saved"])
        self.assertFalse(production.setup_current(self.station))

    def test_mismatch_is_reported_without_authorization_or_camera_self_approval(self):
        write_json(self.home / qualification.VIEWS, {"features": {"main": {"a": 123}}})
        self.program()
        self.station.memory["inspection"]["recipe"] = "0" * 64
        self.assertFalse(production.report(self.station))
        self.assertEqual(hardware.report(self.station)["problem"], "program")
        self.assertEqual(hardware.reference(self.station), {})
        with self.assertRaises(Trouble):
            self.do("hardware.align", id=self.p["id"], role="main", save=True, jpeg="dummy")

    @skipUnless(find_spec("cv2"), "optional image worker")
    def test_portable_reference_is_matched_against_a_new_camera_and_changed_view_holds(self):
        import cv2
        import numpy as np

        def shot(dx):
            img = np.random.default_rng(3).integers(0, 200, size=(480, 640), dtype=np.uint8)
            return base64.b64encode(cv2.imencode(".jpg", np.roll(img, dx, axis=1))[1]).decode()

        self.cameras("main")
        self.station.live["main"] = "on"

        def align(jpeg, **params):
            return self.do("hardware.align", id=self.p["id"], role="main", jpeg=jpeg, **params)

        self.assertTrue(align(shot(1), first=shot(0), save=True)["matched"])
        qualification.export_reference(self.home)
        self.assertNotIn("approval", read_json(self.home / qualification.VIEWS))
        (self.home / "alignment.json").unlink()
        self.program()
        self.assertEqual(hardware.report(self.station)["aligned"], [])
        self.assertTrue(align(shot(2), save=False)["matched"])
        self.tick(SimpleNamespace(receive=lambda: fixtures.packet(timestamp=12.1)))
        self.device.tick()
        self.assertEqual(hardware.report(self.station)["aligned"], ["main"])
        self.assertTrue(hardware.report(self.station)["verified"])
        self.assertEqual(fullshift.step(self.station), "hardware")
        qualification.assign(
            self.station,
            self.there,
            {"oneTest": dict(self.wire, qualified=True, asset="Workcell-A", setup=1)},
        )
        self.assertEqual(fullshift.step(self.station), "watch")
        self.assertTrue(production.setup_current(self.station))
        with self.assertRaises(Trouble):
            align(shot(0), first=shot(1), save=True)
        self.assertFalse(align(shot(55), save=False)["matched"])
        # A real adapter ticks continuously while the camera worker compares views.
        self.tick(SimpleNamespace(receive=lambda: fixtures.packet(timestamp=12.2)))
        self.device.tick()
        self.assertEqual(hardware.report(self.station)["problem"], "views")
        self.assertFalse(production.setup_current(self.station))
        self.assertFalse(production.state(self.station)["allowed"])
        self.assertFalse((self.home / "alignment.json").exists())


class LocalStart(TestCase):
    def test_one_explicit_guard_confirmation_tied_to_the_actual_test(self):
        local = {"guard": True, "ready": True, "cycle": 0, "setup": 1, "link": "site"}
        station = SimpleNamespace(memory={"local_shift": local})
        link = {"id": "site", "shifts": True, "key": "secret"}
        body = {"op": "start", "confirm": True, "cycle": 0}
        with (
            patch.object(fullshift, "link", return_value=link),
            patch.object(checkin, "check_in"),
            patch.object(fullshift, "ask", return_value=(200, {"ok": True, "start": 1})) as post,
        ):
            with self.assertRaises(Trouble):
                checkin.local_shift(station, dict(body, guard=True))
            checkin.remember_test(station, link, {"state": "ready", "text": "test", "key": "1-1-0"})
            with self.assertRaises(Trouble):
                checkin.local_shift(station, body)
            post.assert_not_called()
            checkin.local_shift(station, dict(body, guard=True))
            self.assertEqual(
                post.call_args.args[3],
                {"op": "start", "setup": 1, "cycle": 0, "guard": True, "check": "1-1-0"},
            )
            local.update(guard=False, cycle=1)
            checkin.remember_test(station, link, {"state": "passed", "text": "ready"})
            checkin.local_shift(station, dict(body, cycle=1))
            self.assertEqual(post.call_args.args[3], {"op": "start", "setup": 1, "cycle": 1})

    def test_planned_end_withdraws_run_lease_even_if_the_browser_never_ends_it(self):
        s = SimpleNamespace(memory={"production": {"seen": time.monotonic()}, "shift_end": time.time() - 1})
        with (
            patch.object(production, "read", return_value=None),
            patch.object(production, "check", return_value=False),
            patch.object(production, "write_json") as write,
        ):
            s.home = __import__("pathlib").Path(".")
            production.guard(s)
            self.assertNotIn("production", s.memory)
            self.assertEqual(write.call_args.args[1], {})
            self.assertIn("Scheduled time", s.memory["control_note"])
