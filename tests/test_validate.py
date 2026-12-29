"""The data check (scripts/validate.py): bad input is rejected with a reason, nothing is written, and the
dashboard refuses a day file that failed the check or was edited after it."""
import os, pathlib, shutil, subprocess, sys, tempfile, unittest, yaml

CODE = pathlib.Path(__file__).resolve().parent.parent
DEMO = CODE / "demo"
os.environ.setdefault("FT_DATA", str(DEMO))
sys.path.insert(0, str(CODE / "scripts"))
import validate as V  # noqa: E402


def day(**kw):
    d = {"date": "2026-10-15", "status": "partial", "day_type": "training",
         "meals": {"breakfast": [{"raw": "60g oats", "time": "08:30"}], "lunch": [], "dinner": [], "snacks": []}}
    d.update(kw)
    return d


class CheckDay(unittest.TestCase):
    def check(self, d):
        return V.check_day(d, None, V.foods(), V.lifts())

    def test_a_good_day_passes(self):
        self.assertEqual(self.check(day()), [])

    def test_coach_as_a_sentence_is_rejected_with_the_fix(self):
        d = day(exercise=[{"type": "run", "coach": "Good run."}])
        p = self.check(d)
        self.assertEqual(len(p), 1)
        self.assertIn("coach", p[0]); self.assertIn("a list of {kind, text}", p[0]); self.assertIn("fix:", p[0])
        d["exercise"][0]["coach"] = [{"kind": "good", "text": "Good run."}]
        self.assertEqual(self.check(d), [])

    def test_coach_kind_must_be_known(self):
        p = self.check(day(coach=[{"kind": "great", "text": "x"}]))
        self.assertTrue(any("good, bad or info" in x for x in p))

    def test_unquoted_time_read_as_a_number_is_rejected(self):
        d = day(); d["meals"]["breakfast"][0]["time"] = 586   # YAML reads 9:46 as 586
        p = self.check(d)
        self.assertTrue(any("'09:46'" in x for x in p), p)

    def test_bad_status_set_and_lift(self):
        d = day(status="done", exercise=[{"type": "gym", "lifts": [{"ex": "no-such-lift", "sets": [8, "60x10"]}]}])
        p = "\n".join(self.check(d))
        self.assertIn("complete, partial or unlogged", p)
        self.assertIn("exercises.yaml", p)
        self.assertIn("bodyweight sets need quotes", p)

    def test_date_must_match_the_file_name(self):
        p = V.check_day(day(), pathlib.Path("2026-10-16.yaml"), V.foods(), V.lifts())
        self.assertTrue(any("file's name" in x for x in p))


class Shared(unittest.TestCase):
    def test_an_alias_claimed_by_two_foods_is_reported(self):
        F = {"a": {"aliases": ["broccoli"], "per100": {"k": 30}}, "b": {"aliases": ["Broccoli"], "per100": {"k": 50}}}
        p = V.check_foods(F)
        self.assertEqual(len(p), 1); self.assertIn("claimed by both a and b", p[0])

    def test_a_food_needs_numbers(self):
        p = V.check_foods({"a": {"aliases": ["a"], "per100": {"k": "lots"}}})
        self.assertTrue(any("a number" in x for x in p))

    def test_the_starter_foods_and_demo_files_pass(self):
        self.assertEqual(V.check_foods(), [])


class WriteAndStamp(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        self.path = self.tmp / "2026-10-15.yaml"

    def test_a_rejected_day_writes_nothing(self):
        with self.assertRaises(V.Invalid) as cm:
            V.write_day(self.path, day(coach="not a list"))
        self.assertFalse(self.path.exists())
        self.assertTrue(cm.exception.problems)

    def test_a_written_day_is_stamped_and_an_edit_breaks_the_stamp(self):
        V.write_day(self.path, day())
        d = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertTrue(V.stamped_ok(d))
        d["meals"]["lunch"] = [{"raw": "100g rice"}]
        self.assertFalse(V.stamped_ok(d))
        self.assertTrue(V.stamped_ok(V.write_day(self.path, d)))


class Demo(unittest.TestCase):
    def test_every_demo_day_passes_and_is_stamped(self):
        F, L = V.foods(), V.lifts()
        for f in sorted((DEMO / "days").rglob("*.yaml")):
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
            self.assertEqual(V.check_day(d, f, F, L), [], f.name)
            self.assertTrue(V.stamped_ok(d), f"{f.name} isn't stamped: run FT_DATA=demo python3 scripts/compute.py")


class Refused(unittest.TestCase):
    """compute.py leaves a bad file untouched and says why; the dashboard shows the reason, not the data."""
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, self.tmp)
        shutil.copytree(DEMO, self.tmp / "data", ignore=shutil.ignore_patterns("imports"))
        self.data = self.tmp / "data"
        self.f = sorted((self.data / "days").rglob("*.yaml"))[-1]
        d = yaml.safe_load(self.f.read_text(encoding="utf-8"))
        d["coach"] = "a sentence, not a list"
        self.before = yaml.safe_dump(d, sort_keys=False)
        self.f.write_text(self.before, encoding="utf-8")

    def test_compute_rejects_and_leaves_the_file_as_it_was(self):
        r = subprocess.run([sys.executable, str(CODE / "scripts" / "compute.py"), self.f.stem], capture_output=True, text=True,
                           env={**os.environ, "FT_DATA": str(self.data), "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("rejected", r.stdout); self.assertIn("a list of {kind, text}", r.stdout)
        self.assertEqual(self.f.read_text(encoding="utf-8"), self.before)

    def test_the_dashboard_refuses_the_file_and_gives_the_reason(self):
        code = ("import sys,json; sys.path.insert(0,'app'); import data; d=data.get_day(sys.argv[1]);"
                "print(json.dumps({'unchecked': d.get('unchecked'), 'totals': d.get('totals')}))")
        r = subprocess.run([sys.executable, "-c", code, self.f.stem], cwd=CODE, capture_output=True, text=True,
                           env={**os.environ, "FT_DATA": str(self.data), "PYTHONDONTWRITEBYTECODE": "1"})
        out = yaml.safe_load(r.stdout)
        self.assertIsNone(out["totals"])
        self.assertTrue(any("coach" in x for x in out["unchecked"]), r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
