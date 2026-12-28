"""One station folder: its cameras, its job, and what changed when."""
import copy
import os
from contextlib import contextmanager
from pathlib import Path

from .run_index import Index
from .files import Trouble, add_line, inside, lock, now, read_json, read_lines, write_json

VIEWS = {"above": "camera above", "side": "side camera", "main": "camera", "robot": "camera on the robot",
         "opposite": "second side camera", "front": "front camera", "wrist2": "second wrist camera"}


def camera_name(role):
    """How a camera is spoken of in a sentence, after "the"."""
    return VIEWS.get(role, f"{role} camera")


def capital(text):
    return text[:1].upper() + text[1:]


class Station:
    """Reading is free; `edit()` is the only way anything in station.json changes."""

    def __init__(self, home):
        self.home = Path(home).resolve()
        self.runs = Index(self.home)
        self.live, self.memory = {}, {}                  # what the cameras do right now, and things worth keeping only while the program runs
        self._mark, self._facts = None, None
        if os.environ.get("FULLSHIFT_MANAGED_JOB") and self.path.is_file():
            from . import hardware
            hardware.assign(self, self.facts.get("equipment"))

    @property
    def path(self):
        return self.home / "station.json"

    @property
    def facts(self):
        """A copy of the station's facts, read again only when the file changed."""
        try:
            stat = self.path.stat()
            mark = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            raise Trouble(f"The station folder {self.home} is not there any more. Plug in the disk it is on, or open another station.")
        if mark != self._mark:
            value = next((one for one in map(read_json, (self.path, self.path.with_suffix(".json.before")))
                          if isinstance(one, dict) and one.get("format") == "fullshift-station-1" and isinstance(one.get("parts"), dict) and one.get("name")
                          and all(isinstance(part, dict) for part in one["parts"].values())), None)
            if value is None:
                raise Trouble("This station's file is damaged. Set the station up again. Its photos are still in the folder.")
            self._facts, self._mark = value, mark
        return copy.deepcopy(self._facts)

    @contextmanager
    def edit(self):
        """Change facts safely: `with station.edit() as facts: facts["name"] = "…"`."""
        with lock(self.home):
            facts = self.facts
            before = copy.deepcopy(facts)
            yield facts
            if facts != before:
                write_json(self.path.with_suffix(".json.before"), before)
                write_json(self.path, facts)

    def note(self, what, **more):
        """One line in the station's history."""
        event = {"at": now(), "what": what, **{key: value for key, value in more.items() if value not in (None, "")}}
        with lock(self.home):
            add_line(self.home / "journal.jsonl", event)

    def history(self, last=None):
        return read_lines(self.home / "journal.jsonl", last)

    def cameras(self, facts=None):
        """Roles of the cameras in use, in the order a person would list them."""
        order = {"above": 0, "side": 1}
        roles = [name.split(":", 1)[1] for name, part in (facts or self.facts)["parts"].items() if name.startswith("camera:") and not part.get("gone")]
        return sorted(roles, key=lambda role: (order.get(role, 2), role))

    def views(self, facts=None):
        """Which cameras there are, each with its number. Another camera in the same place gets a new number."""
        facts = facts or self.facts
        return {role: facts["parts"]["camera:" + role].get("rev", 1) for role in self.cameras(facts)}

    def job(self, facts=None):
        """The job with everything its file says, or None."""
        chosen = (facts or self.facts).get("job")
        if not chosen:
            return None
        value = read_json(inside(self.home / "jobs", f"{chosen['id']}.json"))
        return {**value, **chosen} if isinstance(value, dict) else dict(chosen)
