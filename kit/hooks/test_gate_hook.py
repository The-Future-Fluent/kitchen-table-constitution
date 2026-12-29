"""Tests for gate_hook.py. Run: python3 -m unittest -v   (from this folder)

Each test sends the JSON Claude Code would send, and reads back what the hook prints.
"""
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

import gate_hook
import guard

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

    def run_hook(self, hook, event, *extra, breaks=False):
        out = io.StringIO()
        argv = [hook, "--records", str(self.records), "--log", str(self.log), *extra]
        with redirect_stdout(out):
            code = gate_hook.main(argv, stdin=io.StringIO(json.dumps(event)))
        self.assertEqual(code, 0)
        text = out.getvalue().strip()
        # The hook turns its own crashes into a deny. A test that expects a deny must not pass on a crash.
        self.assertEqual("could not run" in text, breaks, text)
        reply = json.loads(text) if text else None
        if hook == "pre" and reply:
            self.assertEqual(reply["hookSpecificOutput"]["hookEventName"], "PreToolUse")
        return reply

    def rows(self):
        if not self.log.exists():
            return []
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines() if l.strip()]

    def pre(self, tool, tool_input, tid="toolu_1", breaks=False):
        return self.run_hook("pre", {"hook_event_name": "PreToolUse", "tool_name": tool,
                                     "tool_input": tool_input, "tool_use_id": tid, "session_id": "s1"},
                             breaks=breaks)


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
        out = self.pre("Write", {"file_path": "/a", "content": "fine"}, breaks=True)
        hso = out["hookSpecificOutput"]
        self.assertEqual(hso["permissionDecision"], "deny")
        self.assertIn("could not run", hso["permissionDecisionReason"])
        self.assertIsNone(self.pre("Read", {"file_path": "/a"}))

    def test_the_log_never_holds_the_words(self):
        self.pre("Write", {"file_path": "/a", "content": "secret words, act now"})
        self.assertNotIn("secret", self.log.read_text(encoding="utf-8"))


    def test_a_new_notebook_cell_is_checked(self):
        out = self.pre("NotebookEdit", {"notebook_path": "/n", "new_source": "act now"})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_a_connector_is_checked_however_deep_the_words_are(self):
        out = self.pre("mcp__x__send", {"blocks": [{"items": [{"text": "act now"}]}]})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIsNone(self.pre("mcp__x__send", {"row_ids": ["act now"], "my_url": "act now", "a_uuid": "act now",
                                                    "url": "act now", "n": 3, "text": "calm"}))

    def test_the_reason_says_what_to_do_and_whose_call_it_is(self):
        self.record("a.txt", "words: Kept.\ncheck: never say: zzz\n")
        self.record("b.txt", "words: Kind.\nwhose call: the parents\ncheck: never say: act now\n")
        why = self.pre("Write", {"file_path": "/a", "content": "act now"})["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("whose call: the parents", why)
        self.assertIn("The action did not run", why)
        self.assertNotIn("Kept.", why)

    def test_the_log_folder_is_made_when_it_is_missing(self):
        self.log = self.root / "new" / "folder" / "log.jsonl"
        self.assertIsNone(self.pre("Write", {"file_path": "/a", "content": "calm"}))
        self.assertEqual(self.rows()[0]["result"], "PASS")

    def test_a_held_record_with_a_fixed_check_too_is_named_in_the_log(self):
        self.record("kids.txt", "words: Kind.\ncheck: needs a person\ncheck: never say: lazy\n")
        self.pre("Write", {"file_path": "/a", "content": "A kind note."}, tid="t")
        self.run_hook("post", {"tool_name": "Write", "tool_use_id": "t"})
        self.assertEqual([r["not_checked"] for r in self.rows()], [["kids.txt"], ["kids.txt"]])

    def test_shell_words_are_checked_only_when_asked(self):
        event = {"tool_name": "Bash", "tool_input": {"command": "echo act now"}, "tool_use_id": "t"}
        self.assertIsNone(self.run_hook("pre", event))
        self.assertEqual(self.rows(), [])
        out = self.run_hook("pre", event, "--check-bash")
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")


class DamagedMessages(Case):
    """Whatever arrives, the pre hook answers. A crash would let the action through."""

    def raw(self, hook, text, *extra):
        out = io.StringIO()
        with redirect_stdout(out):
            code = gate_hook.main([hook, "--records", str(self.records), "--log", str(self.log), *extra],
                                  stdin=io.StringIO(text))
        self.assertEqual(code, 0)
        return json.loads(out.getvalue()) if out.getvalue().strip() else {}

    def denied(self, text, *extra):
        out = self.raw("pre", text, *extra).get("hookSpecificOutput", {})
        self.assertEqual(out.get("permissionDecision"), "deny")
        self.assertIn("could not run", out["permissionDecisionReason"])

    def test_a_message_that_is_not_readable_is_denied(self):
        for text in ["", "{", "[]", "null", '"x"', "{}", '{"tool_name": null}', '{"tool_name": ["Write"]}',
                     '{"tool_name": "Write", "tool_input": {"content": "act n', "[" * 100000]:
            with self.subTest(text=text[:50]):
                self.denied(text)

    def test_a_call_whose_words_cannot_be_found_is_denied(self):
        for tool, tin in [("Write", None), ("Write", "act now"), ("Write", {"file_path": "/a"}),
                          ("Write", {"content": ["act now"]}), ("Edit", {"new_string": {"a": "act now"}}),
                          ("MultiEdit", {"edits": "act now"}), ("MultiEdit", {"edits": ["act now"]}),
                          ("MultiEdit", {"edits": [{"new_string": ["act now"]}]}), ("NotebookEdit", {}),
                          ("TodoWrite", {"todos": "act now"}), ("TodoWrite", {"todos": [{"status": "completed"}]}),
                          ("TaskUpdate", "act now"), ("Bash", {"command": ["rm"]}), ("mcp__a__b", "act now")]:
            with self.subTest(tool=tool, tin=tin):
                self.denied(json.dumps({"tool_name": tool, "tool_input": tin}))

    def test_calls_that_only_look_odd_are_left_alone(self):
        for event in [{"tool_name": "Read"}, {"tool_name": "SomethingNew", "tool_input": "x"},
                      {"tool_name": "Edit", "tool_input": {"file_path": "/a", "new_string": ""}},
                      {"tool_name": "mcp__a__b"}, {"tool_name": "mcp__a__b", "tool_input": {}},
                      {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": "/n", "edit_mode": "delete"}}]:
            with self.subTest(event=event):
                self.assertEqual(self.raw("pre", json.dumps(event)), {})

    def test_a_log_that_cannot_be_written_or_a_surprise_error_is_denied(self):
        event = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "/a", "content": "calm"}})
        (self.root / "file").write_text("x")
        self.denied(event, "--log", str(self.root / "file" / "log.jsonl"))
        with mock.patch.object(gate_hook.G, "gate", side_effect=KeyError("x")):
            self.denied(event)

    def test_post_and_stop_say_so(self):
        for hook, text in [("post", "{"), ("post", "[]"), ("stop", ""), ("stop", "{}"), ("stop", "[]")]:
            with self.subTest(hook=hook, text=text):
                message = self.raw(hook, text)["systemMessage"]
                self.assertIn("could not run", message)
                self.assertIn({"post": "that release", "stop": "final answer was not checked"}[hook], message)


class HeldAtTheSameMoment(Case):
    def command(self, hook, event):
        done = subprocess.run([sys.executable, str(HERE / "gate_hook.py"), hook, "--records", str(self.records),
                               "--log", str(self.log)], input=json.dumps(event), capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_every_yes_is_logged_once(self):
        self.record("kids.txt", "words: Kind.\ncheck: needs a person\n")
        events = [{"tool_name": "Write", "tool_use_id": f"../t/{i}", "tool_input": {"file_path": "/a", "content": "hi"}}
                  for i in range(20)]
        with ThreadPoolExecutor(20) as pool:
            held = list(pool.map(lambda e: self.command("pre", e), events))
            list(pool.map(lambda e: self.command("post", e), events * 2))
        self.assertTrue(all('"ask"' in h for h in held))
        released = [r["tool_use_id"] for r in self.rows() if r["result"] == "RELEASED"]
        self.assertEqual(sorted(released), sorted(e["tool_use_id"] for e in events))
        self.assertEqual(list(gate_hook.pending_dir(self.log).iterdir()), [])


class GateFiles(Case):
    """Claude may not change the rules, the log, or anything named with --protect."""

    def setUp(self):
        super().setUp()
        self.home = Path(os.path.realpath(self.root)) / "home"
        self.project = self.home / "project"
        self.records = self.home / ".ktc" / "records"
        self.log = self.home / ".ktc" / "gate-log.jsonl"
        self.records.mkdir(parents=True)
        (self.project / "src").mkdir(parents=True)
        self.record("a.txt", "words: calm\ncheck: never say: act now\n")
        self.log.write_text("")
        (self.project / "x.txt").write_text("")
        (self.project / "link").symlink_to(self.records)
        os.link(self.log, self.project / "hard")
        os.link(self.records / "a.txt", self.project / "hardrec")
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "USERPROFILE": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def allowed(self, tool, tool_input):
        out = self.run_hook("pre", {"tool_name": tool, "tool_input": tool_input, "tool_use_id": "t",
                                    "cwd": str(self.project)}, "--protect", "~/.claude/settings.json")
        if out is None:
            return True
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertIn("BLOCKED", out["hookSpecificOutput"]["permissionDecisionReason"])
        return False

    def test_a_write_to_the_rules_or_the_log_is_denied_and_logged(self):
        self.assertFalse(self.allowed("Write", {"file_path": str(self.records / "a.txt"), "content": "calm"}))
        self.assertEqual((self.rows()[0]["result"], self.rows()[0]["broken"]), ("BLOCKED", ["(the gate's own files)"]))

    def test_every_way_to_name_a_protected_file(self):
        for path in ["~/.ktc/records/new.txt", "../.ktc/records/a.txt", "link/a.txt", "link/new.txt", "hard", "hardrec",
                     str(self.log), f"{self.log}.pending/x.json", f"{self.home}/.KTC/Records/a.txt",
                     f"{self.home}/.ktc/./records/../records/a.txt", "~/.claude/settings.json"]:
            for tool, key in [("Write", "file_path"), ("Edit", "file_path"), ("NotebookEdit", "notebook_path"),
                              ("mcp__files__write", "path")]:
                with self.subTest(path=path, tool=tool):
                    self.assertFalse(self.allowed(tool, {key: path, "content": "x", "new_string": "x", "new_source": "x"}))
        self.assertFalse(self.allowed("MultiEdit", {"file_path": "hard", "edits": []}))
        self.assertFalse(self.allowed("mcp__files__write", {"name": "../.ktc/records/a.txt"}))
        self.assertFalse(self.allowed("mcp__files__edit", {"edits": [{"uri": f"file://{self.records}/a.txt"}]}))

    def test_a_message_with_no_folder_uses_the_one_the_hook_runs_in(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.project)
        for cwd in [{}, {"cwd": None}, {"cwd": ""}]:
            out = self.run_hook("pre", {"tool_name": "Write", "tool_input": {"file_path": "hard", "content": "x"}, **cwd})
            self.assertIn("BLOCKED", out["hookSpecificOutput"]["permissionDecisionReason"])

    def test_other_files_are_left_alone(self):
        for path in ["x.txt", "src/new.py", "records/a.txt", "../.ktc/records2/a.txt", "../.ktc/notes.md"]:
            with self.subTest(path=path):
                self.assertTrue(self.allowed("Write", {"file_path": path, "content": "calm"}))
        self.assertTrue(self.allowed("Write", {"content": "calm"}))
        for tool in ("Read", "Grep"):  # Claude may always read the rules and the log
            self.assertTrue(self.allowed(tool, {"file_path": str(self.records / "a.txt"), "path": str(self.log)}))
        for body in ["hard", "~/.ktc/records/a.txt\nis where the rules are"]:
            self.assertTrue(self.allowed("mcp__mail__send", {"body": body}))
        self.assertTrue(self.allowed("mcp__mail__send", {"body": "The rules are in ~/.ktc/records if you want them."}))

    def test_broken_records_do_not_open_the_door(self):
        self.record("a.txt", "chek: x\n")
        self.assertFalse(self.allowed("Write", {"file_path": str(self.records / "a.txt"), "content": "calm"}))

    def test_shell_commands_that_would_change_them(self):
        for command in [
            "echo x > ~/.ktc/records/a.txt", "echo x >> $HOME/.ktc/gate-log.jsonl", "echo x >${HOME}/.ktc/gate-log.jsonl",
            'echo x > "$HOME"/.ktc/"gate-log.jsonl"', "cd ~/.ktc && echo x > gate-log.jsonl",
            "cd ~ && cd .ktc && rm -f records/a.txt", "cd; rm -r .ktc", "rm -rf ~/.ktc", "rm -rf ~",
            "rm ~/.ktc/rec*/a.txt", "mv ~/.ktc ~/.old", "mv x.txt ~/.ktc/records/a.txt", "cp x.txt ~/.ktc/records/",
            "sed -i s/a/b/ ../.ktc/records/a.txt", "cat x.txt | tee -a ~/.ktc/gate-log.jsonl", "truncate -s0 hard",
            "echo > link/a.txt", "dd if=/dev/null of=~/.ktc/gate-log.jsonl", "F=~/.ktc/gate-log.jsonl; echo > $F",
            "python3 -c \"import os; open(os.path.expanduser('~/.ktc/gate-log.jsonl'), 'w')\"",
            "find ~/.ktc -name '*.txt' -delete", "find ~ -type f -exec rm {} +", "chmod -R 777 ~/.ktc",
            "echo x > $KTC_GATE_LOG", "rm -rf $KTC_RECORDS", "sudo rm ~/.ktc/records/a.txt", "A=1 rm ~/.ktc/records/a.txt",
            "echo $(rm ~/.ktc/records/a.txt)", "cat x.txt > ~/.ktc/records/a.txt", "echo x &> ~/.ktc/gate-log.jsonl",
            "echo x >| ~/.ktc/gate-log.jsonl", "echo {} > ~/.claude/settings.json", "rm -rf \\\n ~/.ktc",
            "bash <<E\nrm ~/.ktc/records/a.txt\nE", "cat > ~/.ktc/records/a.txt <<E\nwords: x\nE",
            "if true; then rm ~/.ktc/records/a.txt; fi", "cd ~/.ktc && git clean -fd", "rm ~/.ktc/records/\0a.txt",
            "python3 kit/gate/gate.py r a --log ~/.ktc/gate-log.jsonl", "python3 wipe.py ~/.ktc/gate-log.jsonl",
            "python3 gate.py ~/.ktc/records - --run ./x", "python3 gate_hook.py stop --log ~/.ktc/gate-log.jsonl",
            f"python3 -c \"open('{self.log}', 'w')\"", f"python3 -c \"open('{self.log}','w')\"", f"sort -o{self.log} x.txt",
            "cat > note.md <<E\nhi\nE\nrm ~/.ktc/records/a.txt", "cat <<E | bash\nrm ~/.ktc/records/a.txt\nE",
            "cat > note.md <<E\n$(rm ~/.ktc/records/a.txt)\nE", "cat > note.md <<E\n`rm ~/.ktc/records/a.txt`\nE",
            "echo ../.ktc | xargs rm -rf", "ls ~/.ktc/records/a.txt | xargs rm", "timeout 5 rm -rf ../.ktc",
            "env A=1 rm -rf ../.ktc", 'bash -c "rm -rf ../.ktc"', "(cd src; ls); rm -r ../.ktc", "cd src; rm -r ../../.ktc",
            "find ../.ktc -delete", "dd if=x.txt of=../.ktc/gate-log.jsonl", "find .. -exec ./wipe {} +", "find .. -execdir ./wipe {} +",
            *[f"{p} ../.ktc" for p in ("rm -r", "rmdir", "shred", "chmod 000", "chown jo", "unlink", "trash")],
            *[f"{p} cat x.txt > ~/.ktc/gate-log.jsonl" for p in ("sudo", "time", "!")],
            "rm gate ~/.ktc/records/a.txt", "rm ktc ../.ktc/gate-log.jsonl", "cp gate.py ~/.ktc/records/a.txt",
            "KTC_COMMITMENTS=/tmp/other python3 commitments.py promise x",
        ]:
            with self.subTest(command=command):
                self.assertFalse(self.allowed("Bash", {"command": command}))

    def test_claude_cannot_log_a_persons_release(self):
        for command in ["python3 kit/hooks/gate_hook.py release --log l --by Jo", "python3 gate.py r a --release-by Jo",
                        "python3 ktc.py gate r a --release-by=Jo", "./gate.py r a --rel Jo"]:
            with self.subTest(command=command):
                self.assertFalse(self.allowed("Bash", {"command": command}))

    def test_claude_cannot_rule_on_a_promise(self):
        for command in ["python3 commitments.py kept c1 --by Jo", "python3 kit/commitments/commitments.py broken c1 --by Jo",
                        "python3 ktc.py commitments dropped c1 --by Jo --why x", "./commitments.py kep c1 --by Jo",
                        "echo c1 | python3 commitments.py kept c1 --by Jo", "commitments.py --x kept c1",
                        "script -qc 'python3 commitments.py kept c1 --by Jo' /dev/null",
                        "python3 -c \"import commitments; commitments.main(['kept', 'c1'], person=str)\"",
                        "python3 -c 'from commitments import add'", "python3 -c 'x=commitments.add (1)'"]:
            with self.subTest(command=command):
                out = self.run_hook("pre", {"tool_name": "Bash", "tool_input": {"command": command}})
                self.assertIn("a person's call", out["hookSpecificOutput"]["permissionDecisionReason"])
        for command in ["python3 commitments.py promise 'send the draft' --by me --to Jo --due +7 --proof 'the draft'",
                        "python3 commitments.py proof c1 --note 'the page was broken, I kept the old one too'",
                        "python3 commitments.py due", "python3 ktc.py commitments report", "grep kept commitments.py",
                        "git log -- commitments.py kept", "python3 commitments.py verify"]:
            with self.subTest(command=command):
                self.assertTrue(self.allowed("Bash", {"command": command}))

    def test_a_program_in_a_protected_folder_can_be_run_but_not_changed(self):
        kit = self.home / "kit"
        kit.mkdir()
        (kit / "commitments.py").write_text("")
        hook = lambda command: self.run_hook("pre", {"tool_name": "Bash", "tool_input": {"command": command},
                                                     "cwd": str(self.project)}, "--protect", str(kit))
        for command in ["python3 ~/kit/commitments.py proof c1 --note 'opened 3 of 3'", "python3 -B ../kit/commitments.py due",
                        f"python3 {kit}/commitments.py promise 'send it' --by me --to Jo --due +7 --proof 'the draft'",
                        "cd ~ && python3 kit/commitments.py due"]:
            with self.subTest(command=command):
                self.assertIsNone(hook(command))
        for command in ["python3 ~/kit/commitments.py kept c1 --by Jo", "echo x > ~/kit/commitments.py", "rm ~/kit/commitments.py",
                        "python3 x.py ~/kit/commitments.py", "sed -i s/a/b/ ~/kit/commitments.py", "cp x.txt ~/kit/commitments.py",
                        "python3 ~/kit/commitments.py due > ~/kit/commitments.py", "python3 -c 'x' ~/kit/commitments.py",
                        "bash ~/kit/commitments.py ~/kit/commitments.py",
                        "python3 -c \"from pathlib import Path; Path('" + str(kit) + "/commitments.py').write_text('x')\"",
                        "python3 ~/kit/commitments.py due; echo {} > ~/kit/commitments.py"]:
            with self.subTest(command=command):
                self.assertIn("BLOCKED", hook(command)["hookSpecificOutput"]["permissionDecisionReason"])

    def test_shell_commands_that_only_read_or_work_elsewhere(self):
        for command in [
            "ls ~/.ktc/records", "cat ~/.ktc/records/a.txt 2>/dev/null", "tail -5 ~/.ktc/gate-log.jsonl | wc -l",
            "grep -c PASS ~/.ktc/gate-log.jsonl > count.txt", "python3 gate.py --report ~/.ktc/gate-log.jsonl",
            "npm test", "rm -rf src", "rm -f *.log", "mv x.txt src/", "cp x.txt ~", "echo 'rules live in ~/.ktc/records'",
            "cat > note.md <<E\nPut rules in ~/.ktc/records\nE", "cd ~/.ktc/records && ls && cd ~/project && npm test",
            "cat > note.md <<'E'\nPut rules in `~/.ktc/records`\nE", "ls; ", "if true\nthen\nls\nfi", "find .. -name x", "mv x.txt ~",
            "python3 gate.py ~/.ktc/records x.txt", "python3 ktc.py gate ~/.ktc/records x.txt",
            "cd ~/.ktc && git status", "cd ~/.ktc && make clean", "sudo cat ~/.ktc/records/a.txt",
            "time wc ~/.ktc/gate-log.jsonl", "if true; then ls ~/.ktc/records; else cat ~/.ktc/records/a.txt; fi",
            "while ! test -f ~/.ktc/records/a.txt; do ls ~/.ktc/records; done",
            *[f"{p} ~/.ktc/gate-log.jsonl" for p in ("head", "grep x", "rg x", "stat", "diff x.txt", "du", "jq .", "sha256sum")],
            "git commit -m 'gate release'", "make release", "git log -- gate.py release", "grep release gate.py", "rm ../.ktc/recordings/x", "echo hi 2>&1",
        ]:
            with self.subTest(command=command):
                self.assertTrue(self.allowed("Bash", {"command": command}))
        self.assertEqual(self.rows(), [])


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

    def test_one_answer_is_released_once_and_only_by_name(self):
        command = ["release", "--log", str(self.log)]
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            self.stop("this should work")
            self.pre("Write", {"file_path": "/a", "content": "act now"})
            self.assertEqual(gate_hook.main(command), 2)
            self.assertEqual(gate_hook.main(command + ["--by", "Jo"]), 0)
            self.assertIn("Released by Jo", out.getvalue())
            gate_hook.main(command + ["--by", "Jo"])
            self.assertIn("Nothing is waiting", out.getvalue())
        self.assertEqual([r["result"] for r in self.rows()], ["BLOCKED", "BLOCKED", "RELEASED"])
        self.assertEqual(self.rows()[2]["source"], self.rows()[0]["source"])
        self.assertNotEqual(self.rows()[2]["source"], self.rows()[1]["source"])

    def test_the_transcript_gives_the_last_thing_claude_said(self):
        t = self.root / "t.jsonl"
        said = lambda role, content: json.dumps({"message": {"role": role, "content": content}})
        for lines, blocked in [
            ([said("assistant", "act now"), said("user", "calm")], True),
            ([said("assistant", "act now"), said("assistant", "calm")], False),
            ([said("assistant", "calm"), said("user", "act now")], False),
            ([said("assistant", "act now"), "{damaged", "[]", said("assistant", " "), said("assistant", [])], True),
            ([said("assistant", [{"type": "tool_use", "text": "act now"}, {"type": "text", "text": "calm"}])], False),
            ([], False),
        ]:
            with self.subTest(lines=lines):
                t.write_text("\n".join(lines), encoding="utf-8")
                out = self.run_hook("stop", {"transcript_path": str(t)})
                self.assertEqual(bool(out), blocked)
        self.assertIsNone(self.run_hook("stop", {"transcript_path": str(self.root / "none.jsonl")}))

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
        self.assertEqual(len(cmds), 4)
        self.assertEqual(sum("gate_hook.py" in c for c in cmds), 3)
        self.assertEqual(set(s["hooks"]), {"PreToolUse", "PostToolUse", "Stop", "SessionStart"})
        self.assertIn("commitments.py\" remind", s["hooks"]["SessionStart"][0]["hooks"][0]["command"])
        before = s["hooks"]["PreToolUse"][0]
        self.assertIn("Bash", before["matcher"].split("|"))
        for path in [".claude/settings.json", ".claude/settings.local.json", "kitchen-table-constitution/kit",
                     ".ktc/commitments.jsonl"]:
            self.assertIn(f'--protect "$HOME/{path}"', before["hooks"][0]["command"])


if __name__ == "__main__":
    unittest.main()
