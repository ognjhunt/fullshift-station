"""Wait for the scheduler to have started the stand-in, then say exactly what happened.

    python verify.py STATION_FOLDER started N [SECONDS]     wait until it has been started N times in all (fails after SECONDS)
    python verify.py STATION_FOLDER quiet N SECONDS         wait SECONDS and fail if it was started more than N times in all
"""
import json
import subprocess
import sys
import time
from pathlib import Path

station, mode, count = Path(sys.argv[1]), sys.argv[2], int(sys.argv[3])
seconds = int(sys.argv[4]) if len(sys.argv) > 4 else 200
log = station / "agent-starts.log"


def starts():
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


deadline = time.time() + seconds
while time.time() < deadline and (mode == "quiet" or len(starts()) < count):
    time.sleep(5)
seen = starts()
for one in seen:
    print("started:", json.dumps(one))
listed = subprocess.run([sys.executable, str(station / "fullshift"), "checked"], capture_output=True, encoding="utf-8", cwd=str(station)).stdout
print("answers saved:\n" + listed)
if mode == "started" and len(seen) < count:
    sys.exit(f"the scheduler started the stand-in {len(seen)} times in {seconds} s; expected {count}")
if mode == "quiet" and len(seen) > count:
    sys.exit(f"the stand-in was started {len(seen)} times; it should have stayed quiet after {count}")
if seen and seen[-1]["has_a_terminal"]:
    sys.exit("the stand-in was started with a terminal attached; a scheduled start should have none")
print("ok")
