"""The AI as a web address: what goes out, what comes back, and what happens when it goes wrong. No arms, no real AI."""

import json
import os
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from station import agent, brains, fullshift
from station.brains import Chat
from station.files import Trouble, write_json

PICTURE = b"\xff\xd8picture\xff\xd9"


def says(content=None, *calls):
    return {"choices": [{"message": {"role": "assistant", "content": content, "tool_calls": [
        {"id": f"c{n}", "type": "function", "function": {"name": name, "arguments": given if isinstance(given, str) else json.dumps(given)}}
        for n, (name, given) in enumerate(calls)]}}], "usage": {"prompt_tokens": 9, "completion_tokens": 1}}


class Hands:
    """Only remembers what it was asked."""

    def __init__(self):
        self.result, self.asked, self.notes = None, [], []

    def note(self, **event):
        self.notes.append(event)

    def call(self, name, given):
        self.asked.append((name, given))
        if name == "finish":
            self.result = given
            return ["Done."], False
        return (["left hand: here", "above:", PICTURE], False) if name in ("look", "move") else (["Words"], False)


class Brain(unittest.TestCase):
    def setUp(self):
        self.answers, self.got, self.stopped, test = [], [], threading.Event(), self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                test.got.append((self.path, self.headers.get("Authorization"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                answer = test.answers.pop(0)
                status, body = answer if isinstance(answer, tuple) else (200, answer)
                if callable(body):
                    body = body()
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "http://127.0.0.1:9/elsewhere")
                self.end_headers()
                self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

            def log_message(self, *_):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.hands, self.url = Hands(), f"http://127.0.0.1:{server.server_port}/v1"

    def run_it(self, *answers, seconds=20, key="secret"):
        self.answers = list(answers)
        return Chat(self.url, "some-model", key).run(self.hands, "THE JOB", self.stopped, seconds)

    def test_look_move_finish(self):
        found = self.run_it(says("I look.", ("look", {})), says(None, ("where", {"view": "above"}), ("move", {"steps": []})),
                            says(None, ("finish", {"done": True, "note": "ok"})))
        self.assertEqual(found, {"ended": "finished", "tokens": [27, 3], "calls": 3})
        self.assertEqual([name for name, _ in self.hands.asked], ["look", "where", "move", "finish"])
        self.assertEqual(self.hands.notes, [{"kind": "says", "text": "I look."}])
        path, key, first = self.got[0]
        self.assertEqual((path, key, first["model"]), ("/v1/chat/completions", "Bearer secret", "some-model"))
        self.assertEqual([t["function"]["name"] for t in first["tools"]], ["job", "look", "where", "move", "ask", "finish"])
        last = self.got[-1][2]["messages"]
        self.assertEqual([m["role"] for m in last], ["user", "assistant", "tool", "user", "assistant", "tool", "tool", "user"])
        self.assertEqual(last[3]["content"], "(older pictures)")  # only the newest are sent again
        self.assertEqual([p["type"] for p in last[-1]["content"]], ["text", "image_url"])
        self.assertTrue(last[-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,/9"))

    def test_responses_only_for_the_two_openai_controllers(self):
        entry = dict(kind="chat", url="https://api.openai.com/v1/", name="Test", key="", think="low")
        for model in ("gpt-6.3-astra", "gpt-6.2-sol"):
            client = brains._make(dict(entry, model=model))
            self.assertEqual(client.url, "https://api.openai.com/v1/responses")
            self.assertEqual(client._body([], [])["reasoning"], {"effort": "low"})
            other = brains._make(dict(entry, url=self.url, model=model))
            self.assertEqual(other.url, self.url + "/chat/completions")
        self.assertEqual(brains._make(dict(entry, model="other")).url, entry["url"] + "chat/completions")

    def test_responses_images_tools_and_usage(self):
        def reply(n, name, args):
            return dict(status="completed", output=[
                dict(type="reasoning", encrypted_content=f"opaque{n}", summary=[]),
                dict(type="function_call", call_id=f"call{n}", name=name, arguments=json.dumps(args))],
                usage=dict(input_tokens=100, output_tokens=20, input_tokens_details=dict(cached_tokens=60),
                           output_tokens_details=dict(reasoning_tokens=5)))

        client = brains.Responses(self.url, "gpt-6.3-astra", "secret", think="low")
        self.answers = [reply(1, "look", {}), reply(2, "look", {}), reply(3, "finish", {"done": False, "note": "stop"})]
        found = client.run(self.hands, "THE JOB", self.stopped, 20)
        self.assertEqual(found, dict(ended="finished", tokens=[300, 60], calls=3, cached=180))
        path, key, body = self.got[-1]
        self.assertEqual((path, key, body["store"]), ("/v1/responses", "Bearer secret", False))
        self.assertEqual(body["include"], ["reasoning.encrypted_content"])
        self.assertEqual(body["tools"][1]["name"], "look")
        self.assertIs(body["tools"][1]["strict"], False)
        items = body["input"]
        self.assertEqual(items[1]["encrypted_content"], "opaque1")
        self.assertEqual(items[3], dict(type="function_call_output", call_id="call1", output="left hand: here\nabove:"))
        self.assertEqual(items[4]["content"], "(older pictures)")
        self.assertEqual([p["type"] for p in items[-1]["content"]], ["input_text", "input_image"])
        self.assertNotIn("opaque", json.dumps(found))
        self.assertEqual(client._body([dict(role="user", content="new")], [])["input"], [dict(role="user", content="new")])

    def test_responses_never_runs_an_incomplete_tool_call(self):
        self.answers = [dict(status="incomplete", output=[dict(type="function_call", name="move", arguments="{}")])]
        client = brains.Responses(self.url, "gpt-6.2-sol")
        self.assertEqual(client.run(self.hands, "THE JOB", self.stopped, 20)["ended"], "failed")
        self.assertEqual(self.hands.asked, [])
        self.assertNotIn("reasoning", self.got[0][2])

    def test_the_tools_name_the_cameras_of_this_robot(self):
        names = lambda: self.got[-1][2]["tools"][2]["function"]["parameters"]["properties"]["view"]["enum"]
        self.run_it(says(None, ("finish", {})))
        self.assertEqual(names(), ["above", "wrist", "wrist2"])
        self.hands.result, self.hands.tools = None, agent.tools(("above", "side"))
        self.run_it(says(None, ("finish", {})))
        self.assertEqual(names(), ["above", "side"])

    def test_how_long_it_thinks_and_what_that_costs(self):
        answer = says(None, ("finish", {}))
        answer["usage"].update(total_tokens=60, prompt_tokens_details={"cached_tokens": 4})  # Google counts what it thought only here
        self.answers = [answer]
        found = Chat(self.url, "m", think="low").run(self.hands, "THE JOB", self.stopped, 20)
        self.assertEqual((self.got[0][2]["reasoning_effort"], found["tokens"]), ("low", [9, 51]))
        self.assertAlmostEqual(brains.cost({"million": [1, 5], "cached": .1}, found, 1) * 1e6, 5 + 4 * .1 + 51 * 5)
        self.assertAlmostEqual(brains.cost({"million": [1, 5]}, found, 1) * 1e6, 9 + 51 * 5)
        self.hands.result = None
        self.run_it(says(None, ("finish", {})))
        self.assertNotIn("reasoning_effort", self.got[-1][2])
        self.assertIn("additionalProperties", json.dumps(self.got[-1][2]))
        self.hands.result, self.hands.points, self.answers = None, lambda way: None, [says(None, ("finish", {}))]
        Chat(self.url, "m", points="yx1000").run(self.hands, "THE JOB", self.stopped, 20)
        self.assertNotIn("additionalProperties", json.dumps(self.got[-1][2]))  # a word that Google refuses
        with tempfile.TemporaryDirectory() as home:
            entry = dict(name="A", kind="chat", url="https://an.ai/v1", model="m", think="low", points="yx1000")
            brains.keep(home, entry)
            self.assertEqual((brains.current(home).think, brains.current(home).points), ("low", "yx1000"))
            for wrong in (dict(entry, think="a lot"), dict(entry, points="xy")):
                self.assertRaises(Trouble, brains.keep, home, wrong)

    def test_what_google_signs_goes_back_as_it_came(self):
        """Without the signature the next question is refused with 400 (ai.google.dev/gemini-api/docs/generate-content/thought-signatures)."""
        mark = {"google": {"thought_signature": "SIG"}}
        first = says(None, ("where", {}), ("look", {}))
        first["choices"][0]["message"]["tool_calls"][0].update(id="", extra_content=mark)
        self.run_it(first, says(None, ("finish", {})))
        _, said, *answers, pictures = self.got[-1][2]["messages"]
        self.assertEqual(said["tool_calls"][0]["extra_content"], mark)
        self.assertNotIn("content", said)
        self.assertEqual([one["tool_call_id"] for one in answers], [one["id"] for one in said["tool_calls"]])
        self.assertTrue(all(one["tool_call_id"] and one["name"] in ("where", "look") for one in answers))

    def test_google_in_its_own_format(self):
        def gives(*parts, **more):
            return {"candidates": [{"content": {"role": "model", "parts": list(parts)}}],
                    "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 1, "thoughtsTokenCount": 5, "cachedContentTokenCount": 4}, **more}
        look = {"functionCall": {"name": "look", "args": {}, "id": "a1"}, "thoughtSignature": "SIG"}
        where = {"functionCall": {"name": "where", "args": {"view": "above"}}}
        self.answers = [gives({"text": "I look."}, look, where), gives(), gives({"functionCall": {"name": "finish", "args": {"done": False, "note": ""}}})]
        self.hands.points = lambda way: None
        found = brains.Gemini(self.url, "gemini-x", "secret", think="low", points="yx1000").run(self.hands, "THE JOB", self.stopped, 20)
        self.assertEqual((found["ended"], found["tokens"], found["cached"], self.hands.notes), ("finished", [27, 18], 12, [{"kind": "says", "text": "I look."}]))
        path, bearer, body = self.got[1]
        self.assertEqual((path, bearer), ("/v1/models/gemini-x:generateContent", None))
        asked, said, answered = body["contents"]
        self.assertEqual((asked, said["role"], said["parts"][:2]), ({"role": "user", "parts": [{"text": "THE JOB"}]}, "model", [{"text": "I look."}, look]))
        self.assertEqual([next(iter(part)) for part in answered["parts"]], ["functionResponse"] * 2 + ["text", "inlineData"])
        self.assertEqual([part["functionResponse"]["id"] for part in answered["parts"][:2]], ["a1", said["parts"][2]["functionCall"]["id"]])
        self.assertEqual(body["generationConfig"]["thinkingConfig"], {"thinkingLevel": "low"})
        self.assertNotIn("additionalProperties", json.dumps(body))
        self.assertEqual([one["role"] for one in self.got[2][2]["contents"]], ["user", "model", "user", "model", "user"])  # one that said nothing is asked to go on
        self.hands.result = None
        for answer, why in ((gives(candidates=[], promptFeedback={"blockReason": "OTHER"}), "gave no answer: OTHER"), ([], "usual form"),
                            ((400, b'[{"error": {"code": 400, "message": "API key not valid."}}]'), "answered 400: API key not valid.")):
            self.answers = [answer]
            self.assertIn(why, brains.Gemini(self.url, "gemini-x").run(self.hands, "THE JOB", self.stopped, 20)["why"])
        with tempfile.TemporaryDirectory() as home:
            brains.keep(home, dict(name="G", kind="gemini", url="https://an.ai/v1beta", model="gemini-x", think="low", points="yx1000"))
            self.assertIsInstance(brains.current(home), brains.Gemini)
            self.assertRaises(Trouble, brains.keep, home, dict(name="G", kind="gemini", url="https://an.ai/v1beta", model="a/b"))

    def test_an_ai_that_only_talks_is_asked_once_to_go_on(self):
        self.assertEqual(self.run_it(says("Hello"), says("Still talking"))["ended"], "ended")
        self.assertIn("Call finish", self.got[1][2]["messages"][-1]["content"])

    def test_arguments_that_are_no_json_go_back_as_a_refusal(self):
        bad = ["{oops", '{"x": NaN}', '{"x": 1e999}', '{"x": %s}' % ("9" * 400), "[" * 100_000, '{"x": "%s"}' % ("y" * 20_000)]
        self.run_it(says(None, *(("move", one) for one in bad)), says(None, ("finish", {"done": False, "note": ""})))
        self.assertEqual(self.hands.asked[: len(bad)], [("move", None)] * len(bad))
        self.hands.result = None
        shaped = says(None, ("move", ""))
        shaped["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = {"already": "an object"}
        self.run_it(shaped, says(None, ("finish", {"done": False, "note": ""})))
        self.assertEqual(self.hands.asked[-2], ("move", None))

    def test_a_flood_of_calls_ends_with_the_try(self):
        self.hands.call = lambda name, given: (self.hands.asked.append(name), time.sleep(0.1), (["Words"], False))[-1]
        threading.Timer(0.5, self.stopped.set).start()
        self.assertEqual(self.run_it(says(None, *[("look", {})] * 300))["ended"], "stopped")
        self.assertLess(len(self.hands.asked), 9)

    def test_an_answer_that_only_drips_is_not_waited_for(self):
        def drip():
            time.sleep(0.2)
            return b" "
        class Slow:
            read = staticmethod(lambda most: [drip() for _ in range(40)] and b"{}")
            __enter__ = lambda self: self
            __exit__ = lambda self, *_: None
        begun = time.monotonic()
        with patch.object(brains, "_open", return_value=Slow()):
            found = self.run_it(seconds=1)
        self.assertIn("too long", found["why"])
        self.assertTrue(found["away"])  # a line that went dead looks just like this, so somebody has to look at the internet
        self.assertLess(time.monotonic() - begun, 2.5)

    def test_what_stays_on_this_computer_does_not_go_through_a_proxy(self):
        with patch.dict(os.environ, http_proxy="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9"):
            self.assertEqual(self.run_it(says(None, ("finish", {"done": False, "note": ""})))["ended"], "finished")

    def test_a_busy_computer_is_asked_again_and_a_refusal_is_not(self):
        with patch.object(brains, "AGAIN", (0, 0, 0, 0)):
            self.assertEqual(self.run_it((503, b"busy"), (429, b"slow"), says(None, ("finish", {})))["ended"], "finished")
            self.hands.result = None
            found = self.run_it((401, b"wrong key secret"))
        self.assertEqual((found["ended"], len(self.answers)), ("failed", 0))
        self.assertEqual(found["why"], "The AI's computer answered 401: wrong key (key)")
        self.assertNotIn("secre", self.run_it((401, b"x" * 196 + b"secret"))["why"])

    def lost(self, times, *answers, **more):
        """The line is gone for the next `times` questions after the first answer. How it ended, and how often it was asked."""
        opens, asked = brains._open, []

        def one(request, wait):
            asked.append(request)
            if 1 < len(asked) < 2 + times:
                raise urllib.error.URLError(OSError(54, "Connection reset by peer"))
            return opens(request, wait)
        with patch.object(brains, "_open", one):
            return self.run_it(says(None, ("look", {})), *answers, **more), len(asked)

    def test_a_line_that_is_gone_for_a_moment_does_not_end_the_job(self):
        """The arm stands out there then, and somebody would have to bring it back and begin anew."""
        with patch.object(brains, "AGAIN", (.01,) * 4):
            found, asked = self.lost(4, says(None, ("finish", {})))
            self.assertEqual((found["ended"], asked), ("finished", 6))
            self.hands.result = None
            found, asked = self.lost(99)
            self.assertEqual((found["ended"], asked), ("failed", 6))
            self.assertIn("Connection reset", found["why"])

    def test_stop_and_the_end_of_the_time_end_that_patience_too(self):
        with patch.object(brains, "AGAIN", (.4,) * 4):
            threading.Timer(.6, self.stopped.set).start()
            found, asked = self.lost(99)
            self.assertEqual(found["ended"], "stopped")
            time.sleep(.6)  # and nobody goes on asking behind its back
            self.assertLessEqual(asked, 3)
            self.stopped.clear()
            begun = time.monotonic()
            self.assertIn("too long", self.lost(99, seconds=1)[0]["why"])
            self.assertLess(time.monotonic() - begun, 2)

    def test_an_empty_account_is_not_asked_again(self):
        with patch.object(brains, "_open", wraps=brains._open) as asked:
            self.assertIn("depleted", self.run_it((429, b'{"error": {"message": "Your prepayment credits are depleted."}}'))["why"])
        self.assertEqual(asked.call_count, 1)

    def test_a_line_that_breaks_off_for_a_moment_ends_nothing(self):
        def broken():
            raise SystemExit  # the line is cut, and no answer has come
        with patch.object(brains, "AGAIN", (0, 0, 0, 0)):
            self.assertEqual(self.run_it((200, broken), says(None, ("finish", {})))["ended"], "finished")
            self.hands.result = None
            found = self.run_it((200, broken), (200, broken))  # before anything has moved it is said soon that the internet is gone
        self.assertEqual((found["ended"], len(self.answers), len(self.got)), ("failed", 0, 4))

    def test_a_line_that_is_cut_while_it_is_being_made_is_tried_again_and_a_wrong_certificate_is_not(self):
        real, wrong = brains._open, []
        with patch.object(brains.time, "sleep"), patch.object(brains, "_open", lambda *more: (_ for _ in ()).throw(urllib.error.URLError(wrong.pop())) if wrong else real(*more)):
            wrong.append(ssl.SSLEOFError(8, "UNEXPECTED_EOF_WHILE_READING"))
            self.assertEqual(self.run_it(says(None, ("finish", {})))["ended"], "finished")
            self.hands.result = None
            wrong.append(ssl.SSLCertVerificationError(1, "certificate verify failed"))
            self.assertEqual(self.run_it(says(None, ("finish", {})))["ended"], "failed")

    def test_pictures_and_key_follow_no_redirect(self):
        self.assertIn("302", self.run_it((302, b""))["why"])

    def test_nonsense_ends_it_plainly(self):
        for body in (b"<html>", {}, {"choices": []}, {"choices": [{"message": "x"}]}, {"choices": [{"message": {"tool_calls": [{}]}}]}, []):
            found = self.run_it(body)
            self.assertEqual(found["ended"], "failed", body)

    def test_stop_and_time_do_not_wait_for_a_slow_answer(self):
        def slow():
            time.sleep(3)
            return says("late")
        threading.Timer(0.3, self.stopped.set).start()
        begun = time.monotonic()
        self.assertEqual(self.run_it(slow)["ended"], "stopped")
        self.assertLess(time.monotonic() - begun, 1)
        self.stopped.clear()
        found = self.run_it(slow, seconds=1)
        self.assertEqual(found["ended"], "failed")
        self.assertLess(time.monotonic() - begun, 4)

    def test_only_an_encrypted_address_or_this_computer(self):
        for url in ("http://ai.example/v1", "https://user:word@ai.example/v1", "https://ai.example/v1?key=x", "ftp://x", "", None):
            with self.assertRaises(ValueError, msg=url):
                Chat(url, "m")
        for model, key in (("", ""), ("m", "with space"), ("m", "line\nbreak")):
            with self.assertRaises(ValueError):
                Chat("https://ai.example/v1", model, key)
        Chat("https://ai.example/v1", "m", "k")


class Choice(unittest.TestCase):
    """Which AI a robot uses. The Office says so; here it is a pretend one."""

    ONE = dict(name="First", kind="chat", url="https://one.example/v1", model="big", key="word-1", price={"million": [2, 10]})

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def test_another_ai_takes_its_place_and_brings_its_price(self):
        self.assertIsNone(brains.current(self.home))
        brains.keep(self.home, self.ONE)
        self.assertEqual((brains.current(self.home).name, brains.current(self.home).key), ("First", "word-1"))
        self.assertEqual(brains.cost(brains.price(self.home), {"tokens": [1_000_000, 100_000]}, 60), 3.0)
        if os.name == "posix":  # Windows has no such marks: there the person's own folder is private
            self.assertEqual((self.home / brains.FILE).stat().st_mode & 0o77, 0)
        brains.keep(self.home, dict(name="Ours", kind="openpi", url="wss://two.example", model="arms-7", price={"hour": 1.5}))
        self.assertIsInstance(brains.current(self.home), brains.Movement)
        self.assertEqual(brains.cost(brains.price(self.home), {}, 1800), 0.75)
        brains.keep(self.home, None)
        self.assertIsNone(brains.current(self.home))

    def test_what_cannot_work_changes_nothing(self):
        brains.keep(self.home, self.ONE)
        for change in (dict(kind="magic"), dict(url="http://one.example"), dict(url=None), dict(model=""), dict(key="two words"),
                       dict(price={"million": [1]}), dict(price={"hour": -1}), dict(price=[3]), dict(kind="openpi"),
                       dict(kind="act", url="https://one.example/?key=x"), dict(kind="dream", key="")):
            with self.assertRaises(Trouble, msg=change):
                brains.keep(self.home, {**self.ONE, **change})
        for nonsense in ([], "x", {}):
            with self.assertRaises(Trouble):
                brains.keep(self.home, nonsense)
        self.assertEqual(brains.current(self.home).name, "First")

    def test_the_office_decides_and_silence_changes_nothing(self):
        self.assertFalse(brains.ask_office(self.home, "ready", []))  # not paired: nobody is asked
        write_json(self.home / ".fullshift.json", {"key": "a" * 64 + ".b"}, private=True)
        tries = [dict(id="1", ai="First", right=True, note="private words", seconds=9), dict(id="2", seconds=1), dict(id="3", right=False, practice=True)]
        with patch.object(fullshift, "ask", return_value=(200, {"ai": self.ONE})) as asked:
            self.assertTrue(brains.ask_office(self.home, "ready", tries))
        method, path, key, body = asked.call_args.args
        self.assertEqual((path, key, body["using"], [t["id"] for t in body["tries"]]), ("/robot", "a" * 64 + ".b", None, ["1"]))
        self.assertNotIn("private words", json.dumps(body))
        for answer in (dict(side_effect=fullshift.Away("x")), dict(return_value=(200, {})),
                       dict(return_value=(200, {"ai": {"name": "bad"}}))):
            with patch.object(fullshift, "ask", **answer):
                self.assertFalse(brains.ask_office(self.home, "ready", tries))
            self.assertEqual(brains.current(self.home).name, "First")


if __name__ == "__main__":
    unittest.main()
