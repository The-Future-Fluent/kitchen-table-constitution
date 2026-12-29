"""Tests for commitments.py. Run: python3 -m unittest -v   (from this folder)

Every name and promise here is invented.
"""
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import commitments as C

C.ROUNDS = 1000  # ruling phrases are made slow to guess; the tests do not need that
HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example" / "ledger.jsonl"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "ledger.jsonl"
        self.day = datetime.date(2027, 1, 4)  # a Monday
        self.typed = None  # the phrase the person types when asked; None means nobody is at a terminal

    def tearDown(self):
        self.tmp.cleanup()

    def now(self):
        return datetime.datetime.combine(self.day, datetime.time(9, 0), datetime.timezone.utc)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        typed = iter(self.typed) if isinstance(self.typed, list) else None
        person = None if self.typed is None else (lambda prompt: next(typed) if typed else self.typed)
        with redirect_stdout(out), redirect_stderr(err), mock.patch.object(C, "at_a_terminal", lambda: False):
            code = C.main([str(a) for a in args] + ["--ledger", str(self.ledger)], person=person, now=self.now)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *args):
        code, out, err = self.run_cli(*args)
        self.assertEqual((code, err), (0, ""))
        return out

    def refused(self, *args):
        before = self.ledger.read_bytes() if self.ledger.exists() else b""
        code, out, err = self.run_cli(*args)
        self.assertEqual(code, 2, out)
        self.assertEqual(self.ledger.read_bytes() if self.ledger.exists() else b"", before)
        return err + out

    def promise(self, words="Send the draft", by="the assistant", to="Jo", due="2027-01-08", proof="the draft"):
        return self.ok("promise", words, "--by", by, "--to", to, "--due", due, "--proof", proof)

    def rows(self):
        return [json.loads(line) for line in self.ledger.read_text(encoding="utf-8").splitlines()]

    def states(self):
        return {c["id"]: C.status(c, self.day) for c in C.commitments(C.load(self.ledger)[1]).values()}

    def rule(self, verb, cid, by="Jo", *more):
        self.typed = f"{by}'s phrase"
        try:
            return self.ok(verb, cid, "--by", by, *more)
        finally:
            self.typed = None


class Promise(Case):
    def test_a_promise_has_an_owner_a_date_and_the_proof_wanted(self):
        out = self.promise()
        self.assertIn('c1  due 2027-01-08. the assistant promised Jo: "Send the draft"', out)
        row = self.rows()[0]
        self.assertEqual((row["event"], row["id"], row["by"], row["to"], row["due"], row["proof"], row["n"], row["prev"]),
                         ("PROMISED", "c1", "the assistant", "Jo", "2027-01-08", "the draft", 1, ""))
        self.assertEqual(row["time"][:10], "2027-01-04")
        self.promise()
        self.assertEqual([r["id"] for r in self.rows()], ["c1", "c2"])

    def test_a_part_left_empty_is_refused(self):
        for part in ("words", "by", "to", "proof"):
            with self.subTest(part=part):
                values = {"words": "x", "by": "a", "to": "b", "proof": "p", part: " \n "}
                why = self.refused("promise", values["words"], "--by", values["by"], "--to", values["to"],
                                   "--due", "+1", "--proof", values["proof"])
                self.assertIn("its words" if part == "words" else f"--{part}", why)

    def test_the_one_who_promises_cannot_be_the_one_who_rules(self):
        for to in ("the assistant", "The  Assistant", "ＴＨＥ assistant"):
            self.assertIn("same", self.refused("promise", "x", "--by", "the assistant", "--to", to, "--due", "+1", "--proof", "p"))

    def test_the_date(self):
        self.promise(due="+7")
        self.promise(due="2027-01-04")  # today can still be met
        self.assertEqual([r["due"] for r in self.rows()], ["2027-01-11", "2027-01-04"])
        self.assertIn("already past", self.refused("promise", "x", "--by", "a", "--to", "b", "--due", "2027-01-03", "--proof", "p"))
        for bad in ("soon", "+soon", "2027-13-01", "", "+99999999999"):
            with self.subTest(due=bad):
                self.assertIn("--due", self.refused("promise", "x", "--by", "a", "--to", "b", "--due", bad, "--proof", "p"))


class Proof(Case):
    def test_proof_is_recorded_and_changes_nothing_else(self):
        self.promise()
        f = self.root / "draft.txt"
        f.write_text("the draft")
        out = self.ok("proof", "C1", "--note", "sent  it", "--file", f, "--by", "the assistant")
        self.assertIn("not kept until Jo rules", out)
        row = self.rows()[1]
        self.assertEqual((row["event"], row["id"], row["by"], row["note"]), ("PROOF", "c1", "the assistant", "sent it"))
        self.assertEqual((row["files"][0]["path"], row["files"][0]["bytes"], len(row["files"][0]["sha256"])),
                         (str(f.resolve()), 9, 64))
        self.assertEqual(self.states(), {"c1": "PROOF OFFERED"})

    def test_proof_with_nothing_in_it_or_for_nothing_is_refused(self):
        self.promise()
        self.assertIn("--note", self.refused("proof", "c1"))
        self.assertIn("--note", self.refused("proof", "c1", "--note", "  "))
        self.assertIn("no commitment c9", self.refused("proof", "c9", "--note", "x"))
        self.assertIn("could not be read", self.refused("proof", "c1", "--file", self.root / "none.txt"))
        self.ok("proof", "c1", "--note", "x")
        self.assertEqual(self.rows()[1]["by"], "not named")

    def test_no_proof_after_a_ruling(self):
        self.promise()
        self.rule("broken", "c1")
        self.assertIn("already ruled BROKEN by Jo", self.refused("proof", "c1", "--note", "late"))


class Ruling(Case):
    def setUp(self):
        super().setUp()
        self.promise()
        self.ok("proof", "c1", "--note", "sent it")

    def test_nobody_at_a_terminal_means_no_ruling(self):
        for verb in ("kept", "broken", "dropped"):
            with self.subTest(verb=verb):
                self.assertIn("a person's call", self.refused(verb, "c1", "--by", "Jo", "--why", "x"))
        self.assertEqual(self.states(), {"c1": "PROOF OFFERED"})

    def test_as_a_real_command_with_no_terminal(self):
        done = subprocess.run([sys.executable, str(HERE / "commitments.py"), "kept", "c1", "--by", "Jo", "--ledger",
                               str(self.ledger)], input="c1\n", capture_output=True, text=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("a person's call", done.stderr)
        self.assertEqual(len(self.rows()), 2)

    @unittest.skipUnless(hasattr(os, "fork"), "needs a terminal to pretend with")
    def test_a_person_at_a_real_terminal_can_rule(self):
        import pty
        import select
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(sys.executable, [sys.executable, str(HERE / "commitments.py"), "kept", "c1", "--by", "Jo",
                                      "--ledger", str(self.ledger)])
        seen, questions = b"", [b"or more): ", b"phrase again: "]
        try:
            while select.select([fd], [], [], 20)[0]:
                seen += os.read(fd, 1024)
                if questions and seen.endswith(questions[0]):
                    questions.pop(0)
                    os.write(fd, b"a good phrase\n")
        except OSError:
            pass
        os.waitpid(pid, 0)
        os.close(fd)
        self.assertIn(b"A ruling phrase for Jo", seen)
        self.assertNotIn(b"a good phrase", seen)  # the phrase is not shown as it is typed
        self.assertEqual(self.rows()[-1]["event"], "KEPT")
        self.assertNotIn("a good phrase", self.ledger.read_text())

    def test_the_first_ruling_sets_the_phrase_and_later_ones_need_it(self):
        self.typed = "abc"  # too short
        self.assertIn("Nothing was ruled", self.refused("kept", "c1", "--by", "Jo"))
        self.typed = ["a good phrase", "a goof phrase"]  # typed differently the second time
        self.assertIn("Nothing was ruled", self.refused("kept", "c1", "--by", "Jo"))
        self.typed = "a good phrase"
        out = self.ok("kept", "c1", "--by", "Jo")
        self.assertIn("Jo has no ruling phrase yet", out)
        self.assertIn("Send the draft", out)
        self.assertIn("proof from not named on 2027-01-04: sent it", out)
        self.assertIn("c1 is KEPT, ruled by Jo", out)
        key, row = self.rows()[-2:]
        self.assertEqual((key["event"], key["who"], key["rounds"], row["event"], row["id"], row["by"]),
                         ("KEY", "Jo", 1000, "KEPT", "c1", "Jo"))
        self.assertEqual(len(row["sig"]), 64)
        self.assertNotIn("a good phrase", self.ledger.read_text())
        self.promise()
        self.typed = "not the phrase"
        self.assertIn("That is not the ruling phrase. Nothing was ruled.", self.refused("broken", "c2", "--by", "Jo"))
        self.typed = "a good phrase"
        self.assertNotIn("no ruling phrase yet", self.ok("broken", "c2", "--by", " jo "))
        self.assertEqual(sum(r["event"] == "KEY" for r in self.rows()), 1)

    def test_a_four_character_phrase_is_enough(self):
        self.typed = "abcd"
        self.ok("broken", "c1", "--by", "Jo")
        self.assertEqual(self.states(), {"c1": "BROKEN"})

    def test_the_one_who_promised_cannot_rule(self):
        for name in ("the assistant", "THE  ASSISTANT "):
            self.typed = "a phrase"
            self.assertIn("cannot rule on it. It is Jo's call", self.refused("kept", "c1", "--by", name))

    def test_one_ruling_and_no_more(self):
        self.rule("kept", "c1")
        self.typed = "Sam's phrase"
        for verb in ("kept", "broken", "dropped"):
            self.assertIn("already ruled KEPT by Jo", self.refused(verb, "c1", "--by", "Sam", "--why", "x"))
        self.assertIn("no commitment c7", self.refused("kept", "c7", "--by", "Jo"))
        self.assertIn("--by", self.refused("kept", "c1", "--by", " "))

    def test_kept_needs_proof_or_what_the_person_saw(self):
        self.promise()
        self.rule("broken", "c1")
        self.typed = "Jo's phrase"
        self.assertIn("no proof has been offered", self.refused("kept", "c2", "--by", "Jo"))
        self.assertIn("no proof has been offered", self.refused("kept", "c2", "--by", "Jo", "--saw", " "))
        self.rule("kept", "c2", "Jo", "--saw", "I read it")
        self.assertEqual(self.rows()[-1]["saw"], "I read it")
        self.promise()
        self.rule("broken", "c3")  # broken needs no proof

    def test_dropped_needs_a_reason(self):
        self.typed = "Jo's phrase"
        self.assertIn("--why", self.refused("dropped", "c1", "--by", "Jo"))
        self.rule("dropped", "c1", "Jo", "--why", "plans changed")
        self.assertEqual((self.rows()[-1]["event"], self.rows()[-1]["why"]), ("DROPPED", "plans changed"))

    def test_a_ruling_by_someone_else_is_allowed_and_flagged(self):
        self.rule("kept", "c1", "Sam")
        self.assertIn("c1  KEPT by Sam; it was Jo's call", self.ok("report"))

    def test_kept_again_makes_the_same_promise_for_later(self):
        self.typed = "Jo's phrase"
        self.assertIn("--again", self.refused("kept", "c1", "--by", "Jo", "--again", "0"))
        out = self.rule("kept", "c1", "Jo", "--again", "7")
        self.assertIn("c2 is the same promise again, due 2027-01-11", out)
        new = self.rows()[-1]
        self.assertEqual((new["event"], new["id"], new["words"], new["by"], new["to"], new["proof"], new["follows"]),
                         ("PROMISED", "c2", "Send the draft", "the assistant", "Jo", "the draft", "c1"))
        self.assertEqual(self.states(), {"c1": "KEPT", "c2": "OPEN"})
        self.ok("proof", "c2", "--note", "again")
        self.assertIn("c3 is the same promise again, due 2027-01-05", self.rule("kept", "c2", "Jo", "--again", "1"))


class OverTime(Case):
    def test_silence_is_not_kept(self):
        self.promise(due="2027-01-08")
        self.assertEqual(self.states(), {"c1": "OPEN"})
        self.day = datetime.date(2027, 1, 8)
        self.assertEqual(self.states(), {"c1": "OPEN"})
        self.day = datetime.date(2027, 1, 9)
        self.assertEqual(self.states(), {"c1": "OVERDUE"})
        self.ok("proof", "c1", "--note", "done")  # proof does not stop the clock; only a ruling does
        self.assertEqual(self.states(), {"c1": "OVERDUE"})
        self.rule("kept", "c1")
        self.assertEqual(self.states(), {"c1": "KEPT LATE"})
        self.day = datetime.date(2027, 3, 1)
        self.assertEqual(self.states(), {"c1": "KEPT LATE"})

    def test_kept_on_the_day_is_on_time_and_broken_is_broken(self):
        self.promise(due="2027-01-04")
        self.promise(due="2027-01-04")
        self.rule("kept", "c1", "Jo", "--saw", "it")
        self.day = datetime.date(2027, 1, 20)
        self.rule("broken", "c2")
        self.assertEqual(self.states(), {"c1": "KEPT", "c2": "BROKEN"})

    def test_due_lists_what_is_open_and_says_so_in_its_exit_status(self):
        self.assertEqual(self.run_cli("due")[:2], (0, "Nothing is open.\n"))
        self.promise(due="2027-01-20")
        self.promise(words="Second", due="2027-01-06")
        code, out, _ = self.run_cli("due")
        self.assertEqual(code, 0)
        self.assertIn("2 open: 0 overdue, 0 waiting for a person, 2 not due yet.", out)
        self.assertLess(out.index("c2  due"), out.index("c1  due"))
        self.assertIn("proof wanted: the draft (no proof offered)", out)
        self.ok("proof", "c1", "--note", "x")
        code, out, _ = self.run_cli("due")
        self.assertEqual(code, 3)
        self.assertIn("(1 proof offered, waiting for Jo)", out)
        self.day = datetime.date(2027, 1, 7)
        code, out, _ = self.run_cli("due")
        self.assertEqual(code, 1)
        self.assertIn("1 overdue, 1 waiting for a person, 0 not due yet", out)
        self.assertIn("c2  OVERDUE since 2027-01-06.", out)
        self.rule("broken", "c2")
        self.rule("kept", "c1")
        self.assertEqual(self.run_cli("due")[0], 0)

    def four_weeks(self):
        """Nine promises over four weeks, with every kind of ending."""
        for due in ("2027-01-06", "2027-01-08", "2027-01-08", "2027-01-13", "2027-01-15", "2027-01-20", "2027-01-22",
                    "2027-02-03", "2027-02-05"):
            self.promise(due=due)
        self.day = datetime.date(2027, 1, 6)
        self.rule("kept", "c1", "Jo", "--saw", "it")
        self.day = datetime.date(2027, 1, 12)
        self.rule("kept", "c2", "Jo", "--saw", "it")      # late
        self.rule("broken", "c3")
        self.rule("kept", "c4", "Sam", "--saw", "it")
        self.rule("dropped", "c5", "Jo", "--why", "no longer needed")
        self.ok("proof", "c6", "--note", "done")          # never ruled
        self.ok("proof", "c8", "--note", "done early")    # waiting, not due
        self.day = datetime.date(2027, 1, 25)

    def test_the_report_counts_weeks_of_work(self):
        self.assertEqual(self.ok("report"), "No commitments yet.\n")
        self.four_weeks()
        out = self.ok("report")
        for line in ["9 commitments made. Today is 2027-01-25.",
                     "  kept:                   3  (1 late)",
                     "  broken:                 1",
                     "  dropped:                1",
                     "  past due, never ruled:  2  (silence is not kept)",
                     "  not due yet:            2  (1 with proof, waiting for a person)",
                     "Kept on time: 2 of 6 that came due (33%)",
                     "  2027-01-04         3             1          1       1            0",
                     "  2027-01-11         1             1          0       0            0",
                     "  2027-01-18         2             0          0       0            2",
                     "  c6  OVERDUE since 2027-01-20.", "  c7  OVERDUE since 2027-01-22.",
                     "  c4  KEPT by Sam; it was Jo's call"]:
            self.assertIn(line + "\n" if not line.endswith(".") else line, out)
        self.assertNotIn("2027-02-01  ", out)
        self.assertEqual(out.count("; it was Jo's call"), 1)
        out = self.ok("report", "--weeks", "1")
        self.assertIn("  2027-01-18 ", out)
        self.assertNotIn("  2027-01-11 ", out)


class Tampering(Case):
    def setUp(self):
        super().setUp()
        for _ in range(3):
            self.promise()
        self.ok("proof", "c2", "--note", "x")
        self.lines = self.ledger.read_text(encoding="utf-8").splitlines()

    def write(self, lines):
        self.ledger.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_a_ledger_changed_by_hand_is_refused_by_every_command(self):
        kept = json.dumps({"n": 5, "time": "2027-01-04T09:00:00+00:00", "event": "KEPT", "id": "c1", "by": "Jo", "prev": ""})
        changes = {
            "a word changed": (2, [self.lines[0], self.lines[1].replace("Send", "Skip"), *self.lines[2:]]),
            "a date moved": (1, [self.lines[0].replace("2027-01-08", "2027-06-08"), *self.lines[1:]]),
            "a row removed": (2, [self.lines[0], *self.lines[2:]]),
            "the first row removed": (1, self.lines[1:]),
            "rows swapped": (2, [self.lines[0], self.lines[2], self.lines[1], self.lines[3]]),
            "a ruling written in by hand": (5, [*self.lines, kept]),
            "a row that is not a row": (5, [*self.lines, "[]"]),
            "a blank line": (2, [self.lines[0], "", *self.lines[1:]]),
            "a ruling written in by hand, with a made-up mark": (5, [*self.lines, kept[:-1] + ', "mark": "' + "0" * 64 + '"}']),
            "the newest row changed": (4, [*self.lines[:3], self.lines[3].replace('"x"', '"y"')]),
            "half a row": (4, [*self.lines[:3], self.lines[3][:40]]),
        }
        self.typed = "Jo's phrase"
        for what, (line, lines) in changes.items():
            self.write(lines)
            for command in (["due"], ["report"], ["verify"], ["proof", "c1", "--note", "x"], ["kept", "c1", "--by", "Jo"],
                            ["promise", "x", "--by", "a", "--to", "b", "--due", "+1", "--proof", "p"]):
                with self.subTest(what=what, command=command[0]):
                    self.assertIn(f"line {line} of the ledger is not as it was written", self.refused(*command))
        self.write(self.lines)
        self.assertIn("4 rows are as they were written", self.ok("verify"))

    def test_a_row_with_the_right_fingerprint_but_no_promise_behind_it(self):
        row = {"n": 5, "time": "2027-01-04T09:00:00+00:00", "event": "PROOF", "id": "c9", "by": "Jo",
               "prev": C.fingerprint(self.lines[-1])}
        self.write([*self.lines, C.signed(row)])
        self.assertIn("c9, which was never promised", self.refused("due"))
        self.write([*self.lines, C.signed({**row, "event": "FORGIVEN"})])
        self.assertIn("line 5", self.refused("due"))
        self.write([*self.lines, C.signed({**row, "id": 9})])
        self.assertIn("line 5", self.refused("due"))

    def forge(self, **row):
        """Write a row the way a program with the file open could: every fingerprint right, no phrase."""
        lines = self.ledger.read_text(encoding="utf-8").splitlines()
        row = {"n": len(lines) + 1, "time": "2027-01-04T09:00:00+00:00", **row, "prev": C.fingerprint(lines[-1])}
        self.write([*lines, C.signed(row)])
        return row["n"]

    def test_a_ruling_with_no_phrase_behind_it_is_refused_at_once(self):
        self.forge(event="KEPT", id="c1", by="Jo")
        self.assertIn("line 5 of the ledger is a ruling by 'Jo' that was not made with this program", self.refused("due"))
        self.write(self.lines)
        self.rule("broken", "c3")  # now Jo has a phrase
        self.forge(event="KEPT", id="c1", by="Jo")
        self.assertIn("line 7", self.refused("report"))

    def test_a_forged_ruling_is_struck_out_when_the_person_next_types_their_phrase(self):
        self.rule("broken", "c3")
        line = self.forge(event="KEPT", id="c1", by="Jo", sig="0" * 64)
        self.assertEqual(self.states()["c1"], "KEPT")  # nobody can tell yet
        out = self.rule("kept", "c2")
        self.assertIn(f"FORGED: line {line} says c1 was ruled KEPT by Jo, but it was not made with Jo's phrase", out)
        self.assertEqual(self.states(), {"c1": "OPEN", "c2": "KEPT", "c3": "BROKEN"})
        self.assertNotIn("FORGED", self.rule("broken", "c1"))  # struck once, and c1 can be ruled for real
        self.assertEqual(self.states()["c1"], "BROKEN")

    def test_a_copied_signature_does_not_move_to_another_promise(self):
        self.rule("kept", "c2")
        real = self.rows()[-1]
        self.forge(event="KEPT", id="c1", by="Jo", sig=real["sig"])
        self.assertIn("FORGED", self.rule("broken", "c3"))
        self.assertEqual(self.states()["c1"], "OPEN")

    def test_a_forged_strike_cannot_wipe_out_a_real_ruling(self):
        self.rule("broken", "c1")
        real = self.rows()[-1]["n"]
        forged = self.forge(event="VOID", id="c1", by="Jo", line=real, sig="0" * 64)
        self.assertEqual(self.states()["c1"], "OPEN")
        self.typed = "Jo's phrase"
        code, out, _ = self.run_cli("verify", "--by", "Jo")
        self.assertEqual(code, 1)
        self.assertIn(f"FORGED: line {forged} says line {real} was struck out by Jo", out)
        self.assertIn("1 rulings were made with the phrase of Jo. 1 were forged and are now struck out.", out)
        self.assertEqual(self.states()["c1"], "BROKEN")
        self.assertIn("0 were forged", self.ok("verify", "--by", "Jo"))

    def test_one_persons_phrase_never_strikes_another_persons_ruling(self):
        self.rule("broken", "c1", "Jo")
        self.rule("broken", "c2", "Sam")
        self.rule("kept", "c3", "Sam", "--saw", "it")
        self.typed = "Jo's phrase"
        self.assertIn("1 rulings were made with the phrase of Jo. 0 were forged", self.ok("verify", "--by", "Jo"))
        self.typed = "Sam's phrase"
        self.assertIn("2 rulings were made with the phrase of Sam. 0 were forged", self.ok("verify", "--by", "Sam"))
        self.assertEqual(self.states(), {"c1": "BROKEN", "c2": "BROKEN", "c3": "KEPT"})

    def test_a_strike_counts_only_from_the_person_whose_ruling_it_is(self):
        self.rule("broken", "c1")
        real = self.rows()[-1]["n"]
        key = C.key_from("mine", "00" * 16, 1)
        self.forge(event="VOID", id="c1", line=real)
        self.forge(event="VOID", id="c1", line=real, by="Jo")
        self.forge(event="VOID", id="c1", line=real, by="Sam", sig="0" * 64)
        self.forge(event="KEY", id="", who="Sam", salt="00" * 16, rounds=1, check=C.check_of(key))
        self.forge(event="VOID", id="c1", line=real, by="Sam", sig="0" * 64)
        self.forge(event="VOID", id="c1", line=99, by="Jo", sig="0" * 64)
        self.assertEqual(self.states()["c1"], "BROKEN")

    def test_a_ruling_under_a_name_nobody_set_a_phrase_for_is_refused(self):
        self.rule("broken", "c1")
        self.forge(event="KEPT", id="c2", by="Sam", sig="0" * 64)
        self.assertIn("is a ruling by 'Sam' that was not made with this program", self.refused("due"))

    def test_a_persons_own_promises_and_proof_are_not_mistaken_for_forgeries(self):
        self.ok("promise", "Read it by Friday", "--by", "Jo", "--to", "Sam", "--due", "+3", "--proof", "notes")
        self.ok("proof", "c4", "--note", "read", "--by", "Jo")
        self.rule("broken", "c1")
        self.assertNotIn("FORGED", self.rule("broken", "c2"))
        self.assertEqual(self.states()["c4"], "PROOF OFFERED")

    def test_a_second_phrase_for_the_same_name_changes_nothing(self):
        self.rule("broken", "c1")
        self.forge(event="KEY", id="", who="jo", salt="00" * 16, rounds=1, check=C.check_of(C.key_from("mine", "00" * 16, 1)))
        self.typed = "mine"
        self.assertIn("That is not the ruling phrase", self.refused("kept", "c2", "--by", "Jo"))
        self.forge(event="KEPT", id="c2", by="Jo", sig=C.signature(C.key_from("mine", "00" * 16, 1), {}))
        self.assertIn("FORGED", self.rule("broken", "c3"))

    def test_checking_rulings_needs_the_person_and_their_phrase(self):
        self.assertIn("nobody is at a terminal", self.refused("verify", "--by", "Jo"))
        self.typed = "x"
        self.assertIn("so nothing in the ledger was ruled by Jo", self.refused("verify", "--by", "Jo"))
        self.rule("broken", "c1")
        self.typed = "wrong"
        self.assertIn("Nothing was checked", self.refused("verify", "--by", "Jo"))
        self.forge(event="KEY", id="", who="Sam", salt="zz", rounds=1, check="x")
        self.assertIn("Sam's ruling phrase, is not as the program wrote it", self.refused("verify", "--by", "Sam"))

    def test_a_second_ruling_written_in_by_hand_does_not_replace_the_first(self):
        self.rule("broken", "c1")
        self.forge(event="KEPT", id="c1", by="Jo", sig="0" * 64)
        self.assertEqual(self.states()["c1"], "BROKEN")

    def test_the_seal_shows_rows_cut_off_the_end(self):
        seal = self.ok("report").split("Seal: ")[1].split()[0]
        self.assertEqual(seal, f"4:{C.fingerprint(self.lines[3])[:12]}")
        self.assertIn("those rows are as they were", self.ok("verify", "--seal", seal))
        for bad in ("4:", "0:", "0:abc", ":abc", "x", "3:ffffffffffff", "4", "9:abc", "5:" + seal[2:]):
            with self.subTest(seal=bad):
                self.assertEqual(self.run_cli("verify", "--seal", bad)[0], 1)
        self.promise()
        self.assertIn("those rows are as they were", self.ok("verify", "--seal", seal))
        self.write(self.lines[:3])
        code, out, _ = self.run_cli("verify", "--seal", seal)
        self.assertEqual(code, 1)
        self.assertIn("DOES NOT MATCH", out)

    def test_a_proof_file_changed_or_gone_is_found(self):
        a, b = self.root / "a.txt", self.root / "b.txt"
        a.write_text("one")
        b.write_text("two")
        self.ok("proof", "c1", "--file", a, "--file", b)
        self.assertEqual(self.ok("verify").count("as it was"), 2)
        a.write_text("one, edited")
        b.unlink()
        code, out, _ = self.run_cli("verify")
        self.assertEqual(code, 1)
        self.assertIn(f"c1 proof file {a.resolve()}: CHANGED since it was offered", out)
        self.assertIn(f"c1 proof file {b.resolve()}: MISSING", out)

    def test_a_ledger_that_cannot_be_read(self):
        self.ledger.write_bytes(b"\xff\xfe")
        self.assertIn("could not be read (not plain text)", self.refused("due"))
        self.ledger.unlink()
        self.ledger.mkdir()
        code, _, err = self.run_cli("due")
        self.assertEqual(code, 2)
        self.assertIn("could not be read (Is a directory)", err)


class AtTheSameMoment(Case):
    def test_twenty_promises_at_once_each_get_their_own_place(self):
        command = [sys.executable, str(HERE / "commitments.py"), "promise", "x", "--by", "a", "--to", "b", "--due", "+1",
                   "--proof", "p", "--ledger", str(self.ledger)]
        with ThreadPoolExecutor(20) as pool:
            done = list(pool.map(lambda _: subprocess.run(command, capture_output=True, text=True), range(20)))
        self.assertEqual([d.returncode for d in done], [0] * 20, done[0].stderr)
        self.assertEqual(sorted(r["id"] for r in self.rows()), sorted(f"c{i}" for i in range(1, 21)))
        self.assertEqual([r["n"] for r in self.rows()], list(range(1, 21)))
        C.load(self.ledger)
        self.assertFalse(self.ledger.with_name("ledger.jsonl.lock").exists())

    def test_a_lock_left_behind_is_cleared_and_a_held_one_is_waited_for(self):
        lock = self.ledger.with_name("ledger.jsonl.lock")
        lock.write_text("")
        old = C.time.time() - 3600
        os.utime(lock, (old, old))
        self.promise()
        lock.write_text("")
        with mock.patch.object(C.time, "sleep", lambda s: None):
            self.assertIn("in use by another program", self.refused("promise", "x", "--by", "a", "--to", "b", "--due", "+1", "--proof", "p"))
        self.assertTrue(lock.exists())


class Remind(Case):
    def remind(self):
        out = self.ok("remind")
        return json.loads(out) if out else None

    def test_nothing_open_says_nothing(self):
        self.assertIsNone(self.remind())
        self.promise()
        self.rule("broken", "c1")
        self.assertIsNone(self.remind())

    def test_every_session_starts_with_what_is_owed(self):
        self.promise(due="2027-01-20")
        self.promise(words="Second", due="2027-01-06")
        out = self.remind()
        self.assertEqual(set(out), {"hookSpecificOutput"})
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        text = out["hookSpecificOutput"]["additionalContext"]
        self.assertIn("2 open, 0 overdue", text)
        self.assertLess(text.index("Second"), text.index("Send the draft"))
        self.assertIn("You cannot rule on these", text)
        self.assertIn(f'python3 "{HERE / "commitments.py"}" proof ID', text)
        self.ok("proof", "c1", "--note", "x")
        self.assertIn("0 overdue, 1 with proof waiting for your ruling", self.remind()["systemMessage"])
        self.day = datetime.date(2027, 1, 7)
        out = self.remind()
        self.assertIn("2 open, 1 overdue", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn("1 overdue, 1 with proof waiting", out["systemMessage"])
        self.day = datetime.date(2027, 2, 1)
        self.assertIn("2 overdue, 1 with proof waiting", self.remind()["systemMessage"])

    def test_a_ledger_that_cannot_be_trusted_is_said_out_loud(self):
        self.promise()
        self.ledger.write_text("{}\n")
        out = self.remind()
        self.assertIn("could not be read: line 1", out["systemMessage"])
        self.assertEqual(out["systemMessage"], out["hookSpecificOutput"]["additionalContext"])
        with mock.patch.object(C, "load", side_effect=KeyError("x")):
            self.assertIn("something unexpected went wrong (KeyError)", self.remind()["systemMessage"])

    def test_as_claude_code_runs_it(self):
        self.promise()
        done = subprocess.run([sys.executable, str(HERE / "commitments.py"), "remind"], input="{not json", text=True,
                              capture_output=True, env={**os.environ, "KTC_COMMITMENTS": str(self.ledger)})
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("Send the draft", json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"])


class Example(Case):
    """The shipped example must keep doing what the README says it does."""

    def test_the_example_ledger_reads_and_counts(self):
        self.ledger = self.root / "copy.jsonl"
        self.ledger.write_bytes(EXAMPLE.read_bytes())
        self.day = datetime.date(2026, 12, 28)
        self.typed = "kitchen table"  # the example's ruling phrase, as its README says
        self.assertIn("6 rulings were made with the phrase of the parents. 0 were forged", self.ok("verify", "--by", "the parents"))
        self.assertIn("rows are as they were written", self.ok("verify"))
        out = self.ok("report")
        self.assertIn("8 commitments made.", out)
        self.assertIn("Kept on time: 3 of 6 that came due (50%)", out)
        self.assertEqual(self.run_cli("due")[0], 1)


if __name__ == "__main__":
    unittest.main()
