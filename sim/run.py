"""Build a try-out, bring its simulated cell up or down, or talk to the cell's private controls.

    python run.py build SCENARIO TRIAL_ID PORT      make the folders (prints where they are)
    python run.py up TRIAL_ID                       start the cell and wait until it answers
    python run.py down TRIAL_ID                     stop it
    python run.py control TRIAL_ID '{"op": "truth"}'
"""
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
TRIALS = Path(os.environ.get("FST_TRIALS") or "/private/tmp/claude-502/s/902162022576/scratchpad/trials")


def private(trial_id):
    return ROOT / "private" / trial_id


def control(trial_id, body):
    spec = json.loads((private(trial_id) / "server.json").read_text())
    request = urllib.request.Request(f"http://127.0.0.1:{spec['ports']['control']}/", data=json.dumps(body).encode(),
                                     headers={"X-Token": spec["token"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=200) as answer:
        return json.loads(answer.read())


def up(trial_id):
    folder = private(trial_id)
    log = open(folder / "server.out", "ab")
    process = subprocess.Popen([sys.executable, str(HERE / "server.py"), str(folder / "server.json")], stdout=log, stderr=log,
                               start_new_session=True, cwd=str(folder))
    (folder / "server.pid").write_text(str(process.pid))
    spec = json.loads((folder / "server.json").read_text())
    for _ in range(100):
        time.sleep(0.2)
        if process.poll() is not None:
            sys.exit(f"the cell stopped at once; see {folder / 'server.out'}")
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{spec['ports']['api']}/api/v1/status", timeout=2) as answer:
                answer.read()
            print(f"cell {trial_id} is up, pid {process.pid}")
            return
        except OSError:
            continue
    sys.exit("the cell did not answer in 20 s")


def down(trial_id):
    pid_file = private(trial_id) / "server.pid"
    if not pid_file.exists():
        return
    try:
        os.kill(int(pid_file.read_text()), signal.SIGTERM)
    except ProcessLookupError:
        pass
    pid_file.unlink()
    print(f"cell {trial_id} is down")


def main():
    words = sys.argv[1:]
    if words[:1] == ["build"] and len(words) == 4:
        import scenarios
        from build import build
        made = build(scenarios.get(words[1]), words[2], TRIALS, int(words[3]))
        print(json.dumps({k: made[k] for k in ("trial", "station", "robot", "private", "ports")}, indent=1))
        for row in made["truth"]:
            print(f"  {row['run']}  expect {row['expect']:14}  claim {row['claim']!r:22}  {'; '.join(row['reasons'])}")
    elif words[:1] == ["up"] and len(words) == 2:
        up(words[1])
    elif words[:1] == ["down"] and len(words) == 2:
        down(words[1])
    elif words[:1] == ["control"] and len(words) == 3:
        print(json.dumps(control(words[1], json.loads(words[2])), indent=1))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
