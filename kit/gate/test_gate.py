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

    # --- the same words typed another way ----------------------------------
    def said(self, phrase, text):
        return gate.find(phrase, gate.readings(text)) is not None

    def test_the_same_words_typed_another_way_are_still_caught(self):
        for phrase, texts in {
            "don't miss out": ["Don\u2019t miss out", "don`t miss out", "don\u00b4t miss out", "**Don\u2019t** *miss* out",
                               "don&#39;t miss out", "don&rsquo;t miss out"],
            "don\u2019t miss out": ["don't miss out"],
            "act now": ["Act **now**", "**Act** now", "_act now_", "__Act__ _now_", "~~act~~ now", "`act` now", "Act-now",
                        "act\u2011now", "act\u2013now", "act\u2014now", "act--now", "act\u00a0now", "a\u200bct now",
                        "a\u00adct now", "\uff21\uff23\uff34 now", "<b>act</b> now", "act <strong class='x'>now</strong>",
                        "act&nbsp;now", "act<br>now", "[act now](http://example.org)", "\u201cact now\u201d"],
            "non-coercive": ["non coercive", "non\u2011coercive"],
            "pre-*": ["pre-order"],
            "follow-up*": ["follow-ups", "follow ups"],
            "record*": ["**record**ing", "re\u00adcording"],
            "caf\u00e9": ["cafe\u0301"],
            "stra\u00dfe": ["STRASSE"],
            "recording": ["**record**ing"],
            'a "deal"': ["a \u201cdeal\u201d"],
            "*": ["a * b"],
            "!": ["Hello!"],
            "\u2014": ["word\u2014word", "word \u2014 word"],
            "$5": ["only $5"],
            "\u2764\ufe0f": ["I \u2764 it"],
        }.items():
            for text in texts:
                with self.subTest(phrase=phrase, text=text):
                    self.assertTrue(self.said(phrase, text))

    def test_other_words_are_not_caught(self):
        for phrase, text in [("act now", "act nowhere"), ("act now", "react now"), ("act now", "* act\n* now"),
                             ("act now", "act_now()"), ("act now", "Act. Now rest."), ("23", "2*3"), ("2x", "2*x"), ("x2", "x*2"),
                             ("actnow", "act_now"), ("\u00ad*", "calm"), ("23", "2**3"),
                             ("\u2014", "well-known, a - b"), ("$5", "$50"), ("now", "know"), ("cafe", "caf\u00e9"),
                             ("strong", "<strong>x</strong>".replace("strong", "em")), ("record*", "rec order")]:
            with self.subTest(phrase=phrase, text=text):
                self.assertFalse(self.said(phrase, text))

    def test_the_line_is_right_when_the_words_are_styled(self):
        for text in ["a\nb\nAct **now**", "a\r\nb\r\nact&nbsp;now", "<b>a\n</b>\nact-now", "&amp;&amp;\n\n**act** now",
                     "one two three four\nfive six seven\nact now", "one two three four\nfive six seven\n**act** now"]:
            with self.subTest(text=text):
                self.assertEqual(gate.find("act now", gate.readings(text))[0], 3)

    def test_must_say_is_met_by_styled_words(self):
        self.record("a.txt", "words: it is your call\ncheck: must say: it's your call\n")
        self.assertEqual(self.statuses("It\u2019s **your** call.")[0], 0)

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

    def test_a_misspelled_or_missing_key_is_refused_not_ignored(self):
        for line in ["chek: never say: act now", "checks: never say: act now", "cheque: needs a person",
                     "chek never say act now", "check never say: act now", "check needs a person",
                     "- check: never say: act now", "**check:** never say: act now", "never say: act now",
                     "rule: never say: act now", "no longer than: 5 words", "needs a person", "exmaple: a note",
                     "who's call: the eldest", "word: be calm", "whose: the eldest", "call: the eldest",
                     "**wrds**: be calm"]:
            with self.subTest(line=line):
                self.record("a.txt", f"words: be calm\nexample: a note\n{line}\ncheck: never say: hurry\n")
                code, _, err = self.run_cli(self.records, self.answer("act now"))
                self.assertEqual(code, 2)
                self.assertIn("a.txt line 3", err)

    def test_a_line_after_a_check_is_refused(self):
        self.record("a.txt", "words: be calm\ncheck: never say: hurry\n  and rush\n")
        self.assertIn("line 3", self.run_cli(self.records, self.answer("ok"))[2])

    def test_a_check_with_a_part_missing_is_refused(self):
        for check in ["never say", "never say:", "never say: |", "never say hurry", "must say", "must say:",
                      "must say one of:", "no longer than", "no longer than:", "no longer than: many words"]:
            with self.subTest(check=check):
                self.record("a.txt", f"words: be calm\ncheck: {check}\n")
                code, _, err = self.run_cli(self.records, self.answer("ok"))
                self.assertEqual(code, 2)
                self.assertIn("not one the gate knows", err)

    def test_a_key_used_twice_keeps_both(self):
        self.record("a.txt", "words: be calm\nwords:  and kind\ncheck: never say: hurry\n")
        self.assertEqual(self.verdict("ok")[1]["records"][0]["words"], "be calm and kind")

    def test_ordinary_lines_with_a_colon_still_continue(self):
        for line in ["Say it like this: come over", "at 5:30 we eat", "She said: later", "a note: bring food",
                     "we never say goodbye", "one that needs a person to read it aloud", "http://example.org", "words"]:
            with self.subTest(line=line):
                self.record("a.txt", f"words: be calm\nexample: one\n  {line}\ncheck: never say: hurry\n")
                self.assertEqual(self.statuses("ok")[0], 0)

    def test_keys_typed_with_odd_characters_still_work(self):
        self.record("a.txt", "\ufeffwords: calm\nWhose  Call: us\n\u200bcheck\uff1a Never  say: hurry\n")
        self.assertEqual(self.statuses("hurry")[0], 1)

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

    def test_log_names_every_record_that_needs_a_person(self):
        self.record("a.txt", "words: a\ncheck: needs a person\ncheck: never say: hurry\n")
        log = self.root / "log.jsonl"
        self.run_cli(self.records, self.answer("calm"), "--log", log)
        self.assertEqual(json.loads(log.read_text())["not_checked"], ["a.txt"])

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
