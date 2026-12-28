"""Test-only PyInstaller runtime hook or source probe. Never include it in release builds."""
import os
import sys


def install():
    import json
    import time
    import traceback
    from pathlib import Path
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    import startup
    home = Path.home()
    config = json.loads((home / "probe.json").read_text(encoding="utf-8"))
    root = Path(config["root"])
    if not (home == Path(config["home"]) and root.parent.parent == home.parent and
            (home / ".synthetic").is_file() and (root / ".synthetic").is_file()):
        raise RuntimeError("Isolated test homes only")
    result = home / "timings.json"
    measured = {"watch_ms": [], "engine": tk.TkVersion}
    begin = config["began"]
    elapsed = lambda: (time.perf_counter()-begin)*1000
    # No dialogs or per-machine startup registration during the test.
    def install_login(enabled, user):
        if enabled or user != home:
            raise RuntimeError("No login changes allowed")
        measured["auto_start_stub"] = True
    startup.install = install_login
    filedialog.askdirectory = lambda: str(root)
    messagebox.askyesno = lambda *args, **kw: True
    if config.get("pair_delay"):
        import fleet
        measured.update(pair_feedback_ms=[], pair_completion_ms=[], pair_outcome_ms=[], receiver_ms=[], reply_to_screen_ms=[])
        simpledialog.askstring = lambda *args, **kw: "synthetic"
        reply = []
        def offline(code, purpose):
            assert code == "synthetic" and purpose == "fleet"
            started = elapsed()
            time.sleep(config["pair_delay"])
            reply.append(elapsed())
            measured["receiver_ms"].append(reply[-1]-started)
            raise ValueError("Simulated connection failure")
        fleet.pair = offline

    def observe(window, app):
        measured["platform"] = window.tk.call("tk", "windowingsystem")
        measured["existing"] = bool(app.config)
        def save():
            result.write_text(json.dumps(measured, indent=1)+"\n", encoding="utf-8")
        def fault(typ, exc, tb):
            measured["error"] = "".join(traceback.format_exception(typ, exc, tb))[-1000:]
            save()
            window.destroy()
        window.report_callback_exception = fault
        def widgets(el):
            for child in el.winfo_children():
                yield child
                yield from widgets(child)
        def button(label):
            return next(c for c in widgets(app.frame) if isinstance(c, ttk.Button) and c.cget("text") == label)
        def first():
            window.update_idletasks()
            window.lower()
            measured["ready_ms"] = elapsed()
            measured["mapped"] = window.winfo_ismapped()
            save()
            if not app.config:
                button("Choose folder").invoke()
                app.job.set("stack")
                if app.login.get():
                    next(c for c in widgets(app.frame) if isinstance(c, ttk.Checkbutton)).invoke()
                measured["clicked_ms"] = elapsed()
                button("Start monitoring").invoke()
                window.update_idletasks()
                measured["returned_ms"] = elapsed()
                assert app.running or app.status.get() == "Checking the station folder…"
                measured["start_feedback_ms"] = measured["returned_ms"] - measured["clicked_ms"]
            window.after(10, report)
        def report():
            if app.error.get():
                raise AssertionError(app.error.get())
            if app.running and app.status.get().startswith("Read at ") and app.body.get("1.0", "end").strip():
                window.update_idletasks()
                assert Path(app.config["root"]) == root and app.config["job"] == "stack"
                assert (home/".fullshift-monitor"/"Reports"/"shift.json").is_file()
                measured["dashboard_ms"] = elapsed()
                measured["watch_running"] = app.keeper.thread.is_alive()
                save()
                window.after(5, open_pair if config.get("pair_delay") else open_watch)
            elif elapsed() > 90000:
                raise TimeoutError("No visible report after 90 seconds")
            else:
                window.after(10, report)
        def open_pair():
            if app.busy:
                window.after(10, open_pair)
                return
            app.error.set("")
            before = elapsed()
            def missing():
                raise TimeoutError("The pairing result did not arrive")
            def finished():
                window.after_cancel(limit)
                app.error.trace_remove("write", trace)
                window.update_idletasks()
                assert app.error.get() == "Simulated connection failure"
                assert "fleet" not in app.config and not app.pairing()
                now = elapsed()
                measured["pair_completion_ms"].append(now-before)
                measured["reply_to_screen_ms"].append(now-reply[-1])
                window.after(10, open_pair if len(measured["pair_completion_ms"]) < config["samples"] else end)
            def changed(*args):
                if app.error.get() == "Simulated connection failure":
                    measured["pair_outcome_ms"].append(elapsed()-before)
                    window.after(0, finished)
            # Observe the actual user-facing response without polling the UI from the timer.
            limit = window.after(5000, missing)
            trace = app.error.trace_add("write", changed)
            button("Connect Fleet").invoke()
            window.update_idletasks()
            assert app.error.get() == "Simulated connection failure" or "Connecting" in app.status.get()
            measured["pair_feedback_ms"].append(elapsed()-before)
        def open_watch():
            before = elapsed()
            button("Open the watch").invoke()
            window.update_idletasks()
            assert app.watching.window.winfo_ismapped()
            assert app.watching.head.cget("text")
            measured["watch_ms"].append(elapsed()-before)
            app.watching.close()
            if len(measured["watch_ms"]) < config["samples"]:
                window.after(20, open_watch)
            else:
                window.after(10, end)
        def end():
            save()
            measured["quit_clock_ns"] = time.perf_counter_ns()
            start = elapsed()
            app.quit()
            measured["quit_ms"] = elapsed()-start
            save()
        window.after(5, first)

    def instrument(original):
        def enter(window, *args, **kwargs):
            tk.Tk.mainloop, tk.Tk.wait_window = loops
            measured["event_loop"] = original.__name__
            observe(window, sys._getframe(1).f_globals["app"])
            return original(window, *args, **kwargs)
        return enter

    loops = tk.Tk.mainloop, tk.Tk.wait_window
    tk.Tk.mainloop, tk.Tk.wait_window = map(instrument, loops)


if os.environ.get("STATION_PERF_TK") == "1":
    install()
