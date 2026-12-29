"""Stand-ins for the three AIs that only decide. They refuse what the makers' pages forbid and answer in the makers' form.

They look at nothing: what they say is given by the test. `Pretend("jev", {"dropped": 0.9, "next": {"hold": 1.0}})`.
A question that is not named gets the same chance for every answer. Written after the pages of 29 December 2026.
"""

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "Secret-Key-123"


class Refused(Exception):
    pass


def need(good, why):
    if not good:
        raise Refused(why)


def only(row, *known):
    need(isinstance(row, dict) and set(row) <= set(known), f"unknown field in {sorted(row) if isinstance(row, dict) else row}")


class Pretend:
    """One maker on this computer. `next` holds what it does first: a status with a body, or a function that waits."""

    PATH = {"gemini": "/v1beta/decisions", "openai": "/v1/decisions", "jev": "/v1/systemone"}

    def __init__(self, kind, says=None):
        self.kind, self.says, self.got, self.next, pretend = kind, says or {}, [], [], self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                pretend.got.append(body)
                status, answer, more = 200, None, {}
                if pretend.next:
                    status, answer, *rest = (pretend.next.pop(0))()
                    more = rest[0] if rest else {}
                elif self.path != pretend.PATH[kind]:
                    status, answer = 404, {"error": {"code": "not_found", "message": self.path}}
                if answer is None:
                    try:
                        answer = getattr(pretend, kind)(self.headers, json.loads(body))
                    except Refused as problem:
                        status, answer = 400, pretend.refusal(str(problem))
                self.send_response(status)
                for name, value in more.items():
                    self.send_header(name, value)
                self.end_headers()
                try:
                    self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode())
                except OSError:
                    pass  # the other side no longer waits

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}" + self.PATH[kind].rsplit("/", 1)[0]

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def refusal(self, why):
        return {"detail": {"message": why}} if self.kind == "jev" else {"error": {"code": "invalid_request", "message": why}}

    def chances(self, name, options):
        """What the test wants said, or no idea at all."""
        said = self.says.get(name)
        if said is None:
            return {one: round(1 / len(options), 3) for one in options}
        said = dict(enumerate(said)) if isinstance(said, (list, tuple)) else said
        return {one: said.get(one, 0.0) for one in options}

    def gemini(self, headers, body):
        need(headers["x-goog-api-key"] == KEY and not headers["Authorization"], "key")
        only(body, "model", "input", "questions")
        need(body["model"] and body["input"], "Input can't be empty.")
        pictures = 0
        for part in body["input"]:
            if part["type"] == "text":
                only(part, "type", "text")
                need(isinstance(part["text"], str), "text")
            else:
                only(part, "type", "data", "mime_type", "resolution")
                need(part["type"] == "image" and part["mime_type"] == "image/jpeg" and base64.b64decode(part["data"], validate=True)[:2] == b"\xff\xd8"
                     and part["resolution"] in ("low", "medium", "high", "ultra_high"), "image")
                pictures += {"low": 280, "high": 1120}[part["resolution"]]
        need(isinstance(body["questions"], dict) and 1 <= len(body["questions"]) <= 1000, "1 to 1,000 questions")
        need(all(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) for name in body["questions"]), "Question key")
        answers = {name: self.typed(name, question, ("true_description", "false_description"), 255) for name, question in body["questions"].items()}
        for answer in answers.values():
            answer["confidence"] = 0.5
        text = len(json.dumps(body["questions"])) // 4
        return {"answers": answers, "usage": {"total_input_tokens": pictures + text, "total_output_tokens": 0, "total_tokens": pictures + text,
                                              "input_tokens_by_modality": [{"modality": "text", "tokens": text}, {"modality": "image", "tokens": pictures}]}}

    def jev(self, headers, body):
        need(headers["Authorization"] == "Bearer " + KEY, "key")
        only(body, "model", "state", "questions", "assets")
        assets, strings = body.get("assets"), json.dumps([body["state"], body["questions"]])
        need(assets is None or assets and headers["TypeSafe-Danger-Zone-Images"] == "true", "Images are not turned on.")
        for mark, asset in (assets or {}).items():
            only(asset, "type", "format", "data_base64")
            need(asset["type"] == "image" and asset["format"] in ("png", "jpg", "jpeg") and base64.b64decode(asset["data_base64"], validate=True), "asset")
            need(strings.count(mark) == 1, "An asset that is not referenced, or that is there twice.")
        answers = {name: self.typed(name, question, ("true", "false"), 10) for name, question in body["questions"].items()}
        for answer in answers.values():
            if answer["type"] != "noul":
                answer["confidence"] = 0.5
        return {"model": "jev-1.16.0", "answers": answers, "usage": {"input_tokens": 100 + len(strings) // 4, "output_tokens": 12}}

    def typed(self, name, question, words, levels):
        """The question and the answer that Google and TypeSafe write alike."""
        only(question, "type", "instructions", "criteria")
        need(isinstance(question["instructions"], str) and question["instructions"], "instructions")
        criteria = question.get("criteria")
        if question["type"] == "noul":
            only(criteria or {}, *words)
            return {"type": "noul", "noul": self.says.get(name, 0.5)}
        if question["type"] == "choice":
            need(isinstance(criteria, dict) and 2 <= len(criteria) <= 255, "2 to 255 options")
            need(all(one == one.strip() and 1 <= len(one) <= 128 for one in criteria), "Option key")
            chances = self.chances(name, criteria)
            return {"type": "choice", "choice": max(chances, key=chances.get), "probabilities": dict(sorted(chances.items()))}
        need(question["type"] == "score" and isinstance(criteria, list) and 2 <= len(criteria) <= levels and all(criteria), "levels")
        chances = self.chances(name, range(len(criteria)))
        return {"type": "score", "score": sum(n * p for n, p in chances.items()), "legend": {str(n): text for n, text in enumerate(criteria)},
                "probabilities": {str(n): p for n, p in chances.items()}}

    def openai(self, headers, body):
        need(headers["Authorization"] == "Bearer " + KEY, "key")
        only(body, "model", "input", "questions", "prompt_cache_key", "prompt_cache_options", "safety_identifier")
        pictures = 0
        for item in body["input"]:
            only(item, "role", "content", "type")
            need(item["role"] == "user" or item["role"] in ("developer", "system") and isinstance(item["content"], str), "role")
            for part in item["content"] if isinstance(item["content"], list) else ():
                if part["type"] == "input_text":
                    only(part, "type", "text")
                else:
                    only(part, "type", "image_url", "detail")
                    head, data = part["image_url"].split(",")
                    need(part["type"] == "input_image" and head == "data:image/jpeg;base64" and base64.b64decode(data, validate=True)
                         and part["detail"] in ("low", "high", "auto", "original"), "image")
                    pictures += {"low": 231, "high": 360}[part["detail"]]
        need(isinstance(body["questions"], list) and 1 <= len(body["questions"]) <= 400, "1 to 400 questions")
        answers = []
        for question in body["questions"]:
            name = question.get("name")
            need(isinstance(question["instructions"], str), "instructions")
            if self.says.get(name) == "refusal":
                answers.append({"type": "refusal", "name": name})
            elif question["type"] == "predicate":
                only(question, "type", "name", "instructions")
                answers.append({"type": "predicate", "name": name, "probability": self.says.get(name, 0.5)})
            elif question["type"] == "choice":
                only(question, "type", "name", "instructions", "choices")
                for one in question["choices"]:
                    only(one, "value", "description")
                values = [one["value"] for one in question["choices"]]
                need(2 <= len(values) <= 255 and len(set(values)) == len(values), "2 to 255 choices")
                chances = self.chances(name, values)
                answers.append({"type": "choice", "name": name, "choice": max(chances, key=chances.get), "confidence": 0.5,
                                "probabilities": [{"value": one, "probability": p} for one, p in chances.items()]})
            else:
                only(question, "type", "name", "instructions", "levels")
                need(question["type"] == "score" and 2 <= len(question["levels"]) <= 10, "2 to 10 levels")
                chances = self.chances(name, range(len(question["levels"])))
                answers.append({"type": "score", "name": name, "score": sum(n * p for n, p in chances.items()), "confidence": 0.5, "probabilities": [
                    {"value": n, "label": question["levels"][n]["label"], "probability": p} for n, p in chances.items()]})
        tokens = pictures + len(json.dumps(body["questions"])) // 4
        return {"model": body["model"], "answers": answers, "usage": {
            "input_tokens": tokens, "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": 0, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": tokens}}
