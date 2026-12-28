"""One station folder: its cameras, its job, and what changed when."""
import os
from contextlib import contextmanager
from pathlib import Path

from .run_index import Index
from .files import Trouble, add_line, changed_bytes, inside, load, lock, metadata, now, read_json, read_lines, write_json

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
        self._current = None
        if os.environ.get("FULLSHIFT_MANAGED_JOB") and self.path.is_file():
            from . import hardware
            hardware.assign(self, self.facts.get("equipment"))

    @property
    def path(self):
        return self.home / "station.json"

    def _read(self):
        """Keep each version with its facts. Never associate a backup with the primary's timestamp."""
        path = self.path
        try:
            stamp = metadata(path.stat())
        except FileNotFoundError:
            raise Trouble(f"The station folder {self.home} is not there any more. Plug in the disk it is on, or open another station.")
        except OSError as error:
            raise Trouble("Station cannot check its settings. Check the disk and folder access, then try again.") from error
        previous = self._current
        for backup in (False, True):
            try:
                if backup:
                    revision, data = changed_bytes(path.with_suffix(".json.before"))
                else:
                    revision, data = changed_bytes(path, previous and previous[0], stamp=stamp)
                if data is None:
                    if revision is previous[0]:
                        return previous
                    current = revision, previous[1]
                    self._current = current
                    return current
                text = data.decode("utf-8-sig")
                one = load(text)
            except OSError as error:
                # A backup can recover damaged data. A temporary I/O error on
                # the primary must not let a later edit restore stale settings.
                if not backup:
                    raise Trouble("Station cannot read its settings. Check the disk and folder access, then try again.") from error
                continue
            except ValueError:
                continue
            if (isinstance(one, dict) and one.get("format") == "fullshift-station-1" and isinstance(one.get("parts"), dict)
                    and one.get("name") and all(isinstance(part, dict) for part in one["parts"].values())):
                current = revision, text
                if not backup:
                    self._current = current
                return current
        raise Trouble("This station's file is damaged. Set the station up again. Its photos are still in the folder.")

    def version(self):
        return self._read()[0].digest

    @property
    def facts(self):
        """An independent copy for every reader."""
        # Decode the validated text in one pass instead of walking every nested container in Python.
        return load(self._read()[1])

    @contextmanager
    def edit(self):
        """Change facts safely: `with station.edit() as facts: facts["name"] = "…"`."""
        with lock(self.home):
            _, text = self._read()
            facts = load(text)
            yield facts
            before = load(text)
            if facts != before:
                write_json(self.path.with_suffix(".json.before"), before)
                write_json(self.path, facts)
                self._current = None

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
