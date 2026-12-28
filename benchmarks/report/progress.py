"""Read live checkpoints without starting, stopping or changing a test. No provisional passes."""
import argparse
import gzip
import json
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from compare import describe


def progress(path):
    result = json.loads(path.read_bytes())
    settings = result["settings"]
    kind = settings["workload"]
    if kind not in ("browser", "outage", "shift", "tk-run", "tk-shift"):
        raise ValueError("Choose a job workload with a .samples.jsonl.gz file")
    stream = path.with_suffix(".samples.jsonl.gz")
    output = dict(workload=kind, revision=result.get("commit"), target=settings["attempts"],
                  started=result["started"], ended=result.get("ended"),
                  failures=len(result["failures"]), checkpoints=0, incomplete_tail=False,
                  remaining_mib_at_results=shutil.disk_usage(path.parent).free//(1 << 20))
    saved = 0
    first_origin = None
    data = defaultdict(list)
    rates = defaultdict(list)
    if stream.is_file():
        try:
            with gzip.open(stream, "rt", encoding="utf-8") as f:
                for line in f:
                    if not line.endswith("\n"):
                        output["incomplete_tail"] = True
                        break
                    row = json.loads(line)
                    if row["attempt"] != output["checkpoints"]+1:
                        raise ValueError("Missing or repeated attempt checkpoint")
                    output["checkpoints"] += 1
                    output["latest"] = datetime.fromtimestamp(row["time"], timezone.utc).isoformat()
                    difference = row.get("clock_difference_s")
                    if difference is None and "command" in row and "period" in settings:
                        # Older Tk checkpoints record the wall- and timer-based
                        # start of each CLI invocation. Compare with the first
                        # command, allowing for real fixture generation time.
                        command = row["command"]
                        if "command_ns" in command and "input_ms" in command:
                            elapsed = (row["attempt"]-1)*settings["period"] + command["input_ms"]/1000
                            origin = command["command_ns"]/1e9-elapsed
                            if first_origin is None:
                                first_origin = origin
                            difference = origin-first_origin
                    if difference is not None:
                        output["max_clock_difference_s"] = max(output.get("max_clock_difference_s", 0), abs(difference))
                        if abs(difference) > 2:
                            output.setdefault("first_clock_mismatch", row["attempt"])
                    if "command" in row:
                        data["record_ms"].append(row["command"]["record_ms"])
                        output["reported_at_last_command"] = row["reported"]
                    else:
                        batch = row["batch"]
                        saved += len(batch.get("save_at_ms", []))
                        for key in ("observer_ms", "interaction_ms", "grey_ms", "encode_ms", "long_task_ms"):
                            data[key].extend(batch.get(key, []))
                        for camera in row["rates"]:
                            if isinstance(camera.get("fps"), (int, float)):
                                rates[camera["key"]].append(camera["fps"])
        except EOFError:
            # The last gzip member can still be open while the writer works.
            output["incomplete_tail"] = True
    if kind.startswith("tk-"):
        output["record_commands"] = len(data["record_ms"])
    else:
        output.update(saved_responses=saved, intervals_over_500ms=sum(t > 500 for t in data["observer_ms"]))
        output["fps_samples"] = {role: describe(values) for role, values in rates.items()}
    output["latencies"] = {key: describe(values) for key, values in data.items()}
    # A completed command may still be waiting for a watch update or receipt.
    # Only the end-of-run reconciliation and measurements can check the targets.
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("records", nargs="+", type=Path)
    for record in cli.parse_args().records:
        print(json.dumps(progress(record), indent=1, allow_nan=False))
