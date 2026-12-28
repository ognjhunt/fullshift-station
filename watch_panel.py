"""The desktop window of the watch: what is open, who has it, what to do, and the few things only a person can say.

It shows what the watch wrote and passes a person's words to actions.py, the same door that the typed commands and the agent
use. Nothing here reaches a robot.
"""
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

import actions
import common
import incidents
import kinds
import proof
import watch

INK, PAPER, TINT, RED, GREEN, QUIET = "#20251f", "#fffefb", "#f4f3ed", "#9c3219", "#135c46", "#565955"


class Keeper:
    """The watch itself, run beside the window. When another window already keeps it, that one goes on and this only shows."""

    def __init__(self, root, pairing=lambda: None):
        self.root, self.stop, self.why = Path(root), threading.Event(), None
        self.thread = threading.Thread(target=self.run, args=(pairing,), daemon=True)
        self.thread.start()

    def run(self, pairing):
        while not self.stop.is_set():
            try:
                self.why = None
                watch.run(self.root, say=lambda line: None, io=watch.real(self.root, pairing), stop=self.stop)
            except ValueError as problem:                    # another one keeps it: take over when that one ends
                self.why = str(problem)
            except Exception as problem:
                self.why = f"The watch stopped: {common.words(problem)}"
            self.stop.wait(20)

    def end(self):
        self.stop.set()
        self.thread.join(3)


def headline(root, now):
    """(one line for the main window, does it need somebody)."""
    return _headline(common.read(Path(root) / "watch" / "now.json") or {}, now)


def _headline(seen, now):
    age = common.since(seen.get("at"), now)
    if age is None or age > 180:
        return "The watch is starting." if age is None else f"The watch has not looked for {common.spoken(age)}.", age is not None
    open_ = sorted(seen["incidents"], key=lambda one: kinds.LEVELS.index(one["level"]))
    if not open_:
        return "Nothing is wrong.", False
    first = open_[0]
    return f"{first['title']}: {first['step']}." + (f" And {len(open_) - 1} more." if len(open_) > 1 else ""), any(
        one["level"] in ("danger", "now") and one["step"] == "noticed" for one in open_)


class Panel:
    def __init__(self, app):
        self.app, self.root, self.chosen, self.shown = app, Path(app.config["root"]), None, None
        self.closed, self.session, self.heading = False, 0, None
        self.window = window = tk.Toplevel(app.window)
        window.title("Fullshift Station · Watch")
        window.geometry("820x640")
        window.minsize(640, 460)
        window.configure(bg=PAPER)
        import tkinter.font
        self.font = tkinter.font.nametofont("TkDefaultFont").actual("family")
        self.head = tk.Label(window, font=(self.font, 17, "bold"), anchor="w", justify="left", bg=PAPER, wraplength=770)
        self.head.pack(fill="x", padx=22, pady=(18, 2))
        self.quiet = tk.Label(window, font=(self.font, 10), anchor="w", justify="left", bg=PAPER, fg=QUIET, wraplength=770)
        self.quiet.pack(fill="x", padx=22, pady=(0, 8))
        row = tk.Frame(window, bg=PAPER)
        row.pack(side="bottom", fill="x", padx=18, pady=(4, 14))
        for label, do in (("Report trouble", self.report), ("I stepped in", self.step_in), ("Hand checks", self.by_hand), ("Look at the cameras", self.look),
                          ("Check everything", lambda: self.slow("Checking everything…", "doctor"))):
            ttk.Button(row, text=label, command=do).pack(side="left", padx=3)
        self.steps = tk.Frame(window, bg=PAPER)
        self.steps.pack(side="bottom", fill="x", padx=18)
        middle = tk.Frame(window, bg=PAPER)
        middle.pack(fill="both", expand=True, padx=20)
        self.list = tk.Listbox(middle, font=(self.font, 11), width=30, bd=0, highlightthickness=0, bg=TINT, fg=INK, selectbackground="#e3dccf", selectforeground=INK,
                               activestyle="none", exportselection=False)
        self.list.pack(side="left", fill="y", padx=(0, 10))
        self.list.bind("<<ListboxSelect>>", self.choose)
        scroll = ttk.Scrollbar(middle)
        scroll.pack(side="right", fill="y")
        self.body = tk.Text(middle, font=(self.font, 11), bd=0, padx=14, pady=12, spacing3=4, bg=TINT, fg=INK, wrap="word", yscrollcommand=scroll.set)
        scroll.config(command=self.body.yview)
        self.body.pack(side="left", fill="both", expand=True)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def close(self):
        # Retire dialogs and pending UI completions. Keep a single native window
        # until this watch stops, even when someone reopens it immediately.
        self.session += 1
        self.closed = True
        # Return focus to the dashboard during dismissal. Leaving the watch
        # permanently transient would prevent minimizing the two independently.
        owner = self.app.window if self.app.window.winfo_viewable() else None
        if owner:
            self.window.transient(owner)
        try:
            self.window.withdraw()
        finally:
            if owner:
                self.window.transient("")
        for child in self.window.winfo_children():
            if isinstance(child, tk.Toplevel):
                child.destroy()

    def show(self):
        if self.closed:
            self.chosen = self.shown = None
            self.list.yview_moveto(0)
        self.refresh()
        self.closed = False
        self.window.deiconify()
        self.window.lift()

    # -------------------------------------------------------------------------------------------- what it shows

    def refresh(self):
        now = common.utcnow()
        error = None
        try:
            seen = common.read(self.root / "watch" / "now.json") or {}
            line, bad = _headline(seen, now)
            every = incidents.every(self.root, require_all=True)
        except (OSError, ValueError) as problem:
            error = str(problem)
            line, bad, every = error, True, []
        if self.heading != (line, bad):
            self.head.config(text=line, fg=RED if bad else GREEN if line.startswith("Nothing") else INK)
            self.heading = line, bad
        message = self.app.keeper.why or "It looks every few seconds. It never moves, stops or starts the robot."
        if self.quiet.cget("text") != message:
            self.quiet.config(text=message)
        open_ = [one for one in every if not one["closed"]]
        self.items = open_ + [one for one in every if one["closed"]][:15]
        rows = ["The shift"] + [("" if one["closed"] else "● ") + one["title"] + (f", {one['part']}" if one["part"] else "") for one in self.items]
        if rows != list(self.list.get(0, "end")):
            self.list.delete(0, "end")
            for place, row in enumerate(rows):
                self.list.insert("end", row)
                if place and self.items[place - 1]["closed"]:
                    self.list.itemconfig(place, foreground=QUIET)
        names = [one["id"] for one in self.items]
        if self.chosen and self.chosen not in names:
            self.chosen = None
        place = names.index(self.chosen) + 1 if self.chosen else 0
        if self.list.curselection() != (place,):
            self.list.selection_clear(0, "end")
            self.list.selection_set(place)
        one = self.items[place - 1] if place else None
        try:
            if error is not None:
                text = error
            elif one:
                text = actions.incident_text(self.root, now, one)
            else:
                text = actions.current_text(now, seen, open_)
        except (OSError, ValueError) as problem:
            text = str(problem)
        # The names of incidents, and how to answer by typing, are for the command line. Here there are buttons.
        self.write(re.sub(r"[ \t]*\[\d{8}-\d{4}-[a-z0-9-]+\]", "", text).split("\nWhen somebody has it:")[0].rstrip())
        self.offer(one)

    def write(self, text):
        if text == self.shown:
            return                                           # it stays where the person has scrolled to
        self.shown = text
        self.body.config(state="normal")
        self.body.delete("1.0", "end")
        self.body.insert("end", text)
        self.body.config(state="disabled")

    def offer(self, one):
        """Only the steps that make sense now. A person who is offered everything presses the wrong thing."""
        wanted = []
        if one and one["step"] != incidents.CLOSED:
            by_person = [name for name in one["missing"] if name not in proof.PROOFS]
            if not one["owner"]:
                wanted.append(("I have it", lambda: self.say(one, "answer", word="mine")))
            wanted.append(("It is fixed", lambda: self.say(one, "answer", "What did you do?", "says", word="fixed")) if not one["fixed"] else None)
            wanted += [(f"Confirm: {name}", lambda name=name: self.say(one, "confirm", f"{kinds.CHECKS[name].capitalize()}.\n\nWhat did you look at, and what did you find?", "says", check=name)) for name in by_person] if one["fixed"] else []
            if one["fixed"] and not one["missing"] and kinds.KINDS[one["kind"]]["release"] == "person":
                wanted.append(("Work may count again", lambda: self.say(one, "release", sure="Everything on the list is shown. Do you say that work counts again? This does not start the robot.")))
            wanted.append(("It was nothing", lambda: self.say(one, "false_alarm", "How do you know that there was no trouble?", "why")))
        wanted = [each for each in wanted if each]
        # Tk retains every replacement command until the button is destroyed.
        # The callbacks use the title and ID, even if two incidents offer identical steps.
        offered = (one and one["id"], one and one["title"], [label for label, _ in wanted])
        if offered == getattr(self, "offered", None):
            return
        self.offered = offered
        for child in self.steps.winfo_children():
            child.destroy()
        for label, do in wanted:
            ttk.Button(self.steps, text=label, command=do).pack(side="left", padx=3, pady=6)

    def choose(self, _):
        place = self.list.curselection()
        self.chosen = self.items[place[0] - 1]["id"] if place and place[0] else None
        self.refresh()

    # -------------------------------------------------------------------------------------------- what a person says

    def name(self):
        """Who is speaking. Asked once, then offered again: on a shared computer the next person changes it."""
        name = simpledialog.askstring("Your name", "Who is this?", initialvalue=self.app.config.get("who", ""), parent=self.window)
        if name and name.strip():
            self.app.remember("who", name.strip())
        return (name or "").strip()

    def do(self, action, **fields):
        try:
            said = actions.do(self.root, action, {key: value for key, value in fields.items() if value not in (None, "")})
        except (OSError, ValueError) as problem:
            messagebox.showerror("Not yet", str(problem), parent=self.window)
            return None
        self.refresh()
        return said

    def say(self, one, action, question=None, field=None, sure=None, **fields):
        if sure and not messagebox.askyesno(one["title"], sure, parent=self.window):
            return
        if question:
            fields[field] = simpledialog.askstring(one["title"], question, parent=self.window)
            if not (fields[field] or "").strip():
                return
        by = self.name()
        if by:
            self.do(action, incident=one["id"], by=by, **fields)

    def report(self):
        """The commonest things by name, and room for the rest."""
        titles = {kinds.KINDS[kind]["title"]: kind for kind in kinds.KINDS if kind not in UNSEEN}
        box = tk.Toplevel(self.window, bg=PAPER)
        box.title("Report trouble")
        box.transient(self.window)
        tk.Label(box, text="Is anybody hurt, or is there smoke or fire?\nPress the red button and call the emergency number first.", font=(self.font, 11, "bold"), fg=RED, bg=PAPER,
                 justify="left").pack(anchor="w", padx=18, pady=(16, 8))
        kind, seen = tk.StringVar(), tk.StringVar()
        ttk.Combobox(box, textvariable=kind, values=sorted(titles), state="readonly", width=52).pack(padx=18, pady=4)
        tk.Label(box, text="What did you see? One sentence.", bg=PAPER, font=(self.font, 10)).pack(anchor="w", padx=18)
        ttk.Entry(box, textvariable=seen, width=54).pack(padx=18, pady=4)

        def send():
            if not kind.get() or not seen.get().strip():
                return
            box.destroy()
            by = self.name()
            said = by and self.do("report", kind=titles[kind.get()], seen=seen.get(), by=by)
            if said:
                messagebox.showinfo("Reported", said, parent=self.window)
        ttk.Button(box, text="Report", command=send).pack(pady=(6, 16))

    def step_in(self):
        last = (common.lines(self.root / "watch" / "help.jsonl") or [{}])[-1]
        if last.get("on"):
            if messagebox.askyesno("I stepped in", "Help is written down as going on. Is it over now?", parent=self.window):
                self.do("stepped_in", on=False)
            return
        what = simpledialog.askstring("I stepped in", "What are you helping with? Press this again when you are done.", parent=self.window)
        if what:
            self.do("stepped_in", on=True, where="at the robot", what=what, by=self.app.config.get("who"))

    def by_hand(self):
        import rounds
        due = rounds.due(self.root, common.utcnow())
        if not due:
            messagebox.showinfo("Hand checks", "Nothing is due.", parent=self.window)
            return
        box = tk.Toplevel(self.window, bg=PAPER)
        box.title("Checks that only a person can make")
        box.transient(self.window)
        for name in due:
            row = tk.Frame(box, bg=PAPER)
            row.pack(fill="x", padx=16, pady=5)
            tk.Label(row, text=f"{name.capitalize()}. {rounds.BY_HAND[name][1]}", bg=PAPER, wraplength=430, justify="left", anchor="w", font=(self.font, 10)).pack(side="left", fill="x", expand=True, anchor="w")

            def mark(passed, name=name, row=row):
                says = "" if passed else simpledialog.askstring(name.capitalize(), "What was wrong?", parent=box)
                by = self.name() if says is not None else ""
                if by and self.do("done", check=name, by=by, passed=passed, says=says):
                    row.destroy()
            ttk.Button(row, text="Fine", command=lambda mark=mark: mark(True)).pack(side="left", padx=2)
            ttk.Button(row, text="Not right", command=lambda mark=mark: mark(False)).pack(side="left", padx=2)

    # -------------------------------------------------------------------------------------------- slow looks

    def slow(self, meanwhile, action, then=None, **fields):
        """A look at a camera or a robot can take twenty seconds. The window stays alive meanwhile."""
        self.chosen = None
        self.write(meanwhile)
        out, root, session = [], self.root, self.session

        def work():
            try:
                out.append(actions.do(root, action, fields))
            except Exception as problem:
                out.append(ValueError(common.words(problem) or type(problem).__name__))

        def wait():
            if session != self.session or not self.window.winfo_exists():
                return
            if not out:
                self.window.after(200, wait)
            elif isinstance(out[0], Exception):
                messagebox.showerror("Not yet", str(out[0]), parent=self.window)
                self.refresh()
            elif then:
                then(out[0])
            else:
                box = tk.Toplevel(self.window, bg=PAPER)
                box.title("Is everything in order?")
                text = tk.Text(box, font=(self.font, 11), wrap="word", padx=16, pady=14, bg=PAPER, bd=0, width=84, height=26)
                text.insert("end", out[0])
                text.config(state="disabled")
                text.pack(fill="both", expand=True)
                self.refresh()
        threading.Thread(target=work, daemon=True).start()
        self.window.after(200, wait)

    def look(self):
        self.slow("Taking a picture from each camera…", "look", then=self.pictures, keep=True)

    def pictures(self, said):
        """Each camera's picture, small and grey, with the one that was approved beside it, and the button to approve what it shows."""
        import cameras
        import picture
        box = tk.Toplevel(self.window, bg=PAPER)
        box.title("The cameras")
        tk.Label(box, text=said["text"], bg=PAPER, justify="left", wraplength=720, font=(self.font, 10)).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Label(box, text="Take four to eight looks with the arm in a different place in each, then approve. Approve only when the whole work area is in view, sharp and lit.",
                 bg=PAPER, fg=QUIET, justify="left", wraplength=720, font=(self.font, 10)).pack(anchor="w", padx=16)
        box.kept, row = [], tk.Frame(box, bg=PAPER)
        row.pack(padx=12, pady=8)
        for each in said["pictures"]:
            try:
                grey = picture.read(Path(each["path"]).read_bytes())
            except (OSError, ValueError, picture.Unreadable):
                continue
            rows = b"".join(bytes(max(0, min(255, round(value))) for value in grey.row(y)) for y in range(grey.height))
            image = tk.PhotoImage(master=box, data=b"P5 %d %d 255\n" % (grey.width, grey.height) + rows, format="PPM").zoom(max(1, round(300 / grey.width)))
            box.kept.append(image)                           # Tk forgets a picture that nobody holds
            cell = tk.Frame(row, bg=PAPER)
            cell.grid(row=(len(box.kept) - 1) // 2, column=(len(box.kept) - 1) % 2, padx=6, pady=4)
            tk.Label(cell, image=image, bg=PAPER).pack()
            tk.Label(cell, text=each["label"], bg=PAPER, font=(self.font, 10)).pack()

        def approve(camera):
            by = self.name()
            said_ = by and self.do("approve_view", camera=camera, by=by)
            if said_:
                messagebox.showinfo("Approved", said_, parent=box)
                box.destroy()
        bar = tk.Frame(box, bg=PAPER)
        bar.pack(padx=12, pady=(0, 14), anchor="w")
        ttk.Button(bar, text="Look again", command=lambda: (box.destroy(), self.look())).pack(side="left", padx=3)
        for camera in cameras.load(self.root):
            ttk.Button(bar, text=f"Approve {camera['id']}", command=lambda name=camera["id"]: approve(name)).pack(side="left", padx=3)
        self.refresh()


# What Station finds by itself. Nobody has to report these.
UNSEEN = ("camera_review", "camera_drifting", "camera_swapped", "robot_silent", "source_broken", "slow_answer", "records_stale", "records_disagree", "disk_low", "clock_wrong",
          "station_was_off", "no_internet", "agent_cannot_run", "person_unreachable", "success_falling", "slower_than_usual", "no_work_done", "attempt_stuck", "failing_run")
