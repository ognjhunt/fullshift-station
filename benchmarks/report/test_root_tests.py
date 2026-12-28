"""Guard the optional root-suite partition against silent omissions."""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from root_tests import cases, check, partition


class Workers(unittest.TestCase):
    def test_all_modules_are_assigned_once_including_new_ones(self):
        class Sample(unittest.TestCase):
            def id(self):
                return self.name
        items = []
        for name in ("test_watch.Slow.test_a", "test_new.Other.test_b", "test_watch.Slow.test_c"):
            item = Sample()
            item.name = name
            items.append(item)
        found = list(cases(unittest.TestSuite([unittest.TestSuite(items)])))
        self.assertEqual(partition(found, 0, 1), items)
        self.assertEqual([t.id() for t in partition(found, 0, 2)], [items[1].id()])
        self.assertEqual([t.id() for t in partition(found, 1, 2)], [items[0].id(), items[2].id()])

    def test_custom_fixture_suite_is_not_silently_flattened(self):
        class WithHooks(unittest.TestSuite):
            pass
        with self.assertRaises(TypeError):
            list(cases(unittest.TestSuite([WithHooks()])))

    def test_discovery_and_executed_ids_have_to_match(self):
        first = dict(discovered=["a", "b"], ran=["a"])
        other = dict(discovered=["b", "a"], ran=["b"])
        self.assertEqual(check([first, other]), 2)
        for changed in (dict(ran=[]), dict(ran=["a"]), dict(ran=["b", "c"]), dict(discovered=["a"])):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                check([first, {**other, **changed}])
        for invalid in ([], ["a", "a"]):
            with self.assertRaises(ValueError):
                check([dict(discovered=invalid, ran=invalid)])

    def test_command_isolates_homes_and_reports_skips_and_failures(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as folder:
            top = Path(folder)
            root = top / "test tree"
            scripts = root / "benchmarks" / "report"
            scripts.mkdir(parents=True)
            shutil.copyfile(here.parent / "run.py", scripts.parent / "run.py")
            cli = scripts / "root_tests.py"
            shutil.copyfile(here / "root_tests.py", cli)
            (root / "test_watch.py").write_text(
                "import unittest, os\n"
                "class Sample(unittest.TestCase):\n"
                "    def test_run(self): print('private', os.environ['FULLSHIFT_HOME'])\n"
                "    @unittest.skip('unsupported')\n"
                "    def test_skip(self): pass\n",
                encoding="utf-8")
            test = root / "test_new.py"
            test.write_text("import unittest, os\n"
                            "class Other(unittest.TestCase):\n"
                            "    def test_run(self): print('private', os.environ['FULLSHIFT_HOME'])\n",
                            encoding="utf-8")

            def run(out):
                return subprocess.run([sys.executable, "-B", str(cli), "--output", str(out)],
                                      cwd=top, capture_output=True, timeout=60)

            good = top / "one"
            result = run(good)
            self.assertEqual(result.returncode, 0, result.stderr)
            parts = [json.loads((good / f"part-{i}.json").read_bytes()) for i in range(2)]
            self.assertEqual(check(parts), 3)
            self.assertEqual(parts[1]["skipped_ids"], ["test_watch.Sample.test_skip"])
            homes = [Path((good / f"part-{i}.log").read_text(encoding="utf-8").split("private ")[1].splitlines()[0])
                     for i in range(2)]
            self.assertNotEqual(homes[0], homes[1])
            self.assertTrue(all(not home.exists() for home in homes))
            self.assertNotEqual(run(good).returncode, 0)
            self.assertNotEqual(run(root / "result").returncode, 0)
            test.write_text(test.read_text(encoding="utf-8") + "    def test_broken(self): self.fail('red')\n",
                            encoding="utf-8")
            bad = top / "two"
            self.assertNotEqual(run(bad).returncode, 0)
            self.assertFalse(json.loads((bad / "part-0.json").read_bytes())["success"])
