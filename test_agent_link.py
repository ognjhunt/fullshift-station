import base64
import io
import json
import queue
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

import agent_link

HERE = Path(__file__).resolve().parent
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}


def tool(name, run, fields=None, reads_only=True, person=False):
    return dict(name=name, title=name.title(), description="An example.", input=fields or {}, reads_only=reads_only,
                person=person, run=run)


CAMERA = {"camera": {"type": "string", "enum": ["overhead", "side"], "description": "Which camera", "required": True},
          "count": {"type": "integer", "description": "How many"}}


def png(path, width=40, height=30, noise=False):
    raw = b"".join(b"\0" + bytes((x * y * 7919 + x) % 251 if noise else 0 for x in range(width * 3)) for y in range(height))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 0)) + chunk(b"IEND", b""))
    return path


class Program:
    """An agent program on the other end of a running server."""

    def __init__(self, tools, older=False):
        self.inbox, self.outbox, self.older, self.ids = queue.Queue(), queue.Queue(), older, 0
        self.thread = threading.Thread(target=agent_link.serve, args=(tools,), daemon=True,
                                       kwargs=dict(read=lambda most: self.inbox.get(), write=self.outbox.put))
        self.thread.start()
        if older:
            self.ask("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "t", "version": "1"})
            self.send(jsonrpc="2.0", method="notifications/initialized")

    def send(self, **message):
        self.inbox.put(json.dumps(message).encode() + b"\n")

    def start(self, method, number=None, **params):
        self.ids += 1
        number = self.ids if number is None else number
        self.send(jsonrpc="2.0", id=number, method=method, params=params if self.older else dict(params, _meta=META))
        return number

    def next(self):
        return json.loads(self.outbox.get(timeout=2))

    def ask(self, method, **params):
        number, answer = self.start(method, **params), self.next()
        assert answer["id"] == number, answer
        return answer

    def use(self, name, **arguments):
        return self.ask("tools/call", name=name, arguments=arguments)["result"]

    def close(self):
        self.inbox.put(b"")
        self.thread.join(2)
        return not self.thread.is_alive()


def talk(lines, tools=()):
    """Send raw lines and read everything that comes back until the server ends."""
    out = []
    agent_link.serve(list(tools), read=io.BytesIO(b"".join(lines)).readline, write=out.append)
    return [json.loads(line) for line in out]


class Protocol(unittest.TestCase):
    def program(self, *tools, older=False):
        program = Program(list(tools), older)
        self.addCleanup(program.close)
        return program

    def test_the_current_version_needs_no_handshake(self):
        program = self.program(tool("look", lambda a: "seen"))
        found = program.ask("server/discover")["result"]
        self.assertEqual(found["supportedVersions"], ["2026-07-28"])
        self.assertEqual((found["resultType"], found["cacheScope"], found["capabilities"]), ("complete", "private", {"tools": {}}))
        self.assertIn("does not mean that you may", found["instructions"][:512])
        self.assertEqual(found["_meta"]["io.modelcontextprotocol/serverInfo"]["name"], "fullshift-station")
        listed = program.ask("tools/list")["result"]
        self.assertEqual([t["name"] for t in listed["tools"]], ["look"])
        self.assertGreater(listed["ttlMs"], 0)
        self.assertEqual(program.use("look")["content"], [{"type": "text", "text": "seen"}])
        self.assertEqual(program.ask("ping")["error"]["code"], -32601)

    def test_a_request_without_a_version_or_with_an_unknown_one_is_told_what_works(self):
        plain = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        other = dict(plain, id=2, params={"_meta": dict(META, **{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})})
        partial = dict(plain, id=3, params={"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}})
        missing, unknown, half = talk(json.dumps(m).encode() + b"\n" for m in (plain, other, partial))
        self.assertEqual((missing["error"]["code"], half["error"]["code"]), (-32602, -32602))
        self.assertEqual(unknown["error"]["code"], -32022)
        self.assertEqual(unknown["error"]["data"], {"supported": ["2026-07-28", "2025-11-25", "2025-06-18", "2024-11-05"],
                                                    "requested": "1900-01-01"})

    def test_older_programs_open_with_a_handshake(self):
        program = self.program(tool("look", lambda a: "seen"), older=True)          # it already sent one notification: no answer
        self.assertEqual(program.ask("ping")["result"], {})
        self.assertEqual(set(program.ask("tools/list")["result"]), {"tools"})
        self.assertEqual(program.use("look"), {"content": [{"type": "text", "text": "seen"}], "isError": False})
        self.assertEqual(program.ask("server/discover")["error"]["code"], -32601)
        for wanted, given in (("2025-06-18", "2025-06-18"), ("2024-11-05", "2024-11-05"), ("2025-03-26", "2024-11-05"),
                              (None, "2025-11-25")):
            self.assertEqual(program.ask("initialize", protocolVersion=wanted)["result"]["protocolVersion"], given)

    def test_no_message_can_end_it(self):
        good = json.dumps({"jsonrpc": "2.0", "id": "last", "method": "tools/list", "params": {"_meta": META}}).encode()
        bad = [b"{nope\n", b"\xff\xfe\x00\n", b"[1,2]\n", b"7\n", b"[" * 200_000 + b"\n",
               b'{"jsonrpc":"2.0","id":NaN,"method":"ping"}\n',
               b'{"jsonrpc":"2.0","id":null,"method":"ping"}\n', b'{"jsonrpc":"2.0","id":true,"method":"ping"}\n',
               b'{"id":5,"method":"ping"}\n', b'{"jsonrpc":"2.0","id":6,"method":"ping","params":[1]}\n',
               b'{"jsonrpc":"2.0","id":7,"method":"tools/list","params":{"_meta":3}}\n',
               b'{"jsonrpc":"2.0","id":8,"method":["x"]}\n', b"x" * (agent_link.LINE * 2 + 5) + b"\n"]
        silent = [b"\n", b"  \r\n", b'{"jsonrpc":"2.0","id":1,"result":{}}\n', b'{"jsonrpc":"2.0","method":"anything"}\n',
                  b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":[1]}}\n',
                  b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":9}\n']
        answers = talk(bad + silent + [b"\xef\xbb\xbf" + good + b"\r\n", good])
        self.assertEqual([a["error"]["code"] for a in answers[:-2]], [
            -32700, -32700, -32600, -32600, -32700, -32700, -32600, -32600, -32600, -32602, -32602, -32600, -32600])
        self.assertEqual([a.get("id") for a in answers], [None] * 8 + [5, 6, 7, 8, None, "last", "last"])
        self.assertFalse(any("id" in a and a["id"] is None for a in answers))                     # never null, always left out
        self.assertEqual([a["result"]["tools"] for a in answers[-2:]], [[], []])
        for goodbye in (OSError, KeyboardInterrupt):
            self.assertIsNone(agent_link.serve([], read=Mock(side_effect=goodbye), write=self.fail))

    def test_unknown_tool_and_method(self):
        program = self.program(tool("look", lambda a: "seen"))
        wrong = program.ask("tools/call", name="lok", arguments={})["error"]
        self.assertEqual((wrong["code"], wrong["message"]), (-32602, "Unknown tool: lok. The tools are: look."))
        self.assertEqual(program.ask("tools/call", name="look", arguments=[1])["error"]["code"], -32602)
        self.assertEqual(program.ask("robot/move")["error"]["code"], -32601)

    def test_cancelled_work_is_never_answered_and_others_carry_on(self):
        hold, ran = threading.Event(), []
        self.addCleanup(hold.set)
        program = self.program(tool("slow", lambda a: hold.wait(5) and "late"), tool("quick", lambda a: "quick"),
                               tool("save", lambda a: ran.append(1) or hold.wait(5) and "saved", reads_only=False))
        slow = program.start("tools/call", name="slow", arguments={})
        same = program.start("tools/call", str(slow), name="slow", arguments={})
        self.assertEqual(program.use("quick")["content"][0]["text"], "quick")                     # a slow tool holds up nobody
        first, second = (program.start("tools/call", name="save", arguments={}) for _ in range(2))
        for number in (slow, second, 999):
            program.send(jsonrpc="2.0", method="notifications/cancelled", params={"requestId": number, "reason": "changed my mind"})
        self.assertEqual(program.ask("tools/call", name="nope")["error"]["code"], -32602)        # the cancels have been read
        hold.set()
        self.assertEqual({program.next()["id"], program.next()["id"]}, {same, first})             # 1 and "1" are not the same request
        self.assertTrue(program.close())
        self.assertTrue(program.outbox.empty())
        self.assertEqual(ran, [1])                                                                # the cancelled save never began

    def test_a_tool_that_hangs(self):
        hold, saved = threading.Event(), []
        self.addCleanup(hold.set)
        program = self.program(tool("hang", lambda a: hold.wait(5) and "late", reads_only=False), tool("quick", lambda a: "quick"),
                               tool("save", lambda a: saved.append(1) or "saved", reads_only=False))
        with patch.object(agent_link, "ANSWER_WITHIN", 0.05):
            stuck, behind = program.use("hang"), program.use("save")
        self.assertTrue(stuck["isError"] and behind["isError"])
        self.assertIn("may still be working on it", stuck["content"][0]["text"])
        self.assertIn("not started and nothing changed", behind["content"][0]["text"])
        self.assertEqual(program.use("quick")["content"][0]["text"], "quick")
        hold.set()
        self.assertEqual(program.use("save")["content"][0]["text"], "saved")
        self.assertEqual(saved, [1])                                                     # what was given up on never ran later

    def test_stuck_tools_do_not_pile_up(self):
        hold = threading.Event()
        self.addCleanup(hold.set)
        program = self.program(tool("hang", lambda a: hold.wait(5) and "late"))
        with patch.object(agent_link, "AT_ONCE", 2):
            first = [program.start("tools/call", name="hang", arguments={}) for _ in range(2)]
            self.assertIn("nothing changed", program.use("hang")["content"][0]["text"])
        program.start("tools/call", first[0], name="hang", arguments={})
        self.assertEqual(program.next()["error"]["code"], -32600)                                 # the same id twice
        with patch.object(agent_link, "FINISH_WITHIN", 0.05):
            self.assertTrue(program.close())                                                      # it leaves without them


class Tools(unittest.TestCase):
    def test_every_hint_is_set_and_a_person_is_asked(self):
        read, save, ask = (agent_link.definition(tool("x", str, CAMERA, *how)) for how in ((True,), (False,), (True, True)))
        hints = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
        self.assertEqual(read["annotations"], dict(zip(hints, (True, False, True, False))))
        self.assertEqual(save["annotations"], dict(zip(hints, (False, False, False, False))))
        self.assertEqual(ask["annotations"], dict(zip(hints, (False, True, True, True))))
        self.assertIs(ask["_meta"]["anthropic/requiresUserInteraction"], True)
        self.assertIn("A person must approve each call", ask["description"])
        self.assertNotIn("_meta", read)
        self.assertEqual(read["inputSchema"], {
            "type": "object", "additionalProperties": False, "required": ["camera"], "properties": {
                "camera": {"type": "string", "enum": ["overhead", "side"], "description": "Which camera"},
                "count": {"type": "integer", "description": "How many"}}})
        self.assertEqual(agent_link.definition(tool("x", str))["inputSchema"], {"type": "object", "additionalProperties": False})

    def test_a_tool_written_down_wrong_is_found_at_the_start(self):
        for tools in ([tool("move robot", str)], [tool("x" * 41, str)], [tool("a", str), tool("a", str)],
                      [tool("a", str, {"when": {"type": "array", "description": "x"}})]):
            with self.assertRaises(ValueError):
                talk([], tools)

    def test_wrong_arguments_are_answered_with_the_words_that_work(self):
        def check(**arguments):
            return agent_link.checked(tool("look", str, CAMERA), arguments)
        self.assertEqual(check(camera="side", count=3.0), ({"camera": "side", "count": 3}, []))
        self.assertEqual(check(camera="side", count=None), ({"camera": "side"}, []))
        self.assertEqual(check()[1], ["camera is missing: use one of overhead, side."])
        self.assertEqual(check(camera="moon")[1], ['camera cannot be "moon": use one of overhead, side.'])
        self.assertEqual(check(camera="side", camra=1)[1], ['There is no "camra" here. look takes: camera, count.'])
        for value in (True, "3", 3.5, float("inf"), [3], {}):
            self.assertIn("give a whole number", check(camera="side", count=value)[1][0])
        self.assertEqual(check(camera="side", count=10 ** 400)[1], [])
        ran = []
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "look", "arguments": {"camera": "moon"}, "_meta": META}}
        answer, = talk([json.dumps(call).encode() + b"\n"], [tool("look", ran.append, CAMERA)])
        self.assertTrue(answer["result"]["isError"])
        self.assertEqual(ran, [])

    def outcome(self, run):
        with patch("sys.stderr", io.StringIO()) as log:
            answer = agent_link.outcome(tool("x", run), {})
        return answer, answer["content"][0]["text"], log.getvalue()

    def test_a_tool_that_refuses_exits_or_breaks(self):
        def raises(problem):
            def run(_):
                raise problem
            return self.outcome(run)
        for problem, words in ((ValueError("Write hours like this."), "Write hours like this."),
                               (SystemExit("fullshift: no such job"), "fullshift: no such job"),
                               (SystemExit(2), "stopped before it had an answer"), (KeyboardInterrupt(), "KeyboardInterrupt"),
                               (OSError(28, "No space left on device", "C:\\secret"), "OSError: No space left on device")):
            answer, text, _ = raises(problem)
            self.assertTrue(answer["isError"])
            self.assertIn(words, text)
            self.assertNotIn("secret", text)
        answer, text, log = raises(KeyError("token-1234"))
        self.assertIn("KeyError", text)
        self.assertIn("test_agent_link.py", log)
        self.assertNotIn("1234", text + log)
        for nothing in (None, "", 7, [1]):
            self.assertTrue(self.outcome(lambda _: nothing)[0]["isError"])                        # no answer is never a fine answer

    def test_answers(self):
        answer, text, _ = self.outcome(lambda _: {"rate": float("nan"), "file": Path("a"), "name": "caf\u00e9 \udcff", "n": 0})
        self.assertEqual(answer["structuredContent"], {"rate": None, "file": "a", "name": "caf\u00e9 ?", "n": 0})
        self.assertEqual(json.loads(text), answer["structuredContent"])
        for long in ("x" * 50_000, {"x": "x" * 50_000}):
            answer, text, _ = self.outcome(lambda _: long)
            self.assertLess(len(text), 41_000)
            self.assertIn("Cut short", text)
            self.assertNotIn("structuredContent", answer)


class Pictures(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def show(self, *paths, text="Two cameras."):
        pictures = [{"path": str(path), "label": path.stem} for path in paths]
        return agent_link.outcome(tool("look", lambda _: {"text": text, "pictures": pictures}), {})

    def test_each_picture_comes_with_its_words_and_no_structured_answer(self):
        side, top = png(self.home/"side.png"), self.home/"top.jpg"
        top.write_bytes(b"\xff\xd8\xff\xe0 \xff\xda picture \xff\xd9\0\0")
        answer = self.show(side, top)
        self.assertEqual([b["type"] for b in answer["content"]], ["text", "text", "image", "text", "image"])
        self.assertEqual([b["mimeType"] for b in answer["content"] if b["type"] == "image"], ["image/png", "image/jpeg"])
        self.assertEqual(base64.b64decode(answer["content"][2]["data"]), side.read_bytes())
        self.assertIn(str(side), answer["content"][1]["text"])
        self.assertNotIn("structuredContent", answer)
        self.assertEqual(self.show(text="No cameras.")["content"], [{"type": "text", "text": "No cameras."}])

    @patch("agent_link.shutil.which", return_value=None)
    def test_a_picture_that_cannot_be_shown_says_so(self, which):
        whole = png(self.home/"whole.png", 400, 300, noise=True).read_bytes()
        for name, data, why in (("half.png", whole[:-20], "not finished"), ("empty.jpg", b"", "not finished"),
                                ("half.jpg", b"\xff\xd8\xff\xe1\xff\xd9\xff\xda abc", "not finished"),
                                ("notes.jpg", b"the door code is", "Only JPEG and PNG"), ("big.png", whole, "too big")):
            (self.home/name).write_bytes(data)
            with patch.object(agent_link, "LIGHT", 1000), patch.object(agent_link, "HEAVY", 2000):
                _, said = self.show(self.home/name)["content"]
            self.assertIn("NOT SHOWN", said["text"])
            self.assertIn(why, said["text"])
            self.assertIn("do not judge from it", said["text"])
        self.assertIn("no such file", self.show(self.home/"gone.png")["content"][1]["text"])
        self.assertIn("no such file", self.show(self.home)["content"][1]["text"])
        with patch.object(agent_link, "LARGEST", 1000), patch.object(Path, "read_bytes", side_effect=AssertionError):
            self.assertIn("far too big", self.show(self.home/"big.png")["content"][1]["text"])
        self.assertEqual(self.show(self.home/"big.png")["content"][2]["type"], "image")       # fine as it is

    @unittest.skipUnless(agent_link.shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_heavy_picture_is_made_smaller(self):
        big = png(self.home/"big.png", 1600, 400, noise=True)
        with patch.object(agent_link, "LIGHT", 1000):
            _, said, picture = self.show(big)["content"]
        self.assertIn("Made smaller", said["text"])
        self.assertEqual(picture["mimeType"], "image/jpeg")
        self.assertLess(len(picture["data"]), big.stat().st_size / 2)

    @patch("agent_link.subprocess.run", side_effect=AssertionError)
    @patch("agent_link.shutil.which", return_value=".\\ffmpeg.EXE")
    def test_a_program_lying_in_the_current_folder_is_never_run(self, which, run):
        self.assertIsNone(agent_link.shrunk(b"picture"))


class RealProcess(unittest.TestCase):
    def test_nothing_but_the_protocol_reaches_standard_output_and_it_ends_with_its_input(self):
        program = """if True:
            import os, subprocess, sys, time, agent_link
            agent_link.FINISH_WITHIN = 0.1
            def chatty(_):
                print("stray"); os.write(1, b"raw\\n"); sys.__stdout__.write("old\\n"); sys.__stdout__.flush()
                subprocess.run([sys.executable, "-S", "-c", "print('child')"])
                try:
                    input()
                except EOFError:
                    return "said"
            def tool(name, run):
                return dict(name=name, title=name, description=name, input={}, reads_only=True, person=False, run=run)
            agent_link.serve([tool("chatty", chatty), tool("hang", lambda _: time.sleep(60))])
            """
        server = subprocess.Popen([sys.executable, "-c", program], cwd=HERE,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(server.kill)
        for number, name in ((1, "hang"), (2, "chatty")):
            server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": "tools/call",
                                           "params": {"name": name, "_meta": META}}).encode() + b"\n")
        server.stdin.flush()
        first = json.loads(server.stdout.readline())
        out, err = server.communicate(timeout=30)
        self.assertEqual((first["id"], first["result"]["content"][0]["text"], out, server.returncode), (2, "said", b"", 0))
        for stray in (b"stray", b"raw", b"old", b"child"):
            self.assertIn(stray, err)


class Connecting(unittest.TestCase):
    def test_every_agent_program_gets_the_whole_paths(self):
        for python, station in (("/usr/bin/python3", "/home/al ex/station/fullshift"),
                                ("C:\\Program Files\\Python\\python.exe", "C:\\Users\\Zo\u00eb\\station\\fullshift")):
            for agent in agent_link.AGENTS:
                text = agent_link.register(agent, python, station)
                plain = text.replace("\\\\", "\\")
                self.assertIn(python, plain, agent)
                self.assertIn(station, plain, agent)
                self.assertIn("mcp", text)
                if '"mcpServers"' in text:
                    entry = json.loads(text[text.index("{"):])["mcpServers"]["fullshift-station"]
                    self.assertEqual((entry["command"], entry["args"]), (python, [station, "mcp"]))
        self.assertTrue(agent_link.register("claude-code", "/usr/bin/python3", "/home/al ex/station/fullshift").strip().endswith(
            "fullshift-station -- /usr/bin/python3 '/home/al ex/station/fullshift' mcp"))
        self.assertIn('-- "C:\\Program Files\\Python\\python.exe" C:\\Users\\Zo\u00eb\\station\\fullshift mcp',
                      agent_link.register("codex", "C:\\Program Files\\Python\\python.exe", "C:\\Users\\Zo\u00eb\\station\\fullshift"))
        with self.assertRaisesRegex(ValueError, "claude-code, claude-desktop"):
            agent_link.register("skynet", "/usr/bin/python3", "/x/fullshift")
        with self.assertRaisesRegex(ValueError, "whole path"):
            agent_link.register("codex", "python3", "/x/fullshift")

    def test_this_folders_own_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with self.assertRaisesRegex(ValueError, "not the Station folder"):
                agent_link.write_project(home)
            (home/"fullshift").write_text("")
            (home/".mcp.json").write_text('{"mcpServers": {"other": {"command": "x"}}, "kept": 1}')
            path = agent_link.write_project(home)
            written = json.loads(path.read_text())
            self.assertEqual((written["kept"], written["mcpServers"]["other"]), (1, {"command": "x"}))
            entry = written["mcpServers"]["fullshift-station"]
            self.assertEqual(entry["command"], agent_link.this_python())
            self.assertEqual(entry["args"], [str(home/"fullshift"), "mcp"])
            data = home/"night cell"                                       # one program can serve a station that keeps its data elsewhere
            agent_link.write_project(home, data)
            entry = json.loads(path.read_text())["mcpServers"]["fullshift-station"]
            self.assertEqual(entry["args"], [str(home/"fullshift"), "mcp", str(data)])
            for damaged in ("{", "[]", '{"mcpServers": []}'):
                path.write_text(damaged)
                with self.assertRaises(ValueError):
                    agent_link.write_project(home)
                self.assertEqual(path.read_text(), damaged)

    def test_the_python_an_agent_can_start(self):
        self.assertEqual(agent_link.this_python(), sys.executable)
        with patch("sys.executable", str(Path("/py/pythonw.exe"))):
            self.assertEqual(Path(agent_link.this_python()).name, "python.exe")
        with patch("sys.frozen", True, create=True), self.assertRaises(ValueError):
            agent_link.this_python()


if __name__ == "__main__":
    unittest.main()
