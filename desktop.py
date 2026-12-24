"""Fullshift Monitor. Everything except explicit pairing and aggregate sync is local."""
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import common
import fleet
import monitor
import startup
import camera_panel
import camera_watch
import watch_panel

HOME = Path.home() / ".fullshift-monitor"
PREFS = HOME / "settings.json"
REPORT = HOME / "Reports" / "shift.json"
LINKS = {"fleet": monitor.upload, "jobLink": monitor.submit}


def describe(data, issues):
    state = data["state"]
    advice = {"unknown": "Controller status unavailable. Check its export.",
              "fault": "Fault · Check the controller with the technician.",
              "calibration": "Alignment · Ask the site lead to check calibration."}
    lines = [advice.get(state, "Controller · " + state.capitalize()), ""]
    if not data["current"]:
        lines.append("Outside shift hours. Monitoring continues.")
    for r in ([data["current"]] if data["current"] else []) + data["history"]:
        lines.append(f"{r['day']}   {r['hours']}")
        lines.append(f"{r['delivered']} delivered    {r['failed']} failed    {r['pending']} pending")
        c, ops = r["coverage"], r["operations"]
        lines.append((f"{c['accepted']} of {c['assigned']} orders accepted · {c['rejected']} rejected · "
                      f"{c['missing']} missing · {c['unresolved']} unresolved · {c['unexpected']} extra")
                     if c else "No site list for this shift. Order coverage unknown.")
        lines.append((f"{ops['fault']} faults · {ops['seconds']}s down · {ops['intervention']} assists")
                     if ops else "No continuous operations data.")
        lines.extend(monitor.ai_lines(r))
        if r["checks"] is not None:
            gaps = [k for k, ok in r["checks"].items() if not ok]
            lines.append("Review " + ", ".join(gaps) if gaps else "Four setup checks passed.")
        lines.extend(issues[r["day"]])
        lines.append("")
    shown = {r["day"] for r in ([data["current"]] if data["current"] else []) + data["history"]}
    for day in sorted(set(issues) - shown, reverse=True):    # a unit that belongs to no shift still needs a person
        lines += [day, *issues[day], ""] if issues[day] else []
    return "\n".join(lines)


class Monitor:
    def __init__(self, window):
        self.window = window
        self.messages = Queue()
        self.timer = None
        self.running = False
        self.alert = None
        self.panel = None
        self.keeper = None                                   # the watch itself, beside this window
        self.watching = None                                 # its window, when that is open
        self.camera = Queue()
        self.confirmed = None
        self.config = monitor.read(PREFS) if PREFS.exists() else {}
        window.title("Fullshift Station")
        window.geometry("660x580")
        window.minsize(525, 450)
        window.protocol("WM_DELETE_WINDOW", self.quit)
        self.frame = ttk.Frame(window, padding=24)
        self.frame.pack(fill="both", expand=True)
        self.status = tk.StringVar()
        self.error = tk.StringVar()
        if self.config:
            self.dashboard()
        else:
            self.form()
        self.poll()

    def clear(self, title):
        for widget in self.frame.winfo_children():
            widget.destroy()
        ttk.Label(self.frame, text=title, font=("TkDefaultFont", 20, "bold")).pack(anchor="w", pady=(0, 12))
        self.error.set("")

    def actions(self, items):
        row = ttk.Frame(self.frame)
        row.pack(fill="x", pady=8)
        for label, callback in items:
            ttk.Button(row, text=label, command=callback).pack(side="left", padx=(0, 6))

    def note(self, text):
        ttk.Label(self.frame, text=text, wraplength=470).pack(anchor="w", pady=5)

    def form(self):
        self.clear("Monitor this station")
        self.note("Choose one robot data folder per job. Connected Fleet members can see AI costs and usage from ai.csv or run.json.")
        self.folder = tk.StringVar(value=self.config.get("root", ""))
        self.job = tk.StringVar(value=self.config.get("job", "work"))
        self.hours = tk.StringVar(value=self.config.get("hours", "00:00-00:00"))
        self.mode = tk.StringVar(value=self.config.get("mode", "site"))
        self.login = tk.BooleanVar(value=self.config.get("login", True))
        self.actions([("Choose folder", self.browse), ("Use a setup file", self.template)])
        ttk.Label(self.frame, textvariable=self.folder, wraplength=460).pack(anchor="w")
        for label, variable in [("Job ID", self.job), ("Local shift hours · 00:00-00:00 for all day", self.hours)]:
            self.note(label)
            ttk.Entry(self.frame, textvariable=variable).pack(fill="x")
        row = ttk.Frame(self.frame)
        row.pack(fill="x", pady=12)
        for label, mode in [("Own site", "site"), ("Deployment company", "operator")]:
            ttk.Radiobutton(row, text=label, variable=self.mode, value=mode).pack(side="left", padx=5)
        ttk.Checkbutton(self.frame, text="Resume when I sign in to this computer", variable=self.login).pack(anchor="w")
        self.note("No robot controls. Changing folder, job, role or hours stops sharing. Reconnect to share again.")
        self.actions([("Start monitoring", self.start), ("Setup help", self.help)] + ([("Back", self.dashboard)] if self.config else []))
        ttk.Label(self.frame, textvariable=self.error, foreground="#a13220", wraplength=470).pack(anchor="w")

    def help(self):
        webbrowser.open("https://github.com/ognjhunt/fullshift-station/blob/main/MONITOR.md")

    def browse(self):
        path = filedialog.askdirectory()
        if path:
            self.folder.set(path)
            jobs = list((Path(path) / "jobs").glob("*.json"))
            if len(jobs) == 1 and self.job.get() == "work":
                self.job.set(jobs[0].stem)

    def template(self):
        path = filedialog.askopenfilename(filetypes=[("Station setup", "*.json")])
        if path:
            try:
                settings = monitor.setup(monitor.read(Path(path)))
                for name in ("mode", "job", "hours"):
                    getattr(self, name).set(settings[name])
            except (ValueError, OSError, TypeError):
                self.error.set("Choose a Fullshift setup file.")

    def start(self):
        try:
            if not self.folder.get():
                raise ValueError("Choose the robot's data folder first.")
            cfg = dict(format="fullshift-setup-1", mode=self.mode.get(), job=self.job.get().strip(),
                       hours=self.hours.get().strip(), root=self.folder.get(), login=self.login.get())
            data, _ = monitor.collect(cfg, datetime.now(timezone.utc))
            cfg["sources"] = data["sources"]
            if self.config.get("who"):
                cfg["who"] = self.config["who"]
            if self.config.get("root") == cfg["root"] and self.config.get("stopped"):
                cfg["stopped"] = self.config["stopped"]
            for link in LINKS:
                if link in self.config and all(cfg[k] == self.config[k] for k in ("root","mode","hours","job")):
                    cfg[link] = self.config[link]
            startup.install(cfg["login"], Path.home())
            self.hours_of_the_watch(cfg)
            monitor.write(PREFS, cfg)
            self.config = cfg
            self.dashboard()
        except Exception as exc:
            self.error.set(str(exc))

    def hours_of_the_watch(self, cfg):
        """The watch keeps the same hours, unless somebody gave it others, with days or breaks. Then that person is asked."""
        site = Path(cfg["root"]) / "watch" / "site.json"
        last = self.config.get("hours") if self.config.get("root") == cfg["root"] else None
        kept = (common.read(site) or {}).get("hours")
        if kept == cfg["hours"] or kept and kept != last and (cfg["hours"] == last or not messagebox.askyesno(
                "Shift hours", f"The watch keeps these hours: {kept}\n\nShall it keep {cfg['hours']} instead?")):
            return
        with common.changing(cfg["root"]):
            common.write(site, {**(common.read(site) or {}), "hours": cfg["hours"]})

    def dashboard(self):
        self.confirmed = None
        self.clear(self.config["job"] + "   /   Station")
        self.status.set("Reading station…")
        ttk.Label(self.frame, textvariable=self.status, wraplength=470).pack(anchor="w", pady=6)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Open the watch", command=self.show_watch).pack(side="right")
        self.watch_text = tk.Label(bar, anchor="w", justify="left", wraplength=430, font=("TkDefaultFont", 12, "bold"))
        self.watch_text.pack(side="left", fill="x", expand=True)
        if not self.keeper or self.keeper.root != Path(self.config["root"]):
            self.stop_watch()
            self.keeper = watch_panel.Keeper(self.config["root"], self.pairing)
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="Camera review", command=self.show_camera).pack(side="right")
        self.camera_text = tk.Label(bar, anchor="w", justify="left", wraplength=355)
        self.camera_text.pack(side="left", fill="x", expand=True)
        self.body = tk.Text(self.frame, wrap="word", padx=12, pady=10, font=("TkDefaultFont", 11), height=10)
        self.body.pack(fill="both", expand=True)
        self.note("The watch looks every ten seconds, the counts update every 15. Minimize to keep running. Close to stop.")
        items = [(("Stop " if k in self.config else "Connect ") + label, lambda key=k: self.connect(key))
                 for k, label in (("fleet", "Fleet"), ("jobLink", "job")) if k == "fleet" or self.config["mode"] == "operator"]
        self.actions(items + [("Files", lambda: webbrowser.open(REPORT.parent.as_uri() + "/")), ("Settings", self.edit)])
        ttk.Label(self.frame, textvariable=self.error, foreground="#a13220", wraplength=470).pack(anchor="w")
        if self.timer is not None:
            self.window.after_cancel(self.timer)
        self.running = True
        self.next_upload = 0
        self.refresh()

    def pairing(self):
        """The app's own connection, or None for the one of ./fullshift connect in this folder. After somebody said stop here, only one
        that was made since then: until that happens nothing leaves."""
        other, stopped = Path(self.config["root"]) / ".fleet.json", self.config.get("stopped")
        return self.config.get("fleet") or ({} if stopped and not (other.is_file() and other.stat().st_mtime > stopped) else None)

    def show_watch(self):
        if self.watching:
            self.watching.window.lift()
            self.watching.refresh()
        else:
            self.watching = watch_panel.Panel(self)

    def stop_watch(self):
        if self.watching:
            self.watching.close()
        if self.keeper:
            self.keeper.end()
            self.keeper = None

    def remember(self, key, value):
        self.config[key] = value
        monitor.write(PREFS, self.config)

    def look_at_watch(self):
        """The headline here, and the open window with it. The bell rings once for each new thing that somebody has to see now."""
        try:
            line, bad = watch_panel.headline(self.config["root"], datetime.now(timezone.utc))
        except (OSError, ValueError) as exc:
            line, bad = str(exc), True
        self.watch_text.config(text=line, fg="#a13220" if bad else "#135c46")
        if bad and line != getattr(self, "last_trouble", None):
            self.window.bell()
            self.window.deiconify()
        self.last_trouble = line if bad else None
        if self.watching:
            self.watching.refresh()

    def show_camera(self):
        if self.panel:
            self.panel.window.lift()
            self.panel.refresh()
        else:
            self.panel = camera_panel.Panel(self)

    def edit(self):
        if self.can_change():
            if self.panel:
                self.panel.close()
            self.running = False                             # the watch itself goes on: a form left open must not end it
            self.form()

    def can_change(self):
        if getattr(self, "busy", False):
            self.error.set("Finishing the last update. Try again shortly.")
            return False
        return True

    def connect(self, key):
        if not self.can_change():
            return
        cfg = dict(self.config)
        if key in cfg:
            if not messagebox.askyesno("Stop sending?", "Stop local uploads? Revoke the connection on the website too."):
                return
            if not self.can_change():
                return
            del cfg[key]
            cfg.update({"stopped": time.time()} if key == "fleet" else {})
        else:
            prompt = ("Fleet · Share shift totals, checks, operations and AI costs, provider and model with this station's team. "
                      "Get a code from Add station in your private Fleet." if key == "fleet" else
                      "Job · Automatically submit completed, reconciled shifts starting this shift for site review. "
                      "Use the code from the agreed job. Verify the job and shift before connecting.")
            code = simpledialog.askstring("Connect", prompt + "\nNo photos or order IDs. Paste the code here.", show="*")
            if not code or not self.can_change():
                return
            try:
                token = fleet.pair(code, purpose="fleet" if key == "fleet" else "job")
            except Exception as exc:
                self.error.set(str(exc))
                return
            since = monitor.shift_day(datetime.now(timezone.utc), cfg["hours"])
            cfg[key] = dict(monitor.setup(cfg), token=token, since=str(since), sent={})
            if key == "fleet":
                cfg.pop("stopped", None)
                # The same one question as ./fullshift connect. It covers the camera review and everything the watch finds.
                cfg[key]["cameraAlerts"] = cfg[key]["watch"] = messagebox.askyesno(
                    "Share trouble as well?",
                    "Include trouble, camera state and check results?\n\n"
                    "Your Fleet team then sees what kind of trouble is open, how urgent it is, since when and whether somebody has it, "
                    "how many units wait because of it, which kind of camera is not fine, how checks went and where the time of a shift went. "
                    "Members can choose email alerts.\n\n"
                    "Never pictures, names, phone numbers, order IDs or anything somebody wrote. Choose No for ordinary reports only.")
        monitor.write(PREFS, cfg)
        self.config = cfg
        self.dashboard()

    def refresh(self):
        if self.running and not getattr(self, "busy", False):
            self.busy = True
            threading.Thread(target=self.check, daemon=True).start()

    def check(self):
        try:
            now = datetime.now(timezone.utc)
            try:
                watch = camera_panel.collect(self.config, now)
                self.camera.put((camera_panel.notice(watch, self.config["mode"] == "operator"),
                                 bool(watch and camera_watch.unavailable(watch))))
            except Exception:
                self.camera.put(("Camera evidence unavailable. Open Camera review.", True))
                raise
            errors = []
            try:
                data, review = monitor.collect(self.config, now)
                confirmed = data.pop("_camera_count", None)
            except Exception:
                monitor.upload_camera(self.config, self.config.get("fleet"), watch)
                raise
            try:
                monitor.upload_camera(self.config, self.config.get("fleet"), watch, confirmed)
            except (Exception, SystemExit) as exc:
                errors.append("Camera updates · " + str(exc))

            # A held shift cannot be imported as an ordinary final shift.
            current = data["current"]
            monitor.write(REPORT, {**data, "current": None if current and current.get("camera_review") else current,
                                   "history": [r for r in data["history"] if not r.get("camera_review")][:30]})
            # Watch any source that arrives after the initial setup too.
            known = set(self.config.get("sources", []))
            if set(data["sources"]) - known:
                self.config["sources"] = sorted(known.union(data["sources"]))
                monitor.write(PREFS, self.config)
            for name, send in LINKS.items():
                pairing = self.config.get(name)
                if pairing:
                    try:
                        if name == "jobLink" or now.timestamp() >= getattr(self, "next_upload", 0):
                            before = pairing["sent"].copy()
                            send(data, pairing, pairing["sent"])
                            if before != pairing["sent"]:
                                monitor.write(PREFS, self.config)
                            if name == "fleet":
                                self.next_upload = now.timestamp() + 60
                    except (Exception, SystemExit) as exc:
                        errors.append(("Job" if name == "jobLink" else "Fleet") + " · " + str(exc))
            data["_camera_count"] = confirmed
            self.messages.put((data, describe(data, review), " · ".join(errors)))
        except (Exception, SystemExit) as exc:
            self.messages.put((None, "", str(exc)))

    def poll(self):
        try:
            message, warn = self.camera.get_nowait()
            self.camera_text.config(text=message, fg="#a13220" if warn else "#135c46")
            if warn and message != getattr(self, "last_warning", None):
                self.window.bell()
                self.window.deiconify()
            self.last_warning = message if warn else None
            if self.panel:
                self.panel.refresh()
        except Empty:
            pass
        try:
            data, body, error = self.messages.get_nowait()
            self.busy = False
            self.error.set(error + " · Retrying" if error else "")
            self.status.set("Data unavailable · Last results may be stale" if not data else
                            "Read at " + datetime.fromtimestamp(data["captured"]).strftime("%H:%M:%S") +
                            " · " + ", ".join(data["sources"]) +
                            (" · Job reports sent: " + str(len(self.config["jobLink"]["sent"])) if "jobLink" in self.config else ""))
            self.confirmed = data.pop("_camera_count", None) if data else None
            if data:
                if self.panel:
                    self.panel.refresh()
                top = self.body.yview()[0]
                self.body.config(state="normal")
                self.body.delete("1.0", "end")
                self.body.insert("end", body)
                self.body.yview_moveto(top)
                self.body.config(state="disabled")
            alert = error or (data and data["state"] in ("fault", "calibration") and data["state"])
            if alert and alert != self.alert:
                self.window.bell()
                self.window.deiconify()
            self.alert = alert
            self.timer = self.window.after(15000, self.refresh)
        except Empty:
            pass
        self.polls = getattr(self, "polls", -1) + 1
        if self.running and self.polls % 8 == 0:
            self.look_at_watch()
        self.window.after(250, self.poll)

    def quit(self):
        if not (self.running or self.keeper) or messagebox.askyesno(
                "Stop monitoring?", "Closing stops checks and reporting until next launch. Minimize instead to keep monitoring."):
            self.stop_watch()
            self.window.destroy()


def lock_instance():
    # The lock is released by the OS even after a crash.
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (HOME / "monitor.lock").open("a+b")
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return handle


if __name__ == "__main__":
    if "--check-build" in sys.argv:
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "records").mkdir()
            result,_ = monitor.snapshot(root, dict(format="fullshift-setup-1", mode="site", job="work", hours="00:00-00:00"),
                                        datetime.now(timezone.utc))
            assert result["current"]["pending"] == 0
            # One real turn of the watch, a look over everything and the first step: every module has to be in the packed app.
            watch_panel.watch.run(root, turns=1, say=lambda _: None)
            assert common.read(root / "watch" / "now.json")["problems"] == [], common.read(root / "watch" / "now.json")["problems"]
            assert watch_panel.actions.do(root, "doctor") and watch_panel.actions.do(root, "next")
        sys.exit(0)
    window = tk.Tk()
    try:
        lock = lock_instance()
    except OSError:
        messagebox.showinfo("Fullshift", "Station is already running or the settings folder is unavailable.")
        sys.exit(1)
    app = Monitor(window)
    if "--login" in sys.argv:
        window.iconify()
    window.mainloop()
