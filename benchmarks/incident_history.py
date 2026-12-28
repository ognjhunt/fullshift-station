"""Supply isolated Watch histories to the real reader, command and optional Tk panel."""
import json
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from run import MIB, measure, room
from workloads import profile


def history(root, size):
    """One open hold and the remaining archived incidents. No active watch or alert channels."""
    import common
    import incidents
    root.mkdir()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    common.write(root / "watch" / "now.json", dict(at=common.stamp(now), shift=dict(state="on", end=None),
                                                   robot={}, incidents=[], cameras=[], problems=[]))
    latest = None
    for i in range(size):
        opened = now - timedelta(minutes=5*(size-i))
        latest = f"{opened:%Y%m%d-%H%M}-camera-moved-{i+1}"
        place = incidents.folder(root, latest)
        place.mkdir(parents=True)
        events = [dict(at=common.stamp(opened), event="opened", kind="camera_moved", by="Station",
                       who="station", seen="View shifted", part="overhead", level="now", needs=[], evidence=[])]
        if i < size-1:
            events.append(dict(at=common.stamp(opened+timedelta(minutes=1)), event="false alarm",
                               by="Test", person="Test", who="person", why="Checked on the bench"))
        (place / "events.jsonl").write_text("".join(json.dumps(row)+"\n" for row in events), encoding="utf-8")
    return latest


def exercise(args, src, home, report, save):
    import actions
    import incidents
    results = report["measurements"][args.workload] = {}
    for size in sorted(set(args.sizes)):
        room(home, 64*MIB + size*16000)
        root = home / f"history-{size}"
        current = history(root, size)
        if args.incident_age == "recent":
            # The process exits after this workload. Hold only the reader's
            # clock in its first tick, leaving Tk and all timers on real time.
            tick = time.time_ns()
            incidents.time = SimpleNamespace(time_ns=lambda: tick)
        elif args.incident_age == "settled" and size:
            time.sleep(1.1)  # Outside all timers. Coarse clocks still require byte reads.
        row = results[str(size)] = {}
        all_items, row["first"] = measure(lambda: incidents.every(root))
        assert len(all_items) == size and sum(not one["closed"] for one in all_items) == bool(size)
        if size:
            assert all_items[0]["id"] == current
        del all_items

        def sample(name, task):
            result, row[name] = measure(task, args.samples)
            if args.profile:
                row[name]["profile"] = profile(task)
            save()
            return result

        if args.workload == "incidents":
            holds = sample("holds", lambda: incidents.held(root))
            assert [one["id"] for _, _, one in holds] == ([current] if current else [])
            text = sample("now", lambda: actions.do(root, "now"))
            assert (current in text if current else "No trouble is open." in text)
            if current:
                detail = sample("detail", lambda: actions.do(root, "trouble", {"incident": current}))
                assert "View shifted" in detail["text"]
            continue

        import tkinter as tk
        import watch_panel
        window = tk.Tk()
        try:
            window.withdraw()
            app = SimpleNamespace(window=window, config={"root": str(root)}, keeper=SimpleNamespace(why=None))
            panel = watch_panel.Panel(app)
            window.update_idletasks()
            assert panel.window.winfo_ismapped()

            def refresh():
                panel.refresh()
                panel.window.update_idletasks()
                return panel.body.get("1.0", "end")

            text = sample("overview", refresh)
            assert ("(overhead)" in text if current else "No trouble is open." in text)
            if current:
                panel.chosen = current
                assert "View shifted" in sample("detail", refresh)
                assert panel.chosen == current
        finally:
            window.destroy()
