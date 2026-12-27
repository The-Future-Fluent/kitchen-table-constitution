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

A phrase matches whole words, ignoring letter case, spacing, line breaks, curly or
straight quotes, a hyphen or a space between words, bold and other text styling,
and invisible characters. End a phrase with * to match any ending: optimi* matches
optimize and optimizing.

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
import difflib
import functools
import html
import json
import re
import shlex
import subprocess
import sys
import unicodedata
from pathlib import Path

RECORD_SUFFIXES = {".txt", ".md", ".record"}
KEYS = ("words", "whose call", "example", "check")
KINDS = r"(?:never say|must say one of|must say|no longer than)"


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
        line = "".join(ch for ch in raw if unicodedata.category(ch) != "Cf").strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.replace("\uff1a", ":").partition(":")
        key = " ".join(key.lower().split())
        if sep and key in KEYS:
            value = value.strip()
            if key == "check":
                rec["checks"].append(parse_check(value, path.name, n))
                last = None
            else:
                rec[key] = (rec[key] + " " + value).strip() if rec[key] else value
                last = key
        elif looks_like_a_key(line):
            raise GateError(f"{path.name} line {n}: this looks like a misspelled or missing key, so the record was not "
                            f"used: {line[:60]!r}. The keys are {', '.join(k + ':' for k in KEYS)}. "
                            "If it is meant as ordinary text, put it on the same line as the key above it")
        elif last:
            rec[last] = (rec[last] + " " + line).strip()
        else:
            raise GateError(f"{path.name} line {n}: expected one of {', '.join(k + ':' for k in KEYS)}")
    if not rec["words"]:
        raise GateError(f"{path.name}: a record needs a `words:` line")
    if not rec["checks"]:
        raise GateError(f"{path.name}: a record needs at least one `check:` line (use `check: needs a person` if no fixed check fits)")
    return rec


def looks_like_a_key(line):
    """True for a line that was probably meant to be a key, such as `chek: never say: hurry`.

    A line with no key continues the line above it. Without this, a misspelled check
    would quietly become part of the example, and the gate would never run it."""
    low = " ".join(unicodedata.normalize("NFKC", line).lower().split())
    close = lambda word, key: difflib.SequenceMatcher(None, word, key).ratio() >= 0.7
    if re.fullmatch(r"\W*(?:\w{0,12}\s*:)?\W*needs a person\W*", low) or re.match(rf"\W*\w{{0,12}}\W*{KINDS}\s*:", low):
        return True
    first = re.match(rf"\W*(\w+)\W+(?:{KINDS}|needs a person)\b", low)
    if first and close(first.group(1), "check"):
        return True
    key, sep, _ = low.partition(":")
    key = re.sub(r"^\W+|\W+$", "", key)
    return bool(sep and key) and (key in ("whose", "call") or any(close(key, k) for k in KEYS))


def parse_check(value, name, n):
    low = " ".join(value.lower().split())
    if low == "needs a person":
        return {"kind": "person"}
    kind, sep, rest = value.partition(":")
    kind, rest = " ".join(kind.lower().split()), rest.strip()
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
# Text is a list of (character, line) pairs until the last step, so a match can
# always name the line it came from.
#
# The same words can be typed many ways: "don\u2019t" or "don't", "act **now**" or
# "act now", "act-now" or "act now". Each answer is read three ways, and a phrase
# counts as said if any reading has it: as typed; with typing differences evened
# out; and with common HTML formatting taken off as well.
SAME = {**dict.fromkeys("\u2018\u2019\u201b\u2032\u02bc\u00b4\uff07", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d", "-")}
INLINE = r"b|i|u|s|em|strong|span|mark|a|small|big|code|font|sub|sup|del|ins"
BREAKS = r"br|p|div|li|td|th|tr|h[1-6]"


def with_lines(text):
    out, line = [], 1
    for ch in unicodedata.normalize("NFC", text):
        if not "\ufe00" <= ch <= "\ufe0f":  # these only pick between two looks of one symbol
            out.append((ch, line))
        if ch == "\n":
            line += 1
    return out


def swap(chars, pattern, new):
    """re.sub for (character, line) pairs. `new` gets the match and returns text."""
    s, out, at = "".join(ch for ch, _ in chars), [], 0
    for m in re.finditer(pattern, s, re.I):
        out += chars[at:m.start()]
        out += [(ch, chars[m.start()][1]) for ch in new(m)]
        at = m.end()
    return out + chars[at:]


def even_out(chars):
    """Remove the differences a reader would not count as different words."""
    out = []
    for ch, line in chars:
        if unicodedata.category(ch) == "Cf":
            continue  # invisible: zero-width spaces, soft hyphens
        out += [(c, line) for c in SAME.get(ch) or unicodedata.normalize("NFKC", ch)]
    out = swap(out, r"(?<=\w)`(?=\w)", lambda m: "'")
    return swap(swap(out, r"[*_~`]+", styling), r"(?<=\w)-+(?=\w)", lambda m: " ")


def styling(m):
    """Drop * _ ~ ` where they style a word. Keep a bullet, snake_case and 2*3."""
    s = m.string
    left, right = s[m.start() - 1:m.start()], s[m.end():m.end() + 1]
    if not (left.strip() or right.strip()):
        return m.group()
    if left.isalnum() and right.isalnum() and (set(m.group()) == {"_"} or left.isdigit() or right.isdigit()):
        return m.group()
    return ""


def without_html(chars):
    chars = swap(chars, rf"</?(?:{INLINE})(?:\s[^<>]*)?/?>", lambda m: "")
    chars = swap(chars, rf"</?(?:{BREAKS})(?:\s[^<>]*)?/?>", lambda m: " ")
    return swap(chars, r"&(?:#\d{1,7}|#x[0-9a-f]{1,6}|[a-z]\w{1,30});", lambda m: html.unescape(m.group()))


def squash(chars):
    """Lower-case, single-spaced text plus the line each character came from."""
    out, lines, gap = [], [], False
    for ch, line in chars:
        if ch.isspace():
            gap = True
            continue
        if gap and out:
            out.append(" ")
            lines.append(line)
        gap = False
        for c in ch.casefold():
            out.append(c)
            lines.append(line)
    return "".join(out), lines


READINGS = (lambda c: c, even_out, lambda c: even_out(without_html(c)))


def readings(text):
    chars = with_lines(text)
    return [squash(read(chars)) for read in READINGS]


@functools.lru_cache(maxsize=4096)
def phrase_regex(phrase, reading=0):
    """The pattern for a phrase in one reading, or None if that reading leaves no words in it."""
    parts = []
    for w in phrase.split():
        star = len(w) > 1 and w.endswith("*")
        words = squash(READINGS[reading](with_lines(w[:-1] if star else w)))[0].split()
        parts += [re.escape(x) for x in words]
        if star and words:
            parts[-1] += r"\w*"
    bare = squash(READINGS[reading](with_lines(phrase.rstrip("*") or phrase)))[0]
    if not parts or (reading and not re.search(r"\w", bare)):
        return None  # a phrase that is only a symbol, such as a long dash, is matched as typed
    # Whole words only. A phrase that starts or ends with a symbol has no word edge there.
    start = r"(?<!\w)" if re.match(r"\w", bare) else ""
    end = r"(?!\w)" if re.search(r"\w$", bare) else ""
    return re.compile(start + " ".join(parts) + end)


def find(phrase, texts):
    for i, (hay, lines) in enumerate(texts):
        pattern = phrase_regex(phrase, i)
        m = pattern.search(hay) if pattern else None
        if m:
            return lines[m.start()], hay[m.start():m.end()]
    return None


# ---------- judging ----------------------------------------------------------
def judge(record, answer):
    texts = readings(answer)
    reasons, needs_person = [], False
    for c in record["checks"]:
        if c["kind"] == "person":
            needs_person = True
        elif c["kind"] == "never say":
            for p in c["phrases"]:
                hit = find(p, texts)
                if hit:
                    reasons.append(f'line {hit[0]} says "{hit[1]}"')
        elif c["kind"] == "must say":
            if not find(c["phrases"][0], texts):
                reasons.append(f'it never says "{c["phrases"][0]}"')
        elif c["kind"] == "must say one of":
            if not any(find(p, texts) for p in c["phrases"]):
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
        "not_checked": waiting(results),
        "source": source,
    }
    if released_by:
        row["released_by"] = released_by
    append_row(path, row)


def waiting(results):
    """The records that need a person, including those whose fixed checks held."""
    return [r["file"] for r in results if r["status"] == "NOT CHECKED" or r.get("also needs a person")]


def append_row(path, row):
    """Add one line in a single write, so rows written at the same moment do not mix."""
    with open(path, "ab", buffering=0) as f:
        f.write((json.dumps(row) + "\n").encode("utf-8"))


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
