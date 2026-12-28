"""Test receiver in its own process. Keep hashes and pixel checks, never a shift's worth of base64."""
import base64
import hashlib
import io
import json
import sys
import time
import unittest
from pathlib import Path

JOB = "FS-7255362ABCDE"
KIT = "HW-7255362ABCDE"


def roles(count):
    return [("main", "dev-b")] if count == 1 else [("above", "dev-a"), ("side", "dev-b"), ("robot", "dev-c"), ("opposite", "dev-d")][:count]


def inspect_photo(shot):
    from PIL import Image
    from tests.browser.drive import tower
    data = base64.b64decode(shot["jpeg"], validate=True)
    image = Image.open(io.BytesIO(data)).convert("RGB")
    w, h = image.size
    def white(i):
        return int(sum(image.getpixel((round((246+i*12)*w/1280), round(36*h/720)))) > 380)
    tag = sum(white(i) << i for i in range(10))
    cubes = None
    if shot["camera"] in ("side", "main") and shot["when"] != "during":
        if w != 1280:
            buf = io.BytesIO()
            image.resize((1280, 720)).save(buf, format="JPEG", quality=95)
            data_for_judge = buf.getvalue()
        else:
            data_for_judge = data
        cubes = tower(data_for_judge)
    return dict(when=shot["when"], camera=shot["camera"], at=shot["at"], bytes=len(data), tag=tag,
                width=w, height=h, cubes=cubes, sha256=hashlib.sha256(data).hexdigest())


def serve(src, folder, views, signal):
    sys.path.insert(0, str(Path(src) / "next"))
    from tests.bench import Fullshift, fullshift
    test = unittest.TestCase()
    table = {}
    config = dict(shifts=True, job=JOB, retention=2)
    if signal:
        config["hardware"] = dict(name="Drawn workcell", id=KIT, alignment="scene", driver="vendor",
                                  views=[name for name, _ in roles(views)])
    until = int((time.time()+9*3600)*1000)
    path = folder / "receiver.jsonl"

    class Office(Fullshift):
        def take(self, method, url, body, key):
            began = time.time()
            route = url.split("/api/fleet")[-1]
            row = dict(at=began, path=route, method=method,
                       body_bytes=len(json.dumps(body).encode()) if body else 0)
            if (folder / "away").exists():
                status, reply = 503, {}
            elif route == "/pair" and key == self.code:
                status, reply = 200, dict(token=self.token, **config)
            elif key != self.token:
                status, reply = 401, {"connected": False}
            elif route == "/live":
                row["live"] = {k: body[k] for k in ("state", "queued", "last", "fault", "hidden")}
                status, reply = 200, dict(monitoring=True, until=until, jobTiming=True, **config)
            elif route.startswith("/jobs/"):
                n = int(route.split("/")[-1])
                if method == "PUT":
                    shots = [inspect_photo(s) for s in body["photos"]]
                    counts = {one["when"]: one["cubes"] for one in shots if one["cubes"] is not None}
                    answer = "can't tell"
                    if not body.get("unseen") and "before" in counts and "after" in counts:
                        if counts["after"] == 6:
                            answer = "not a job" if counts["before"] == 6 else "finished"
                        else:
                            answer = "not finished" if counts["after"] > counts["before"] else "not a job"
                    row.update(number=n, shots=shots, answer=answer, unseen=body.get("unseen"),
                               unwatched=body.get("unwatched"), timing=body.get("timing"),
                               started=body["started"], ended=body["ended"])
                    payload = dict(job=n, answer=answer, because="Synthetic pixel check", kept=[one["sha256"] for one in shots])
                    if table.setdefault(n, payload) != payload:
                        row["mismatch"] = True
                status, reply = (200, table[n]) if n in table else (404, {"error": "absent"})
            else:
                status, reply = super().take(method, url, body, key)
            row.update(status=status, reply_bytes=len(json.dumps(reply).encode()), elapsed_ms=(time.time()-began)*1000)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, separators=(",", ":"))+"\n")
            return status, reply

    service = Office(test)
    print(json.dumps({"address": fullshift.ADDRESS, "code": service.code}), flush=True)
    try:
        sys.stdin.readline()
    finally:
        test.doCleanups()


if __name__ == "__main__":
    serve(sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), sys.argv[4] != "camera")
