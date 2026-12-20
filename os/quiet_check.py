"""The small check with no AI in it that stands in front of the agent.

    python quiet_check.py STATION_FOLDER RUNS_FOLDER

Prints the finished runs that have no answer yet, one per line, and exits 0. Exits 1 when there is nothing to do,
so quiet times cost nothing. A run is finished when its run.json says so; one still running is left alone.
"""
import json
import subprocess
import sys
from pathlib import Path

station, runs = Path(sys.argv[1]), Path(sys.argv[2])
listed = subprocess.run([sys.executable, str(station / "fullshift"), "checked"], capture_output=True, encoding="utf-8",
                        cwd=str(station)).stdout
answered = {line.split("  |  ")[0].strip() for line in listed.splitlines() if "  |  " in line}
waiting = []
for note in sorted(runs.glob("*/run.json")):
    run = json.loads(note.read_text(encoding="utf-8"))
    if run.get("state") != "running" and note.parent.name not in answered:
        waiting.append(note.parent.name)
print("\n".join(waiting))
sys.exit(0 if waiting else 1)
