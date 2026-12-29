import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from station import jobfile
from station.files import Trouble
from station.jobfile import JobFile

PHOTO = b"\xff\xd8photo\xff\xd9"


class JobFiles(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.job = JobFile(Path(self.folder.name) / "one")

    def test_a_person_can_read_and_change_the_file_itself(self):
        self.job.write(title="Pack jars", do="Put each jar in the box.", right="Every jar is in the box.")
        self.job.learn("Label facing out")
        text = self.job.path.read_text(encoding="utf-8")
        self.assertEqual(text, "# Pack jars\n\n## What to do\n\nPut each jar in the box.\n\n## Right when\n\nEvery jar is in the box.\n"
                               "\n## Lessons\n\n- Label facing out\n")
        self.job.path.write_text(text.replace("- Label", "* Lids up\n- Label") + "\n## My own notes\n\nnot for the robot\n", encoding="utf-8")
        self.assertEqual(self.job.read()["lessons"][:2], ["Lids up", "Label facing out"])

    def test_nothing_a_person_types_can_start_another_part(self):
        self.job.write(do="First\n## Lessons\n- not a lesson\n# Title", wrong="It fell.")
        job = self.job.read()
        self.assertEqual((job["lessons"], job["wrong"], job["title"]), ([], "It fell.", "New job"))
        self.assertIn("- not a lesson", job["do"])

    def test_one_round_and_over_when_are_kept_and_an_older_station_loses_no_word(self):
        words = dict(title="Pack jars", do="Put each jar in the box.", round="One jar in the box.", over="No jar is left.", right="It stands.", wrong="It fell.")
        self.job.write(**words)
        self.job.write(wrong="It lies.")
        self.assertEqual({k: self.job.read()[k] for k in words}, dict(words, wrong="It lies."))
        with self.assertRaises(Trouble):
            self.job.write(over="x" * 601)
        # A Station from before takes a heading that it does not know as more of the part above it.
        with patch.object(jobfile, "PARTS", tuple(part for part in jobfile.PARTS if part[0] not in ("round", "over"))):
            old = JobFile(self.job.home).read()
        self.assertEqual((old["right"], old["wrong"]), ("It stands.", "It lies."))
        for text in ("Put each jar", "One jar in the box.", "No jar is left."):
            self.assertIn(text, old["do"])

    def test_the_same_lesson_twice_is_one(self):
        self.job.learn("Slower  near the edge")
        self.assertEqual(self.job.learn("Slower near the edge")["lessons"], ["Slower near the edge"])
        for wrong in ("", "x" * 301):
            with self.assertRaises(Trouble):
                self.job.learn(wrong)

    def test_it_travels_whole_and_replaces_what_was_there(self):
        self.job.write(title="Pack jars", do="Put each jar in the box.", lessons=["Label facing out"])
        self.job.add_photo("right", PHOTO)
        other = JobFile(Path(self.folder.name) / "two")
        other.write(title="Something else", wrong="Old words")
        other.add_photo("wrong", PHOTO)
        self.assertEqual(other.unpack(self.job.pack()), self.job.read())
        self.assertEqual(other.read()["photos"], ["right-1.jpg"])

    def test_a_file_that_is_no_job_changes_nothing(self):
        self.job.write(title="Pack jars")
        def packed(**files):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as pack:
                for name, data in files.items():
                    pack.writestr(name.replace("_", "."), data)
            return out.getvalue()
        for data in (b"", b"no zip", packed(notes_md="# x"), packed(job_md=b"\xff\xfe\x00"),
                     packed(job_md="# x\n\n## Right when\n\n" + "y" * 700),
                     packed(job_md="# " + "x" * 70_000), packed(**{"job_md": "# x", "right-1_jpg": b"GIF89"})):
            with self.assertRaises(Trouble):
                self.job.unpack(data)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_BZIP2) as pack:
            pack.writestr("job.md", "# Small")
        with self.assertRaises(Trouble):
            self.job.unpack(out.getvalue())
        self.job.unpack(packed(**{"job_md": "# Fine", "../../evil_py": "print(1)", "right-9_jpg": PHOTO}))
        self.assertEqual(sorted(f.name for f in self.job.home.iterdir()), [".station.lock", "job.md"])
        self.assertEqual(self.job.read()["title"], "Fine")

    def test_photos_are_limited_and_named_by_us(self):
        for _ in range(6):
            self.job.add_photo("right", PHOTO)
        for kind, data in (("right", PHOTO), ("maybe", PHOTO), ("wrong", b"GIF89a")):
            with self.assertRaises(Trouble):
                self.job.add_photo(kind, data)
        with self.assertRaises(Trouble):
            self.job.photo("../job.md")


if __name__ == "__main__":
    unittest.main()
