"""One job as a folder that travels to the next robot: `job.md` in plain words, and photos of right and wrong.

An AI agent reads `job.md` as it is, before every try. A person can change it here or in any editor. The lessons
are what somebody told the robot after a try. Camera positions, limits and keys are no part of it: those belong
to one robot and are measured there.
"""

import io
import re
import zipfile
from pathlib import Path

from . import rules
from .files import Trouble, lock

# An older Station adds a heading that it does not know to the part above it. "What to do" has room for that.
PARTS = (("do", "What to do"), ("says", "In one sentence"), ("out", "Put out"), ("press", "Also before every press"), ("round", "One round"),
         ("over", "Over when"), ("right", "Right when"), ("wrong", "Wrong when"), ("lessons", "Lessons"), ("trouble", rules.HEAD))
MOST = {"title": 90, "do": 4000, "says": 120, "out": 200, "press": 120, "round": 600, "over": 600, "right": 600, "wrong": 600}
LESSON, LESSONS = 300, 40
LISTS = {"lessons": (LESSON, LESSONS), "trouble": (rules.RULE, rules.RULES)}  # characters in one line, and how many lines
PHOTO, PHOTOS = 4_000_000, 6  # bytes in one, and how many of each kind
NAME = re.compile(r"(right|wrong)-([1-6])\.jpg")


class JobFile:
    def __init__(self, folder):
        self.home = Path(folder)
        self.home.mkdir(parents=True, exist_ok=True)

    @property
    def path(self):
        return self.home / "job.md"

    def read(self):
        """{"title", "do", "says", "out", "press", "round", "over", "right", "wrong": text, "lessons": [text], "photos": [name]}. Empty for a new one.

        `says` is the job as the robot says it, "I put the jars into the tray, six in each.", `out` what a person puts out for it, "The jars and an
        empty tray.", and `press` what else has to be so before every press, "and the machine stands still"."""
        try:
            text = self.path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            text = ""
        return dict(_parts(text), photos=self.photos())

    def words(self):
        """The job as the AI reads it, without its rules for trouble. It hears the one that counts when it counts."""
        return rules.without(self.path.read_text(encoding="utf-8")) if self.path.is_file() else ""

    def write(self, **changes):
        """Change some of it. Nothing that is left out is lost."""
        with lock(self.home):
            job = self.read()
            for key, value in changes.items():
                if key == "trouble" and len(value) > rules.RULES:
                    raise Trouble(f"{rules.RULES} rules are the most for one job.")  # none may get lost without a word
                if key in LISTS:
                    job[key] = [_line(one, LISTS[key][0]) for one in value][: LISTS[key][1]]
                elif key in MOST:
                    value = str(value).replace("\r", "").strip()
                    if len(value) > MOST[key]:
                        raise Trouble(f"Keep this to {MOST[key]} characters.")
                    # A line that looks like one of our headings would end the part it stands in.
                    job[key] = _line(value, MOST[key]) if key == "title" else re.sub(r"(?m)^#+\s*", "", value)
                else:
                    raise Trouble("A job has a title, what to do, the same in one sentence, what to put out, what else to look for before every press, one round, when it is over, "
                                  "when it is right or wrong, and lessons.")
            body = "# " + (job["title"] or "New job") + "\n"
            for key, name in PARTS:
                text = "\n".join("- " + one for one in job[key]) if key in LISTS else job[key]
                body += f"\n## {name}\n\n{text}\n" if text else ""
            fresh = self.path.with_suffix(".md.new")
            fresh.write_text(body, encoding="utf-8")
            fresh.replace(self.path)
        return self.read()

    def learn(self, lesson):
        """Add what somebody said. The same words twice are one lesson."""
        lesson = _line(lesson, LESSON)
        known = self.read()["lessons"]
        if not lesson:
            raise Trouble("Say in a few words what it should do differently.")
        if len(known) >= LESSONS and lesson not in known:
            raise Trouble("There are too many lessons for one job. Write the best of them into what to do.")
        return self.write(lessons=known if lesson in known else [*known, lesson])

    # ------------------------------------------------------------ photos

    def photos(self):
        return sorted(f.name for f in self.home.glob("*.jpg") if NAME.fullmatch(f.name))

    def add_photo(self, kind, data):
        if kind not in ("right", "wrong"):
            raise Trouble("Say whether the photo shows it right or wrong.")
        if not 4 < len(data) <= PHOTO or not data.startswith(b"\xff\xd8"):
            raise Trouble("Use a JPEG photo of up to 4 MB.")
        with lock(self.home):
            taken = {int(NAME.fullmatch(name)[2]) for name in self.photos() if name.startswith(kind)}
            if len(taken) >= PHOTOS:
                raise Trouble(f"{PHOTOS} photos of each kind are enough. Remove one first.")
            name = f"{kind}-{min(set(range(1, PHOTOS + 1)) - taken)}.jpg"
            (self.home / name).write_bytes(data)
        return name

    def photo(self, name):
        if name not in self.photos():
            raise Trouble("That photo is not here.")
        return self.home / name

    # ------------------------------------------------------------ to the next robot and back

    def pack(self):
        """The whole job as one zip file."""
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as pack:
            pack.write(self.path, "job.md")
            for name in self.photos():
                pack.write(self.home / name, name)
        return out.getvalue()

    def unpack(self, data):
        """Take over a job from another robot, in place of this one. Nothing but its words and photos is read."""
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as pack:
                rows = {row.filename: row for row in pack.infolist()}
                names = [name for name in rows if NAME.fullmatch(name)]
                if any(rows[n].compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for n in rows.keys() & {"job.md", *names}):
                    raise ValueError  # the others are unpacked whole before anybody can see how large they are
                if "job.md" not in rows or rows["job.md"].file_size > 60_000 or any(rows[n].file_size > PHOTO for n in names):
                    raise ValueError
                job, photos = _parts(pack.read("job.md").decode("utf-8-sig")), {name: pack.read(name) for name in names}
            if any(not photo.startswith(b"\xff\xd8") for photo in photos.values()):
                raise ValueError
        except (ValueError, KeyError, OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
            raise Trouble("This is not a job file from Station.") from None
        return self.replace(job, photos)

    def replace(self, job, photos):
        """Other words and photos in place of these."""
        with lock(self.home):
            self.write(**job)  # refuses what is too long before anything is lost
            for name in self.photos():
                (self.home / name).unlink()
            for name, photo in photos.items():
                (self.home / name).write_bytes(photo)
        return self.read()


def _line(text, most):
    text = " ".join(str(text).split())
    if len(text) > most:
        raise Trouble(f"Keep this to {most} characters.")
    return text


def _parts(text):
    job, part, names = dict.fromkeys(MOST, ""), None, {name.lower(): key for key, name in PARTS}
    for line in text.splitlines():
        head = re.match(r"(#{1,2})\s+(.*\S)", line)
        if head and head[1] == "#" and not job["title"]:
            job["title"], part = head[2], None
        elif head and head[2].lower() in names:
            part = names[head[2].lower()]
            job.setdefault(part, "")
        elif part:
            job[part] += line + "\n"
    lists = {key: [re.sub(r"^\s*[-*]\s+", "", line).strip() for line in job.pop(key, "").splitlines()] for key in LISTS}
    return dict({key: value.strip() for key, value in job.items()}, **{key: [one for one in found if one] for key, found in lists.items()})
