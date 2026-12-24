"""Desktop surface for the local watch. No network, hardware or payment actions."""
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import camera_watch as watch


def collect(config, now):
    root = Path(config["root"])
    if "camera watch" in config.get("sources", []) and not watch.open_watch(root):
        raise ValueError("Camera records missing. Restore the local database.")
    return watch.scan(root, config["job"], now)


def notice(s, operator):
    if not s:
        return ""
    text = watch.summary(s, operator)
    if s["incident"]:
        lines = [text[0], text[1]]
        if operator:
            lines.append(next((item for group in s["errors"].values() for item in group),
                              next((item for item in text if item.startswith("Next")), text[3])))
        else:
            lines.append(text[2])
        return "\n".join(lines)
    return text[0] + (" · Orders under review" if watch.next_action(s) else "")


class Panel:
    def __init__(self, app):
        self.app = app
        self.root = Path(app.config["root"])
        self.operator = app.config["mode"] == "operator"
        self.window = w = tk.Toplevel(app.window)
        w.title("Fullshift Station · Camera review")
        w.geometry("660x634")
        w.minsize(500, 430)
        w.configure(bg="#fffefb")
        import tkinter.font
        self.font = tkinter.font.nametofont("TkDefaultFont").actual("family")
        self.strap = tk.Label(w, font=(self.font, 10, "bold"), anchor="w", bg="#fffefb", fg="#aa381d")
        self.strap.pack(fill="x", padx=24, pady=(20, 0))
        self.head = tk.Label(w, font=(self.font, 18, "bold"), anchor="w", bg="#fffefb", wraplength=472)
        self.head.pack(fill="x", padx=24, pady=(4, 8))
        self.next = tk.Label(w, font=(self.font, 11, "bold"), anchor="w", padx=12, pady=9,
                             bg="#f7e6db", fg="#8f301c", wraplength=430, justify="left")
        self.next.pack(fill="x", padx=24, pady=5)
        self.body = tk.Text(w, font=(self.font, 11), height=15, bd=0, padx=14,
                            pady=12, spacing3=5, bg="#f4f3ed", fg="#20251f", wrap="word")
        scroll = ttk.Scrollbar(w, command=self.body.yview)
        self.body.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.body.pack(fill="both", expand=True, padx=20, pady=8)
        self.body.tag_config("heading", font=(self.font, 11, "bold"), spacing1=5)
        self.body.tag_config("alert", foreground="#9c3219", font=(self.font, 11, "bold"))
        self.body.tag_config("done", foreground="#135c46")
        self.body.tag_config("quiet", foreground="#565955", font=(self.font, 10))
        self.actions = ttk.Frame(w)
        self.actions.pack(fill="x", padx=20, pady=12)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def close(self):
        self.app.panel = None
        self.window.destroy()

    def button(self, text, callback):
        ttk.Button(self.actions, text=text, command=callback).pack(side="left", padx=2)

    def review(self, action):
        number = watch.target(self.s)
        title = watch.ACTIONS[action]
        evidence = simpledialog.askstring(title, "Record an action already taken under site procedures.\n"
                                          "Enter a ticket, result or approval reference. No commands are sent.",
                                          parent=self.window)
        if evidence and self.window.winfo_exists():
            self.refresh((action, evidence, number))

    def pin(self, revise=False):
        path = filedialog.askopenfilename(parent=self.window, filetypes=[("Approved camera settings", "*.json")])
        if not path:
            return
        evidence = simpledialog.askstring("Use approved references", "Site approval reference for this baseline",
                                          parent=self.window)
        if not evidence:
            return
        try:
            if watch.read_doc(Path(path))["job"] != self.app.config["job"]:
                raise ValueError("Select the baseline for this job.")
            watch.enroll(self.root, Path(path), datetime.now(timezone.utc), evidence, revise)
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Could not pin baseline", str(exc), parent=self.window)

    def refresh(self, decision=None):
        top = self.body.yview()[0] if self.body.get("1.0","end").strip() else 0.0
        for child in self.actions.winfo_children():
            child.destroy()
        self.body.config(state="normal")
        self.body.delete("1.0", "end")
        self.strap.config(text="FULLSHIFT    /    CAMERA REVIEW    /    " + ("OPERATOR" if self.operator else "SITE"))
        self.next.config(text="Review this station’s setup", bg="#f7e6db", fg="#8f301c")
        try:
            if decision:
                watch.scan(self.root, self.app.config["job"], datetime.now(timezone.utc), decision)
            self.s = s = collect(self.app.config, datetime.now(timezone.utc))
            if not s:
                self.head.config(text="Set up camera monitoring")
                self.body.insert("end", "Use the site’s approved configuration and reference images.\n\n"
                                 "The provider must also export ongoing measurements to this job folder. "
                                 "Only enroll when that feed is ready.\n\nSee CAMERAS.md for the provider contract.")
                self.button("Choose baseline", self.pin)
            else:
                lines = watch.summary(s, self.operator)
                self.head.config(text=lines[0], fg="#9c3219" if watch.unavailable(s) else "#135c46")
                self.strap.config(text=self.strap.cget("text") + "     /     " + s["baseline"]["station"])
                guidance = next((v for v in lines if v.startswith("Next")), None)
                if self.operator and s["incident"]:
                    guidance = guidance or "Check the incident below"
                elif s["incident"]:
                    guidance = lines[3] if not s["incident"].get("fixed") else lines[2]
                elif s["pending"]:
                    guidance = "Waiting for all required views"
                elif watch.outstanding(s):
                    guidance = "Review the affected orders"
                else:
                    guidance = "Required camera views within limits"
                    self.next.config(bg="#e5f1ec", fg="#135c46")
                self.next.config(text=guidance)
                for i, value in enumerate(lines[1:]):
                    if value == guidance:
                        continue
                    tag = "heading" if value.startswith(("Incident #","Baseline")) else (
                        "done" if value.startswith("✓") else "alert" if value.startswith("Site escort")
                        or "limit " in value else "quiet" if value.startswith(("Station records", "Last diagnostic")) else "")
                    self.body.insert("end", value+"\n", tag)
                    if i == 0 and s["incident"]:
                        count = getattr(self.app, "confirmed", None)
                        if count is not None and count[0] == s["incident"]["id"]:
                            self.body.insert("end", f"{count[1]} orders confirmed by site receipts before review\n","done")
                if self.operator:
                    self.body.insert("end", "\nRecent activity · local time\n", "heading")
                    for r in watch.journal(self.root, 10):
                        at = datetime.fromisoformat(r["at"]).astimezone()
                        self.body.insert("end", f"{at:%d %b %H:%M:%S}    {r['event'].replace('_',' ')}    {r['actor']}\n", "quiet")
                step = watch.next_action(s)
                keys = ["remote", "visit"] if step == "assess" else [step]
                if step == "fixed" and s["incident"]["route"] == "remote":
                    keys.append("visit")
                if s["incident"] and s["incident"].get("fixed"):
                    keys.append("failed")
                for key in keys:
                    if key in watch.ACTIONS and key != "calibration" and (self.operator or key in (
                            "access", "safety", "authorize", "reconcile", "acceptance", "failed")):
                        self.button(watch.ACTIONS[key], lambda k=key: self.review(k))
                if self.operator and s["incident"] and not s["incident"].get("fixed"):
                    self.button("Revise baseline", lambda: self.pin(True))
        except Exception as exc:
            self.head.config(text="Review required", fg="#9c3219")
            self.body.delete("1.0","end")
            self.body.insert("end", str(exc))
        self.button("Refresh", self.refresh)
        self.body.config(state="disabled")
        self.body.yview_moveto(top)
