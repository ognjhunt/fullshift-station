"""No browser, network or optional Python packages needed."""
import json
import sys
import unittest
from unittest.mock import Mock

from pair import BENCH
sys.path.insert(0, str(BENCH))
from bounded import Target


class InspectorTests(unittest.TestCase):
    def test_only_an_exact_loopback_origin_may_open(self):
        for url in ("http://example.invalid:5199", "http://user@127.0.0.1:5110", "http://127.0.0.1:9/?k=secret",
                    "https://127.0.0.1:7000", "http://127.0.0.1"):
            with self.assertRaises(ValueError):
                Target(None, url, [])

    def setUp(self):
        self.tab = Target.__new__(Target)
        self.tab.session = "local"
        self.tab.answers = {}
        self.tab.base = "http://127.0.0.1:9183"
        self.tab.failures = []
        self.tab.post = Mock()

    def packet(self, method, session="local", **data):
        self.tab.receive(dict(sessionId=session, message=json.dumps(dict(method=method, params=data))))

    def test_control_is_scoped_no_extra_request_url_or_image_retained(self):
        self.packet("Fetch.requestPaused", requestId="1", request={"url": self.tab.base+"/api/run.photo?k=secret"})
        self.tab.post.assert_called_once_with("Fetch.continueRequest", {"requestId": "1"}, wait=False)
        self.packet("Fetch.requestPaused", requestId="2", request={"url": self.tab.base+"0/private?k=secret"})
        self.tab.post.assert_called_with("Fetch.failRequest", {"requestId": "2", "errorReason": "BlockedByClient"}, wait=False)
        self.assertEqual(self.tab.failures, ["Unexpected external request"])
        self.assertEqual(self.tab.answers, {})

    def test_slow_cpu_trial_applies_only_to_the_disposable_tab_before_navigation(self):
        for factor in (1, 4):
            self.tab.send = Mock(return_value={})
            self.tab.wait = Mock()
            self.tab.evaluate = Mock(return_value=False)
            self.tab.open(self.tab.base+"/open", "fixture", slowdown=factor)
            calls = [call.args[0] for call in self.tab.send.call_args_list]
            control = "Emulation.setCPUThrottlingRate"
            if factor == 1:
                self.assertNotIn(control, calls)
            else:
                self.assertLess(calls.index(control), calls.index("Page.navigate"))
                self.tab.send.assert_any_call(control, rate=factor)

    def test_local_http_errors_name_only_the_request_type(self):
        for path, kind in (("/open?k=secret", "entry"), ("/api/state?details=secret", "API"),
                           ("/files/secret/id/private.jpg", "picture"), ("/favicon.ico", "favicon"),
                           ("/?info=secret", "page"), ("/private/secret.js", "resource")):
            self.packet("Network.responseReceived", response={"status": 404, "url": self.tab.base+path})
            self.assertEqual(self.tab.failures.pop(), "HTTP 404 ("+kind+")")
        self.packet("Network.responseReceived", response={"status": 401, "url": self.tab.base+"0/open?k=secret"})
        self.assertEqual(self.tab.failures, ["HTTP 401"])
        self.assertEqual(self.tab.answers, {})

    def test_capture_failures_without_storing_bodies(self):
        self.packet("Network.responseReceived", session="other", response={"status": 500})
        self.packet("Network.responseReceived", response={"status": 200})
        self.assertFalse(self.tab.failures)
        self.packet("Network.responseReceived", response={"status": 503, "url": "private"})
        self.packet("Runtime.exceptionThrown", exceptionDetails="private")
        self.assertEqual(self.tab.failures, ["HTTP 503", "Page exception"])
        self.assertEqual(self.tab.answers, {})
