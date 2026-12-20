"""Make a small folder of saved runs for the schedule try-out: some finished, one still running."""
import json
import sys
from pathlib import Path

runs = Path(sys.argv[1])
for name, state in (zip(sys.argv[2::2], sys.argv[3::2])):
    folder = runs / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "run.json").write_text(json.dumps({"run": name, "state": state, "result": "DONE 5/5" if state == "finished" else None}), encoding="utf-8")
print(sorted(p.name for p in runs.iterdir()))
