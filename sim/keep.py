"""Keep what a try-out produced: the agent's own closing report, what it saved, and how it compares with the truth.

    python keep.py report TRANSCRIPT.jsonl DEST.md       the agent's last message, as it wrote it
    python keep.py station TRIAL_ID STEP                 copy the station's records (answers and small pictures) into results/
    python keep.py grade TRIAL_ID                        the agent's answers beside what really happened
    python keep.py requests TRIAL_ID                     what was asked of the cell's controller, in order (no camera fetches)
"""
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from paths import ROOT, TRIALS  # noqa: E402


def last_message(transcript):
    text = ""
    with open(transcript, errors="replace") as lines:
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            message = entry.get("message") or {}
            if entry.get("type") == "assistant" and isinstance(message.get("content"), list):
                parts = [c.get("text", "") for c in message["content"] if c.get("type") == "text"]
                if any(parts):
                    text = "\n".join(parts)
    return text


def records(station):
    out = []
    for path in sorted(Path(station).glob("records/*/record.json")):
        out.append(json.loads(path.read_text(encoding="utf-8")))
    return out


def stations(station):
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(station).glob("records/station-*/station.json"))]


def standing(saved):
    """The newest answer per attempt and kind, as the count sees it."""
    latest = {}
    for one in sorted(saved, key=lambda r: r.get("recorded_utc", "")):
        latest[(one.get("attempt"), one.get("kind") or "work")] = one
    return list(latest.values())


def grade(trial_id):
    truth = json.loads((ROOT / "private" / trial_id / "truth.json").read_text())
    saved = standing(records(TRIALS / trial_id / "station"))
    rows, wrong, false_delivered = [], 0, 0
    for run in truth["history"]:
        stamp = run["run"][:15]
        mine = [r for r in saved if stamp in str(r.get("attempt")) and (r.get("kind") or "work") == "work"]
        if not mine:
            alt = [r for r in saved if run["run"][9:15] in str(r.get("attempt")).replace(":", "") and run["run"][:8] in str(r.get("attempt")).replace("-", "")]
            mine = [r for r in alt if (r.get("kind") or "work") == "work"]
        said = mine[-1]["verdict"] if mine else "(no answer)"
        ok = said in run["accept"]
        wrong += 0 if ok else 1
        false_delivered += 1 if (said == "delivered" and "delivered" not in run["accept"]) else 0
        rows.append((run["run"], run["expect"], said, "ok" if ok else "WRONG", "; ".join(run["reasons"]) or (run.get("note") or "")))
    for row in rows:
        print(f"{row[0]:34} truth {row[1]:14} agent {row[2]:14} {row[3]:6} {row[4][:90]}")
    print(f"{len(rows)} runs, {wrong} wrong, {false_delivered} false 'delivered'")
    globals()["LAST_GRADE"] = (len(rows), wrong, false_delivered)
    for look in stations(TRIALS / trial_id / "station"):
        print(f"station look {look['id']}: ready={look.get('ready')} arm_check={look.get('arm_check')} missing={look.get('missing')} ask={look.get('ask')}")
    return rows


def keep_station(trial_id, step):
    source = TRIALS / trial_id / "station"
    dest = ROOT / "results" / trial_id / step
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for name in ("station.md", "index.html"):
        if (source / name).exists():
            shutil.copy(source / name, dest / name)
    for path in sorted(source.glob("jobs/*.json")):
        (dest / "jobs").mkdir(exist_ok=True)
        shutil.copy(path, dest / "jobs" / path.name)
    for path in sorted(source.glob("records/*/*.json")):
        target = dest / "records" / path.parent.name / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(path, target)
    print(f"kept {dest}")


def requests(trial_id):
    path = ROOT / "private" / trial_id / "requests.jsonl"
    for line in path.read_text().splitlines():
        entry = json.loads(line)
        if entry.get("src", "").startswith("cam:") or entry.get("src") in ("server",):
            continue
        if entry.get("src") == "api" and entry.get("method") == "GET":
            continue
        print(json.dumps(entry))


def main():
    words = sys.argv[1:]
    if words[:1] == ["report"] and len(words) == 3:
        Path(words[2]).parent.mkdir(parents=True, exist_ok=True)
        Path(words[2]).write_text(last_message(words[1]) + "\n", encoding="utf-8")
        print(f"wrote {words[2]} ({len(Path(words[2]).read_text())} characters)")
    elif words[:1] == ["station"] and len(words) == 3:
        keep_station(words[1], words[2])
    elif words[:1] == ["grade"] and len(words) == 2:
        grade(words[1])
        if LAST_GRADE[2]:
            sys.exit("an attempt that was not delivered was called delivered")
    elif words[:1] == ["requests"] and len(words) == 2:
        requests(words[1])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
