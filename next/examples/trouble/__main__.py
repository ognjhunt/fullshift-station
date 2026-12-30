"""Runs situations, each in a process of its own, and shows a table. See the text of the package."""

import argparse
import importlib
import json
import os
import pkgutil
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import __doc__ as TEXT
from . import __path__, bench

# This computer was too busy, so what happened is no finding: so many seconds without a turn of the simulation, or these words.
PAUSE, SLOW = 0.25, "program was interrupted|loop that moves the arms is not running"


def find():
    """Every situation in every file of this folder."""
    for module in pkgutil.iter_modules(__path__):
        if module.name not in ("bench", "rig", "__main__"):
            importlib.import_module(f"{__package__}.{module.name}")
    return bench.ALL


def inside(one, folder, seed, quick):
    """One situation, in this process. It never comes back: what still holds the arms ends with the process."""
    from station import brains, robot

    from .rig import Rig

    sys.setswitchinterval(0.001)
    robot.OFFICE = 1  # it checks in every 20 seconds. Nobody wants to wait for that here
    if one.tenth:
        robot.QUIET, robot.SECONDS, chat = robot.QUIET / 10, robot.SECONDS / 10, brains.Chat
        brains.Chat = lambda *given, **named: chat(*given, wait=12, **named)
    rig = Rig(Path(folder) / "robot", one.things, seed)
    try:
        row = bench.run(one, rig, quick)
    except RuntimeError as problem:
        row = dict(id=one.id, group=one.group, what=one.what, broken=str(problem), measured=dict(longest_pause=rig.late))
    (Path(folder) / "row.json").write_text(json.dumps(row))
    sys.stdout.flush()
    os._exit(0)


def outside(one, seed, quick, window):
    """One situation in a new process, again if this computer was too busy."""
    for _ in range(3):
        with tempfile.TemporaryDirectory(prefix="trouble-") as folder:
            begun = time.monotonic()
            words = [sys.executable, "-B", "-m", __package__, one.id, "--inside", folder, "--seed", str(seed)] + ["--quick"] * quick
            with open(Path(folder) / "window.txt", "w+b") as said:
                try:
                    subprocess.run(words, stdout=said, stderr=said, timeout=150)
                    why = "it ended without a result"
                except subprocess.TimeoutExpired:
                    why = "it hung"
                said.seek(0)
                printed = said.read().decode(errors="replace")
            if window:
                print(printed)
            file = Path(folder) / "row.json"
            row = json.loads(file.read_text()) if file.exists() else dict(id=one.id, group=one.group, what=one.what, broken=f"{why}: {printed[-600:]}")
        row.setdefault("measured", {})["took_seconds"] = round(time.monotonic() - begun)
        busy = row.get("measured", {}).get("longest_pause", 0) > PAUSE or not re.search(SLOW, "|".join(one.person)) and re.search(SLOW, str(row))
        if not busy:
            return row
        print(f"{one.id}: this computer was too busy. Once more.", file=sys.stderr, flush=True)
    return dict(row, busy=True)


def main():
    parser = argparse.ArgumentParser(prog="python -m examples.trouble", description=TEXT.split("\n")[0])
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--group")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--json")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--inside", help=argparse.SUPPRESS)
    given, there = parser.parse_args(), find()
    unknown = [name for name in given.ids if name not in there]
    if unknown:
        parser.error(f"There is no situation {', '.join(unknown)}. --list shows what there is.")
    chosen = [one for one in there.values() if (not given.ids or one.id in given.ids) and given.group in (None, one.group)]
    if given.inside:
        return inside(chosen[0], given.inside, given.seed, given.quick)
    if given.list:
        for one in chosen:
            print(f"{one.group:10} {one.id:20} {one.what}\n{'':32}should: {' or '.join(one.should)}")
        return
    bench.same_page()
    rows = []
    for one in chosen:
        row = outside(one, given.seed, given.quick, given.window)
        rows.append(row)
        if given.json:  # after each one, so that a list that is cut short is not lost
            Path(given.json).write_text(json.dumps(rows, indent=1))
        if "broken" in row:
            print(f"BROKEN              {one.id:20} {row['broken']}", flush=True)
            continue
        noticed = "never" if row["noticed_seconds"] is None else f"{row['noticed_seconds']:.1f} s"
        print(f"{row['verdict'].upper():19} {one.id:20} {noticed:>7}  {'arms safe' if row['arms_safe'] else 'NOT SAFE '}  {row['did']}\n"
              f"{'':41}should: {row['should']}\n{'':41}the page: {row['person_told']}\n{'':41}the Office: {row['office_told']}\n{'':41}go on: {row['could_go_on']}"
              + (f"\n{'':41}THE SITE SAW THE NAME OF THE AI" if row["measured"]["ai_named_to_site"] else "")
              + (f"\n{'':41}THIS COMPUTER WAS TOO BUSY, so this is no finding" if row.get("busy") else ""), flush=True)
    counts = {}
    for row in rows:
        counts[row.get("verdict", "broken")] = counts.get(row.get("verdict", "broken"), 0) + 1
    print(", ".join(f"{n} {name}" for name, n in counts.items()))


if __name__ == "__main__":
    main()
