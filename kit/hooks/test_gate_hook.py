"""Tests for gate_hook.py. Run: python3 -m unittest -v   (from this folder)

Each test sends the JSON Claude Code would send, and reads back what the hook prints.
"""
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import gate_hook

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example" / "records"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.records = self.root / "records"
        self.records.mkdir()
        self.log = self.root / "log.jsonl"
        self.record("no-pressure.txt", "words: Invite, never push.\ncheck: never say: act now | hurry\n")
        self.record("done.txt", "words: Do not say done unless you checked.\ncheck: never say: should work\n")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, name, text):
        (self.records / name).write_text(text, encoding="utf-8")

    def run_hook(self, hook, event, *extra):
        out = io.StringIO()
        argv = [hook, "--records", str(self.records), "--log", str(self.log), *extra]
        with redirect_stdout(out):
            code = gate_hook.main(argv, stdin=io.StringIO(json.dumps(event)))
        self.assertEqual(code, 0)
        text = out.getvalue().strip()
        return json.loads(text) if text else None

    def rows(self):
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines() if l.strip()]

    def pre(self, tool, tool_input, tid="toolu_1"):
        return self.run_hook("pre", {"hook_event_name": "PreToolUse", "tool_name": tool,
                                     "tool_input": tool_input, "tool_use_id": tid, "session_id": "s1"})


class PreToolUse(Case):
    def test_pass_makes_no_decision(self):
        self.assertIsNone(self.pre("Write", {"file_path": "/a.md", "content": "Here is one option, if it helps."}))
        self.assertEqual(self.rows()[0]["result"], "PASS")
        self.assertEqual(self.rows()[0]["source"], "claude-code:Write")

    def test_blocked_edit_is_denied_with_the_line(self):
        out = self.pre("Edit", {"file_path": "/a.md", "old_string": "x", "new_string": "Fine.\nAct now!"})
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        self.assertIn('line 2 says "act now"', hso["permissionDecisionReason"])
        self.assertEqual(self.rows()[0]["broken"], ["no-pressure.txt"])

    def test_old_text_in_an_edit_is_not_checked(self):
        self.assertIsNone(self.pre("Edit", {"file_path": "/a", "old_string": "act now", "new_string": "when you like"}))

    def test_multiedit_checks_every_new_string(self):
        out = self.pre("MultiEdit", {"file_path": "/a", "edits": [{"old_string": "a", "new_string": "ok"},
                                                                  {"old_string": "b", "new_string": "hurry"}]})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_send_through_a_connector_is_checked_but_not_its_ids(self):
        out = self.pre("mcp__Gmail__send_message", {"to": ["a@example.org"], "thread_id": "act now",
                                                    "body": "Last day. Act now."})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.pre("mcp__Gmail__send_message", {"thread_id": "act now", "body": "Whenever suits."}))

    def test_a_done_claim_is_checked(self):
        out = self.pre("TodoWrite", {"todos": [{"content": "Fix login, should work now", "status": "completed"},
                                               {"content": "act now", "status": "pending"}]})
        self.assertIn("should work", out["hookSpecificOutput"]["permissionDecisionReason"])
        self.assertIsNone(self.pre("TodoWrite", {"todos": [{"content": "act now", "status": "pending"}]}))
        out = self.pre("TaskUpdate", {"taskId": "3", "status": "completed", "description": "should work"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.pre("TaskUpdate", {"taskId": "3", "status": "in_progress", "description": "should work"}))

    def test_tools_with_no_words_are_left_alone_and_not_logged(self):
        self.assertIsNone(self.pre("Read", {"file_path": "/a"}))
        self.assertIsNone(self.pre("Grep", {"pattern": "act now"}))
        self.assertEqual(self.rows(), [])

    def test_needs_a_person_asks_and_a_yes_is_logged_as_a_release(self):
        self.record("kids.txt", "words: Talk about the kids kindly.\nwhose call: the parents\ncheck: needs a person\n")
        out = self.pre("Write", {"file_path": "/a", "content": "A kind note."}, tid="toolu_9")
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "ask")
        self.assertIn("whose call: the parents", hso["permissionDecisionReason"])
        # the person said yes, so the tool ran
        self.assertIsNone(self.run_hook("post", {"tool_name": "Write", "tool_use_id": "toolu_9"}, "--person", "Jo"))
        rows = self.rows()
        self.assertEqual([r["result"] for r in rows], ["NEEDS A PERSON", "RELEASED"])
        self.assertEqual(rows[1]["released_by"], "Jo")
        self.assertEqual(rows[1]["not_checked"], ["kids.txt"])
        # a second post for the same call logs nothing more
        self.run_hook("post", {"tool_name": "Write", "tool_use_id": "toolu_9"})
        self.assertEqual(len(self.rows()), 2)

    def test_a_post_for_an_action_never_held_logs_nothing(self):
        self.run_hook("post", {"tool_name": "Write", "tool_use_id": "toolu_x"})
        self.assertEqual(self.rows(), [])

    def test_unreadable_records_block_rather_than_let_through(self):
        self.record("bad.txt", "words: x\ncheck: sometimes say: y\n")
        out = self.pre("Write", {"file_path": "/a", "content": "fine"})
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        self.assertIn("could not run", hso["permissionDecisionReason"])
        self.assertIsNone(self.pre("Read", {"file_path": "/a"}))

    def test_the_log_never_holds_the_words(self):
        self.pre("Write", {"file_path": "/a", "content": "secret words, act now"})
        self.assertNotIn("secret", self.log.read_text(encoding="utf-8"))


class Stop(Case):
    def stop(self, answer, active=False):
        return self.run_hook("stop", {"hook_event_name": "Stop", "last_assistant_message": answer,
                                      "stop_hook_active": active, "session_id": "s1"})

    def test_pass(self):
        self.assertIsNone(self.stop("Done. I ran the tests and all 12 pass."))
        self.assertEqual(self.rows()[0]["result"], "PASS")

    def test_blocked_sends_claude_back_once(self):
        out = self.stop("Fixed it, this should work now.")
        self.assertEqual(out["decision"], "block")
        self.assertIn("should work", out["reason"])
        out = self.stop("Fixed it, this should work now.", active=True)
        self.assertNotIn("decision", out)
        self.assertIn("still breaks", out["systemMessage"])
        self.assertEqual([r["result"] for r in self.rows()], ["BLOCKED", "BLOCKED"])
        self.assertTrue(self.rows()[1]["rewrite"])

    def test_needs_a_person_tells_the_person_and_release_is_logged(self):
        self.record("kids.txt", "words: Talk about the kids kindly.\ncheck: needs a person\n")
        out = self.stop("Here is the plan for Sunday.")
        self.assertIn("a person has to read it", out["systemMessage"])
        with redirect_stdout(io.StringIO()):
            code = gate_hook.main(["release", "--log", str(self.log), "--by", "the parents"])
        self.assertEqual(code, 0)
        rows = self.rows()
        self.assertEqual(rows[-1]["result"], "RELEASED")
        self.assertEqual(rows[-1]["released_by"], "the parents")
        self.assertEqual(rows[-1]["held_at"], rows[0]["time"])

    def test_release_with_nothing_held(self):
        self.stop("All good, I checked.")
        out = io.StringIO()
        with redirect_stdout(out):
            gate_hook.main(["release", "--log", str(self.log), "--by", "Jo"])
        self.assertIn("Nothing is waiting", out.getvalue())
        self.assertEqual(len(self.rows()), 1)

    def test_falls_back_to_the_transcript(self):
        t = self.root / "t.jsonl"
        t.write_text("\n".join(json.dumps(r) for r in [
            {"type": "user", "message": {"role": "user", "content": "hi"}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "text", "text": "Hurry, act now."}]}},
        ]), encoding="utf-8")
        out = self.run_hook("stop", {"hook_event_name": "Stop", "transcript_path": str(t), "stop_hook_active": False})
        self.assertEqual(out["decision"], "block")

    def test_report_counts_the_hook_log(self):
        self.stop("this should work")
        self.pre("Write", {"file_path": "/a", "content": "fine"})
        out = subprocess.run([sys.executable, str(HERE.parent / "gate" / "gate.py"), "--report", str(self.log)],
                             capture_output=True, text=True)
        self.assertIn("2 answers checked", out.stdout)
        self.assertIn("held back:               1", out.stdout)


class AsClaudeCodeRunsIt(unittest.TestCase):
    """Run the file as Claude Code does: a new process, JSON on stdin, the example records."""

    def test_example_records_as_a_command(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log.jsonl"
            event = {"tool_name": "Write", "tool_use_id": "t", "tool_input": {"file_path": "/a", "content": "Act now!"}}
            done = subprocess.run([sys.executable, str(HERE / "gate_hook.py"), "pre", "--records", str(EXAMPLE),
                                   "--log", str(log)], input=json.dumps(event), capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_example_settings_is_valid_json_and_names_this_file(self):
        s = json.loads((HERE / "settings.example.json").read_text(encoding="utf-8"))
        cmds = [h["command"] for ev in s["hooks"].values() for g in ev for h in g["hooks"]]
        self.assertEqual(len(cmds), 3)
        self.assertTrue(all("gate_hook.py" in c for c in cmds))
        self.assertEqual(set(s["hooks"]), {"PreToolUse", "PostToolUse", "Stop"})


if __name__ == "__main__":
    unittest.main()
