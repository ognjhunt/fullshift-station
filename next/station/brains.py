"""The AI that thinks for the arms. It is an address and a key, and another one takes its place at any time.

Fullshift chooses it in the Office and the robot takes it over at its next check-in, from the next job on. The
arms, their limits, the job and the record stay as they are. The site neither chooses it nor sees it.

    chat     any AI behind the usual chat API that can see and call tools: a maker's own, or an open one we host
    gemini   the same talk with Google's models in Google's own format

The others are robot models. They give the movement itself, many times a second, and get only one short sentence
of the job: no photos and no lessons.

    act      open models behind the `/act` address of Amazon FAR's Ora and Ai2's MolmoAct2, on a computer we rent
             near the robot. Ora answers with a sixth of a second of movement at a time, and says when it is done
    openpi   open models behind openpi's websocket, such as our own trained pi0.5 (`station.open_model`)
    dream    Dream Labs' Dream-1. Its public terms (10.7, read on 29 December 2026) allow research and tests only,
             so it must not work at a customer before they have signed something else with us

With a robot model the Office may send a second AI, its `boss`: a chat AI that reads the job and the rules, and gives the
model one short task after the other (`Boss`). Without one a robot model works alone, and a person takes over when something
goes wrong.

No robot model has moved a real arm through this yet. Their formats are written after their own code and pages.
"""

import base64
import contextlib
import http.client
import io
import json
import math
import queue
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from . import intelligence, plain
from .agent import HOT, SHORT, TOOLS, WAYS
from .files import Trouble, read_json, write_json
from .manufacturer import SLACK
from .pair import Held

TOLD = ".setup.json"  # which setup the Office says that this robot is
PEOPLE = ".people.json"  # whom a site calls, as the Office says
FILE = ".ai.json"  # only its owner can read it, and no page gives it out
MOST = 20_000  # characters of one call
SAME = 5  # times that an AI may ask for the same refused thing in a row
SENTENCE = 300  # characters of the job that a movement model gets
LONG, GONE = 45, 1.5  # seconds that one task under a boss may take, and how long it goes on after a hand has let go
THINK = ("minimal", "low", "medium", "high")  # how long an AI thinks before it answers, where it can be told
AGAIN = (2, 8, 20, 30)  # seconds until an AI that is busy, or not to be reached, is asked once more


class Chat:
    """Any AI behind the usual chat API: a maker's own, or an open model that we run on a rented computer (vLLM and others).

    It gets the job, the newest pictures and the list of tools, and answers with the next call. Then the same again.
    It needs a model that can see and can call tools. The key comes from the environment and is never written down.
    """

    def __init__(self, url, model, key="", wait=120, name=None, think=None, points=None):
        _address(url)  # up to and with /v1
        if not isinstance(model, str) or not model or not re.fullmatch(r"[\x21-\x7e]{0,1000}", key or ""):
            raise ValueError("Give the name of the model, and a key without spaces.")
        if think not in (None, *THINK) or points not in (None, *WAYS):
            raise ValueError(f'"think" is one of {", ".join(THINK)}, and "points" one of {", ".join(WAYS)}.')
        self.url, self.model, self.key, self.wait = url.rstrip("/") + "/chat/completions", model, key, wait
        self.think, self.points = think, points
        self.name = name or model

    def run(self, hands, prompt, stopped, seconds):
        """Let it work until it finishes, falls silent, `stopped` is set or the time is up."""
        until, found = time.monotonic() + seconds, {"ended": "ended", "tokens": [0, 0], "calls": 0}
        talk, silent, same, refused = [{"role": "user", "content": prompt}], 0, 0, None
        if self.points:
            hands.points(self.points)
        while hands.result is None:
            if stopped.is_set() or time.monotonic() > until:
                return dict(found, ended="stopped" if stopped.is_set() else "out of time")
            try:
                said, tokens = self._ask(talk, getattr(hands, "tools", TOOLS), min(self.wait, max(until - time.monotonic(), 1)), stopped)
            except (OSError, ValueError) as problem:
                return dict(found, ended="stopped" if stopped.is_set() else "failed", why=str(problem)[:300], away=isinstance(problem, (OSError, json.JSONDecodeError)))  # a network that wants a sign-in answers with its own page
            if said is None:
                return dict(found, ended="stopped")
            found["tokens"] = [a + b for a, b in zip(found["tokens"], tokens)]
            if any(tokens[2:]):  # of those that went in, what the maker still knew from the last question
                found["cached"] = found.get("cached", 0) + tokens[2]
            found["calls"] += 1
            if said.get("content"):
                hands.note(kind="says", text=str(said["content"]).strip()[:1500])
            calls = (said.get("tool_calls") or [])[:16]
            for n, call in enumerate(calls):
                call["id"] = call.get("id") or f"call-{found['calls']}-{n}"  # some makers forget it, and then two answers look the same
            # As it came. Google refuses the next question when the signatures in `extra_content` or `parts` are missing.
            talk.append({"role": "assistant", **({"tool_calls": calls} if calls else {"content": ""}),
                         **{key: said[key] for key in ("content", "extra_content", "parts") if said.get(key)}})
            silent = 0 if calls else silent + 1
            if silent > 1:
                return found
            if silent:
                talk.append({"role": "user", "content": "Go on with the tools. Call finish when the job is over, whether it worked or not."})
            pictures = []
            for call in calls:
                if stopped.is_set() or time.monotonic() > until:
                    break
                try:
                    asked = call["function"].get("arguments") or "{}"
                    given = json.loads(asked if len(asked) < MOST else "", parse_constant=_no, parse_float=_real, parse_int=_whole)
                except (ValueError, TypeError, RecursionError):
                    given = None
                answer, wrong = hands.call(call["function"].get("name"), given)
                same = same + 1 if wrong and call["function"] == refused else int(wrong)
                refused = call["function"]
                if same >= SAME:
                    return dict(found, ended="stuck", why=answer[-1])
                talk.append({"role": "tool", "tool_call_id": call["id"], "name": call["function"].get("name"),
                             "content": "\n".join(a for a in answer if isinstance(a, str))})
                pictures += [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(a).decode()}}
                             if isinstance(a, bytes) else {"type": "text", "text": a} for a in answer if isinstance(a, bytes) or a.endswith(":")]
            if any(part["type"] == "image_url" for part in pictures):  # a tool's own answer may hold only words in this API
                for old in talk:
                    if old["role"] == "user" and isinstance(old["content"], list):
                        old["content"] = "(older pictures)"  # they cost time and money, and show what no longer is
                talk.append({"role": "user", "content": pictures})
        return dict(found, ended="finished")

    def _headers(self):
        return {"Authorization": "Bearer " + self.key} if self.key else {}

    def _body(self, talk, tools):
        plain = _plain if self.points else lambda schema: schema
        return {"model": self.model, "messages": talk, "tools": [
            {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": plain(t["inputSchema"])}}
            for t in tools], **({"reasoning_effort": self.think} if self.think else {})}

    def _said(self, answer):
        """What came back: (message, tokens in and out, and those in that it still knew)."""
        said = answer["choices"][0]["message"]
        if not isinstance(said, dict) or not all(isinstance(c["function"], dict) for c in said.get("tool_calls") or []):
            raise TypeError
        used = answer.get("usage") or {}
        read, wrote = (int(used.get(k) or 0) for k in ("prompt_tokens", "completion_tokens"))
        known = (used.get("prompt_tokens_details") or {}).get("cached_tokens")
        return said, (read, max(wrote, int(used.get("total_tokens") or 0) - read), int(known or 0))  # some count what it thought only in the total

    def _ask(self, talk, tools, wait, stopped):
        """One question and its answer: (message, tokens in and out). None when somebody stopped the robot meanwhile."""
        body = json.dumps(self._body(talk, tools)).encode()
        headers = {"Content-Type": "application/json", **self._headers()}
        done, late = queue.Queue(), time.monotonic() + wait
        out = any(one["role"] == "assistant" for one in talk)  # an arm may stand out there, and all would begin anew. So that is worth some patience

        def go():
            try:
                for n, again in enumerate((*(AGAIN if out else AGAIN[:2]), None)):
                    try:
                        with _open(urllib.request.Request(self.url, body, headers), wait) as reply:
                            return done.put(json.loads(reply.read(4_000_000)))
                    except urllib.error.HTTPError as problem:
                        why = _words(problem.read(20_000).decode("utf-8", "replace"))
                        if problem.code not in (429, 500, 502, 503, 529) or again is None or plain.unpaid(why):
                            raise ValueError(f"The AI's computer answered {problem.code}: " + why.replace(self.key or "\0", "(key)")[:200]) from None
                    except (OSError, http.client.HTTPException, json.JSONDecodeError) as problem:  # the line is gone. Before anything has moved it is said soon
                        if again is None or n and not out or isinstance(getattr(problem, "reason", problem), ssl.SSLCertVerificationError):
                            raise
                    if stopped.wait(again) or time.monotonic() > late:
                        return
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
                if time.monotonic() > late:
                    raise TimeoutError("The AI took too long.")
        if isinstance(answer, Exception):
            raise answer if isinstance(answer, (OSError, ValueError)) else ValueError(f"The AI did not answer ({type(answer).__name__}).")
        try:
            return self._said(answer)
        except (KeyError, IndexError, TypeError, AttributeError, OverflowError):
            raise ValueError("The AI's answer is not in the usual form.") from None


class Responses(Chat):
    """OpenAI tool turns with reasoning. Keep replay state in the current talk only."""

    def __init__(self, url, model, key="", **more):
        super().__init__(url, model, key, **more)
        self.url = url.rstrip("/") + "/responses"

    def _body(self, talk, tools):
        items = []
        for one in talk:
            if one["role"] == "assistant" and one.get("parts"):
                items.extend(one["parts"])
            elif one["role"] == "tool":
                items.append(dict(type="function_call_output", call_id=one["tool_call_id"], output=one["content"]))
            else:
                content = one["content"]
                if isinstance(content, list):
                    content = [
                        dict(type="input_image", image_url=part["image_url"]["url"])
                        if part["type"] == "image_url" else dict(type="input_text", text=part["text"])
                        for part in content
                    ]
                items.append(dict(role=one["role"], content=content))
        return dict(model=self.model, input=items, store=False, include=["reasoning.encrypted_content"],
                    tools=[dict(type="function", name=t["name"], description=t["description"],
                                parameters=t["inputSchema"], strict=False) for t in tools],
                    **({"reasoning": {"effort": self.think}} if self.think else {}))

    def _said(self, answer):
        if answer.get("status") != "completed":
            raise ValueError("OpenAI did not finish the response.")
        calls, text, parts = [], [], []
        for item in answer["output"]:
            if item["type"] == "function_call":
                if not item.get("call_id") or not isinstance(item["arguments"], str):
                    raise ValueError("Incomplete OpenAI tool call.")
                calls.append(dict(id=item["call_id"], type="function",
                                  function=dict(name=item["name"], arguments=item["arguments"])))
            elif item["type"] == "message":
                text.extend(p["text"] for p in item["content"] if p["type"] == "output_text")
            parts.append(item)
            if len(calls) == 16:  # Chat.run answers at most sixteen calls per turn.
                break
        usage = answer["usage"]
        inputs = usage.get("input_tokens_details") or {}
        counts = (usage["input_tokens"], usage["output_tokens"], inputs.get("cached_tokens", 0))
        if any(type(n) is not int or n < 0 for n in counts) or counts[2] > counts[0]:
            raise ValueError("Invalid usage from OpenAI.")
        return dict(content="".join(text), tool_calls=calls, parts=parts), counts


class Gemini(Chat):
    """Google's models by Google's own `generateContent`, up to and with /v1beta, with everything that they gave sent back as it came:
    without the signatures of its thoughts Google refuses the next question."""

    MOST = 8000  # tokens of one answer, with what it thought

    def __init__(self, url, model, key="", **more):
        super().__init__(url, model, key, **more)
        if not re.fullmatch(r"[a-z0-9.-]+", model):
            raise ValueError("Give the name of the model as Google writes it.")
        self.url = f"{url.rstrip('/')}/models/{model}:generateContent"

    def _headers(self):
        return {"x-goog-api-key": self.key} if self.key else {}

    def _body(self, talk, tools):
        turns = []
        for one in talk:
            if one["role"] == "assistant":
                turns.append({"role": "model", "parts": one.get("parts") or [{"text": one.get("content") or "..."}]})
                continue
            if one["role"] == "tool":
                parts = [{"functionResponse": {"id": one["tool_call_id"], "name": one["name"], "response": {"result": one["content"]}}}]
            elif isinstance(one["content"], str):
                parts = [{"text": one["content"]}]
            else:
                parts = [{"text": part["text"]} if part["type"] == "text" else
                         {"inlineData": {"mimeType": "image/jpeg", "data": part["image_url"]["url"].partition(",")[2]}} for part in one["content"]]
            if turns and turns[-1]["role"] == "user":  # the answers of the tools and their pictures are one turn
                turns[-1]["parts"] += parts
            else:
                turns.append({"role": "user", "parts": parts})
        return {"contents": turns, "generationConfig": {"maxOutputTokens": self.MOST, **({"thinkingConfig": {"thinkingLevel": self.think}} if self.think else {})},
                "tools": [{"functionDeclarations": [{"name": t["name"], "description": t["description"], "parametersJsonSchema": _plain(t["inputSchema"])}
                                                    for t in tools]}]}

    def _said(self, answer):
        if not answer.get("candidates"):
            raise ValueError("Google gave no answer: " + str((answer.get("promptFeedback") or {}).get("blockReason") or "no reason")[:80])
        parts, calls = (answer["candidates"][0].get("content") or {}).get("parts") or [], []
        for n, part in enumerate(parts):
            if "functionCall" in part:
                call = part["functionCall"]
                call.setdefault("id", f"call-{time.monotonic_ns()}-{n}")
                calls.append({"id": call["id"], "type": "function", "function": {"name": call["name"], "arguments": json.dumps(call.get("args") or {})}})
                if len(calls) == 16:  # each one has to be answered, and `run` answers no more
                    parts = parts[: n + 1]
                    break
        used = answer.get("usageMetadata") or {}
        read, wrote, thought, known = (int(used.get(k) or 0) for k in ("promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "cachedContentTokenCount"))
        return {"content": "".join(part.get("text") or "" for part in parts if not part.get("thought")), "tool_calls": calls, "parts": parts}, (read, wrote + thought, known)


def _words(text):
    """What a maker's computer says is wrong, without the brackets around it."""
    try:
        told = json.loads(text)
        text = str((told[0] if isinstance(told, list) else told)["error"]["message"])
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        pass
    return " ".join(text.split())


def _plain(schema):
    """Without the one word that Google's computers refuse. The tools themselves refuse names that they do not know."""
    if isinstance(schema, dict):
        return {key: _plain(value) for key, value in schema.items() if key != "additionalProperties"}
    return [_plain(one) for one in schema] if isinstance(schema, list) else schema


def _no(word):
    raise ValueError(f"{str(word)[:20]} is no number.")


def _real(text):
    return float(text) if math.isfinite(float(text)) else _no(text)


def _whole(text):
    return int(text) if len(text) < 16 else _no(text)


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None  # pictures and key go to the address that was given, and to no other


OPENER = urllib.request.build_opener(_Stay)
HERE = urllib.request.build_opener(_Stay, urllib.request.ProxyHandler({}))


def _open(request, wait):
    """What stays on this computer must not go through an office's proxy, where it would be readable."""
    return (HERE if request.full_url.startswith("http:") else OPENER).open(request, timeout=wait)


class Movement:
    """A robot model that turns pictures and one sentence into movement."""

    def __init__(self, client, name, codec=None):
        from .policy_contract import CONTRACTS
        self.client, self.name = client, name
        self.requirements = CONTRACTS[codec] if codec else None

    def lacks(self, hands):
        """What this robot has not got and such a model needs, or None."""
        if self.requirements:
            return self.requirements.check(hands)
        if not {"above", "wrist", "wrist2"} <= set(hands.eyes.views) or hands.reach.one or hands.pair.row.joints != 6:
            return "A robot model needs two arms of six joints, a camera above and one on each hand."

    def run(self, hands, prompt, stopped, seconds):
        """The whole job, until the model says that it is done or both arms rest in their start pose again."""
        pair, attempt = hands.pair, hands.attempt
        until, found = time.monotonic() + seconds, {"ended": "ended", "tokens": [0, 0], "calls": 0}
        if self.lacks(hands):
            return dict(found, ended="failed", why=self.lacks(hands))
        pair.by_word(attempt, False)
        try:
            why = self._drive(hands, " ".join(hands.job.read()["do"].split())[:SENTENCE], stopped, until, lambda: pair.finished and "back", found)
            if why == "hot":
                return dict(found, ended="failed", why="A motor is too hot to go on.")
            if why == "done":
                pair.by_word(attempt)
                while not pair.needs_chunk(attempt):
                    time.sleep(0.01)
                hands.home()
                if not pair.done(attempt):
                    raise ValueError("The arms are not back in their start pose.")
                hands.result = {"done": True, "note": "The robot says that it is done."}
            elif why == "back":
                hands.result = {"done": None, "note": "The arms are back in their start pose."}
            else:  # it hears no rules, and to it a person's words would be another job. So a person takes over
                return dict(found, ended=why)
        except Held:
            return found
        except Exception as problem:  # whatever its library raises
            return dict(found, ended="failed", why=f"{type(problem).__name__}: {problem}"[:300], away=isinstance(problem, OSError))
        return dict(found, ended="finished")

    def piece(self, hands, words, stopped, until):
        """One short task for the boss. Returns why it ended. The arms stay where they are then, and hold what they hold."""
        pair, watch = hands.pair, hands.watch
        before, begun, gave, back, out = watch.felt["let go"], None, None, None, False

        def also():
            nonlocal begun, gave, back, out
            now, rests = time.monotonic(), pair.resting()
            begun, out = begun or now, out or not rests
            gave = gave or (now if watch.felt["let go"] > before else None)
            back = (back or now) if out and rests else None
            if hands.along and hands.along.why:  # the watcher knows that a camera cannot see, and nothing moves until it is clear
                return "blind"
            return ("let go" if gave and now - gave > GONE else "back" if back and now - back > pair.rest else
                    "late" if now - begun > LONG else None)
        return ENDS[self._drive(hands, words, stopped, until, also, {"calls": 0})]

    def _drive(self, hands, words, stopped, until, also, found):
        """Movement after movement, until something ends it. Returns what that was: one of ENDS."""
        pair, attempt, watch = hands.pair, hands.attempt, getattr(hands, "watch", None)
        looked, felt, warm, model = 0.0, 0.0, 0, self.client(words)
        try:
            if self.requirements and not self.requirements.timing(model):
                raise Trouble("The controller timing differs from the qualified model.")
            while True:
                why = also()
                if why:
                    return why
                if stopped.is_set() or time.monotonic() > until:
                    return "stopped" if stopped.is_set() else "out of time"
                if time.monotonic() - felt > 1:
                    felt, warm = time.monotonic(), hands._heat()
                if warm >= HOT:
                    return "hot"
                if watch:
                    watch.look()
                if watch and watch.open():
                    return "trouble"
                if not hands.said.empty():
                    return "stopped" if stopped.is_set() else "told"
                free = pair.left(attempt) <= model.ahead / model.hz
                if free and not model.ahead:
                    free = pair.needs_chunk(attempt)
                if not free and time.monotonic() - looked < 0.2:
                    time.sleep(0.004)
                    continue
                if not getattr(hands.eyes, "fresh", lambda since: True)(looked) and time.monotonic() - looked < 1:
                    time.sleep(0.004)  # a quick model asks before the slowest camera has a new picture. One that sends none ends in a hold
                    continue
                taken, pose, images = pair.observe(attempt)
                looked = time.monotonic()
                sample = intelligence.Observation(taken, pose, images, words, not found["calls"])
                if not free:
                    model.see(sample)
                    continue
                answer = model.predict(sample)
                if answer is None:
                    return "done"
                rows = intelligence.paced(_inside(answer, pair.limits), pair.ends(attempt), pair.limits, pair.step, model.horizon)
                if not pair.submit(attempt, hands.sequence, taken, model.hz, rows, follow=True):
                    raise Held(pair.fault)
                hands.sequence += 1
                hands.last = time.monotonic()
                found["calls"] += 1
        finally:
            model.close()


ENDS = {  # why a robot model stopped, as its boss hears it
    "done": "The robot model says that it is done. Look whether that is true.", "let go": "It ended, because a hand has let go.",
    "back": "It ended, because both arms are back in their start pose.", "late": f"It was stopped after {LONG} seconds.",
    "trouble": "It was stopped, because something went wrong.", "blind": "It was stopped, because a camera cannot see.", "told": "It was stopped, because the person said something.",
    "hot": "It was stopped, because a motor is too hot to go on. Call finish now.", "stopped": "It was stopped.", "out of time": "The time for this try is over."}
TASK = dict(name="task", title="A short task", description="Give the robot model one short task, such as \"Put the red block in the white tray\". With empty hands "
            "the arms first go back to their start pose. Then it moves them by itself until it says that it is done, a hand lets go, something goes wrong, the "
            f"person says something or {LONG} seconds are over. The answer says why it ended and what the hands hold, with new pictures.",
            inputSchema={"type": "object", "additionalProperties": False, "required": ["words"], "properties": {
                "words": {"type": "string", "description": f"One sentence of up to {SHORT} characters"}}})


class Boss:
    """A chat AI above a robot model. It reads the job, its photos and the rules, looks and decides. The model only moves."""

    about = """- A robot model does the ordinary work: `task` gives it one short sentence about one thing. It is quicker than you, but it hears nothing else. It \
knows neither the job nor the rules nor what the person says, and it forgets everything afterwards. So say which thing by its look, and where it goes.
- It also says that it is done when it is not. Look at the new pictures every time. If the same task fails twice, do it with `move`, or ask the person.
- While something is open `task` is refused. Do with `move` what the rule asks for.
"""

    def __init__(self, chat, model):
        self.chat, self.model, self.name, self._ask = chat, model, model.name, chat._ask  # one name: the Office compares AIs by it

    def run(self, hands, prompt, stopped, seconds):
        if self.model.lacks(hands):
            return {"ended": "failed", "why": self.model.lacks(hands), "tokens": [0, 0], "calls": 0}
        until, wrong = time.monotonic() + seconds, {}

        def task(words):
            try:
                return self.model.piece(hands, words, stopped, until)
            except Held:
                raise
            except Exception as problem:  # whatever its library raises
                wrong["why"] = f"{type(problem).__name__}: {problem}"[:300]  # for Fullshift only
                return "The robot model could not be reached or did not work."
        hands.tools, hands.task = [*hands.tools, TASK], task
        found = self.chat.run(hands, prompt, stopped, seconds)
        return {**wrong, **found}


def _inside(rows, limits):
    """Arms that rest on their stops read a hair outside their range, and a model gives back what it sees. Only that hair is taken off."""
    rows = rows.tolist() if hasattr(rows, "tolist") else rows
    near = lambda x, lo, hi: min(max(x, lo), hi) if lo - SLACK <= x <= hi + SLACK else x
    return [[near(x, lo, hi) if k % 7 != 6 else x for k, (x, (lo, hi)) in enumerate(zip(row, limits))] if len(row) == len(limits) else row for row in rows]


class Act:
    """`/act` of Ora's own two-YAM server (serving/sglang/omni_yam/act_server.py, December 2026): joints of the left
    arm, its gripper (1 is open), then the right one, just as here. Its server plans from the end of what it sent
    last, so the next question goes out while the last answer still plays."""

    hz, horizon, ahead = 30, 5, 5

    def __init__(self, url, key, words, wait=0.7):
        self.url, self.wait = url.rstrip("/"), wait
        self.headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})}
        self._post("/reset", {"instruction": words}, 30)

    def _post(self, path, body, wait):
        try:
            with _open(urllib.request.Request(self.url + path, json.dumps(body).encode(), self.headers), wait) as reply:
                answer = json.loads(reply.read(4_000_000))
        except urllib.error.HTTPError as problem:
            raise ValueError(f"The model's computer answered {problem.code}.") from None
        if not isinstance(answer, dict):
            raise ValueError("The model's answer is not in its usual form.")
        return answer

    def predict(self, sample):
        import numpy as np

        state = [min(max(x, 0.0), 1.0) if k % 7 == 6 else x for k, x in enumerate(sample.state)]
        picture = lambda view: {"__jpeg__": base64.b64encode(sample.images[view]).decode()}
        answer = self._post("/act", {"top_cam": picture("above"), "left_cam": picture("wrist"), "right_cam": picture("wrist2"),
                                     "state": state, "instruction": sample.instruction, "execution": "client_pipelined"}, self.wait)
        if answer.get("done") is True:
            return None
        rows = answer["actions"]
        kind = np.dtype(rows["dtype"])
        if kind.kind != "f" or len(rows["shape"]) != 2 or rows["shape"][1] != 14:
            raise ValueError("The model gave no movement for two arms.")
        return np.frombuffer(base64.b64decode(rows["__numpy__"]), kind).reshape(rows["shape"]).astype(float).tolist()

    def see(self, sample):
        pass

    def close(self):
        pass


class Openpi:
    """`station.open_model` for a server that announces `model` as its version."""

    hz, horizon, ahead = 30, 30, 0
    names = {"above": "top", "wrist": "left", "wrist2": "right"}

    def __init__(self, url, key, model):
        from .open_model import OpenProvider

        self.line = OpenProvider(url, key or None, model, 0.7, tuple(self.names.values()))

    def predict(self, sample):
        images = {self.names[view]: picture for view, picture in sample.images.items()}
        return self.line.predict(intelligence.Observation(sample.captured, sample.state, images, sample.instruction, sample.first)).rows

    def see(self, sample):
        pass

    def close(self):
        self.line.close()


class Dream:
    """Dream Labs' client 1.1.35 as its page "Your own control loop" shows it. It keeps nine pictures, 0.2 s apart."""

    SDK = "1.1.35"
    hz, horizon, ahead = 20, 40, 0
    names = {"above": "overhead", "wrist": "wrist_l", "wrist2": "wrist_r"}
    PARTS = {"right_arm": [0, 6], "right_gripper": [6, 7], "left_arm": [7, 13], "left_gripper": [13, 14]}

    def __init__(self, key, model, warm=120):
        import dream

        if dream.__version__ != self.SDK:
            raise ValueError(f"This was written for Dream's client {self.SDK}.")
        self.client, self.trouble = dream.DreamClient(api_key=key), dream.DreamServerError
        try:
            self.client.policy({"checkpoint": model, "embodiment": {
                "state": self.PARTS, "action": self.PARTS, "video": {v: f"observation.images.{v}" for v in self.names.values()}},
                "ik": {"arm": "yam", "head": "joint"}})
            until = time.monotonic() + warm  # a model that sleeps wakes up at the first question, before any arm moves
            while True:
                try:
                    self._tell([0.0] * 6 + [1.0] + [0.0] * 6 + [1.0], {view: _black() for view in self.names}, "wait")
                    self.client.get_action()
                    break
                except self.trouble as problem:
                    if not problem.retryable or time.monotonic() > until:
                        raise ValueError(f"Dream-1 is not awake: {problem.reason}.") from None
                    time.sleep(min(problem.retry_after_s or 1.0, 10))
            self.client.reset_episode()
        except BaseException:
            self.client.close()
            raise

    def _tell(self, state, images, words):
        state = list(state)
        self.client.set_observation(
            {"video." + self.names[view]: base64.b64encode(_wide(picture)).decode() for view, picture in images.items()},
            {"prompt": words, "state.left_arm": state[:6], "state.left_gripper": [min(max(state[6], 0.0), 1.0)],
             "state.right_arm": state[7:13], "state.right_gripper": [min(max(state[13], 0.0), 1.0)]})

    def see(self, sample):
        self._tell(sample.state, sample.images, sample.instruction)

    def predict(self, sample):
        self.see(sample)
        answer = self.client.get_action()
        left, right = ([[float(x) for x in row] for row in answer[side]] for side in ("q_l_chunk", "q_r_chunk"))
        if len(left) != len(right) or any(len(row) != 7 for row in left + right):
            raise ValueError("The model gave no movement for two arms.")
        return [a + b for a, b in zip(left, right)]

    def close(self):
        self.client.close()


def _wide(picture):
    """The middle of a picture as 640 x 360."""
    from PIL import Image

    with Image.open(io.BytesIO(picture), formats=["JPEG"]) as image:
        image = image.convert("RGB")
        tall = round(image.width * 9 / 16)
        top = max((image.height - tall) // 2, 0)
        return _jpeg(image.crop((0, top, image.width, top + tall)).resize((640, 360)))


def _black():
    from PIL import Image

    return _jpeg(Image.new("RGB", (640, 480)))


def _jpeg(image):
    out = io.BytesIO()
    image.save(out, "JPEG", quality=85)
    return out.getvalue()


def keep(folder, entry):
    """Take over the AI that Fullshift chose. It thinks from the next job on, never in the middle of one."""
    if entry is None:
        if read_json(Path(folder) / FILE) != {}:
            write_json(Path(folder) / FILE, {}, private=True)
        return
    row = _entry(entry)
    if entry.get("boss") is not None:
        row["boss"] = _entry(entry["boss"])
    _make(row)  # refuses what cannot work
    if row != read_json(Path(folder) / FILE):
        write_json(Path(folder) / FILE, row, private=True)


def _entry(entry):
    """One AI as the Office describes it, or Trouble."""
    if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("name", "kind", "url", "model")):
        raise Trouble("This AI is not described completely.")
    price = entry.get("price") or {}
    good = isinstance(price, dict) and (
        "hour" in price and _money(price["hour"]) or not price
        or isinstance(price.get("million"), list) and len(price["million"]) == 2 and all(map(_money, price["million"])))
    if not good or not _money(price.get("cached", 0)):
        raise Trouble("Write prices as plain numbers, in dollars.")
    return {**{k: entry[k] for k in ("name", "kind", "url", "model")}, "key": str(entry.get("key") or ""), "price": price,
            **{k: entry[k] for k in ("think", "points") if entry.get(k)}}


def current(folder):
    """The AI in use, or None."""
    row = read_json(Path(folder) / FILE)
    return _make(row) if isinstance(row, dict) and row.get("url") else None


def told(folder):
    """The name of the setup that this site bought, by the Office, or None."""
    return (read_json(Path(folder) / TOLD) or {}).get("setup")


def tell(folder, setup):
    if isinstance(setup, str):
        write_json(Path(folder) / TOLD, {"setup": setup[:40]}, private=True)


def forget(folder):
    """This computer is no robot's any more: the AI goes first, then the connection. Its job and its photos stay for as long as only this
    robot can come back. When another one comes, `station.join` puts them away before anything of that one is saved."""
    from . import fullshift

    keep(folder, None)
    write_json(fullshift._file(SimpleNamespace(home=Path(folder))), {}, private=True)


def price(folder):
    """What the AI in use costs, as it was told with it, and its boss."""
    row = read_json(Path(folder) / FILE) or {}
    return {**(row.get("price") or {}), **({"boss": row["boss"].get("price") or {}} if row.get("boss") else {})}


def linked(folder):
    """Whether this robot is connected to Fullshift's Office at all."""
    from . import fullshift

    return bool(fullshift.link(SimpleNamespace(home=Path(folder))))


def cost(price, result, seconds):
    """Dollars of one try by the prices that came with the AI that did it, or None. With a boss, its words and the model's hours."""
    if "boss" in price:
        parts = cost(price["boss"], result, seconds), cost({k: v for k, v in price.items() if k != "boss"}, {}, seconds)
        return None if None in parts else sum(parts)
    if "hour" in price:
        return price["hour"] * seconds / 3600
    if "million" in price and result.get("tokens"):
        less = result.get("cached", 0) * (price["million"][0] - price.get("cached", price["million"][0]))
        return (sum(n * dollars for n, dollars in zip(result["tokens"], price["million"])) - less) / 1e6
    return None


def people(folder):
    """Whom to call: the emergency number, somebody of the site and Fullshift, as far as the Office said it."""
    row = read_json(Path(folder) / PEOPLE)
    return {k: row[k] for k in ("emergency", "site", "fullshift") if isinstance(row.get(k), str)} if isinstance(row, dict) else {}


def ask_office(folder, phase, tries, more=None, batch=None, events=None):
    """Tell Fullshift's Office how the tries went and hear which AI to use. Without an answer everything stays as it is.

    `more` is what `station.bell` has to say and `events` what `station.rules` has. An Office that does not know such words yet refuses
    the whole call, so it then gets it without the newest ones: a robot must never lose its AI over this, nor the words of a stop over
    those of a rule. Returns the answer, with "old" for an Office that does not know `more`, and "deaf" for one that does not know `events`.
    """
    from . import approved, check, fullshift

    there = fullshift.link(SimpleNamespace(home=Path(folder)))
    if not there:
        return False
    row = read_json(Path(folder) / FILE) or {}
    judged = [dict({k: t.get(k) for k in ("id", "at", "ai", "words", "seconds", "done", "right", "usd")})
              for t in tries if type(t.get("right")) is bool and not t.get("practice")][-50:]
    known, old, deaf = {"using": row.get("name"), "phase": "running" if phase in ("between", "knowing") else phase, "tries": judged}, False, False
    if batch and (Path(folder) / check.FILE).is_file():  # an Office that never sent a checker knows no batches either
        known["batch"] = batch
    try:
        ask = lambda *parts: fullshift.ask("POST", "/robot", there["key"], {key: one for part in parts for key, one in (part or {}).items()}, timeout=8)
        status, reply = ask(known, more, events)
        if status in (400, 409) and events:
            status, reply = ask(known, more)
            deaf = status == 200
        if status == 400 and more and phase != "closed":
            status, reply = ask(known)
            old = deaf = True
        # Process a managed hold even when another setting is missing or
        # its cache cannot be written. The hardware protection is separate.
        if status == 200 and isinstance(reply, dict):
            with contextlib.suppress(OSError):
                approved.heard(folder, reply.get("job"))
        if status != 200 or "ai" not in reply:  # an Office that has lost its records is no reason to stop a robot
            return False
        if reply.get("connected") is False:  # another computer took its place, or Fullshift cut it off
            forget(folder)
            return False
        with contextlib.suppress(OSError):  # a full disk is no reason not to hear the rest
            keep(folder, reply["ai"])
            if "checker" in reply:
                check.keep(folder, reply["checker"])
            if isinstance(reply.get("setup"), str) and reply["setup"][:40] != told(folder):
                tell(folder, reply["setup"])
            if isinstance(reply.get("people"), dict):
                numbers = {k: v[:120] for k, v in reply["people"].items() if k in ("emergency", "site", "fullshift") and isinstance(v, str)}
                if numbers != people(folder):
                    write_json(Path(folder) / PEOPLE, numbers, private=True)
        return dict(reply, old=old, deaf=deaf and bool(events))
    except (fullshift.Away, Trouble):
        return False


def _money(value):
    return type(value) in (int, float) and 0 <= value <= 10_000


def _make(row):
    if row.get("boss"):
        boss, model = _make(row["boss"]), _make({**row, "boss": None})
        if not isinstance(boss, Chat) or not isinstance(model, Movement):
            raise Trouble("Only a chat AI can be the boss, and only of a robot model.")
        return Boss(boss, model)
    kind, name, url, model, key = (row[k] for k in ("kind", "name", "url", "model", "key"))
    try:
        if kind == "chat" and url.rstrip("/") == "https://api.openai.com/v1" and model in ("gpt-6.3-astra", "gpt-6.2-sol"):
            return Responses(url, model, key, name=name, think=row.get("think"), points=row.get("points"))
        if kind in ("chat", "gemini"):
            return (Chat if kind == "chat" else Gemini)(url, model, key, name=name, think=row.get("think"), points=row.get("points"))
        if kind == "act":
            _address(url)
            return Movement(lambda words: Act(url, key, words), name, kind)
        if kind == "openpi":
            from .open_model import _address as line

            line(url)
            return Movement(lambda words: Openpi(url, key, model), name, kind)
        if kind == "dream" and key and model:
            return Movement(lambda words: Dream(key, model), name, kind)
    except ValueError as problem:
        raise Trouble(str(problem)) from None
    raise Trouble("This AI is not described completely, or its kind is not known here.")


def _address(url):
    """Pictures and keys travel encrypted, or not at all."""
    parts = urlsplit(url if isinstance(url, str) else "")
    if not parts.hostname or parts.username or parts.query or not (
            parts.scheme == "https" or parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost")):
        raise ValueError("Give an https address, without a key in it.")
