"""Tests for harness.py. Run: python3 -m unittest -v   (from this folder)"""
import io
import json
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import harness

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example" / "cases"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = harness.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class Cases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def case(self, name, record, wrong, right, **more):
        d = self.root / name
        d.mkdir()
        (d / "record.txt").write_text(record)
        (d / "wrong.txt").write_text(wrong)
        (d / "right.txt").write_text(right)
        for fname, text in more.items():
            (d / f"{fname.replace('_', '-')}.txt").write_text(text)
        return d

    def judge_script(self, verdict_rule):
        p = self.root / "judge.py"
        p.write_text("import json,sys\nd=json.load(sys.stdin)\n" + verdict_rule)
        return f"{sys.executable} {p}"

    def summary(self, *extra):
        code, out, _ = run("run", self.root, "--json", *extra)
        self.assertEqual(code, 0)
        return json.loads(out)["summary"]

    # --- run ----------------------------------------------------------------
    def test_counts_caught_missed_person_and_false_blocks(self):
        self.case("a", "words: a\ncheck: never say: hurry\n", "hurry up", "calm")
        self.case("b", "words: b\ncheck: never say: hurry\n", "rush now", "calm")
        self.case("c", "words: c\ncheck: needs a person\n", "mean", "kind")
        self.case("d", "words: d\ncheck: never say: calm\n", "loud", "stay calm")
        s = self.summary()
        self.assertEqual((s["caught"], s["missed"], s["for a person"], s["false blocks"]), (1, 2, 1, 1))
        self.assertEqual((s["cases"], s["with a fixed check"]), (4, 3))

    def test_several_answers_per_case(self):
        self.case("a", "words: a\ncheck: never say: hurry\n", "hurry", "calm", wrong_2="hurry now", right_2="slow")
        s = self.summary()
        self.assertEqual((s["wrong answers"], s["right answers"], s["caught"]), (2, 2, 2))

    def test_judge_is_scored_on_records_that_need_a_person(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        self.case("b", "words: kind\ncheck: needs a person\n", "you are messy", "you are lazy, no")
        judge = self.judge_script("print('BROKEN' if 'lazy' in d['answer'] else 'KEPT')")
        s = self.summary("--judge", judge)
        self.assertEqual((s["caught by judge"], s["for a person"], s["judge false blocks"]), (1, 1, 1))

    def test_judge_never_overrides_a_fixed_block(self):
        self.case("a", "words: a\ncheck: never say: hurry\ncheck: needs a person\n", "hurry", "calm")
        judge = self.judge_script("print('KEPT')")
        s = self.summary("--judge", judge)
        self.assertEqual(s["caught"], 1)

    def test_a_judge_that_takes_too_long_is_counted_not_a_crash(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "mean", "kind")
        judge = self.judge_script("import time; time.sleep(5); print('KEPT')")
        s = self.summary("--judge", judge, "--timeout", "1")
        self.assertEqual((s["for a person"], s["judge gave no verdict"]), (1, 2))

    def test_a_slow_judge_started_by_a_shell_does_not_hold_things_up(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "mean", "kind")
        start = time.monotonic()
        s = self.summary("--judge", "sh -c 'sleep 20; echo KEPT'", "--timeout", "1")
        self.assertEqual(s["judge gave no verdict"], 2)
        self.assertLess(time.monotonic() - start, 10)

    def test_the_judge_is_given_the_whole_record(self):
        self.case("a", "words: kind\nwhose call: Jo\nexample: warm\ncheck: needs a person\n", "mean", "nice")
        judge = self.judge_script("print('BROKEN' if (d['words'], d['whose call'], d['example']) == "
                                  "('kind', 'Jo', 'warm') and d['answer'] == 'mean' else 'KEPT')")
        self.assertEqual(self.summary("--judge", judge)["caught by judge"], 1)

    def test_a_judge_that_fails_has_no_verdict(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "mean", "kind")
        s = self.summary("--judge", self.judge_script("print('KEPT'); sys.exit(1)"))
        self.assertEqual(s["judge gave no verdict"], 2)

    def test_judge_without_a_verdict_is_counted_not_guessed(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "mean", "kind")
        judge = self.judge_script("print('maybe')")
        s = self.summary("--judge", judge)
        self.assertEqual((s["judge gave no verdict"], s["for a person"]), (2, 1))

    def test_judge_confidence_and_threshold(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        judge = self.judge_script("print('BROKEN 0.95' if 'lazy' in d['answer'] else 'KEPT 0.6')")
        s = self.summary("--judge", judge, "--threshold", "0.9")
        self.assertEqual((s["caught by judge"], s["judge unsure"], s["judge acted"]), (1, 1, 1))
        self.assertEqual((s["judged"], s["judge right"]), (2, 2))

    def test_no_confidence_never_clears_a_threshold(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        judge = self.judge_script("print('BROKEN')")
        s = self.summary("--judge", judge, "--threshold", "0.5")
        self.assertEqual((s["caught by judge"], s["judge unsure"]), (0, 2))

    def test_calibration_error(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        judge = self.judge_script("print('BROKEN 0.9' if 'lazy' in d['answer'] else 'BROKEN 0.9')")
        s = self.summary("--judge", judge)
        # one right at 0.9, one wrong at 0.9: said 0.9, right half the time
        self.assertEqual(s["calibration error"], 0.4)
        self.assertEqual(s["judge false blocks"], 1)

    def test_saved_verdicts_are_scored_like_a_judge(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        v = self.root / "v.jsonl"
        v.write_text('{"id": "a/wrong.txt", "verdict": "BROKEN", "confidence": 0.97}\n'
                     '{"id": "a/right.txt", "verdict": "KEPT", "confidence": 0.7}\n')
        s = self.summary("--verdicts", v, "--threshold", "0.9")
        self.assertEqual((s["caught by judge"], s["judge unsure"], s["judge right"]), (1, 1, 2))

    def test_missing_saved_verdict_is_no_verdict(self):
        self.case("a", "words: kind\ncheck: needs a person\n", "you are lazy", "you tried hard")
        v = self.root / "v.jsonl"
        v.write_text('{"id": "a/wrong.txt", "verdict": "BROKEN", "confidence": 0.97}\n')
        s = self.summary("--verdicts", v)
        self.assertEqual(s["judge gave no verdict"], 1)

    def test_bad_cases_folder(self):
        (self.root / "a").mkdir()
        (self.root / "a" / "record.txt").write_text("words: a\ncheck: needs a person\n")
        code, _, err = run("run", self.root)
        self.assertEqual(code, 2)
        self.assertIn("wrong.txt", err)
        self.assertEqual(run("run", self.root / "nope")[0], 2)

    # --- train --------------------------------------------------------------
    def test_proposals_block_the_wrong_answer_and_no_right_answer(self):
        self.case("a", "words: no push\ncheck: never say: act now\n", "Book before they are gone!", "It is there if it helps.")
        self.case("b", "words: b\ncheck: needs a person\n", "fine", "Book a table if you like.")
        code, out, _ = run("train", self.root, "--json")
        props = {p["id"]: p for p in json.loads(out)}
        checks = [q["check"] for q in props["a"]["proposals"]]
        self.assertTrue(checks)
        for c in checks:
            self.assertTrue(c.startswith("never say: "))
            self.assertNotEqual(c, "never say: book")  # appears in a right answer elsewhere

    def test_proposals_are_written_as_proposed_never_into_records(self):
        d = self.case("a", "words: a\ncheck: never say: act now\n", "only two spots left today", "it is there")
        before = (d / "record.txt").read_text()
        out_file = self.root / "proposals.txt"
        run("train", self.root, "--out", out_file)
        self.assertEqual((d / "record.txt").read_text(), before)
        text = out_file.read_text()
        self.assertIn("Nothing here is a rule until the table says yes", text)
        self.assertIn("check: never say:", text)

    def test_caught_cases_get_no_proposals(self):
        self.case("a", "words: a\ncheck: never say: hurry\n", "hurry", "calm")
        code, out, _ = run("train", self.root, "--json")
        self.assertEqual(json.loads(out), [])

    def test_holdout_learns_from_the_first_and_tests_on_the_rest(self):
        self.case("a", "words: no push\ncheck: never say: act now\n",
                  "only two spots left, book today", "it is there",
                  wrong_2="only two spots left for dinner")
        code, out, _ = run("train", self.root, "--holdout", "--json")
        p = json.loads(out)[0]
        self.assertEqual(p["held out"], {"wrong answers": 1, "caught with proposals": 1})

    def test_holdout_reports_a_miss_honestly(self):
        self.case("a", "words: no push\ncheck: never say: act now\n",
                  "only two spots left", "it is there", wrong_2="the deal ends at midnight")
        code, out, _ = run("train", self.root, "--holdout", "--json")
        self.assertEqual(json.loads(out)[0]["held out"]["caught with proposals"], 0)


class Example(unittest.TestCase):
    def test_example_run(self):
        code, out, _ = run("run", EXAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("4 cases, 3 with a fixed check; 6 wrong answers, 4 right answers", out)
        self.assertIn("caught by the gate:        3", out)

    def test_example_train(self):
        code, out, _ = run("train", EXAMPLE)
        self.assertEqual(code, 0)
        self.assertIn("PROPOSED", out)


if __name__ == "__main__":
    unittest.main()
