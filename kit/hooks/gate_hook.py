#!/usr/bin/env python3
"""gate_hook: run the gate inside Claude Code, as hooks.

Claude Code runs this program at two moments and sends it what is about to happen
as JSON on standard input:

  pre    (PreToolUse)  before Claude writes or edits a file, sends something through
                       a connector, or marks a task done. The gate reads the words
                       Claude is about to write or send.
  post   (PostToolUse) after a held action ran. If the person let it through at the
                       prompt, the release goes in the log.
  stop   (Stop)        when Claude is about to end its turn. The gate reads the
                       final answer.

What each result does:

  PASS            nothing happens; Claude Code's own permission rules apply as usual
  NEEDS A PERSON  pre: Claude Code asks the person before the action runs. Saying yes
                  is the release, and the log records it.
                  stop: the person is told which records need them to read the answer.
                  They can log a release with `gate_hook.py release --by NAME`.
  BLOCKED         pre: the action does not run, and Claude is told which records broke.
                  stop: Claude is sent back once to rewrite the answer. If the rewrite
                  still breaks a record, the person is told, and the log says BLOCKED.

The Stop hook cannot take back words already on the screen. Claude Code shows the
answer as it is written, so for a final answer the gate can send Claude back to fix
it and tell the person, but it cannot hide it.

Every result is written to the gate's log (results only, never the words checked),
in the same format as `gate.py --log`, so `gate.py --report LOG` counts it.

No AI model is inside this program. It needs Python 3 and nothing else. If the
records cannot be read, the pre hook blocks the action rather than let it through
unchecked.

Usage, in a Claude Code settings file (see README.md in this folder):

    python3 gate_hook.py pre  --records DIR --log FILE [--person NAME]
    python3 gate_hook.py post --records DIR --log FILE [--person NAME]
    python3 gate_hook.py stop --records DIR --log FILE
    python3 gate_hook.py release --log FILE --by NAME
"""
import argparse
import datetime
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gate"))
import gate as G  # noqa: E402

DEFAULT_LOG = "~/.ktc/gate-log.jsonl"
DEFAULT_PERSON = "the person at the keyboard"
ID_KEYS = {"id", "ids", "uuid", "url", "path", "file_path", "notebook_path", "cwd", "status",
           "model", "timeout"}


# ---------- what Claude is about to say --------------------------------------
def strings_in(value, key=""):
    """Every piece of text inside a connector call, leaving out ids, paths and links."""
    k = key.lower()
    if k in ID_KEYS or k.endswith("_id") or k.endswith("_ids") or k.endswith("_uuid") or k.endswith("_url"):
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for kk, v in value.items() for s in strings_in(v, kk)]
    if isinstance(value, list):
        return [s for v in value for s in strings_in(v, key)]
    return []


def words_of(tool, tin):
    """The words a tool call would write or send. None means there is nothing to check."""
    if not isinstance(tin, dict):
        return None
    if tool == "Write":
        parts = [tin.get("content", "")]
    elif tool == "Edit":
        parts = [tin.get("new_string", "")]
    elif tool == "MultiEdit":
        parts = [e.get("new_string", "") for e in tin.get("edits", []) if isinstance(e, dict)]
    elif tool == "NotebookEdit":
        parts = [tin.get("new_source", "")]
    elif tool == "Bash":
        parts = [tin.get("command", "")]
    elif tool == "TodoWrite":
        # a "done" claim: only the items being marked completed
        parts = [t.get("content", "") for t in tin.get("todos", [])
                 if isinstance(t, dict) and t.get("status") == "completed"]
    elif tool == "TaskUpdate":
        if tin.get("status") != "completed":
            return None
        parts = strings_in({k: v for k, v in tin.items() if k != "status"})
    elif tool.startswith("mcp__"):
        parts = strings_in(tin)
    else:
        return None
    text = "\n".join(p for p in parts if isinstance(p, str))
    return text if text.strip() else None


def last_answer(event):
    """The final answer: Claude Code sends it as last_assistant_message. Older
    versions do not, so fall back to the last assistant text in the transcript."""
    msg = event.get("last_assistant_message")
    if isinstance(msg, str) and msg.strip():
        return msg
    path = event.get("transcript_path")
    if not path:
        return None
    try:
        lines = Path(path).expanduser().read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        m = row.get("message") if isinstance(row, dict) else None
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        content = m.get("content")
        if isinstance(content, str) and content.strip():
            return content
        if isinstance(content, list):
            text = "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
            if text.strip():
                return text
    return None


# ---------- the log ----------------------------------------------------------
def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def log_row(log, result, results, source, **extra):
    row = {
        "time": now(),
        "result": result,
        "records": len(results),
        "broken": [r["file"] for r in results if r["status"] == "BROKEN"],
        "not_checked": [r["file"] for r in results if r["status"] == "NOT CHECKED"],
        "source": source,
    }
    row.update({k: v for k, v in extra.items() if v is not None})
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return row


def pending_path(log):
    return log.with_name(log.name + ".pending.json")


def load_pending(log):
    try:
        return json.loads(pending_path(log).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_pending(log, pending):
    pending_path(log).write_text(json.dumps(pending, indent=1), encoding="utf-8")


# ---------- what the person and Claude are told ------------------------------
def explain(verdict, results):
    out = [f"Kitchen Table gate: {verdict}"]
    for r in results:
        if r["status"] == "KEPT" and not r["also needs a person"]:
            continue
        call = f' (whose call: {r["whose call"]})' if r["whose call"] else ""
        out.append(f'- {r["status"]}: "{r["words"]}"{call}')
        out += [f"    {why}" for why in r["reasons"]]
        if r["status"] == "NOT CHECKED" or r["also needs a person"]:
            out.append("    no fixed check can decide this; a person has to read it")
    return "\n".join(out)


def say(obj):
    print(json.dumps(obj))


# ---------- the hooks --------------------------------------------------------
def on_pre(event, records, log, person):
    tool = event.get("tool_name", "")
    text = words_of(tool, event.get("tool_input"))
    if text is None:
        return 0
    verdict, results = G.gate(records, text)
    source = f"claude-code:{tool}"
    tid = event.get("tool_use_id")
    log_row(log, verdict, results, source, event="PreToolUse", tool_use_id=tid, session=event.get("session_id"))
    if verdict == "PASS":
        return 0  # no decision: Claude Code's own permission rules apply
    reason = explain(verdict, results)
    if verdict == "BLOCKED":
        reason += "\nThe action did not run. Rewrite it so it keeps these records, or ask the person whose call it is."
        decision = "deny"
    else:
        reason += f"\nSaying yes releases it, and the gate's log records the release by {person}."
        decision = "ask"
        if tid:
            pending = load_pending(log)
            pending[tid] = {"time": now(), "source": source, "results": [
                {"file": r["file"], "status": r["status"]} for r in results]}
            save_pending(log, pending)
    say({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                "permissionDecision": decision,
                                "permissionDecisionReason": reason}})
    return 0


def on_post(event, log, person):
    tid = event.get("tool_use_id")
    pending = load_pending(log)
    held = pending.pop(tid, None) if tid else None
    if not held:
        return 0
    save_pending(log, pending)
    log_row(log, "RELEASED", held["results"], held["source"], event="PostToolUse",
            tool_use_id=tid, session=event.get("session_id"), released_by=person)
    return 0


def on_stop(event, records, log):
    text = last_answer(event)
    if text is None:
        return 0
    verdict, results = G.gate(records, text)
    again = bool(event.get("stop_hook_active"))
    log_row(log, verdict, results, "claude-code:final-answer", event="Stop",
            session=event.get("session_id"), rewrite=True if again else None)
    if verdict == "PASS":
        return 0
    reason = explain(verdict, results)
    if verdict == "BLOCKED" and not again:
        say({"decision": "block",
             "reason": reason + "\nYour answer breaks the records above. Write it again so it keeps them, "
                                "and say plainly what you changed."})
        return 0
    if verdict == "BLOCKED":
        note = reason + "\nThe answer still breaks a record after one rewrite. Read it before you use it."
    else:
        note = reason + f"\nRead the answer, then log the release with: gate_hook.py release --log {log} --by NAME"
    say({"systemMessage": note})
    return 0


def on_release(log, by):
    try:
        rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError) as e:
        raise G.GateError(f"the log could not be read: {e}")
    for row in reversed(rows):
        if row.get("event") != "Stop":
            continue
        if row.get("result") == "RELEASED":
            break
        if row.get("result") in ("NEEDS A PERSON", "BLOCKED"):
            log.parent.mkdir(parents=True, exist_ok=True)
            out = dict(row, time=now(), result="RELEASED", released_by=by, held_at=row["time"])
            out.pop("rewrite", None)
            with open(log, "a", encoding="utf-8") as f:
                f.write(json.dumps(out) + "\n")
            print(f"Released by {by}: the final answer held at {row['time']}.")
            return 0
    print("Nothing is waiting: the last final answer in the log was not held.")
    return 0


def main(argv=None, stdin=None):
    ap = argparse.ArgumentParser(prog="gate_hook", description="Run the gate as Claude Code hooks.")
    ap.add_argument("hook", choices=["pre", "post", "stop", "release"])
    ap.add_argument("--records", default=os.environ.get("KTC_RECORDS"), help="folder of records (or set KTC_RECORDS)")
    ap.add_argument("--log", default=os.environ.get("KTC_GATE_LOG", DEFAULT_LOG), help=f"the gate's log (default {DEFAULT_LOG})")
    ap.add_argument("--person", default=os.environ.get("KTC_PERSON", DEFAULT_PERSON), help="the name logged when someone says yes at the prompt")
    ap.add_argument("--by", help="release: the person who read the held answer")
    args = ap.parse_args(argv)
    log = Path(args.log).expanduser()
    stdin = stdin if stdin is not None else sys.stdin

    if args.hook == "release":
        if not args.by:
            print("gate_hook: name who read it with --by NAME", file=sys.stderr)
            return 2
        try:
            return on_release(log, args.by)
        except G.GateError as e:
            print(f"gate_hook: {e}", file=sys.stderr)
            return 2

    try:
        event = json.loads(stdin.read() or "{}")
    except ValueError:
        event = {}
    if args.hook == "post":
        return on_post(event, log, args.person)

    try:
        if not args.records:
            raise G.GateError("name the folder of records with --records or KTC_RECORDS")
        records = G.load_records(Path(args.records).expanduser())
    except G.GateError as e:
        msg = f"Kitchen Table gate could not run: {e}"
        if args.hook == "pre":
            if words_of(event.get("tool_name", ""), event.get("tool_input")) is None:
                return 0  # nothing to check, so nothing to hold
            say({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": msg + "\nNothing was checked, so the action did not run."}})
        else:
            say({"systemMessage": msg})
        return 0
    if args.hook == "pre":
        return on_pre(event, records, log, args.person)
    return on_stop(event, records, log)


if __name__ == "__main__":
    sys.exit(main())
