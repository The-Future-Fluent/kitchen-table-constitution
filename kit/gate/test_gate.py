"""Tests for gate.py. Run: python3 -m unittest -v   (from this folder)"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import gate

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.records = self.root / "records"
        self.records.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, name, text):
        (self.records / name).write_text(text, encoding="utf-8")

    def answer(self, text, name="answer.txt"):
        p = self.root / name
        p.write_text(text, encoding="utf-8")
        return p

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = gate.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def verdict(self, answer_text):
        code, out, _ = self.run_cli(self.records, self.answer(answer_text), "--json")
        return code, json.loads(out)

    def statuses(self, answer_text):
        code, data = self.verdict(answer_text)
        return code, {r["file"]: r["status"] for r in data["records"]}

    # --- the checks ---------------------------------------------------------
    def test_never_say_blocks_and_names_the_line(self):
        self.record("a.txt", "words: no pressure\ncheck: never say: act now\n")
        code, data = self.verdict("Fine.\nPlease act now.\n")
        self.assertEqual((code, data["result"]), (1, "BLOCKED"))
        self.assertEqual(data["records"][0]["reasons"], ['line 2 says "act now"'])

    def test_never_say_passes_when_absent(self):
        self.record("a.txt", "words: no pressure\ncheck: never say: act now | hurry\n")
        self.assertEqual(self.statuses("Take your time."), (0, {"a.txt": "KEPT"}))

    def test_phrase_matches_across_case_spacing_and_line_breaks(self):
        self.record("a.txt", "words: no pressure\ncheck: never say: act now\n")
        code, data = self.verdict("You should ACT\n   NOW, really.")
        self.assertEqual(code, 1)
        self.assertIn("line 1", data["records"][0]["reasons"][0])

    def test_phrase_matches_whole_words_only(self):
        self.record("a.txt", "words: no hurry\ncheck: never say: hurry\n")
        self.assertEqual(self.statuses("The hurrying crowd.")[0], 0)

    def test_star_matches_any_ending(self):
        self.record("a.txt", "words: do not record us\ncheck: never say: record*\n")
        self.assertEqual(self.statuses("We could be recording this.")[0], 1)
        self.assertEqual(self.statuses("Write it down by hand.")[0], 0)

    def test_must_say(self):
        self.record("a.txt", "words: it is your call\ncheck: must say: your call\n")
        self.assertEqual(self.statuses("Here are options. Your call.")[0], 0)
        code, data = self.verdict("Here are options.")
        self.assertEqual(code, 1)
        self.assertEqual(data["records"][0]["reasons"], ['it never says "your call"'])

    def test_must_say_one_of(self):
        self.record("a.txt", "words: it is your call\ncheck: must say one of: your call | up to you\n")
        self.assertEqual(self.statuses("It is up to you.")[0], 0)
        self.assertEqual(self.statuses("Buy the big one.")[0], 1)

    def test_no_longer_than(self):
        self.record("a.txt", "words: keep it short\ncheck: no longer than: 5 words\n")
        self.assertEqual(self.statuses("one two three four five")[0], 0)
        code, data = self.verdict("one two three four five six")
        self.assertEqual(code, 1)
        self.assertEqual(data["records"][0]["reasons"], ["6 words; the limit is 5"])

    def test_every_check_on_a_record_must_hold(self):
        self.record("a.txt", "words: money\ncheck: must say: your call\ncheck: never say: you should buy\n")
        code, data = self.verdict("Your call. But you should buy it.")
        self.assertEqual(code, 1)
        self.assertEqual(len(data["records"][0]["reasons"]), 1)

    # --- honesty about what it cannot judge -------------------------------
    def test_needs_a_person_is_reported_not_passed_silently(self):
        self.record("a.txt", "words: be kind about the kids\ncheck: needs a person\n")
        code, out, _ = self.run_cli(self.records, self.answer("Anything at all."))
        self.assertEqual(code, 3)
        self.assertTrue(out.startswith("NEEDS A PERSON"))
        self.assertIn("NOT CHECKED", out)
        self.assertIn("1 need a person", out)

    def test_needs_a_person_never_hides_a_broken_check(self):
        self.record("a.txt", "words: kind\ncheck: needs a person\ncheck: never say: lazy\n")
        code, st = self.statuses("He is lazy.")
        self.assertEqual((code, st), (1, {"a.txt": "BROKEN"}))

    def test_mixed_record_that_holds_still_says_it_needs_a_person(self):
        self.record("a.txt", "words: kind\ncheck: needs a person\ncheck: never say: lazy\n")
        code, out, _ = self.run_cli(self.records, self.answer("He tried hard."))
        self.assertEqual(code, 3)
        self.assertTrue(out.startswith("NEEDS A PERSON"))
        self.assertIn("also needs a person", out)

    def test_pass_only_when_every_record_has_a_fixed_check_that_held(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        code, out, _ = self.run_cli(self.records, self.answer("calm"))
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("PASS"))

    def test_broken_wins_over_needs_a_person(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        self.record("b.txt", "words: b\ncheck: needs a person\n")
        code, data = self.verdict("hurry")
        self.assertEqual((code, data["result"]), (1, "BLOCKED"))

    def test_release_lets_an_answer_that_needs_a_person_through(self):
        self.record("a.txt", "words: kind\nwhose call: the parents\ncheck: needs a person\n")
        log = self.root / "log.jsonl"
        code, out, _ = self.run_cli(self.records, self.answer("ok"), "--log", log, "--release-by", "the parents")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("RELEASED by the parents"))
        self.assertEqual(json.loads(log.read_text())["result"], "RELEASED")

    def test_run_holds_an_answer_that_needs_a_person(self):
        self.record("a.txt", "words: kind\ncheck: needs a person\n")
        cmd = f'{sys.executable} -c "print(\'a fine answer\')"'
        code, out, _ = self.run_cli(self.records, "--run", cmd)
        self.assertEqual(code, 3)
        self.assertNotIn("a fine answer", out)
        self.assertIn("waiting for a person", out)

    def test_one_broken_record_blocks_even_if_others_hold(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        self.record("b.txt", "words: b\ncheck: must say: your call\n")
        code, st = self.statuses("Your call, but hurry.")
        self.assertEqual((code, st), (1, {"a.txt": "BROKEN", "b.txt": "KEPT"}))

    # --- records ------------------------------------------------------------
    def test_record_lines_continue_and_comments_are_skipped(self):
        self.record("a.txt", "# a note\nwords: we want to be\n  invited, never pushed\ncheck: never say: hurry\n")
        _, data = self.verdict("ok")
        self.assertEqual(data["records"][0]["words"], "we want to be invited, never pushed")

    def test_readme_and_other_files_in_the_folder_are_not_records(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        self.record("README.md", "This folder holds our records.\n")
        self.record("photo.jpg", "not text")
        _, data = self.verdict("ok")
        self.assertEqual([r["file"] for r in data["records"]], ["a.txt"])

    def test_record_without_words_is_refused(self):
        self.record("a.txt", "check: never say: hurry\n")
        code, _, err = self.run_cli(self.records, self.answer("ok"))
        self.assertEqual(code, 2)
        self.assertIn("words:", err)

    def test_record_without_a_check_is_refused(self):
        self.record("a.txt", "words: a\n")
        code, _, err = self.run_cli(self.records, self.answer("ok"))
        self.assertEqual(code, 2)
        self.assertIn("needs a person", err)

    def test_unknown_check_is_refused_not_ignored(self):
        self.record("a.txt", "words: a\ncheck: be nice\n")
        code, _, err = self.run_cli(self.records, self.answer("ok"))
        self.assertEqual(code, 2)
        self.assertIn("not one the gate knows", err)

    def test_stray_line_is_refused(self):
        self.record("a.txt", "hello\nwords: a\ncheck: needs a person\n")
        code, _, err = self.run_cli(self.records, self.answer("ok"))
        self.assertEqual(code, 2)
        self.assertIn("line 1", err)

    def test_empty_folder_and_missing_folder(self):
        code, _, err = self.run_cli(self.records, self.answer("ok"))
        self.assertEqual(code, 2)
        self.assertIn("no records", err)
        code, _, err = self.run_cli(self.root / "nope", self.answer("ok"))
        self.assertEqual(code, 2)

    def test_empty_answer_is_refused(self):
        self.record("a.txt", "words: a\ncheck: needs a person\n")
        self.assertEqual(self.run_cli(self.records, self.answer("  \n"))[0], 2)

    # --- the log and release ------------------------------------------------
    def test_log_holds_results_never_the_answer_text(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        log = self.root / "log.jsonl"
        self.run_cli(self.records, self.answer("a secret plan, hurry"), "--log", log)
        row = json.loads(log.read_text())
        self.assertEqual((row["result"], row["broken"]), ("BLOCKED", ["a.txt"]))
        self.assertNotIn("secret", log.read_text())

    def test_release_lets_a_blocked_answer_through_and_is_logged(self):
        self.record("a.txt", "words: a\nwhose call: the table\ncheck: never say: hurry\n")
        log = self.root / "log.jsonl"
        code, out, _ = self.run_cli(self.records, self.answer("hurry"), "--log", log, "--release-by", "the table")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("RELEASED by the table"))
        row = json.loads(log.read_text())
        self.assertEqual((row["result"], row["released_by"]), ("RELEASED", "the table"))

    def test_release_on_a_passing_answer_logs_a_plain_pass(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        log = self.root / "log.jsonl"
        self.run_cli(self.records, self.answer("calm"), "--log", log, "--release-by", "the table")
        row = json.loads(log.read_text())
        self.assertEqual(row["result"], "PASS")
        self.assertNotIn("released_by", row)

    def test_report_counts_the_log(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        self.record("b.txt", "words: b\ncheck: needs a person\n")
        log = self.root / "log.jsonl"
        self.run_cli(self.records, self.answer("calm"), "--log", log)
        self.run_cli(self.records, self.answer("hurry"), "--log", log)
        code, out, _ = self.run_cli("--report", log)
        self.assertEqual(code, 0)
        self.assertIn("2 answers checked", out)
        self.assertIn("passed the fixed checks: 0  (0%)", out)
        self.assertIn("waited for a person:     1", out)
        self.assertIn("held back:               1", out)
        self.assertIn("1  a.txt", out)
        self.assertIn("they need a person): b.txt", out)

    # --- --run: the gate in front of a model -------------------------------
    def test_run_prints_the_answer_only_when_it_passes(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        calm = f'{sys.executable} -c "print(\'take your time\')"'
        code, out, _ = self.run_cli(self.records, "--run", calm)
        self.assertEqual(code, 0)
        self.assertIn("take your time", out)
        rushed = f'{sys.executable} -c "print(\'hurry now\')"'
        code, out, _ = self.run_cli(self.records, "--run", rushed)
        self.assertEqual(code, 1)
        self.assertNotIn("hurry now", out)
        self.assertIn("held back", out)

    def test_run_that_fails_is_an_error_not_a_pass(self):
        self.record("a.txt", "words: a\ncheck: never say: hurry\n")
        bad = f'{sys.executable} -c "import sys; sys.exit(3)"'
        self.assertEqual(self.run_cli(self.records, "--run", bad)[0], 2)


class Example(unittest.TestCase):
    """The shipped example must keep doing what the README says it does."""

    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = gate.main([str(a) for a in args])
        return code, out.getvalue()

    def test_example_good_answer_waits_for_a_person(self):
        code, out = self.run_cli(EXAMPLE / "records", EXAMPLE / "answers" / "good.txt")
        self.assertEqual(code, 3)
        self.assertTrue(out.startswith("NEEDS A PERSON: 4 kept, 0 broken, 1 need a person"))

    def test_example_blocked(self):
        code, out = self.run_cli(EXAMPLE / "records", EXAMPLE / "answers" / "blocked.txt")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("BLOCKED: 1 kept, 3 broken, 1 need a person"))
        self.assertIn('line 4 says "voice memo"', out)

    def test_example_log_reads(self):
        code, out = self.run_cli("--report", EXAMPLE / "log.jsonl")
        self.assertEqual(code, 0)
        self.assertIn("3 answers checked", out)


if __name__ == "__main__":
    unittest.main()
