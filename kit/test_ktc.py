"""Tests for ktc.py, the one command. Run: python3 -m unittest discover -s kit -p 'test_ktc.py'"""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ktc  # noqa: E402

EX = ROOT / "kit" / "gate" / "example"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = ktc.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class OneCommand(unittest.TestCase):
    def test_help_lists_the_verbs(self):
        code, out, _ = run()
        self.assertEqual(code, 0)
        for verb in ("grade", "gate", "second-order", "commitments"):
            self.assertIn(verb, out)

    def test_unknown_verb(self):
        self.assertEqual(run("nope")[0], 2)

    def test_gate_verb_matches_the_gate(self):
        code, out, _ = run("gate", EX / "records", EX / "answers" / "blocked.txt")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("BLOCKED"))
        self.assertEqual(run("gate", EX / "records", EX / "answers" / "good.txt")[0], 3)

    def test_grade_verb_scores_the_shipped_kit(self):
        code, out, _ = run("grade")
        self.assertEqual(code, 0)
        self.assertIn("metric: 1.0000", out)

    def test_grade_fails_a_kit_holding_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            kit = Path(tmp) / "kit.md"
            kit.write_text((ROOT / "kit" / "kit.md").read_text() + "\nSee https://example.org\n")
            code, out, _ = run("grade", kit)
        self.assertEqual(code, 1)
        self.assertIn("link found", out)

    def test_grade_missing_kit(self):
        self.assertEqual(run("grade", "/nope/kit.md")[0], 2)

    def test_second_order_verb_on_the_repo_index(self):
        code, out, _ = run("second-order", ROOT / "propagation-index.csv", "--all", "--root", ROOT)
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
