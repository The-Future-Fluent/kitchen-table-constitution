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

The pre hook also keeps Claude away from the gate's own files. A write, an edit, a
connector call or a shell command that would change the records, the log or a path
named with --protect does not run, and neither does a shell command that releases
an answer in a person's name. See guard.py for what this can and cannot see.

No AI model is inside this program. It needs Python 3 and nothing else. If the
records cannot be read, the log cannot be written or the message from Claude Code is
damaged, the pre hook blocks the action rather than let it through unchecked.

Usage, in a Claude Code settings file (see README.md in this folder):

    python3 gate_hook.py pre  --records DIR --log FILE [--person NAME] [--protect PATH] [--check-bash]
    python3 gate_hook.py post --records DIR --log FILE [--person NAME]
    python3 gate_hook.py stop --records DIR --log FILE
    python3 gate_hook.py release --log FILE --by NAME
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gate"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate as G  # noqa: E402
import guard  # noqa: E402

DEFAULT_LOG = "~/.ktc/gate-log.jsonl"
DEFAULT_PERSON = "the person at the keyboard"
GATE_FILES = "(the gate's own files)"
ID_KEYS = {"id", "ids", "uuid", "url", "path", "file_path", "notebook_path", "cwd", "status",
           "model", "timeout"}


# The part of each tool call the gate has to be able to read, and what it must be.
SHAPES = {"Write": ("content", str), "Edit": ("new_string", str), "MultiEdit": ("edits", list),
          "NotebookEdit": ("new_source", str), "Bash": ("command", str), "TodoWrite": ("todos", list)}


class Damaged(Exception):
    pass


def read_event(stdin):
    """The message from Claude Code. Anything the hook cannot read is damage, never an empty message."""
    try:
        event = json.loads(stdin.read())
    except (ValueError, RecursionError, OSError):
        raise Damaged("the message from Claude Code was not readable JSON")
    if not isinstance(event, dict):
        raise Damaged("the message from Claude Code was not in the expected form")
    return event


def check_shape(event):
    """Refuse a tool call whose words the hook would not find where it looks for them."""
    tool, tin = event.get("tool_name"), event.get("tool_input")
    if not isinstance(tool, str) or not tool:
        raise Damaged("the message does not name a tool")
    if tool not in SHAPES and tool != "TaskUpdate" and not tool.startswith("mcp__"):
        return
    if tin is None and tool.startswith("mcp__"):
        return  # a connector call with no input has no words
    if not isinstance(tin, dict):
        raise Damaged(f"the {tool} call has no readable input")
    if tool in SHAPES:
        key, kind = SHAPES[tool]
        if not isinstance(tin.get(key), kind):
            if tool == "NotebookEdit" and tin.get("edit_mode") == "delete":
                return
            raise Damaged(f"the {tool} call has no readable `{key}`")
        if kind is list:
            word = "new_string" if tool == "MultiEdit" else "content"
            if not all(isinstance(x, dict) and isinstance(x.get(word), str) for x in tin[key]):
                raise Damaged(f"the {tool} call has an item with no readable `{word}`")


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
        "not_checked": G.waiting(results),
        "source": source,
    }
    row.update({k: v for k, v in extra.items() if v is not None})
    log.parent.mkdir(parents=True, exist_ok=True)
    G.append_row(log, row)
    return row


# Each held action waits in a file of its own. Claude Code can hold several at the same
# moment, each in its own process, and one shared file would lose all but the last.
def pending_dir(log):
    return log.with_name(log.name + ".pending")


def pending_file(log, tid):
    return pending_dir(log) / (hashlib.sha256(str(tid).encode("utf-8", "replace")).hexdigest() + ".json")


def hold(log, tid, held):
    path = pending_file(log, tid)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps(held), encoding="utf-8")
    os.replace(part, path)


def take_held(log, tid):
    """Return what was held and stop holding it. Two hooks asking at once cannot both get it."""
    path = pending_file(log, tid)
    mine = path.with_name(f"{path.name}.{os.getpid()}.taken")
    try:
        os.replace(path, mine)
    except FileNotFoundError:
        return None
    held = json.loads(mine.read_text(encoding="utf-8"))
    mine.unlink()
    return held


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


def deny(reason):
    say({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                "permissionDecisionReason": reason}})


# ---------- the hooks --------------------------------------------------------
def on_pre(event, args, log, person):
    check_shape(event)
    tool, tin = event["tool_name"], event.get("tool_input")
    tid = event.get("tool_use_id")
    protected = [p for p in (args.records, log, pending_dir(log), *args.protect) if p]
    why = guard.reason(tool, tin, event.get("cwd"), protected)
    if why:
        log_row(log, "BLOCKED", [{"file": GATE_FILES, "status": "BROKEN"}], f"claude-code:{tool}",
                event="PreToolUse", tool_use_id=tid, session=event.get("session_id"))
        deny(f"Kitchen Table gate: BLOCKED\n- {why}\nThe action did not run. The rules and the log belong to the "
             "people at the table. To suggest a change, write it in your answer and let them make it. "
             "To look at these files, use the Read tool.")
        return 0
    text = None if tool == "Bash" and not args.check_bash else words_of(tool, tin)
    if text is None:
        return 0
    records = load_records(args)
    verdict, results = G.gate(records, text)
    source = f"claude-code:{tool}"
    log_row(log, verdict, results, source, event="PreToolUse", tool_use_id=tid, session=event.get("session_id"))
    if verdict == "PASS":
        return 0  # no decision: Claude Code's own permission rules apply
    reason = explain(verdict, results)
    if verdict == "BLOCKED":
        reason += "\nThe action did not run. Rewrite it so it keeps these records, or ask the person whose call it is."
        deny(reason)
    else:
        reason += f"\nSaying yes releases it, and the gate's log records the release by {person}."
        if tid:
            hold(log, tid, {"time": now(), "source": source, "results": [
                {k: r[k] for k in ("file", "status", "also needs a person")} for r in results]})
        say({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                    "permissionDecisionReason": reason}})
    return 0


def on_post(event, log, person):
    tid = event.get("tool_use_id")
    held = take_held(log, tid) if tid else None
    if not held:
        return 0
    log_row(log, "RELEASED", held["results"], held["source"], event="PostToolUse",
            tool_use_id=tid, session=event.get("session_id"), released_by=person)
    return 0


def on_stop(event, args, log):
    if "last_assistant_message" not in event and not event.get("transcript_path"):
        raise Damaged("the message does not hold the final answer or say where it is")
    text = last_answer(event)
    if text is None:
        return 0
    records = load_records(args)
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
            G.append_row(log, out)
            print(f"Released by {by}: the final answer held at {row['time']}.")
            return 0
    print("Nothing is waiting: the last final answer in the log was not held.")
    return 0


def load_records(args):
    if not args.records:
        raise G.GateError("name the folder of records with --records or KTC_RECORDS")
    return G.load_records(Path(args.records).expanduser())


def main(argv=None, stdin=None):
    ap = argparse.ArgumentParser(prog="gate_hook", description="Run the gate as Claude Code hooks.")
    ap.add_argument("hook", choices=["pre", "post", "stop", "release"])
    ap.add_argument("--records", default=os.environ.get("KTC_RECORDS"), help="folder of records (or set KTC_RECORDS)")
    ap.add_argument("--log", default=os.environ.get("KTC_GATE_LOG", DEFAULT_LOG), help=f"the gate's log (default {DEFAULT_LOG})")
    ap.add_argument("--person", default=os.environ.get("KTC_PERSON", DEFAULT_PERSON), help="the name logged when someone says yes at the prompt")
    ap.add_argument("--protect", action="append", default=[], metavar="PATH",
                    help="pre: another file or folder Claude may not change; repeat for several")
    ap.add_argument("--check-bash", action="store_true",
                    help="pre: also check the words in shell commands, not only the files they change")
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

    # Whatever goes wrong, a pre hook must not let the action through unchecked. An error that
    # stopped this program would do that, because Claude Code carries on when a hook fails.
    try:
        event = read_event(stdin)
        if args.hook == "pre":
            return on_pre(event, args, log, args.person)
        if args.hook == "post":
            return on_post(event, log, args.person)
        return on_stop(event, args, log)
    except (G.GateError, Damaged) as e:
        why = str(e)
    except OSError as e:
        why = f"a file could not be used ({e.strerror or type(e).__name__})"
    except Exception as e:
        why = f"something unexpected went wrong ({type(e).__name__})"
    msg = f"Kitchen Table gate could not run: {why}"
    if args.hook == "pre":
        deny(msg + "\nNothing was checked, so the action did not run.")
    elif args.hook == "post":
        say({"systemMessage": msg + "\nIf you just said yes to a held action, that release may not be in the log."})
    else:
        say({"systemMessage": msg + "\nThe final answer was not checked."})
    return 0


if __name__ == "__main__":
    sys.exit(main())
