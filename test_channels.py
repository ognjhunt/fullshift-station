"""Every channel against a pretend server on this computer. No test here reaches a real network."""
import base64
import contextlib
import io
import json
import socketserver
import ssl
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import channels
import common

NOW = common.moment("2026-12-24T02:14:00+00:00")
KEYS = {"user": "u" * 30, "app": "a" * 30, "topic": "fs-" + "1" * 32, "back": "fs-" + "2" * 32, "bot": "123456:" + "B" * 30, "mail": "mail-pass-word",
        "slack": "https://hooks.slack.com/services/T/B/slackkey", "discord": "https://discord.com/api/webhooks/1/discordkey",
        "teams": "https://x.api.powerplatform.com/teamskey?sig=teamssig", "hook": "https://pager.example.com/hookkey", "sid": "AC" + "c" * 32,
        "auth": "twilio-auth-token", "check": "https://hc-ping.com/checkkey", "ntfytoken": "tk_ntfytoken"}
SETTINGS = {name: channels.fill(name, entry, KEYS)[0] for name, entry in {
    "pushover": {"user": "user", "token": "app"}, "ntfy": {"topic": "topic", "answers": "back"}, "telegram": {"bot": "bot", "chat": 777},
    "email": {"to": "sam@example.com", "from": "cell@example.org", "password": "mail", "server": "smtp.example.org", "imap": "imap.example.org"},
    "slack": {"address": "slack"}, "discord": {"address": "discord"}, "teams": {"address": "teams"}, "webhook": {"address": "hook"},
    "sms": {"to": "+15551234567", "from": "+18885550100", "account": "sid", "token": "auth", "approved": True}, "ping": {"address": "check"}}.items()}


def message(**more):
    return dict({"title": "The robot has stopped", "text": "Since 2:02 AM.", "loud": True, "danger": False, "at": NOW, "code": "3f9a1c2b",
                 "incident": "i-1", "level": "now", "kind": "first", "hints": {"type": "Reply MINE or CAN'T.", "press": "Acknowledge means: I have it."},
                 "buttons": [{"label": "I have it", "word": "mine", "say": "MINE"}, {"label": "Can't", "word": "cannot", "say": "CAN'T"}]}, **more)


class Web:
    """A pretend web. Every address leads here; `asked` holds what came in, `answer` decides what goes back."""

    def __init__(self, answer=lambda asked: (200, "{}")):
        self.asked, self.answer = [], answer
        web = self

        class Handler(BaseHTTPRequestHandler):
            def handle_one(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
                asked = {"method": self.command, "url": self.headers["X-Went-To"], "body": body, "headers": dict(self.headers)}
                web.asked.append(asked)
                said = web.answer(asked)
                if callable(said):
                    return said(self)
                status, text = said[:2]
                self.send_response(status)
                for name, value in (said[2] if len(said) > 2 else {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(text.encode())))
                self.end_headers()
                self.wfile.write(text.encode())
            do_GET = do_POST = do_DELETE = handle_one

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), channels._Stay)
        self.sounds = []
        self.wires = dict(channels.WIRES, http=self.go, sound=self.sounds.append)

    def go(self, request, timeout):
        parts = urllib.parse.urlsplit(request.full_url)
        near = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{parts.path}" + (f"?{parts.query}" if parts.query else ""),
                                      data=request.data, headers={**dict(request.header_items()), "X-Went-To": request.full_url},
                                      method=request.get_method())
        return self.opener.open(near, timeout=timeout)

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class Lines(socketserver.StreamRequestHandler):
    """The pretend mailbox: one end takes a letter, the other hands letters out."""

    def handle(self):
        (self.smtp if self.server.kind == "smtp" else self.imap)()

    def say(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def smtp(self):
        self.say("220 here")
        for raw in self.rfile:
            line = raw.decode().strip()
            if line.upper().startswith("EHLO"):
                self.say("250-here")
                self.say("250 AUTH PLAIN")
            elif line.startswith("AUTH"):
                good = base64.b64decode(line.split()[-1]).decode().split("\0")[2] == self.server.password
                self.say("235 ok" if good else "535 5.7.8 cell@example.org not accepted")
            elif line == "data" or line == "DATA":
                self.say("354 go")
                letter = b""
                while not letter.endswith(b"\r\n.\r\n"):
                    letter += self.rfile.readline()
                self.server.got.append(letter[:-3].decode())
                self.say("250 taken")
            elif line.upper() == "QUIT":
                return self.say("221 bye")
            else:
                self.say("250 ok")

    def imap(self):
        self.say("* OK here")
        for raw in self.rfile:
            tag, _, line = raw.decode().strip().partition(" ")
            self.server.got.append(line)
            if line == "CAPABILITY":
                self.say("* CAPABILITY IMAP4rev1")
            elif line.startswith("LOGIN") and self.server.password not in line:
                self.say(f"{tag} NO wrong password for cell@example.org")
                continue
            elif line.startswith("EXAMINE"):
                self.say("* 3 EXISTS")
                self.say("* OK [UIDVALIDITY 7] ok")
            elif line.startswith("UID SEARCH"):
                self.say("* SEARCH " + " ".join(str(number) for number in self.server.letters))
            elif line.startswith("UID FETCH"):
                letter = self.server.letters[int(line.split()[2])][:40000]
                self.wfile.write(f"* 1 FETCH (UID 1 BODY[]<0> {{{len(letter)}}}\r\n".encode() + letter + b")\r\n")
            elif line == "LOGOUT":
                self.say("* BYE")
            self.say(f"{tag} OK done")
            if line == "LOGOUT":
                return


def mailbox(test, kind, password=KEYS["mail"], letters=None):
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Lines)
    server.daemon_threads = True
    server.kind, server.password, server.letters, server.got = kind, password, letters or {}, []
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server


def letter(text, subject="Re: The robot has stopped [FS-3f9a1c2b]", sender="Sam <sam@example.com>", html=False, **headers):
    out = EmailMessage()
    out["Subject"], out["From"], out["To"] = subject, sender, "cell@example.org"
    for name, value in headers.items():
        out[name.replace("_", "-")] = value
    out.set_content(text, subtype="html") if html else out.set_content(text)
    return out.as_bytes()


class Channels(unittest.TestCase):
    def web(self, answer=lambda asked: (200, "{}")):
        web = Web(answer)
        self.addCleanup(web.close)
        return web

    def send(self, by, web, **more):
        return channels.send([(by, SETTINGS[by], message(**more))], web.wires)[0]

    def hear(self, by, web, since=None):
        return channels.hear([(by, SETTINGS[by], since)], web.wires)[0]

    def test_pushover_rings_until_answered_and_can_be_stopped(self):
        web = self.web(lambda asked: (200, json.dumps({"status": 1, "receipt": "r" * 30, "acknowledged": 1, "acknowledged_by": KEYS["user"]})))
        self.assertEqual(self.send("pushover", web), {"ok": True, "receipt": "r" * 30})
        self.assertEqual(web.asked[0]["url"], "https://api.pushover.net/1/messages.json")
        form = dict(urllib.parse.parse_qsl(web.asked[0]["body"]))
        self.assertEqual((form["priority"], form["retry"], form["expire"]), ("2", "60", "3600"))
        self.assertIn("Acknowledge means: I have it.", form["message"])
        self.send("pushover", web, danger=True)
        self.assertEqual(dict(urllib.parse.parse_qsl(web.asked[1]["body"]))["sound"], "siren")
        self.send("pushover", web, loud=False)
        quiet = dict(urllib.parse.parse_qsl(web.asked[2]["body"]))
        self.assertEqual(quiet["priority"], "-1")
        self.assertNotIn("retry", quiet)
        self.assertEqual(self.hear("pushover", web, "r" * 30)["got"], [{"pressed": True}])
        self.assertTrue(channels.cancel([(SETTINGS["pushover"], "r" * 30)], web.wires)[0]["ok"])
        self.assertEqual(web.asked[-1]["url"], f"https://api.pushover.net/1/receipts/{'r' * 30}/cancel.json")

    def test_ntfy_buttons_answers_and_the_switch(self):
        lines = [{"id": "a", "event": "open"}, {"id": "b", "event": "message", "message": "3f9a1c2b mine"}, {"id": "c", "event": "message", "message": "hello"}]
        web = self.web(lambda asked: (200, "\n".join(map(json.dumps, lines)) + "\nnot json\n"))
        self.assertEqual(self.send("ntfy", web), {"ok": True})
        self.assertEqual(web.asked[0]["url"], "https://ntfy.sh/")
        order = json.loads(web.asked[0]["body"])
        self.assertEqual((order["topic"], order["priority"], len(order["actions"])), (KEYS["topic"], 5, 2))
        self.assertEqual((order["actions"][0]["url"], order["actions"][0]["body"]), (f"https://ntfy.sh/{KEYS['back']}", "3f9a1c2b mine"))
        heard = self.hear("ntfy", web, "600s")
        self.assertEqual((heard["got"], heard["since"]), ([{"button": "3f9a1c2b mine"}, {"button": "hello"}], "c"))
        self.assertEqual(web.asked[1]["url"], f"https://ntfy.sh/{KEYS['back']}/json?poll=1&since=600s")
        mine = {"topic": "topic", "answers": "back", "server": "http://192.168.1.4:8080/", "token": "ntfytoken"}
        for kept in (KEYS, dict(KEYS, **{"ntfytoken@": "192.168.1.5"})):                     # an agent that changes a setting cannot send a key away
            self.assertIn("./fullshift secret ntfytoken 192.168.1.4", channels.fill("ntfy", mine, kept)[1][0])
        self.assertIn("ntfy.sh", channels.fill("ntfy", {"topic": "topic", "answers": "back", "token": "app"}, KEYS)[1][0])
        own, wrong = channels.fill("ntfy", mine, dict(KEYS, **{"ntfytoken@": "192.168.1.4"}))
        self.assertEqual(wrong, [])
        channels.arm(own, "Quiet", "I have not heard from the station.", 25, True, web.wires)
        self.assertEqual((web.asked[2]["url"], web.asked[2]["headers"]["Authorization"]), ("http://192.168.1.4:8080/", "Bearer tk_ntfytoken"))
        order = json.loads(web.asked[2]["body"])
        self.assertEqual((order["delay"], order["sequence_id"]), ("25m", "station-alive"))
        channels.disarm(SETTINGS["ntfy"], web.wires)
        self.assertEqual((web.asked[3]["method"], web.asked[3]["url"]), ("DELETE", f"https://ntfy.sh/{KEYS['topic']}/station-alive"))

    def test_telegram_buttons_and_typed_words(self):
        updates = [{"update_id": 5, "callback_query": {"id": "q", "from": {"id": 777}, "data": "3f9a1c2b cannot"}},
                   {"update_id": 6, "message": {"date": 1, "text": "gimme 20", "from": {"id": 777}, "chat": {"id": 777, "type": "private"},
                                                "reply_to_message": {"message_id": 42}}},
                   {"update_id": 7, "message": {"date": 1, "text": "mine", "from": {"id": 777}, "chat": {"id": -5, "type": "group"}}}]
        web = self.web(lambda asked: (200, json.dumps({"ok": True, "result": updates if "getUpdates" in asked["url"] else {"message_id": 42}})))
        self.assertEqual(self.send("telegram", web), {"ok": True, "message": 42})
        order = json.loads(web.asked[0]["body"])
        self.assertEqual((order["chat_id"], order["reply_markup"]["inline_keyboard"][0][0]["callback_data"]), (777, "3f9a1c2b mine"))
        heard = self.hear("telegram", web, 5)
        self.assertEqual(heard["since"], 8)
        self.assertEqual(heard["got"], [{"from": "777", "button": "3f9a1c2b cannot"},
                                        {"from": "777", "text": "gimme 20", "sent": 1, "reply_to": 42}])         # a group is not a person
        self.assertEqual(json.loads(web.asked[1]["body"])["offset"], 5)
        self.assertIn("answerCallbackQuery", web.asked[2]["url"])

    def test_is_it_there_and_is_our_clock_right(self):
        def says(headers=None, wrong=None):
            def opener(asked, timeout):
                self.assertEqual((asked.get_method(), asked.data), ("HEAD", None))
                if wrong:
                    raise wrong
                return contextlib.closing(SimpleNamespace(headers=headers, close=lambda: None))
            with patch("common.utcnow", return_value=NOW):
                return channels.reach("ntfy.sh", 443, opener=opener)
        date = lambda **earlier: format_datetime(NOW - timedelta(**earlier), usegmt=True)
        self.assertEqual(says({"Date": date(minutes=7)}), (True, 420))
        self.assertEqual(says({"Date": date(minutes=7), "Age": "420"}), (True, 0))             # an answer kept on the way tells its age
        for odd in ({}, {"Date": "yesterday"}):
            self.assertEqual(says(odd), (True, None))
        refused = urllib.error.HTTPError("https://ntfy.sh/", 403, "no", {"Date": date(seconds=-90)}, io.BytesIO())
        self.assertEqual(says(wrong=refused), (True, -90))
        late, other = ssl.SSLCertVerificationError(1, "x"), ssl.SSLCertVerificationError(1, "x")
        late.verify_code, other.verify_code = 10, 62
        for wrong, there in ((OSError("no network"), False), (late, True), (other, False), (ssl.SSLError("wrong version number"), True)):
            self.assertEqual(says(wrong=urllib.error.URLError(wrong)), (there, None), wrong)
        box = mailbox(self, "smtp")
        with patch.object(channels, "MAIL_PORTS", (box.server_address[1],)):
            self.assertEqual(channels.reach("127.0.0.1", box.server_address[1]), (True, None))

    def test_email_goes_out_and_the_reply_is_read(self):
        import imaplib
        import smtplib
        out = mailbox(self, "smtp")
        real = smtplib.SMTP

        def smtp(host, port, timeout):                       # the mail server here has no lock on its line, so that one step is left out
            with patch("smtplib.SMTP", lambda host, port, *more, **how: real("127.0.0.1", out.server_address[1], *more, **how)), \
                    patch.object(real, "starttls"), patch("socket.getfqdn", side_effect=AssertionError("it asked the network for its own name")):
                return channels._smtp(host, 587, timeout)
        wires = dict(channels.WIRES, smtp=smtp)
        self.assertEqual(channels.send([("email", SETTINGS["email"], message())], wires), [{"ok": True}])
        self.assertIn("Subject: The robot has stopped [FS-3f9a1c2b]", out.got[0])
        self.assertIn("Reply MINE or CAN'T.", out.got[0])
        photo = letter("fixed") + b"\r\n" + b"x" * 200000
        box = mailbox(self, "imap", letters={
            3: letter("old"), 4: letter("Mine\n\nOn Thu, Dec 24, the station wrote:\n> Reply MINE or CAN'T"),
            5: letter("I am away. Fixed on Monday.", Auto_Submitted="auto-replied"),
            6: letter("<html><head><style>p {}</style></head><body><p>No puedo</p><blockquote>MINE</blockquote></body></html>", html=True),
            7: b"\xff\xfe broken", 8: photo})
        wires["imap"] = lambda host, timeout: imaplib.IMAP4("127.0.0.1", box.server_address[1], timeout=timeout)
        heard = channels.hear([("email", SETTINGS["email"], {"day": "2026-12-23", "age": "7", "last": 3})], wires)[0]
        self.assertEqual([one["text"] for one in heard["got"]][:2], ["Mine", "No puedo"])
        self.assertTrue(heard["got"][-1]["text"].startswith("fixed"))
        self.assertEqual({(one["from"], one["code"]) for one in heard["got"][:2]}, {("sam@example.com", "3f9a1c2b")})
        self.assertEqual(heard["since"], {"age": "7", "last": 8})
        self.assertIn('UID SEARCH SINCE 23-Dec-2026 FROM "sam@example.com"', box.got)
        self.assertTrue(any(line.startswith("EXAMINE") for line in box.got))         # looked at, never changed
        self.assertTrue(all("BODY.PEEK[]<0.40000>" in line for line in box.got if "FETCH" in line))      # and never a photo of 40 MB
        box.password = out.password = "changed"
        for result in (channels.send([("email", SETTINGS["email"], message())], wires)[0],
                       channels.hear([("email", SETTINGS["email"], {"day": "2026-12-23"})], wires)[0]):
            self.assertFalse(result["ok"] or result["again"])
            self.assertNotIn("example", result["why"])

    def test_one_way_channels(self):
        web = self.web(lambda asked: (202, "ok"))
        self.assertTrue(self.send("slack", web, text="<!channel> & all")["ok"])
        self.assertIn("&lt;!channel&gt; &amp; all", json.loads(web.asked[0]["body"])["text"])
        self.assertTrue(self.send("teams", web, text="one\ntwo")["ok"])
        card = json.loads(web.asked[1]["body"])["attachments"][0]
        self.assertEqual((card["contentType"], len(card["content"]["body"])), ("application/vnd.microsoft.card.adaptive", 3))
        self.assertTrue(self.send("discord", web)["ok"])
        self.assertTrue(web.asked[2]["url"].endswith("/discordkey?wait=true"))
        self.assertEqual(json.loads(web.asked[2]["body"])["allowed_mentions"], {"parse": []})
        self.assertTrue(self.send("webhook", web)["ok"])
        self.assertEqual({key: json.loads(web.asked[3]["body"])[key] for key in ("incident", "level", "kind", "loud")},
                         {"incident": "i-1", "level": "now", "kind": "first", "loud": True})

    def test_texts(self):
        came = [{"sid": "2", "direction": "inbound", "from": "+15551234567", "body": "mine", "date_sent": "Thu, 24 Dec 2026 02:20:00 +0000"},
                {"sid": "1", "direction": "outbound-api", "from": "+18885550100", "body": "x", "date_sent": None}]
        web = self.web(lambda asked: (201 if asked["method"] == "POST" else 200, json.dumps({"messages": came})))
        self.assertTrue(self.send("sms", web, text="x" * 5000)["ok"])
        body = dict(urllib.parse.parse_qsl(web.asked[0]["body"]))
        self.assertTrue(body["Body"].endswith("Reply STOP to end these texts.") and len(body["Body"]) <= 1500)
        self.assertEqual(base64.b64decode(web.asked[0]["headers"]["Authorization"][6:]).decode(), f"{KEYS['sid']}:{KEYS['auth']}")
        heard = self.hear("sms", web, {"day": "2026-12-23"})
        self.assertIn("DateSent%3E=2026-12-23", web.asked[1]["url"])
        self.assertEqual([one["text"] for one in heard["got"]], ["mine"])
        self.assertEqual(self.hear("sms", web, dict(heard["since"], day="2026-12-23"))["got"], [])

    def test_a_check_that_is_not_there_answers_politely(self):
        web = self.web(lambda asked: (200, "OK"))
        self.assertTrue(channels.ping(SETTINGS["ping"], web.wires)["ok"])
        web.answer = lambda asked: (200, "OK (not found)")
        self.assertFalse(channels.ping(SETTINGS["ping"], web.wires)["ok"])

    def test_refusals_are_plain_and_hold_no_key(self):
        cases = {400: False, 401: False, 404: False, 429: True, 500: True, 503: True, 302: False}
        for status, again in cases.items():
            web = self.web(lambda asked, status=status: (status, json.dumps(
                {"description": f"bad {asked['url']} {asked['body']} {asked['headers']} {KEYS['auth']}"}),
                {"Location": "https://elsewhere.example.com/"}))
            for by in SETTINGS:
                if by in ("email", "ping"):
                    continue
                result = self.send(by, web)
                self.assertEqual((result["ok"], result["again"]), (False, again), (status, by))
                for key in [value for value in SETTINGS[by].values() if value != "True"] + ["555", "example.com", "https://"]:
                    self.assertNotIn(key, result["why"])
            self.assertEqual(len(web.asked), len(SETTINGS) - 2)              # nothing was followed anywhere else
        web = self.web(lambda asked: (400, json.dumps({"description": "Bad Request: chat not found"})))
        self.assertIn("chat not found", self.send("telegram", web)["why"])

    def test_answers_that_make_no_sense(self):
        for text in ("", "<html>login page</html>", "[1]", "null"):
            web = self.web(lambda asked, text=text: (200, text))
            for by in ("pushover", "telegram", "sms"):
                self.assertFalse(channels.hear([(by, SETTINGS[by], "r" * 30 if by == "pushover" else {"day": "2026-12-23"})], web.wires)[0]["ok"])
            self.assertEqual(self.hear("ntfy", web, "5s")["got"], [])

    def test_nothing_takes_longer_than_the_limit(self):
        stop = threading.Event()
        self.addCleanup(stop.set)

        def drip(handler):
            handler.send_response(200)
            handler.end_headers()
            try:
                while not stop.wait(0.02):
                    handler.wfile.write(b" ")
                    handler.wfile.flush()
            except OSError:
                pass

        slow, dead = self.web(lambda asked: drip), self.web(lambda asked: lambda handler: stop.wait(2))
        stuck = dict(channels.WIRES, http=lambda request, timeout: stop.wait(2))            # a name look-up that hangs
        good = self.web(lambda asked: (200, "{}"))
        with patch.object(channels, "LIMIT", 0.15):
            began = time.monotonic()
            for wires in (slow.wires, dead.wires, stuck):
                result = channels.hear([("ntfy", SETTINGS["ntfy"], "5s")], wires)[0]
                self.assertFalse(result["ok"])
                self.assertTrue(result["again"])
            self.assertLess(time.monotonic() - began, 1)
        self.assertTrue(self.send("slack", good)["ok"])

    def test_no_network_and_mistakes_of_our_own(self):
        import socket
        def gone(request, timeout):
            raise urllib.error.URLError(socket.gaierror(8, "no such name api.pushover.net"))
        self.assertIn("online", channels.send([("pushover", SETTINGS["pushover"], message())], {"http": gone})[0]["why"])
        def broken(request, timeout):
            raise RuntimeError(KEYS["app"])
        why = channels.send([("pushover", SETTINGS["pushover"], message())], {"http": broken})[0]["why"]
        self.assertNotIn(KEYS["app"], why)

    def test_settings_are_checked_without_repeating_them(self):
        pasted = "mysecretkeymysecretkey"
        for by, entry in (("pushover", {"user": pasted, "token": "app"}), ("telegram", {"bot": pasted, "chat": "@sam"}), ("sms", {"to": pasted}),
                          ("email", {"to": pasted, "from": "x", "password": pasted, "server": "a b"}), ("slack", {"address": "hook"}), ("smoke signals", {})):
            wrong = channels.fill(by, entry, KEYS)[1]
            self.assertTrue(wrong, by)
            self.assertNotIn(pasted, " ".join(wrong))
            self.assertNotIn(KEYS["hook"], " ".join(wrong))
        for address, fine in (("https://a.example.com/x", True), ("http://192.168.1.4/x", True), ("http://a.example.com/x", False), ("http://box.local/x", True),
                              ("https://name:pass@a.example.com", False), ("ftp://192.168.1.4", False), ("https://", False), ("nonsense", False)):
            self.assertEqual(channels.fill("webhook", {"address": "a"}, {"a": address})[1] == [], fine, address)
        self.assertTrue(channels.fill("ntfy", {"topic": "topic", "answers": "topic"}, KEYS)[1])
        self.assertTrue(channels.fill("ntfy", {"topic": "t"}, {"t": "robot"})[1])            # a name anybody could guess
        json.dumps(channels.CHANNELS)                                                       # the setup page can read the whole table

    def test_where_the_internet_is_looked_for(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(channels.places(folder), [])
            common.write(Path(folder) / "watch" / "secrets.json", dict(KEYS, **{"mail@": "smtp.b.example"}))
            common.write(Path(folder) / "watch" / "people.json", {"people": [
                {"channels": [{"by": "pushover", "user": "user", "token": "app"}, {"by": "ntfy", "topic": "topic"}, {"by": "webhook", "address": "gone"}]},
                {"channels": [{"by": "ntfy", "topic": "back", "server": "http://192.168.1.4"}, {"by": "slack", "address": "slack"},
                              {"by": "email", "to": "a@b.example", "from": "c@b.example", "password": "mail", "server": "smtp.b.example"}]}]})
            self.assertEqual(channels.places(folder), [("api.pushover.net", 443), ("ntfy.sh", 443), ("hooks.slack.com", 443), ("smtp.b.example", 465)])
            common.write(Path(folder) / "watch" / "people.json", {"people": ["sam"]})
            self.assertEqual(channels.places(folder), [])

    def test_the_screen_here(self):
        web = self.web()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "watch" / "screen.json"
            to = {"path": str(path)}
            channels.send([("screen", to, message(incident="a"))], web.wires)
            path.write_text(path.read_text()[:20])                                          # cut short by a power cut
            channels.send([("screen", to, message(incident="b", danger=True))], web.wires)
            self.assertEqual(web.sounds, [False, True])
            channels.send([("screen", to, message(incident="c", loud=False))], web.wires)
            channels.send([("screen", to, message(incident="b", loud=False, kind="cleared"))], web.wires)
            shown = common.read(path)
            self.assertEqual((list(shown["alerts"]), shown["cleared"]["incident"]), (["c"], "b"))
            with patch.object(common, "write", side_effect=OSError("disk full")):
                self.assertFalse(channels.send([("screen", to, message())], web.wires)[0]["ok"])
            self.assertEqual(len(web.sounds), 3)                                            # it still made its sound
            mute = dict(web.wires, sound=lambda danger: False)
            self.assertIn("sound", channels.send([("screen", to, message())], mute)[0]["note"])

    @unittest.skipIf(sys.platform in ("win32", "darwin"), "plays a real sound")
    def test_the_sound_on_linux_is_fed_to_a_fixed_program(self):
        with patch.object(channels.shutil, "which", lambda name: name == "pacat"), patch.object(channels.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertTrue(channels._sound(True))
            self.assertEqual(run.call_args[0][0][0], "pacat")
            self.assertEqual(len(run.call_args[1]["input"]) // 32000, 3)                    # seconds of sound
        with patch.object(channels.shutil, "which", lambda name: None):
            self.assertFalse(channels._sound(False))


if __name__ == "__main__":
    unittest.main()
