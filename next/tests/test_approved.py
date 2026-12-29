"""The job that the customer approved, on its way from the Office to the robot. The Office is pretended here."""

import base64
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from station import approved, brains, fullshift
from station.files import Trouble, write_json
from station.jobfile import JobFile

PHOTO = b"\xff\xd8photo\xff\xd9"
ONE, TWO = "job-" + "1" * 16, "job-" + "2" * 16


def job(id=ONE, version=1, title="Pack jars", photos=1, **words):
    words = {"title": title, "do": "Put each jar in the box.", "round": "One jar.", "over": "No jar is left.", "right": "It stands in the box.", **words}
    return dict(id=id, version=version, by="Ana Ruiz", at=1798567428000, words=words,
                photos={f"right-{n + 1}.jpg": base64.b64encode(PHOTO).decode() for n in range(photos)})


class Approved(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        write_json(home / ".fullshift.json", {"key": "a" * 64 + ".b"}, private=True)
        self.robot = SimpleNamespace(home=home, job=JobFile(home / "job"), lock=threading.RLock(), phase="ready", now=None, past=[])
        self.robot.tries = lambda: self.robot.past
        self.office, self.told = None, []
        patcher = patch.object(fullshift, "ask", self.ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, method, path, key, body=None, **_):
        if path == "/robot":
            return 200, {"ai": None, **({"job": {k: self.office[k] for k in ("id", "version")}} if self.office else {})}
        self.told.append(body["have"])
        have = body["have"] or {}
        return 200, {"job": None if (have.get("id"), have.get("version")) == (self.office["id"], self.office["version"]) else self.office}

    def check_in(self, office=None):
        self.office = office or self.office
        self.assertTrue(brains.ask_office(self.robot.home, "ready", []))
        approved.take(self.robot)
        return self.robot.job.read()

    def test_it_comes_once_with_words_and_photos_and_the_office_hears_so(self):
        self.assertEqual(self.check_in()["do"], "")  # an Office that knows of no job, or an older one
        self.assertIsNone(approved.shown(self.robot))
        here = self.check_in(job())
        self.assertEqual((here["title"], here["round"], here["over"], here["photos"]), ("Pack jars", "One jar.", "No jar is left.", ["right-1.jpg"]))
        self.assertEqual(self.told, [None, dict(id=ONE, version=1, changed=False)])
        self.check_in()
        self.assertEqual(len(self.told), 2, "nothing new, nothing asked")
        self.assertEqual(approved.shown(self.robot), dict(version=1, by="Ana Ruiz", at=1798567428000, changed=False, new=None))

    def test_a_new_version_keeps_the_lessons_and_leaves_nothing_of_the_old_one(self):
        self.check_in(job(wrong="A jar fell."))
        self.robot.job.learn("Gentler with glass")
        here = self.check_in(job(version=2, title="Pack all jars", photos=0))
        self.assertEqual((here["title"], here["wrong"], here["photos"], here["lessons"]), ("Pack all jars", "", [], ["Gentler with glass"]))

    def test_never_during_a_try_a_batch_or_while_a_try_waits_for_its_judgement(self):
        self.check_in(job())
        for name, value in (("phase", "running"), ("phase", "between"), ("batch", SimpleNamespace(running=True)), ("past", [dict(at=time.time())])):
            before = getattr(self.robot, name, None)
            setattr(self.robot, name, value)
            self.assertEqual(self.check_in(job(version=2, title="Later"))["title"], "Pack jars", name)
            self.assertEqual(approved.shown(self.robot)["new"]["version"], 2)
            setattr(self.robot, name, before)
        self.assertEqual(self.check_in()["title"], "Later")

    def test_another_job_puts_this_one_aside_and_finds_its_lessons_when_it_comes_back(self):
        self.check_in(job())
        self.robot.job.learn("Gentler with glass")
        self.assertEqual(self.check_in(job(id=TWO, title="Sort caps"))["lessons"], [])
        self.assertIn("Gentler with glass", (self.robot.home / "jobs" / ONE / "job.md").read_text())
        self.assertTrue((self.robot.home / "jobs" / ONE / "right-1.jpg").is_file())
        self.robot.job.learn("Round ones first")
        self.assertEqual(self.check_in(job(version=2))["lessons"], ["Gentler with glass"])

    def test_what_somebody_changed_here_is_not_overwritten_until_they_choose(self):
        self.check_in(job())
        self.robot.job.write(do="Put each jar in the box, lid up.")
        self.check_in()
        self.assertEqual(self.told[-1], dict(id=ONE, version=1, changed=True))
        here = self.check_in(job(version=2, title="From the Office"))
        self.assertEqual((here["title"], here["do"]), ("Pack jars", "Put each jar in the box, lid up."))
        new = approved.shown(self.robot)["new"]
        self.assertEqual((new["words"]["title"], new["photos"], new["kept"]), ("From the Office", 1, False))
        approved.choose(self.robot, False)
        self.assertEqual(self.check_in()["title"], "Pack jars")
        self.assertTrue(approved.shown(self.robot)["new"]["kept"])
        self.check_in(job(version=3, title="Third"))
        self.assertFalse(approved.shown(self.robot)["new"]["kept"], "a newer one is asked about again")
        approved.choose(self.robot, True)
        self.assertEqual(self.robot.job.read()["title"], "Third")
        kept = [f for f in (self.robot.home / "jobs").iterdir()]
        self.assertIn("lid up", (kept[0] / "job.md").read_text())
        with self.assertRaises(Trouble):
            approved.choose(self.robot, True)

    def test_a_job_typed_here_before_the_first_approval_is_shown_beside_it(self):
        self.robot.job.write(title="Mine", do="Stack them.")
        self.assertEqual(self.check_in(job())["title"], "Mine")
        self.assertTrue(approved.shown(self.robot)["changed"])

    def test_what_is_not_a_whole_job_changes_nothing(self):
        self.check_in(job())
        gif = base64.b64encode(b"GIF89a").decode()
        for bad in (dict(photos={"../../x.jpg": gif}), dict(photos={"right-1.jpg": gif}), dict(photos={"right-1.jpg": "%"}),
                    dict(words={"title": "x", "code": "y"}), dict(words={"right": "x" * 601}), dict(by=None), dict(words=None)):
            with self.assertRaises(Trouble, msg=bad):
                self.check_in({**job(version=2), **bad})
        self.assertEqual(self.robot.job.read()["title"], "Pack jars")
        self.assertIsNone(approved.shown(self.robot)["new"])


if __name__ == "__main__":
    unittest.main()
