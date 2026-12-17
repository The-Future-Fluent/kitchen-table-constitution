"""Tests for second_order.py. Run: python3 -m unittest -v   (from this folder)"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import second_order as so

HEADER = "topic_key,layer,place,must_say,find_it,old_text,edit_route,whose_edit,last_verified,notes\n"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, text):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def index(self, body, header=HEADER, name="index.csv"):
        return self.put(name, header + body)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = so.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def statuses(self, *args):
        code, out, _ = self.run_cli(*args, "--json")
        data = json.loads(out)
        return code, [r["status"] for r in data["results"]], data

    # --- the three verdicts -------------------------------------------------
    def test_ok_when_place_says_it(self):
        self.put("a.md", "We stop at 8 pm.\n")
        i = self.index("t,doc,a.md,Stop at 8,stop at 8 pm,stop at 9 pm,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[:2], (0, ["OK"]))

    def test_change_when_wording_missing(self):
        self.put("a.md", "We stop when we like.\n")
        i = self.index("t,doc,a.md,Stop at 8,stop at 8 pm,,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t")
        self.assertEqual((code, st), (1, ["CHANGE"]))
        self.assertIn("missing", data["results"][0]["why"])

    def test_change_when_old_wording_still_there_even_if_new_is_too(self):
        self.put("a.md", "We stop at 8 pm.\nReminder: we stop at 9 pm.\n")
        i = self.index("t,doc,a.md,Stop at 8,stop at 8 pm,stop at 9 pm,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t")
        self.assertEqual((code, st), (1, ["CHANGE"]))
        self.assertIn("line 2", data["results"][0]["why"])

    def test_unverified_when_file_missing(self):
        i = self.index("t,doc,nope.md,Stop at 8,stop at 8 pm,,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t")
        self.assertEqual((code, st), (1, ["UNVERIFIED"]))
        self.assertEqual(data["results"][0]["why"], "file not found")

    def test_unverified_when_row_has_no_find_text(self):
        self.put("a.md", "anything\n")
        i = self.index("t,doc,a.md,Stop at 8,,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[:2], (1, ["UNVERIFIED"]))

    def test_never_ok_from_an_empty_file(self):
        self.put("a.md", "")
        i = self.index("t,doc,a.md,Stop at 8,stop at 8 pm,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[1], ["CHANGE"])

    # --- staying inside the root -------------------------------------------
    def test_place_outside_root_is_refused(self):
        outside = Path(self.tmp.name).parent / "second_order_outside.md"
        outside.write_text("stop at 8 pm\n")
        try:
            sub = self.root / "inside"
            sub.mkdir()
            i = self.index("t,doc,../../second_order_outside.md,Stop,stop at 8 pm,,,,,\n", name="inside/index.csv")
            code, st, data = self.statuses(i, "--topic", "t")
            self.assertEqual(st, ["UNVERIFIED"])
            self.assertIn("outside the root", data["results"][0]["why"])
        finally:
            outside.unlink()

    def test_absolute_place_is_refused(self):
        p = self.put("a.md", "stop at 8 pm\n")
        i = self.index(f"t,doc,{p},Stop,stop at 8 pm,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[1], ["UNVERIFIED"])

    def test_symlink_out_of_root_is_refused(self):
        outside = Path(self.tmp.name).parent / "second_order_link_target.md"
        outside.write_text("stop at 8 pm\n")
        try:
            os.symlink(outside, self.root / "link.md")
            i = self.index("t,doc,link.md,Stop,stop at 8 pm,,,,,\n")
            self.assertEqual(self.statuses(i, "--topic", "t")[1], ["UNVERIFIED"])
        finally:
            outside.unlink()

    def test_folder_and_binary_places_are_unverified(self):
        (self.root / "dir").mkdir()
        (self.root / "b.bin").write_bytes(b"\xff\xfe\x00\x01stop at 8 pm")
        i = self.index("t,doc,dir,Stop,stop at 8 pm,,,,,\nt,doc,b.bin,Stop,stop at 8 pm,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[1], ["UNVERIFIED", "UNVERIFIED"])

    # --- matching -----------------------------------------------------------
    def test_wrapped_sentence_still_matches(self):
        self.put("a.md", "No messages are sent\n   after 8 pm, ever.\n")
        i = self.index("t,doc,a.md,Stop,No messages are sent after 8 pm,,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t")
        self.assertEqual(st, ["OK"])
        self.assertIn("line 1", data["results"][0]["why"])

    def test_letter_case_matters(self):
        self.put("a.md", "NO MESSAGES ARE SENT AFTER 8 PM\n")
        i = self.index("t,doc,a.md,Stop,No messages are sent after 8 pm,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[1], ["CHANGE"])

    def test_commas_quotes_and_accents_in_the_wording(self):
        self.put("a.md", 'She said "wait, ask Renée first" and we do.\n')
        i = self.index('t,doc,a.md,Ask first,"said ""wait, ask Renée first""",,,,,\n')
        self.assertEqual(self.statuses(i, "--topic", "t")[1], ["OK"])

    def test_windows_line_endings_and_byte_order_mark(self):
        self.put("a.md", "stop at 8 pm\r\n")
        p = self.root / "index.csv"
        p.write_bytes(("﻿" + HEADER + "t,doc,a.md,Stop,stop at 8 pm,,,,,\n").replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(self.statuses(p, "--topic", "t")[:2], (0, ["OK"]))

    # --- picking rows -------------------------------------------------------
    def test_only_the_named_topic_is_checked(self):
        self.put("a.md", "stop at 8 pm\n")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,,,,,\nother,doc,missing.md,X,x,,,,,\n")
        self.assertEqual(self.statuses(i, "--topic", "t")[:2], (0, ["OK"]))
        self.assertEqual(self.statuses(i, "--all")[1], ["OK", "UNVERIFIED"])
        self.assertEqual(self.statuses(i, "--topic", "t", "--topic", "other")[1], ["OK", "UNVERIFIED"])

    def test_unknown_topic_and_no_topic_stop_with_the_keys(self):
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,,,,,\n")
        code, _, err = self.run_cli(i, "--topic", "zzz")
        self.assertEqual(code, 2)
        self.assertIn("Topics: t", err)
        self.assertEqual(self.run_cli(i)[0], 2)

    def test_list_prints_keys(self):
        i = self.index("b,doc,a.md,S,s,,,,,\na,doc,a.md,S,s,,,,,\na,doc,c.md,S,s,,,,,\n")
        code, out, _ = self.run_cli(i, "--list")
        self.assertEqual((code, out.splitlines()), (0, ["a  (2 places)", "b  (1 place)"]))

    def test_blank_rows_are_skipped(self):
        self.put("a.md", "stop at 8 pm\n")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,,,,,\n,,,,,,,,,\n\n")
        self.assertEqual(self.statuses(i, "--all")[1], ["OK"])

    # --- a broken index -----------------------------------------------------
    def test_bad_indexes_exit_2(self):
        self.assertEqual(self.run_cli(self.root / "missing.csv", "--all")[0], 2)
        self.assertEqual(self.run_cli(self.put("empty.csv", ""), "--all")[0], 2)
        code, _, err = self.run_cli(self.put("short.csv", "topic_key,place\nt,a.md\n"), "--all")
        self.assertEqual(code, 2)
        self.assertIn("must_say", err)

    def test_index_without_old_text_column_still_works(self):
        self.put("a.md", "stop at 8 pm\n")
        i = self.index("t,a.md,Stop,stop at 8 pm\n", header="topic_key,place,must_say,find_it\n")
        self.assertEqual(self.statuses(i, "--all", "--sweep")[:2], (0, ["OK"]))

    # --- the sweep ----------------------------------------------------------
    def test_sweep_finds_old_wording_in_an_unlisted_file(self):
        self.put("a.md", "stop at 8 pm\n")
        self.put("deep/notes.md", "old rule: stop at 9 pm\n")
        self.put(".git/config", "stop at 9 pm\n")
        (self.root / "pic.png").write_bytes(b"stop at 9 pm")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,stop at 9 pm,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t", "--sweep")
        self.assertEqual((code, st), (1, ["OK"]))
        self.assertEqual([m["place"] for m in data["misses"]], [os.path.join("deep", "notes.md")])

    def test_sweep_does_not_report_a_listed_place_twice_or_the_index_itself(self):
        self.put("a.md", "stop at 9 pm\n")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,stop at 9 pm,,,,\n")
        code, st, data = self.statuses(i, "--topic", "t", "--sweep")
        self.assertEqual((st, data["misses"]), (["CHANGE"], []))

    def test_root_can_be_set(self):
        self.put("docs/a.md", "stop at 8 pm\n")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,,,,,\n")
        self.assertEqual(self.statuses(i, "--all", "--root", self.root / "docs")[1], ["OK"])
        self.assertEqual(self.run_cli(i, "--all", "--root", self.root / "nope")[0], 2)

    def test_it_changes_nothing(self):
        a = self.put("a.md", "stop at 9 pm\n")
        i = self.index("t,doc,a.md,Stop,stop at 8 pm,stop at 9 pm,,,,\n")
        before = {p: p.read_bytes() for p in (a, i)}
        self.run_cli(i, "--all", "--sweep")
        self.assertEqual(before, {p: p.read_bytes() for p in (a, i)})
        self.assertEqual(sorted(x.name for x in self.root.iterdir()), ["a.md", "index.csv"])


if __name__ == "__main__":
    unittest.main()
