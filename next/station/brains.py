"""The AI that thinks for the arms. It is an address and a key, and another one takes its place at any time.

Fullshift chooses it in the Office and the robot takes it over at its next check-in, from the next job on. The
arms, their limits, the job and the record stay as they are. The site neither chooses it nor sees it.

    chat       any AI behind the usual chat API that can see and call tools: a maker's own, or an open one we host
    movement   an open model for robot arms on a computer we rent, by openpi's protocol (`station.open_model`). It
               gives the movement itself, many times a second, and knows only one short sentence of the job
"""

import base64
import json
import queue
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import intelligence
from .agent import TOOLS
from .files import Trouble, read_json, write_json
from .pair import Held

FILE = ".ai.json"  # only its owner can read it, and no page gives it out
SENTENCE = 300  # characters of the job that a movement model gets


class Chat:
    """Any AI behind the usual chat API: a maker's own, or an open model that we run on a rented computer (vLLM and others).

    It gets the job, the newest pictures and the list of tools, and answers with the next call. Then the same again.
    It needs a model that can see and can call tools. The key comes from the environment and is never written down.
    """

    def __init__(self, url, model, key="", wait=120, name=None):
        parts = urlsplit(url if isinstance(url, str) else "")
        if not parts.hostname or parts.username or parts.query or not (
                parts.scheme == "https" or parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")):
            raise ValueError("Give the https address of the AI, up to and with /v1.")
        if not isinstance(model, str) or not model or not re.fullmatch(r"[\x21-\x7e]{0,1000}", key or ""):
            raise ValueError("Give the name of the model, and a key without spaces.")
        self.url, self.model, self.key, self.wait = url.rstrip("/") + "/chat/completions", model, key, wait
        self.name = name or model

    def run(self, hands, prompt, stopped, seconds):
        """Let it work until it finishes, falls silent, `stopped` is set or the time is up."""
        until, found = time.monotonic() + seconds, {"ended": "ended", "tokens": [0, 0], "calls": 0}
        talk, silent = [{"role": "user", "content": prompt}], 0
        while hands.result is None:
            if stopped.is_set() or time.monotonic() > until:
                return dict(found, ended="stopped" if stopped.is_set() else "out of time")
            try:
                said, tokens = self._ask(talk, getattr(hands, "tools", TOOLS), min(self.wait, max(until - time.monotonic(), 1)), stopped)
            except (OSError, ValueError) as problem:
                return dict(found, ended="stopped" if stopped.is_set() else "failed", why=str(problem)[:300])
            if said is None:
                return dict(found, ended="stopped")
            found["tokens"] = [a + b for a, b in zip(found["tokens"], tokens)]
            found["calls"] += 1
            if said.get("content"):
                hands.note(kind="says", text=str(said["content"]).strip()[:1500])
            calls = said.get("tool_calls") or []
            talk.append({"role": "assistant", "content": said.get("content") or "", **({"tool_calls": calls} if calls else {})})
            silent = 0 if calls else silent + 1
            if silent > 1:
                return found
            if silent:
                talk.append({"role": "user", "content": "Go on with the tools. Call finish when the job is over, whether it worked or not."})
            pictures = []
            for call in calls:
                try:
                    given = json.loads(call["function"].get("arguments") or "{}", parse_constant=_no)
                except ValueError:
                    given = None
                answer, _ = hands.call(call["function"].get("name"), given)
                talk.append({"role": "tool", "tool_call_id": call.get("id"), "content": "\n".join(a for a in answer if isinstance(a, str))})
                pictures += [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(a).decode()}}
                             if isinstance(a, bytes) else {"type": "text", "text": a} for a in answer if isinstance(a, bytes) or a.endswith(":")]
            if any(part["type"] == "image_url" for part in pictures):  # a tool's own answer may hold only words in this API
                for old in talk:
                    if old["role"] == "user" and isinstance(old["content"], list):
                        old["content"] = "(older pictures)"  # they cost time and money, and show what no longer is
                talk.append({"role": "user", "content": pictures})
        return dict(found, ended="finished")

    def _ask(self, talk, tools, wait, stopped):
        """One question and its answer: (message, tokens in and out). None when somebody stopped the robot meanwhile."""
        body = json.dumps({"model": self.model, "messages": talk, "tools": [
            {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
            for t in tools]}).encode()
        headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + self.key} if self.key else {})}
        done = queue.Queue()

        def go():
            try:
                for again in (2, 8, None):
                    try:
                        with OPENER.open(urllib.request.Request(self.url, body, headers), timeout=wait) as reply:
                            return done.put(json.loads(reply.read(4_000_000)))
                    except urllib.error.HTTPError as problem:
                        why = " ".join(problem.read(2000).decode("utf-8", "replace").split())
                        if problem.code not in (429, 500, 502, 503, 529) or again is None:
                            raise ValueError(f"The AI's computer answered {problem.code}: {why[:200]}".replace(self.key or "\0", "(key)")) from None
                        time.sleep(again)
            except Exception as problem:
                done.put(problem)
        threading.Thread(target=go, name="brain", daemon=True).start()
        while True:  # a person's stop does not wait for an answer from far away
            try:
                answer = done.get(timeout=0.1)
                break
            except queue.Empty:
                if stopped.is_set():
                    return None, (0, 0)
        if isinstance(answer, Exception):
            raise answer if isinstance(answer, (OSError, ValueError)) else ValueError(f"The AI did not answer ({type(answer).__name__}).")
        try:
            said = answer["choices"][0]["message"]
            if not isinstance(said, dict) or not all(isinstance(c["function"], dict) for c in said.get("tool_calls") or []):
                raise TypeError
            used = answer.get("usage") or {}
            return said, (int(used.get("prompt_tokens") or 0), int(used.get("completion_tokens") or 0))
        except (KeyError, IndexError, TypeError):
            raise ValueError("The AI's answer is not in the usual form.") from None


def _no(word):
    raise ValueError(f"{word} is no number.")


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # pictures and key go to the address that was given, and to no other


OPENER = urllib.request.build_opener(_Stay)


class Movement:
    """An open model that turns pictures and one sentence into movement, on a computer that we rent."""

    def __init__(self, url, model, key="", name=None, connect=None, hz=30, horizon=30, wait=0.6):
        from . import open_model

        open_model._address(url)
        self.model, self.name, self.hz, self.horizon = model, name or model, hz, horizon
        self.connect = connect or (lambda: open_model.OpenProvider(url, key or None, model, wait, tuple(VIEWS.values())))

    def run(self, hands, prompt, stopped, seconds):
        """Movement after movement until both arms lie in their start pose again, which is how these models end."""
        pair, attempt = hands.pair, hands.attempt
        until, found = time.monotonic() + seconds, {"ended": "ended", "tokens": [0, 0], "calls": 0}
        words = " ".join(hands.job.read()["do"].split())[:SENTENCE]
        try:
            client = self.connect()
        except Exception as problem:  # whatever its library raises, nothing has moved yet
            return dict(found, ended="failed", why=str(problem)[:300])
        pair.by_word(attempt, False)
        try:
            while not pair.finished:
                if stopped.is_set() or time.monotonic() > until:
                    return dict(found, ended="stopped" if stopped.is_set() else "out of time")
                if not pair.needs_chunk(attempt):
                    time.sleep(0.005)
                    continue
                while not hands.said.empty():
                    words = hands.said.get()[:SENTENCE]
                taken, pose, images = pair.observe(attempt)
                answer = client.predict(intelligence.Observation(
                    taken, pose, {name: images[view] for view, name in VIEWS.items()}, words, not found["calls"]))
                rows = intelligence.paced(answer.rows, pair.commanded(attempt), pair.limits, pair.step, self.horizon)
                if not pair.submit(attempt, hands.sequence, taken, self.hz, rows):
                    raise Held(pair.fault)
                hands.sequence += 1
                hands.last = time.monotonic()
                found["calls"] += 1
        except Held:
            return found
        except Exception as problem:
            return dict(found, ended="failed", why=str(problem)[:300])
        finally:
            client.close()
        hands.result = {"done": None, "note": "The arms are back in their start pose. This AI does not say how it went."}
        return dict(found, ended="finished")


VIEWS = {"above": "top", "wrist": "left", "wrist2": "right"}  # as the open YAM models name their cameras


def keep(folder, entry):
    """Take over the AI that Fullshift chose. It thinks from the next job on, never in the middle of one."""
    if entry is None:
        write_json(Path(folder) / FILE, {}, private=True)
        return
    if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("name", "kind", "url", "model")):
        raise Trouble("This AI is not described completely.")
    price = entry.get("price") or {}
    good = isinstance(price, dict) and (
        "hour" in price and _money(price["hour"]) or not price
        or isinstance(price.get("million"), list) and len(price["million"]) == 2 and all(map(_money, price["million"])))
    if not good:
        raise Trouble("Write prices as plain numbers, in dollars.")
    row = {**{k: entry[k] for k in ("name", "kind", "url", "model")}, "key": str(entry.get("key") or ""), "price": price}
    _make(row)  # refuses what cannot work
    if row != read_json(Path(folder) / FILE):
        write_json(Path(folder) / FILE, row, private=True)


def current(folder):
    """The AI in use, or None."""
    row = read_json(Path(folder) / FILE)
    return _make(row) if isinstance(row, dict) and row.get("url") else None


def cost(folder, result, seconds):
    """Dollars of one try by the prices that came with the AI, or None."""
    price = (read_json(Path(folder) / FILE) or {}).get("price") or {}
    if "hour" in price:
        return price["hour"] * seconds / 3600
    if "million" in price and result.get("tokens"):
        return sum(n * dollars for n, dollars in zip(result["tokens"], price["million"])) / 1e6
    return None


def ask_office(folder, phase, tries):
    """Tell Fullshift's Office how the tries went and hear which AI to use. Without an answer everything stays as it is."""
    from . import fullshift

    there = fullshift.link(SimpleNamespace(home=Path(folder)))
    if not there:
        return False
    row = read_json(Path(folder) / FILE) or {}
    judged = [dict({k: t.get(k) for k in ("id", "at", "ai", "words", "seconds", "done", "right", "usd")})
              for t in tries if type(t.get("right")) is bool and not t.get("practice")][-50:]
    try:
        status, reply = fullshift.ask("POST", "/robot", there["key"], {"using": row.get("name"), "phase": phase, "tries": judged}, timeout=8)
        if status != 200 or "ai" not in reply:
            return False
        keep(folder, reply["ai"])
        return True
    except (fullshift.Away, Trouble):
        return False


def _money(value):
    return type(value) in (int, float) and 0 <= value <= 10_000


def _make(row):
    try:
        return {"chat": Chat, "movement": Movement}[row["kind"]](row["url"], row["model"], row["key"], name=row["name"])
    except KeyError:
        raise Trouble("This kind of AI is not known here.") from None
    except ValueError as problem:
        raise Trouble(str(problem)) from None
