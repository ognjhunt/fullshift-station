"""A stand-in for the operator's agent, for machines that have none. It is not an AI and judges nothing.

    python stand_in_agent.py STATION_FOLDER RUNS_FOLDER "the one plain request"

It writes down that it was started, how, and with which request, and saves an honest "cannot tell" for each waiting
run, so the rest of the chain (the count, the page, the next quiet check) can be seen working.
"""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

def shows_a_window():
    """Is this process on a screen a person could see? On Windows a hidden console still counts as a terminal, so ask the window itself."""
    if os.name == "nt":
        import ctypes
        window = ctypes.windll.kernel32.GetConsoleWindow()
        return bool(window and ctypes.windll.user32.IsWindowVisible(window))
    return sys.stdin is not None and sys.stdin.isatty()


station, runs, request = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
waiting = subprocess.run([sys.executable, str(Path(__file__).with_name("quiet_check.py")), str(station), str(runs)],
                         capture_output=True, encoding="utf-8").stdout.split()
with open(station / "agent-starts.log", "a", encoding="utf-8") as log:
    log.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "request": request, "folder": os.getcwd(),
                          "shows_a_window": shows_a_window(), "user": os.environ.get("USERNAME") or os.environ.get("USER") or "",
                          "waiting": waiting,
                          "path": os.environ.get("PATH", "")[:200]}) + "\n")
for name in waiting:
    finding = {"job": "stack-all-cubes", "attempt": name, "kind": "work", "source": "saved run", "verdict": "cannot tell",
               "because": ["Checked by a stand-in with no eyes: this machine has no agent on it."],
               "ask": "A person or a real agent has to look at this one.", "checked_by": "stand-in (not an AI)"}
    subprocess.run([sys.executable, str(station / "fullshift"), "record"], input=json.dumps(finding), encoding="utf-8",
                   cwd=str(station), check=True, capture_output=True)
