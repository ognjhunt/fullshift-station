"""Ways to reach a person, one function each, and ways to hear the answer. Only the Python standard library.

Nothing here decides who is told or when: that is people.py. Nothing here runs unless a person set that channel up.
- Every call is over within LIMIT seconds, even when a cable is out or the other side never stops talking.
- Nothing here raises. A failed send comes back as {"ok": False, "why": one plain sentence, "again": worth trying again}.
- A key, an address or a phone number never appears in what comes back: many of these addresses ARE the key.
- Four channels bring an answer back without a public web address: Pushover, ntfy, Telegram and email. Texts do too, for
  somebody who already has an approved number.

Addresses, fields and limits were read in each service's own documentation on 2026-12-24.
"""
import base64
import email
import email.policy
import email.utils
import http.client
import imaplib
import ipaddress
import json
import re
import shutil
import smtplib
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta
from email.message import EmailMessage
from html import unescape
from pathlib import Path

import common

LIMIT = 10                                                   # seconds for any one call, all of it
MOST = 1_000_000                                             # bytes read from any answer
MAIL_PORTS = (25, 465, 587, 2525)
ALIVE = "station-alive"                                      # the one scheduled message, replaced again and again
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _channel(title, needs, how, answers=False, wakes=False, quiet=True, free=True, day_one=True):
    return dict(title=title, how=how, answers=answers, wakes=wakes, quiet=quiet, free=free, day_one=day_one,
                needs=[dict(field=name, what=what, secret="secret" in kind, optional="optional" in kind)
                       for name, kind, what in needs])


# answers: can the person say "I have it" there. wakes: can it ring a sleeping phone, once that person has allowed it.
# quiet: can it arrive without a sound. secret: the value lives in watch/secrets.json and people.json holds only its name there.
CHANNELS = {
    "pushover": _channel(
        "Pushover", [("user", "secret", "the person's own user key, shown in their Pushover app"),
                     ("token", "secret", "the application token made once for this station at pushover.net")],
        "Install the app and make an account. $5 once for each kind of phone, after a trial. Rings again and again until the person "
        "presses Acknowledge. On an iPhone, turn on Critical Alerts in the app, or it stays silent when the phone does.",
        answers=True, wakes=True, free=False),
    "ntfy": _channel(
        "ntfy", [("topic", "secret", "a long random name; whoever knows it can read the messages"),
                 ("answers", "secret optional", "a second long random name, where the buttons send the answer"),
                 ("server", "optional", "your own ntfy server's address, instead of ntfy.sh"),
                 ("token", "secret optional", "an access token, when your own server asks for one")],
        "Install the app and subscribe to the long random topic name. Free, no account, 250 messages a day. On Android, turn on "
        "instant delivery, and let the highest priority through Do Not Disturb. An iPhone on silent may stay silent. On your own "
        "server, anybody must be allowed to write to the answers topic, because the phone does that when a button is pressed.",
        answers=True, wakes=True),
    "telegram": _channel(
        "Telegram", [("bot", "secret", "the token of a bot made with @BotFather, used for nothing else"),
                     ("chat", "", "the person's own number in Telegram, from a private chat with the bot")],
        "Make a bot with @BotFather. Each person opens it and presses Start once, or it may not write to them. Whether it wakes "
        "anybody depends on the phone's settings for Telegram.", answers=True, wakes=True),
    "email": _channel(
        "Email", [("to", "", "the person's address"), ("from", "", "the station's own mailbox"),
                  ("password", "secret", "that mailbox's password, or its app password"),
                  ("server", "", "the mailbox's outgoing server, such as smtp.gmail.com"),
                  ("port", "optional", "465, or 587 when the provider says so; 465 if left out"),
                  ("imap", "optional", "the mailbox's incoming server, such as imap.gmail.com, so that replies are read")],
        "Give the station a mailbox of its own. Gmail needs 2-step verification and an app password. Microsoft 365 is switching "
        "password sign-in off, so use another provider. Good for the record and for the daytime; it wakes nobody.", answers=True),
    "slack": _channel(
        "Slack", [("address", "secret", "the incoming webhook's address, https://hooks.slack.com/services/...")],
        "Make a Slack app with an incoming webhook for one channel. It only tells: nobody can answer from there."),
    "teams": _channel(
        "Microsoft Teams", [("address", "secret", "the address the Workflows app gave you")],
        "In the channel, choose Workflows, then Send webhook alerts to a channel, and copy the address. The old connectors stopped in "
        "May 2026. The flow belongs to one person, so add a second owner. It only tells: nobody can answer from there."),
    "discord": _channel(
        "Discord", [("address", "secret", "the webhook's address, https://discord.com/api/webhooks/...")],
        "Channel settings, Integrations, Webhooks. It only tells: nobody can answer from there."),
    "webhook": _channel(
        "Your own web address", [("address", "secret", "where to send it: https, or http inside your own network")],
        "Sends the message as JSON to an address you give, such as a paging service you already pay for. Never a robot's address."),
    "sms": _channel(
        "Text message through Twilio", [("to", "", "the person's number, like +15551234567"), ("from", "", "your Twilio number"),
                                        ("account", "secret", "the account SID"), ("token", "secret", "the auth token"),
                                        ("approved", "", "true, once your number is registered or verified for texts")],
        "Only when you already have a Twilio number that is approved for texts, and the person has said yes to being texted. In the US "
        "an unregistered number is blocked, and approval takes days or weeks. STOP is honoured at once.",
        answers=True, wakes=True, quiet=False, free=False, day_one=False),
    "screen": _channel(
        "This computer", [], "Always on. Shown on the station's page and in the desktop app, with a sound from this computer. Turn its "
        "speaker up: only people near it notice.", wakes=False),
    "ping": _channel(
        "A check that notices silence", [("address", "secret", "the check's own address, such as https://hc-ping.com/...")],
        "Make a check at healthchecks.io or a service like it, with a period of 10 minutes and 15 more of grace, and tell it whom to call. "
        "If this computer dies, that service notices."),
}


class Failed(Exception):
    """Why something could not be sent, in words that hold no key, address or number."""

    def __init__(self, why, again=True):
        super().__init__(why)
        self.again = again


# ------------------------------------------------------------------------------------------------ settings

def _address_problem(address):
    try:
        parts = urllib.parse.urlsplit(address)
        host, _ = parts.hostname, parts.port
    except ValueError:
        return "is not a web address"
    if not host or parts.username or parts.password or re.search(r"[\s\x00-\x1f]", address):
        return "is not a plain web address"
    return None if parts.scheme == "https" or parts.scheme == "http" and _near(host) else "must begin with https://"


def _near(host):
    """Is this a machine on the site's own network?"""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return host == "localhost" or host.endswith(".local")


def _good(pattern):
    return lambda value: re.fullmatch(pattern, value) is not None


_mail, _host, _phone = _good(r"[^@\s\"<>,;]+@[^@\s\"<>,;]+\.[^@\s\"<>,;]+"), _good(r"[A-Za-z0-9.-]+"), _good(r"\+[1-9]\d{7,14}")
SHAPES = {
    ("pushover", "user"): _good(r"[A-Za-z0-9]{30}"), ("pushover", "token"): _good(r"[A-Za-z0-9]{30}"),
    ("ntfy", "topic"): _good(r"[-_A-Za-z0-9]{16,64}"), ("ntfy", "answers"): _good(r"[-_A-Za-z0-9]{16,64}"),
    ("telegram", "bot"): _good(r"\d+:[-_A-Za-z0-9]{20,}"), ("telegram", "chat"): _good(r"[1-9]\d*"),
    ("email", "to"): _mail, ("email", "from"): _mail, ("email", "server"): _host, ("email", "imap"): _host,
    ("email", "port"): _good(r"[1-9]\d{0,4}"),
    ("slack", "address"): _good(r"https://hooks\.slack(-gov)?\.com/\S+"),
    ("discord", "address"): _good(r"https://(ptb\.|canary\.)?discord(app)?\.com/api/webhooks/\S+"),
    ("sms", "to"): _phone, ("sms", "from"): _phone, ("sms", "account"): _good(r"AC[0-9a-fA-F]{32}"),
    ("sms", "approved"): _good("True"),
}


def fill(by, entry, kept):
    """One channel's settings with the secrets put in, and what is wrong with them: (settings, [plain sentences]).

    The sentences name the field and never its value, because people paste a key where its name belongs.
    """
    if by not in CHANNELS or by == "screen":
        ways = ", ".join(name for name in CHANNELS if name not in ("screen", "ping"))
        return {}, [f"is not a way to reach a person. Use one of: {ways}."]
    settings, wrong = {}, []
    for need in CHANNELS[by]["needs"]:
        field, value = need["field"], entry.get(need["field"])
        if value in (None, ""):
            if not need["optional"]:
                wrong.append(f'needs "{field}": {need["what"]}.')
            continue
        if need["secret"]:
            value = kept.get(value) if isinstance(value, str) else None
            if not isinstance(value, str) or not value.strip():
                wrong.append(f'"{field}" must be the NAME of something kept in watch/secrets.json. Nothing of that name is there.')
                continue
        value = str(value).strip()
        problem = _address_problem(value) if field in ("address", "server") and by != "email" else None
        if problem:
            wrong.append(f'"{field}" {problem}.')
        elif (by, field) in SHAPES and not SHAPES[by, field](value):
            wrong.append(f'"{field}" does not look right. It should be {need["what"]}.')
        settings[field] = value
    for field, servers in {"ntfy": (("token", ("server",)),), "email": (("password", ("server", "imap")),)}.get(by, ()):
        for server in servers:
            host = common.host_of(settings.get(server) or ("ntfy.sh" if by == "ntfy" else ""))
            if settings.get(field) and host and not common.belongs(kept, entry[field], host):
                wrong.append(f'"{field}" was not kept for {host}, so it is not sent there. The person types it once more, with where it may go: '
                             f"./fullshift secret {entry[field] if re.fullmatch(r'[A-Za-z0-9_-]{1,30}', entry[field]) else 'NAME'} {host}")
    if by == "ntfy" and settings.get("topic") and settings.get("topic") == settings.get("answers"):
        wrong.append("needs two different names: one for messages and one for answers.")
    return settings, wrong


def places(root):
    """The services on the internet that this station's own messages go through: [(host, port)]. [] when none is set up.

    Whoever wants to know whether the internet is there asks these, and so nobody that no person here has chosen.
    """
    fixed, out = {"pushover": "api.pushover.net", "telegram": "api.telegram.org", "sms": "api.twilio.com"}, []
    try:
        folder = Path(root) / "watch"
        kept = common.read(folder / "secrets.json", {})
        for way in [way for one in common.read(folder / "people.json", {"people": []})["people"] for way in one["channels"]]:
            by, (settings, wrong) = way["by"], fill(way["by"], way, kept)
            if by == "email":
                host, port = settings.get("server"), int(settings.get("port") or 465)
            else:
                parts = urllib.parse.urlsplit(settings.get("address") or settings.get("server") or "https://ntfy.sh")
                host, port = fixed.get(by) or parts.hostname, parts.port or 443
            if not wrong and not _near(host) and (host, port) not in out:
                out.append((host, port))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):                    # people.check() says what is wrong
        pass
    return out


def reach(host, port, timeout=5, opener=None):
    """(does this place answer, seconds this computer's clock is ahead of the one there or None). It is only greeted: nothing is sent.

    A web place is asked the way every web page is, so through the site's proxy where there is one. Its answer carries its own time.
    """
    if port in MAIL_PORTS:
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True, None
        except OSError:
            return False, None
    try:
        address = urllib.request.Request(f"https://{host}:{port}/" if port != 443 else f"https://{host}/", method="HEAD", headers={"User-Agent": "Station"})
        with (opener or urllib.request.build_opener(_Stay).open)(address, timeout=timeout) as answer:
            said = answer.headers
    except urllib.error.HTTPError as answer:                 # it does not like the question, and it is there
        said = answer.headers
        answer.close()
    except (OSError, http.client.HTTPException) as problem:
        why = getattr(problem, "reason", problem)
        if isinstance(why, ssl.SSLCertVerificationError):    # with a clock that is years off no certificate is in date. Any other wrong
            return why.verify_code in (9, 10), None          # one is somebody else answering, and no message would get through either
        return isinstance(why, (ssl.SSLError, http.client.HTTPException)), None      # it answers, in another language
    try:
        theirs = email.utils.parsedate_to_datetime(said.get("Date")) + timedelta(seconds=int(said.get("Age") or 0))
        return True, round((common.utcnow() - theirs).total_seconds())
    except (TypeError, ValueError):                          # no time in its answer
        return True, None


# ------------------------------------------------------------------------------------------------ the wires

class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):                          # following one could hand the key to somebody else
        return None


def _http(request, timeout):
    return urllib.request.build_opener(_Stay).open(request, timeout=timeout)


# What this computer calls itself to a mail server. Python would look its name up in the network, which can take a Mac longer than
# the whole message may, and would tell the server that name.
NAMELESS = "[127.0.0.1]"


def _smtp(host, port, timeout):
    secure = ssl.create_default_context()
    if port == 465:
        return smtplib.SMTP_SSL(host, port, NAMELESS, timeout=timeout, context=secure)
    server = smtplib.SMTP(host, port, NAMELESS, timeout=timeout)
    server.starttls(context=secure)                          # raises when the server will not, before any password is sent
    return server


def _imap(host, timeout):
    return imaplib.IMAP4_SSL(host, timeout=timeout, ssl_context=ssl.create_default_context())


def _sound(danger):
    """Make this computer itself sound. Returns False when it has no way to."""
    times = 8 if danger else 3
    if sys.platform == "win32":
        import winsound
        for _ in range(times):
            winsound.Beep(880, 250)
            winsound.Beep(1320, 250)
        return True
    if sys.platform == "darwin":
        ways, sound = [["afplay", "/System/Library/Sounds/Sosumi.aiff"]] * min(times, 4), b""
    else:
        ways = [["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", "16000", "-c", "1", "-"],
                ["pacat", "--format=s16le", "--rate=16000", "--channels=1"]]
        high, low = b"\xff\x3f", b"\x00\xc0"                 # two square tones, a quarter of a second each
        sound = b"".join((high * half + low * half) * (4000 // (2 * half)) for half in (9, 6)) * times
    worked = False
    for way in ways:
        if shutil.which(way[0]):
            try:
                worked = subprocess.run(way, input=sound, capture_output=True, timeout=LIMIT - 2).returncode == 0
            except (OSError, subprocess.SubprocessError):
                worked = False
            if worked and sys.platform != "darwin":
                break
    return worked


WIRES = {"http": _http, "smtp": _smtp, "imap": _imap, "sound": _sound}      # tests put their own in place of these


def _call(wires, by, method, url, data=None, form=None, headers=None, settings=None):
    """One web request: the answer's text. Raises Failed."""
    title, headers = CHANNELS[by]["title"], {"User-Agent": "fullshift-station", **(headers or {})}
    if data is not None:
        body, headers["Content-Type"] = json.dumps(data).encode(), "application/json"
    elif form is not None:
        body, headers["Content-Type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    else:
        body = None
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        try:
            with wires["http"](request, LIMIT) as reply:
                return _whole(reply, title)
        except urllib.error.HTTPError as refused:
            with refused:
                said = _whole(refused, title)
            raise _refused(title, refused.code, said, settings or {}) from None
    except urllib.error.URLError as problem:
        raise _unreachable(title, problem.reason) from None
    except (OSError, ValueError, http.client.HTTPException) as problem:
        raise _unreachable(title, problem) from None


def _whole(reply, title):
    """The text of an answer, but never more than MOST of it and never for longer than LIMIT, however slowly it drips."""
    end, out = time.monotonic() + LIMIT, b""
    while len(out) < MOST:
        if time.monotonic() > end:
            raise Failed(f"{title} did not finish its answer in {LIMIT} seconds.")
        part = reply.read1(65536)
        if not part:
            break
        out += part
    return out.decode("utf-8", "replace")


def _refused(title, status, said, settings):
    if status == 429:
        return Failed(f"{title} says there have been too many messages for now.")
    if status >= 500:
        return Failed(f"{title} has trouble of its own ({status}).")
    if 300 <= status < 400:
        return Failed(f"{title}: the address has moved. Put in the new one.", again=False)
    try:                                                     # "chat not found" tells the person setting it up what to do
        said = common.parse(said)
        said = said.get("description") or said.get("message") or said.get("errors") or said.get("error") or ""
        said = "; ".join(map(str, said)) if isinstance(said, list) else str(said)
    except (ValueError, AttributeError):
        said = ""
    for value in settings.values():
        said = said.replace(value, "...")
    said = common.words(re.sub(r"https?://\S+|\S+@\S+|\+?\d[\d -]{5,}", "...", said), 120)
    return Failed(f"{title} did not accept it ({status})" + (f": {said}" if said else ". Check its settings") + ".", again=False)


def _unreachable(title, problem):
    if isinstance(problem, ssl.SSLError):
        return Failed(f"{title}: the connection could not be made private, so nothing was sent.")
    if isinstance(problem, socket.gaierror):
        return Failed(f"{title} cannot be found from here. Is this computer online?")
    if isinstance(problem, TimeoutError) or isinstance(problem, socket.timeout):
        return Failed(f"{title} did not answer within {LIMIT} seconds.")
    return Failed(f"{title} cannot be reached from here.")


def _json(text, title):
    try:
        value = common.parse(text)
    except ValueError:
        value = None
    if not isinstance(value, dict):
        raise Failed(f"{title} gave an answer that could not be read.")
    return value


def _fit(message, limit, hint=""):
    """The message's text with its hint, cut so that the hint always survives."""
    text, tail = message["text"], f"\n{hint}" if hint else ""
    room = limit - len(tail)
    return (text if len(text) <= room else text[:room - 1].rstrip() + "\u2026") + tail


# ------------------------------------------------------------------------------------------------ one function per channel
# A message is {"title", "text", "buttons": [{"label", "word", "say"}], "hints": {"type", "press"}, "loud", "danger", "at"}, with
# "code", "incident", "level" and "kind" added by people.py. Each returns what is needed later to hear the answer.

def _pushover(to, message, wires):
    form = {"token": to["token"], "user": to["user"], "title": message["title"][:250], "priority": 2 if message["loud"] else -1,
            "message": _fit(message, 1024, message["hints"]["press"] if message["loud"] and message["buttons"] else "")}
    if message["loud"]:                                      # rings until it is answered, taken back or an hour has passed
        form.update(retry=30 if message["danger"] else 60, expire=3600)
        if message["danger"]:
            form["sound"] = "siren"
    reply = _json(_call(wires, "pushover", "POST", "https://api.pushover.net/1/messages.json", form=form, settings=to), "Pushover")
    if reply.get("status") != 1:
        raise Failed("Pushover did not accept it. Check its settings.", again=False)
    return {"receipt": str(reply["receipt"])} if reply.get("receipt") else {}


def _ntfy(to, message, wires):
    order = {"topic": to["topic"], "title": message["title"][:200], "message": _fit(message, 1000),      # its limit is 4,096 bytes
             "priority": 5 if message["loud"] else 2}
    if message.get("code") and to.get("answers"):
        order["actions"] = [{"action": "http", "label": one["label"], "url": f"{_ntfy_server(to)}/{to['answers']}",
                             "body": f"{message['code']} {one['word']}", "clear": True} for one in message["buttons"][:3]]
    _call(wires, "ntfy", "POST", _ntfy_server(to) + "/", data=order, headers=_ntfy_key(to), settings=to)
    return {}


def _ntfy_server(to):
    return (to.get("server") or "https://ntfy.sh").rstrip("/")


def _ntfy_key(to):
    return {"Authorization": f"Bearer {to['token']}"} if to.get("token") else {}


def _telegram(to, message, wires):
    order = {"chat_id": int(to["chat"]), "text": f"{message['title']}\n{_fit(message, 3800)}",
             "disable_notification": not message["loud"], "link_preview_options": {"is_disabled": True}}
    if message.get("code"):
        order["reply_markup"] = {"inline_keyboard": [[{"text": one["label"], "callback_data": f"{message['code']} {one['word']}"}]
                                                     for one in message["buttons"]]}
    reply = _telegram_ask(to, "sendMessage", order, wires)
    return {"message": reply["message_id"]} if isinstance(reply, dict) and "message_id" in reply else {}


def _telegram_ask(to, method, order, wires):
    address = f"https://api.telegram.org/bot{to['bot']}/{method}"
    reply = _json(_call(wires, "telegram", "POST", address, data=order, settings=to), "Telegram")
    if reply.get("ok") is not True:
        raise Failed("Telegram did not accept it. Check its settings.", again=False)
    return reply.get("result")


def _email(to, message, wires):
    letter = EmailMessage()
    letter["Subject"] = common.words(message["title"], 120) + (f" [FS-{message['code']}]" if message.get("code") else "")
    letter["From"], letter["To"] = to["from"], to["to"]
    letter["Date"] = email.utils.format_datetime(message["at"])
    letter["Message-ID"] = email.utils.make_msgid(domain="station.invalid")
    letter["Auto-Submitted"] = "auto-generated"              # asks "out of office" replies to stay away
    if message["loud"]:
        letter["X-Priority"] = "1"
    letter.set_content(_fit(message, 20000, message["hints"]["type"] if message.get("code") else ""))
    try:
        with wires["smtp"](to["server"], int(to.get("port") or 465), LIMIT) as server:
            server.login(to["from"], to["password"])
            server.send_message(letter)
    except smtplib.SMTPAuthenticationError:
        raise Failed("Email: the mailbox did not accept its name and password.", again=False) from None
    except smtplib.SMTPRecipientsRefused:
        raise Failed("Email: the mailbox would not send to that address.", again=False) from None
    except smtplib.SMTPNotSupportedError:
        raise Failed("Email: the server offers no private connection, so nothing was sent.", again=False) from None
    except smtplib.SMTPException:
        raise Failed("Email: the server did not take the message.") from None
    except OSError as problem:
        raise _unreachable("Email", problem) from None
    return {}


def _slack(to, message, wires):
    text = f"{message['title']}\n{_fit(message, 3000)}"
    for sign, safe in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;")):       # so that no text can call a whole channel
        text = text.replace(sign, safe)
    _call(wires, "slack", "POST", to["address"], data={"text": text}, settings=to)
    return {}


def _teams(to, message, wires):
    lines = [{"type": "TextBlock", "text": message["title"], "weight": "Bolder", "wrap": True}]
    lines += [{"type": "TextBlock", "text": line, "wrap": True} for line in _fit(message, 4000).split("\n")]
    card = {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.2", "body": lines}
    _call(wires, "teams", "POST", to["address"], settings=to, data={"type": "message", "attachments": [
        {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}]})
    return {}


def _discord(to, message, wires):
    address = to["address"] + ("&" if "?" in to["address"] else "?") + "wait=true"      # without it a lost message looks sent
    _call(wires, "discord", "POST", address, settings=to, data={"content": f"{message['title']}\n{_fit(message, 1700)}",
                                                                "allowed_mentions": {"parse": []}})
    return {}


def _webhook(to, message, wires):
    _call(wires, "webhook", "POST", to["address"], settings=to, data={
        "source": "fullshift-station", "title": message["title"], "text": message["text"], "loud": message["loud"],
        "at": common.stamp(message["at"]), **{key: message.get(key) for key in ("incident", "level", "kind")}})
    return {}


def _sms(to, message, wires):
    text = _fit(message, 1400, (message["hints"]["type"] + " " if message.get("code") else "") + "Reply STOP to end these texts.")
    _call(wires, "sms", "POST", _twilio(to), form={"To": to["to"], "From": to["from"], "Body": f"{message['title']}\n{text}"},
          headers=_twilio_key(to), settings=to)
    return {}


def _twilio(to):
    return f"https://api.twilio.com/2010-04-01/Accounts/{to['account']}/Messages.json"


def _twilio_key(to):
    return {"Authorization": "Basic " + base64.b64encode(f"{to['account']}:{to['token']}".encode()).decode()}


def _screen(to, message, wires):
    """watch/screen.json, for the page and the desktop app: {"alerts": {incident: {...}}, "cleared": the last one that ended}."""
    path, wrote = Path(to["path"]), True
    line = {key: message.get(key) for key in ("incident", "level", "kind", "title", "text", "loud")}
    line["at"] = common.stamp(message["at"])
    try:
        shown = common.read(path, {})
    except (OSError, ValueError):
        shown = {}
    alerts = shown.get("alerts") if isinstance(shown, dict) and isinstance(shown.get("alerts"), dict) else {}
    ended = shown.get("cleared") if isinstance(shown, dict) else None
    alerts.pop(message["incident"], None)
    if message["kind"] == "cleared":
        ended = line
    else:
        alerts[message["incident"]] = line
    try:
        common.write(path, {"alerts": alerts, "cleared": ended})
    except OSError:
        wrote = False
    heard = wires["sound"](message["danger"]) if message["loud"] else None                # also when the disk is full
    if not wrote:
        raise Failed("The message for this computer's own screen could not be saved. Is the disk full?")
    return {"note": "This computer could not make a sound."} if heard is False else {}


SENDERS = {"pushover": _pushover, "ntfy": _ntfy, "telegram": _telegram, "email": _email, "slack": _slack, "teams": _teams,
           "discord": _discord, "webhook": _webhook, "sms": _sms, "screen": _screen}


# ------------------------------------------------------------------------------------------------ hearing the answer
# Each reader takes the settings and where it had got to, and returns ([what came in], where it has got to now).

def _hear_pushover(to, receipt, wires):
    if not re.fullmatch(r"[A-Za-z0-9]{1,64}", receipt):
        raise Failed("Pushover's receipt could not be read.", again=False)
    address = f"https://api.pushover.net/1/receipts/{receipt}.json?token={to['token']}"
    reply = _json(_call(wires, "pushover", "GET", address, settings=to), "Pushover")
    return [{"pressed": True}] if reply.get("acknowledged") == 1 else [], "over" if reply.get("expired") == 1 else receipt


def _hear_ntfy(to, since, wires):
    came = _call(wires, "ntfy", "GET", f"{_ntfy_server(to)}/{to['answers']}/json?poll=1&since={urllib.parse.quote(str(since))}",
                 headers=_ntfy_key(to), settings=to)
    got = []
    for line in came.split("\n"):
        try:
            one = common.parse(line)
        except ValueError:
            continue
        if isinstance(one, dict) and one.get("event") == "message":
            since = one.get("id") or since
            got.append({"button": str(one.get("message") or "")})
    return got, since


def _hear_telegram(to, since, wires):
    order = {"timeout": 3, "allowed_updates": ["message", "callback_query"]}
    if since:
        order["offset"] = since
    got = []
    for one in _telegram_ask(to, "getUpdates", order, wires) or []:
        since = one["update_id"] + 1
        press, said = one.get("callback_query") or {}, one.get("message") or {}
        if press:
            got.append({"from": str((press.get("from") or {}).get("id")), "button": str(press.get("data") or "")})
            try:                                             # stops the little clock on the button; nothing depends on it
                _telegram_ask(to, "answerCallbackQuery", {"callback_query_id": press.get("id"), "text": "OK"}, wires)
            except Failed:
                pass
        elif (said.get("chat") or {}).get("type") == "private":
            got.append({"from": str((said.get("from") or {}).get("id")), "text": str(said.get("text") or said.get("caption") or ""),
                        "sent": said.get("date"), "reply_to": (said.get("reply_to_message") or {}).get("message_id")})
    return got, since


def _hear_email(to, since, wires):
    """Replies from this one person, newest 20 at most. The mailbox is only looked at: nothing is marked as read."""
    since = since or {}
    day = since["day"]
    try:
        box = wires["imap"](to["imap"], LIMIT)
        try:
            box.login(to["from"], to["password"])
            box.select("INBOX", readonly=True)
            age = (box.response("UIDVALIDITY")[1] or [b""])[0]
            age, last = (age or b"").decode(), since.get("last", 0)
            if since.get("age") != age:
                last = 0
            from_day = f"{day[8:]}-{MONTHS[int(day[5:7]) - 1]}-{day[:4]}"
            listed = box.uid("SEARCH", None, "SINCE", from_day, "FROM", f'"{to["to"]}"')[1]
            got = []
            for number in [int(one) for one in (listed[0] or b"").split() if int(one) > last][-20:]:
                last = max(last, number)
                parts = box.uid("FETCH", str(number), "(BODY.PEEK[]<0.40000>)")[1]          # never a 40 MB photo
                got += [_letter(part[1]) for part in parts or [] if isinstance(part, tuple)]
        finally:
            try:
                box.logout()
            except (OSError, imaplib.IMAP4.error):
                pass
    except imaplib.IMAP4.error:
        raise Failed("Email: the mailbox could not be read. Check its password, and that IMAP is allowed.", again=False) from None
    except OSError as problem:
        raise _unreachable("Email", problem) from None
    return [one for one in got if one], {"age": age, "last": last}


def _letter(raw):
    """One reply, or None. A letter nobody can read is passed over, or it would be in the way of every later one."""
    try:
        return _read_letter(email.message_from_bytes(raw, policy=email.policy.default))
    except Exception:
        return None


def _read_letter(letter):
    if str(letter.get("Auto-Submitted", "no")).lower() != "no" or letter.get("X-Autoreply"):
        return None                                          # an "out of office" is not an answer
    code = re.search(r"\[FS-([0-9a-f]{8})\]", str(letter.get("Subject", "")))
    part = letter.get_body(preferencelist=("plain", "html"))
    text = part.get_content() if part is not None else ""
    if part is not None and part.get_content_subtype() == "html":
        text = re.sub(r"(?is)<(head|style|script)\b.*?</\1>|<blockquote.*", "", text)
        text = unescape(re.sub(r"<[^>]+>", "\n", text))
    fresh = []
    for line in text.split("\n"):                            # what they wrote, not the message they answered
        if re.match(r"\s*(>|On .*wrote:|El .*escribi\w*:|From:|De:|-{3,}|_{5,})", line):
            break
        fresh.append(line)
    return {"from": email.utils.parseaddr(str(letter.get("From", "")))[1], "code": code.group(1) if code else None,
            "text": "\n".join(fresh).strip()}


def _hear_sms(to, since, wires):
    asked = urllib.parse.urlencode({"To": to["from"], "From": to["to"], "DateSent>": since["day"], "PageSize": 50})
    page = _call(wires, "sms", "GET", f"{_twilio(to)}?{asked}", headers=_twilio_key(to), settings=to)
    seen, got = since.get("seen") or [], []
    for one in reversed(_json(page, "Text messages").get("messages") or []):              # it lists the newest first
        if one.get("direction") == "inbound" and one.get("sid") not in seen:
            seen = seen + [one.get("sid")]
            try:
                sent = email.utils.parsedate_to_datetime(one.get("date_sent") or "").timestamp()
            except (TypeError, ValueError):
                sent = None
            got.append({"from": str(one.get("from")), "text": str(one.get("body") or ""), "sent": sent})
    return got, {"seen": seen[-100:]}


READERS = {"pushover": _hear_pushover, "ntfy": _hear_ntfy, "telegram": _hear_telegram, "email": _hear_email, "sms": _hear_sms}


# ------------------------------------------------------------------------------------------------ what people.py calls

def _together(jobs):
    """Do all of these at once and be back within LIMIT seconds, whatever happens to them. One result each, in order."""
    results = [None] * len(jobs)

    def run(place, job):
        try:
            results[place] = {"ok": True, **job()}
        except Failed as problem:
            results[place] = {"ok": False, "why": str(problem), "again": problem.again}
        except Exception as problem:                         # a channel never takes the watch down with it
            results[place] = {"ok": False, "again": True, "why": f"This program made a mistake of its own ({type(problem).__name__})."}

    threads = [threading.Thread(target=run, args=pair, daemon=True) for pair in enumerate(jobs)]
    end = time.monotonic() + LIMIT
    for thread in threads:
        thread.start()
    for thread in threads:                                   # looking a name up can hang for longer than any time limit allows
        thread.join(max(0, end - time.monotonic()))
    return [one or {"ok": False, "why": f"There was no answer within {LIMIT} seconds.", "again": True} for one in list(results)]


def send(orders, wires=None):
    """[(channel, settings, message)] all at once. Each result is {"ok": True, ...} or {"ok": False, "why", "again"}."""
    return _together([lambda by=by, to=to, message=message: SENDERS[by](to, message, wires or WIRES) for by, to, message in orders])


def hear(places, wires=None):
    """[(channel, settings, since)] all at once. Each result is {"ok": True, "got": [...], "since": ...} or a failure."""
    def one(by, to, since):
        got, since = READERS[by](to, since, wires or WIRES)
        return {"got": got, "since": since}
    return _together([lambda place=place: one(*place) for place in places])


def cancel(calls, wires=None):
    """Stop phones that are still ringing about something that is settled: [(Pushover settings, receipt)]."""
    def one(to, receipt):
        _call(wires or WIRES, "pushover", "POST", f"https://api.pushover.net/1/receipts/{receipt}/cancel.json",
              form={"token": to["token"]}, settings=to)
        return {}
    return _together([lambda call=call: one(*call) for call in calls])


def arm(to, title, text, minutes, loud, wires=None):
    """Leave a message with ntfy that goes out by itself in so many minutes, in place of the one left there before."""
    order = {"topic": to["topic"], "title": title, "message": text, "priority": 5 if loud else 2, "delay": f"{minutes}m",
             "sequence_id": ALIVE}

    def job():
        _call(wires or WIRES, "ntfy", "POST", _ntfy_server(to) + "/", data=order, headers=_ntfy_key(to), settings=to)
        return {}
    return _together([job])[0]


def disarm(to, wires=None):
    """Take that message back before it goes out."""
    def job():
        _call(wires or WIRES, "ntfy", "DELETE", f"{_ntfy_server(to)}/{to['topic']}/{ALIVE}", headers=_ntfy_key(to), settings=to)
        return {}
    return _together([job])[0]


def ping(to, wires=None):
    """Tell a check that this station is alive."""
    def job():
        if "not found" in _call(wires or WIRES, "ping", "GET", to["address"], settings=to)[:200].lower():
            raise Failed("The check's address answers, but knows no such check. Copy the address again.", again=False)
        return {}                                            # healthchecks.io says "OK (not found)" with a cheerful 200
    return _together([job])[0]


def since_day(at):
    """The day before this moment, as mailboxes and Twilio want it. A day early, because their day may not be ours."""
    return f"{at - timedelta(days=1):%Y-%m-%d}"
