#!/usr/bin/env python3
"""gate: check an AI's answer against a community's own records before it reaches a person.

A record is one value, written by the people it belongs to, in a plain text file:

    words: Reader wants to partner with me in a non-coercive way
    whose call: the author
    example: An invitation. Never a deadline or a push.
    check: never say: act now | limited time | last chance

The gate reads every record in a folder, reads the answer, and prints:

  KEPT         the answer keeps this record
  BROKEN       the answer breaks it (with the line and the words that broke it)
  NOT CHECKED  the record needs a person; no fixed check can decide it

The answer gets one of three results:

  PASS            every record was kept by a fixed check
  NEEDS A PERSON  nothing broke, but at least one record needs a person to read it
  BLOCKED         at least one record is BROKEN

Only a PASS goes straight through. An answer that is BLOCKED or NEEDS A PERSON is
held back until the person whose call it is releases it, and the release is logged.

Checks a record can carry (one per `check:` line, as many lines as you like):

    never say: phrase | phrase         none of these may appear
    must say: phrase                   this must appear
    must say one of: phrase | phrase   at least one must appear
    no longer than: 600 words
    needs a person                     say so honestly; the gate will not guess

A phrase matches whole words, ignoring letter case, spacing and line breaks.
End a phrase with * to match any ending: optimi* matches optimize and optimizing.

These are fixed checks. They catch wording. They do not judge meaning. A record
whose check is `needs a person` is reported, never passed silently.

No AI model is inside this program. It needs Python 3 and nothing else. It reads
the records and the answer, and writes only the log you name with --log. The log
holds results, never the text of an answer.

Exit status: 0 passed (or released by a person), 1 blocked, 2 could not run,
3 needs a person.
"""
import argparse
import datetime
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

RECORD_SUFFIXES = {".txt", ".md", ".record"}
KEYS = ("words", "whose call", "example", "check")


class GateError(Exception):
    pass


# ---------- records ----------------------------------------------------------
def parse_record(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise GateError(f"{path.name}: could not be read ({getattr(e, 'strerror', None) or 'not plain text'})")
    rec = {"file": path.name, "words": "", "whose call": "", "example": "", "checks": []}
    last = None
    for n, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(":")
        key = key.strip().lower()
        if sep and key in KEYS:
            value = value.strip()
            if key == "check":
                rec["checks"].append(parse_check(value, path.name, n))
                last = None
            else:
                rec[key] = (rec[key] + " " + value).strip() if rec[key] else value
                last = key
        elif last:
            rec[last] = (rec[last] + " " + line).strip()
        else:
            raise GateError(f"{path.name} line {n}: expected one of {', '.join(k + ':' for k in KEYS)}")
    if not rec["words"]:
        raise GateError(f"{path.name}: a record needs a `words:` line")
    if not rec["checks"]:
        raise GateError(f"{path.name}: a record needs at least one `check:` line (use `check: needs a person` if no fixed check fits)")
    return rec


def parse_check(value, name, n):
    low = value.lower().strip()
    if low == "needs a person":
        return {"kind": "person"}
    kind, sep, rest = value.partition(":")
    kind, rest = kind.strip().lower(), rest.strip()
    if sep and kind in ("never say", "must say one of"):
        phrases = [p.strip() for p in rest.split("|") if p.strip()]
        if phrases:
            return {"kind": kind, "phrases": phrases}
    elif sep and kind == "must say" and rest:
        return {"kind": "must say", "phrases": [rest]}
    elif sep and kind == "no longer than":
        m = re.fullmatch(r"(\d+)\s*words?", rest.lower())
        if m:
            return {"kind": "no longer than", "words": int(m.group(1))}
    raise GateError(f"{name} line {n}: this check is not one the gate knows: {value!r}")


def load_records(folder):
    folder = Path(folder)
    if not folder.is_dir():
        raise GateError(f"the records folder was not found: {folder}")
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in RECORD_SUFFIXES
                   and p.name.lower() != "readme.md")
    if not files:
        raise GateError(f"no records in {folder} (a record is a .txt, .md or .record file)")
    return [parse_record(p) for p in files]


# ---------- matching ---------------------------------------------------------
def squash(text):
    """Lower-case, single-spaced text plus the line each character came from."""
    out, lines, line, gap = [], [], 1, False
    for ch in text:
        if ch.isspace():
            if ch == "\n":
                line += 1
            gap = True
            continue
        if gap and out:
            out.append(" ")
            lines.append(line)
        gap = False
        out.append(ch.lower())
        lines.append(line)
    return "".join(out), lines


def phrase_regex(phrase):
    words = phrase.lower().split()
    parts = []
    for w in words:
        star = w.endswith("*")
        core = re.escape(w[:-1] if star else w)
        parts.append(core + (r"\w*" if star else ""))
    return re.compile(r"(?<!\w)" + r"\s".join(parts) + r"(?!\w)")


def find(phrase, hay, lines):
    m = phrase_regex(phrase).search(hay)
    return (lines[m.start()], hay[m.start():m.end()]) if m else None


# ---------- judging ----------------------------------------------------------
def judge(record, answer):
    hay, lines = squash(answer)
    reasons, needs_person = [], False
    for c in record["checks"]:
        if c["kind"] == "person":
            needs_person = True
        elif c["kind"] == "never say":
            for p in c["phrases"]:
                hit = find(p, hay, lines)
                if hit:
                    reasons.append(f'line {hit[0]} says "{hit[1]}"')
        elif c["kind"] == "must say":
            if not find(c["phrases"][0], hay, lines):
                reasons.append(f'it never says "{c["phrases"][0]}"')
        elif c["kind"] == "must say one of":
            if not any(find(p, hay, lines) for p in c["phrases"]):
                reasons.append("it says none of: " + ", ".join(f'"{p}"' for p in c["phrases"]))
        elif c["kind"] == "no longer than":
            n = len(answer.split())
            if n > c["words"]:
                reasons.append(f'{n} words; the limit is {c["words"]}')
    if reasons:
        status = "BROKEN"
    elif needs_person and len(record["checks"]) == 1:
        status = "NOT CHECKED"
    else:
        status = "KEPT"
    return {"file": record["file"], "words": record["words"], "whose call": record["whose call"],
            "status": status, "reasons": reasons, "also needs a person": needs_person and status != "NOT CHECKED"}


def gate(records, answer):
    results = [judge(r, answer) for r in records]
    broken = [r for r in results if r["status"] == "BROKEN"]
    if broken:
        return "BLOCKED", results
    if any(r["status"] == "NOT CHECKED" or r["also needs a person"] for r in results):
        return "NEEDS A PERSON", results
    return "PASS", results


# ---------- the log ----------------------------------------------------------
def write_log(path, verdict, results, source, released_by=None):
    row = {
        "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "result": "RELEASED" if released_by else verdict,
        "records": len(results),
        "broken": [r["file"] for r in results if r["status"] == "BROKEN"],
        "not_checked": [r["file"] for r in results if r["status"] == "NOT CHECKED"],
        "source": source,
    }
    if released_by:
        row["released_by"] = released_by
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def report(path):
    try:
        rows = [json.loads(l) for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError) as e:
        raise GateError(f"the log could not be read: {e}")
    if not rows:
        print("The log is empty.")
        return
    total = len(rows)
    count = {k: sum(1 for r in rows if r.get("result") == k) for k in ("PASS", "NEEDS A PERSON", "BLOCKED", "RELEASED")}
    print(f"{total} answer{'' if total == 1 else 's'} checked, {rows[0]['time'][:10]} to {rows[-1]['time'][:10]}")
    print(f"  passed the fixed checks: {count['PASS']}  ({count['PASS'] * 100 // total}%)")
    print(f"  waited for a person:     {count['NEEDS A PERSON']}")
    print(f"  held back:               {count['BLOCKED']}")
    print(f"  released by a person:    {count['RELEASED']}")
    broke = {}
    for r in rows:
        for name in r.get("broken", []):
            broke[name] = broke.get(name, 0) + 1
    if broke:
        print("Records broken most often:")
        for name, n in sorted(broke.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {n:>3}  {name}")
    unchecked = sorted({name for r in rows for name in r.get("not_checked", [])})
    if unchecked:
        print("Never checked by the gate (they need a person): " + ", ".join(unchecked))


# ---------- command line -----------------------------------------------------
def read_answer(args):
    if args.run:
        try:
            cmd = shlex.split(args.run)
            prompt = sys.stdin.read() if args.answer == "-" else None
            done = subprocess.run(cmd, input=prompt, stdin=None if prompt is not None else subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=args.timeout)
        except (OSError, ValueError) as e:
            raise GateError(f"the command could not be run: {e}")
        except subprocess.TimeoutExpired:
            raise GateError(f"the command gave no answer in {args.timeout} seconds")
        if done.returncode != 0:
            raise GateError(f"the command failed (exit {done.returncode}): {done.stderr.strip()[:200]}")
        return done.stdout, "command"
    if args.answer in (None, "-"):
        return sys.stdin.read(), "stdin"
    try:
        return Path(args.answer).read_text(encoding="utf-8"), Path(args.answer).name
    except (OSError, UnicodeDecodeError) as e:
        raise GateError(f"the answer could not be read: {getattr(e, 'strerror', None) or 'not plain text'}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gate", description="Check an AI's answer against a community's own records.")
    ap.add_argument("records", nargs="?", help="folder of records")
    ap.add_argument("answer", nargs="?", help="file holding the AI's answer; - or nothing reads standard input")
    ap.add_argument("--run", metavar="COMMAND", help="run this command, take what it prints as the answer, and print it only if it passes; add - to send standard input to the command as its prompt")
    ap.add_argument("--timeout", type=int, default=300, help="seconds to wait for --run (default 300)")
    ap.add_argument("--log", metavar="FILE", help="add one line per answer to this log (results only, never the answer's text)")
    ap.add_argument("--release-by", metavar="NAME", help="the person whose call it is releases an answer that was blocked or needs a person; logged")
    ap.add_argument("--report", metavar="LOG", help="read a log and count passes, blocks and releases")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args(argv)
    try:
        if args.report:
            report(args.report)
            return 0
        if not args.records:
            raise GateError("name the folder of records")
        records = load_records(args.records)
        answer, source = read_answer(args)
        if not answer.strip():
            raise GateError("the answer is empty")
        verdict, results = gate(records, answer)
        released = bool(args.release_by) and verdict != "PASS"
        if args.log:
            write_log(args.log, verdict, results, source, args.release_by if released else None)
    except GateError as e:
        print(f"gate: {e}", file=sys.stderr)
        return 2

    n = {s: sum(1 for r in results if r["status"] == s) for s in ("KEPT", "BROKEN", "NOT CHECKED")}
    if args.json:
        print(json.dumps({"result": "RELEASED" if released else verdict, "count": n, "records": results}, indent=2))
    else:
        head = "RELEASED by " + args.release_by if released else verdict
        print(f'{head}: {n["KEPT"]} kept, {n["BROKEN"]} broken, {n["NOT CHECKED"]} need a person')
        for r in results:
            call = f'  (whose call: {r["whose call"]})' if r["whose call"] and r["status"] != "KEPT" else ""
            print(f'  {r["status"]:<12}"{r["words"]}"{call}')
            for why in r["reasons"]:
                print(f"               {why}")
            if r["status"] == "NOT CHECKED":
                print("               no fixed check can decide this; a person has to read it")
            elif r["also needs a person"]:
                print("               the fixed checks held; this record also needs a person to read it")
        if args.run:
            if verdict == "PASS" or released:
                print("\n" + answer.rstrip())
            elif verdict == "NEEDS A PERSON":
                print("\nThe answer is waiting for a person. Read it, then run again with --release-by NAME to let it through.")
            else:
                print("\nThe answer was held back.")
    if verdict == "PASS" or released:
        return 0
    return 3 if verdict == "NEEDS A PERSON" else 1


if __name__ == "__main__":
    sys.exit(main())
