"""Structural checks only. Slow shared CI hosts should not set field-performance policy."""
import json
import sys
from pathlib import Path


def check(record):
    if record.get("failures") or not record.get("ended"):
        raise ValueError("Incomplete workload or failed checks")
    settings = record["settings"]
    if settings["workload"] != "quick" or not settings["profile"]:
        raise ValueError("Run quick with --profile")
    measurements = record["measurements"]
    for size in ("0", "480"):
        row = measurements["quick"][size]
        for name in (["warm", "mark", "edit"] if int(size) else ["warm", "mark"]):
            action = row[name]
            if len(action["wall_ms"]) != settings["samples"]:
                raise ValueError("Missing samples")
            calls = action["profile"]["calls"]
            stats = calls["posix.stat"] + calls["nt.stat"] + calls.get("posix.fstat", 0) + calls.get("nt.fstat", 0)
            opened = calls["_io.open"] + calls.get("posix.open", 0) + calls.get("nt.open", 0)
            reads = calls.get("posix.read", 0) + calls.get("nt.read", 0)
            if (calls["everything"] or calls["scandir"] or calls["listdir"] or stats > 200
                    or calls["read_json"] > 32 or opened > 32 or reads > 64
                    or calls["_dates"] > (3 if name == "edit" else 0)):
                raise ValueError(f"{size} {name} scanned a history or exceeded the fixed I/O budget: {calls}")
            if name == "mark" and (calls["builtins.sorted"] or calls["fsync"]):
                raise ValueError("An idle poll sorted or wrote data")
        cli = measurements["standalone"][size]
        if sum(cli["outcomes"].values()) != int(size) or not cli["pack_files"]:
            raise ValueError("Report or export was incomplete")
    if not measurements["uploads"]["retry_drain"]["wall_ms"]:
        raise ValueError("The dropped-acknowledgment case did not run")


if __name__ == "__main__":
    check(json.loads(Path(sys.argv[1]).read_bytes()))
    print("Bounded history reads, export and queue checks passed. No wall-clock gate.")
