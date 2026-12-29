#!/usr/bin/env python3
"""commitments: promises with an owner, a date and proof, ruled on by a person.

The gate checks one answer at a time. A promise lasts longer than that: "I will
open every source before I plan", "the draft is with you by Friday". This keeps
each promise in a ledger until a person rules on it, however many sessions or
weeks that takes.

    python3 commitments.py promise "WORDS" --by WHO --to WHOSE-CALL --due 2027-01-15 --proof "WHAT WILL SHOW IT"
    python3 commitments.py proof c3 --note "what was done" [--file PATH]
    python3 commitments.py due                      what is open, waiting or overdue
    python3 commitments.py kept c3 --by NAME        a person rules, with their phrase; also: broken, dropped
    python3 commitments.py report                   kept, broken and never ruled, week by week
    python3 commitments.py verify                   was the ledger or any proof file changed?
    python3 commitments.py remind                   a Claude Code SessionStart hook: what is owed

Three things make it more than a list:

1. Anyone can promise and anyone can offer proof. Only a person at a terminal can
   rule kept, broken or dropped, and never the one who made the promise. Each
   ruling is signed with a phrase only that person knows. A ruling written into
   the ledger any other way is found and struck out the next time they type it.
2. Silence is not kept. A promise past its date with no ruling is OVERDUE, and the
   report counts it that way. The date does this, so nobody has to remember.
3. Rows are only ever added. Each row carries its own fingerprint and that of the
   row before it, so a row changed, added or removed by hand is found the next
   time the ledger is read.

No AI model is inside this program. It needs Python 3 and nothing else.
The ledger holds the words of each promise, so keep it as private as they are.

Exit status: 0 fine, 1 something is overdue, broken by hand or changed, 2 could
not run, 3 something waits for a person.
"""
import argparse
import datetime
import getpass
import hashlib
import hmac
import json
import os
import sys
import time
import unicodedata
from pathlib import Path

DEFAULT_LEDGER = "~/.ktc/commitments.jsonl"
RULINGS = {"kept": "KEPT", "broken": "BROKEN", "dropped": "DROPPED"}
EVENTS = ("PROMISED", "PROOF", *RULINGS.values(), "KEY", "VOID")
ROUNDS = 200_000  # how hard a ruling phrase is to guess from the ledger


class LedgerError(Exception):
    pass


# ---------- the ledger -------------------------------------------------------
def fingerprint(line):
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def signed(row):
    """The row as one line of text, ending with a fingerprint of everything before it."""
    body = json.dumps(row, ensure_ascii=False)
    return json.dumps({**row, "mark": fingerprint(body)}, ensure_ascii=False)


def load(ledger):
    """The ledger's lines and rows. Refuses a ledger whose rows no longer follow one another."""
    try:
        text = ledger.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], []
    except (OSError, UnicodeDecodeError) as e:
        raise LedgerError(f"the ledger could not be read ({getattr(e, 'strerror', None) or 'not plain text'})")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    rows = []
    for i, line in enumerate(lines):
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        follows = isinstance(row, dict) and row.get("n") == i + 1 and row.get("prev") == (
            fingerprint(lines[i - 1]) if i else "") and signed({k: v for k, v in row.items() if k != "mark"}) == line
        if not follows or row.get("event") not in EVENTS or not isinstance(row.get("id"), str):
            raise LedgerError(
                f"line {i + 1} of the ledger is not as it was written. A row was changed, added or removed "
                "by hand, so nothing can be relied on from there. Put back a copy from before the change, or "
                "keep this file as it is and start a new ledger.")
        rows.append(row)
    return lines, rows


class locked:
    """One writer at a time, so two rows never claim the same place."""

    def __init__(self, ledger):
        self.path = ledger.with_name(ledger.name + ".lock")

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(500):
            try:
                os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                return self
            except FileExistsError:
                try:
                    if time.time() - self.path.stat().st_mtime > 30:  # left behind by a program that died
                        self.path.unlink()
                except OSError:
                    pass
                time.sleep(0.02)
        raise LedgerError("the ledger is in use by another program; try again")

    def __exit__(self, *exc):
        try:
            self.path.unlink()
        except OSError:
            pass


def add(ledger, make, now, key=None):
    """Add one row. `make` gets the rows so far and returns the new one, or refuses.
    With a person's key, the row is signed."""
    with locked(ledger):
        lines, rows = load(ledger)
        row = {"n": len(rows) + 1, "time": now().isoformat(timespec="seconds"), **make(rows),
               "prev": fingerprint(lines[-1]) if lines else ""}
        if key:
            row["sig"] = signature(key, row)
        with open(ledger, "ab", buffering=0) as f:
            f.write((signed(row) + "\n").encode("utf-8"))
    return row


def seal(lines):
    return f"{len(lines)}:{fingerprint(lines[-1])[:12]}" if lines else "0:"


# ---------- what the rows add up to ------------------------------------------
def commitments(rows):
    out, gone = {}, struck(rows)
    for row in rows:
        if row["event"] in ("KEY", "VOID") or row["n"] in gone:
            continue
        if row["event"] in RULINGS.values() and not (key_row(rows, row.get("by", "")) and isinstance(row.get("sig"), str)):
            raise LedgerError(f"line {row['n']} of the ledger is a ruling by {row.get('by')!r} that was not made with "
                              "this program. A ruling is a person's call")
        if row["event"] == "PROMISED":
            out[row["id"]] = {**row, "proofs": [], "ruling": None}
            continue
        c = out.get(row["id"])
        if c is None:
            raise LedgerError(f"line {row['n']} of the ledger is about {row['id']}, which was never promised")
        if row["event"] == "PROOF":
            c["proofs"].append(row)
        elif c["ruling"] is None:
            c["ruling"] = row
    return out


def status(c, today):
    r = c["ruling"]
    if r:
        late = r["event"] == "KEPT" and r["time"][:10] > c["due"]
        return "KEPT LATE" if late else r["event"]
    if today.isoformat() > c["due"]:
        return "OVERDUE"
    return "PROOF OFFERED" if c["proofs"] else "OPEN"


def same(a, b):
    fold = lambda s: " ".join(unicodedata.normalize("NFKC", str(s)).casefold().split())
    return fold(a) == fold(b)


def find(cs, cid):
    c = next((c for k, c in cs.items() if same(k, cid)), None)
    if c is None:
        raise LedgerError(f"there is no commitment {cid}. `due` lists the open ones")
    return c


def one_line(c, today):
    st = status(c, today)
    when = f"OVERDUE since {c['due']}" if st == "OVERDUE" else f"due {c['due']}"
    proof = f"{len(c['proofs'])} proof offered, waiting for {c['to']}" if c["proofs"] else "no proof offered"
    return (f"{c['id']}  {when}. {c['by']} promised {c['to']}: \"{c['words']}\"\n"
            f"      proof wanted: {c['proof']} ({proof})")


def unruled(cs):
    return [c for c in cs.values() if not c["ruling"]]


# ---------- the commands -----------------------------------------------------
def due_date(text, today):
    try:
        if text.startswith("+"):
            day = today + datetime.timedelta(days=int(text[1:]))
        else:
            day = datetime.date.fromisoformat(text)
    except (ValueError, OverflowError):
        raise LedgerError(f"--due must be a date like 2027-01-15, or +7 for seven days from today; got {text!r}")
    if day < today:
        raise LedgerError(f"--due {day} is already past. A promise needs a date that can still be met")
    return day.isoformat()


def promise(args, ledger, now):
    fields = {"words": args.words, "by": args.by, "to": args.to, "proof": args.proof}
    for key, value in fields.items():
        fields[key] = " ".join(value.split())
        if not fields[key]:
            raise LedgerError(f"a commitment needs {'its words' if key == 'words' else '--' + key}, and it was empty")
    if same(fields["by"], fields["to"]):
        raise LedgerError("--by and --to are the same. The one who promises cannot be the one who rules on it")
    due = due_date(args.due.strip(), now().date())
    row = add(ledger, lambda rows: {"event": "PROMISED", "id": f"c{sum(r['event'] == 'PROMISED' for r in rows) + 1}",
                                    **fields, "due": due}, now)
    print(f"{row['id']}  due {due}. {row['by']} promised {row['to']}: \"{row['words']}\"\n"
          f"Only {row['to']}, or another person who is not {row['by']}, can rule it kept, broken or dropped.")
    return 0


def file_proof(path):
    p = Path(path).expanduser().resolve()
    try:
        data = p.read_bytes()
    except OSError as e:
        raise LedgerError(f"the proof file could not be read: {path} ({e.strerror})")
    return {"path": str(p), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def proof(args, ledger, now):
    note = " ".join((args.note or "").split())
    files = [file_proof(f) for f in args.file]
    if not note and not files:
        raise LedgerError("proof needs --note, --file or both")

    def make(rows):
        c = find(commitments(rows), args.id)
        if c["ruling"]:
            raise LedgerError(f"{c['id']} was already ruled {c['ruling']['event']} by {c['ruling']['by']}")
        return {"event": "PROOF", "id": c["id"], "by": " ".join(args.by.split()) or "not named", "note": note,
                "files": files}

    row = add(ledger, make, now)
    c = find(commitments(load(ledger)[1]), row["id"])
    print(f"Proof added to {row['id']}. It is not kept until {c['to']} rules on it.")
    return 0


def at_a_terminal():
    return sys.stdin.isatty() and sys.stdout.isatty()


# ---------- ruling phrases ---------------------------------------------------
# A ruling is signed with a phrase only the person knows. The phrase is never stored.
# Without it nobody can check a signature, so a forged ruling counts until the person
# next types their phrase. Then it is found and struck out, for good.
def key_from(phrase, salt, rounds):
    return hashlib.pbkdf2_hmac("sha256", phrase.encode("utf-8"), bytes.fromhex(salt), rounds)


def check_of(key):
    return hashlib.sha256(b"ktc ruling phrase" + key).hexdigest()


def signature(key, row):
    body = json.dumps({k: v for k, v in row.items() if k not in ("sig", "mark")}, ensure_ascii=False)
    return hmac.new(key, body.encode("utf-8"), hashlib.sha256).hexdigest()


def key_row(rows, name):
    """The first phrase set for a name is the only one. A later one changes nothing."""
    return next((r for r in rows if r["event"] == "KEY" and same(r.get("who", ""), name)), None)


def struck(rows):
    """The lines a person has struck out. A person can strike only rows in their own name,
    and a strike that was itself struck out does not count."""
    out, at = set(), {r["n"]: r for r in rows}
    for row in reversed(rows):
        target = at.get(row.get("line")) if row["event"] == "VOID" and row["n"] not in out else None
        by = row.get("by", "")
        if target and same(target.get("by", ""), by) and key_row(rows, by) and isinstance(row.get("sig"), str):
            out.add(target["n"])
    return out


def phrase_key(ledger, by, person, now):
    """Ask for the person's ruling phrase and return their key. The first time, they choose it."""
    rows = load(ledger)[1]
    k = key_row(rows, by)
    if k is None:
        print(f"{by} has no ruling phrase yet. Choose one now. You will type it each time you rule, and it is never "
              f"stored, so keep it to yourself.\nIf you already chose one, stop here: this ledger has no record of it, "
              "so it may not be the ledger you think it is.")
        phrase = person(f"A ruling phrase for {by} (4 characters or more): ")
        if len(phrase.strip()) < 4 or person("The same phrase again: ") != phrase:
            return None
        salt = os.urandom(16).hex()
        key = key_from(phrase, salt, ROUNDS)

        def make(rows):
            if key_row(rows, by):
                raise LedgerError(f"{by} already has a ruling phrase")
            return {"event": "KEY", "id": "", "who": by, "salt": salt, "rounds": ROUNDS, "check": check_of(key)}

        add(ledger, make, now)
        return key
    try:
        key = key_from(person(f"{by}'s ruling phrase: "), k["salt"], k["rounds"])
    except (TypeError, ValueError, KeyError, OverflowError):
        raise LedgerError(f"line {k['n']} of the ledger, {by}'s ruling phrase, is not as the program wrote it")
    return key if hmac.compare_digest(check_of(key), str(k.get("check"))) else None


def strike_forgeries(ledger, by, key, now):
    """Strike out every row in this person's name that was not signed with their phrase."""
    def bad(rows):
        out = struck(rows)
        return [r for r in rows if r["event"] in (*RULINGS.values(), "VOID") and same(r.get("by", ""), by)
                and r["n"] not in out and not hmac.compare_digest(signature(key, r), str(r.get("sig")))]

    found = bad(load(ledger)[1])
    for target in found:
        add(ledger, lambda rows: {"event": "VOID", "id": target["id"], "by": by, "line": target["n"]}, now, key)
        what = f"{target['id']} was ruled {target['event']}" if target["event"] != "VOID" else f"line {target.get('line')} was struck out"
        print(f"FORGED: line {target['n']} says {what} by {by}, but it was not made with {by}'s phrase. "
              "It no longer counts.")
    return len(found)


def rule(args, ledger, now, person):
    """A person's ruling. `person` asks them for their phrase; without a terminal there is nobody to ask."""
    event, by = RULINGS[args.verb], " ".join(args.by.split())
    why = " ".join((getattr(args, "why", None) or "").split())
    saw = " ".join((getattr(args, "saw", None) or "").split())
    again = getattr(args, "again", None)
    if not by:
        raise LedgerError("name who is ruling with --by NAME")
    if event == "DROPPED" and not why:
        raise LedgerError("say why it is dropped with --why, so the ledger shows it was let go and not forgotten")
    if again is not None and again < 1:
        raise LedgerError("--again needs a number of days, 1 or more")

    def check(rows):
        c = find(commitments(rows), args.id)
        if c["ruling"]:
            raise LedgerError(f"{c['id']} was already ruled {c['ruling']['event']} by {c['ruling']['by']}. If that "
                              f"was not {c['ruling']['by']}, they can strike it out with `verify --by NAME`")
        if same(by, c["by"]):
            raise LedgerError(f"{c['by']} made this promise, so {c['by']} cannot rule on it. It is {c['to']}'s call")
        if event == "KEPT" and not c["proofs"] and not saw:
            raise LedgerError(f"no proof has been offered for {c['id']}. If you saw it kept yourself, say what you "
                              "saw with --saw \"...\"")
        return c

    check(load(ledger)[1])
    if person is None:
        if not at_a_terminal():
            raise LedgerError("a ruling is a person's call, and nobody is at a terminal to make it. Run this command "
                              "yourself. The program that did the work cannot rule on its own promise")
        person = getpass.getpass
    key = phrase_key(ledger, by, person, now)
    if key is None:
        print("That is not the ruling phrase. Nothing was ruled.")
        return 2
    strike_forgeries(ledger, by, key, now)
    c = check(load(ledger)[1])
    print(one_line(c, now().date()))
    for p in c["proofs"]:
        files = "".join(f"\n        file: {f['path']}" for f in p["files"])
        print(f"      proof from {p['by']} on {p['time'][:10]}: {p['note'] or '(no note)'}{files}")

    def make(rows):
        c = check(rows)
        return {"event": event, "id": c["id"], "by": by, **({"why": why} if why else {}), **({"saw": saw} if saw else {})}

    add(ledger, make, now, key)
    print(f"{c['id']} is {event}, ruled by {by}.")
    if again is not None:
        due = (now().date() + datetime.timedelta(days=again)).isoformat()
        new = add(ledger, lambda rows: {
            "event": "PROMISED", "id": f"c{sum(r['event'] == 'PROMISED' for r in rows) + 1}", "words": c["words"],
            "by": c["by"], "to": c["to"], "proof": c["proof"], "due": due, "follows": c["id"]}, now)
        print(f"{new['id']} is the same promise again, due {due}.")
    return 0


def due(args, ledger, now):
    today = now().date()
    open_ = unruled(commitments(load(ledger)[1]))
    if not open_:
        print("Nothing is open.")
        return 0
    states = [status(c, today) for c in open_]
    print(f"{len(open_)} open: {states.count('OVERDUE')} overdue, {states.count('PROOF OFFERED')} waiting for a person, "
          f"{states.count('OPEN')} not due yet.")
    for c in sorted(open_, key=lambda c: c["due"]):
        print(one_line(c, today))
    return 1 if "OVERDUE" in states else 3 if "PROOF OFFERED" in states else 0


def monday(day):
    d = datetime.date.fromisoformat(day)
    return (d - datetime.timedelta(days=d.weekday())).isoformat()


def report(args, ledger, now):
    today = now().date()
    lines, rows = load(ledger)
    cs = list(commitments(rows).values())
    if not cs:
        print("No commitments yet.")
        return 0
    st = {c["id"]: status(c, today) for c in cs}
    n = lambda *names: sum(1 for s in st.values() if s in names)
    came_due = [c for c in cs if st[c["id"]] in ("KEPT", "KEPT LATE", "BROKEN", "OVERDUE")]
    waiting = n("PROOF OFFERED")
    print(f"{len(cs)} commitments made. Today is {today}.")
    print(f"  kept:                   {n('KEPT', 'KEPT LATE')}  ({n('KEPT LATE')} late)")
    print(f"  broken:                 {n('BROKEN')}")
    print(f"  dropped:                {n('DROPPED')}")
    print(f"  past due, never ruled:  {n('OVERDUE')}  (silence is not kept)")
    print(f"  not due yet:            {n('OPEN', 'PROOF OFFERED')}  ({waiting} with proof, waiting for a person)")
    if came_due:
        print(f"Kept on time: {n('KEPT')} of {len(came_due)} that came due ({round(100 * n('KEPT') / len(came_due))}%)")
    weeks = sorted({monday(c["due"]) for c in came_due})
    if args.weeks:
        weeks = weeks[-args.weeks:]
    if weeks:
        print("\nBy the week each was due:")
        print("  week of     came due  kept on time  kept late  broken  never ruled")
        for w in weeks:
            wk = [st[c["id"]] for c in came_due if monday(c["due"]) == w]
            print(f"  {w}  {len(wk):8}  {wk.count('KEPT'):12}  {wk.count('KEPT LATE'):9}  {wk.count('BROKEN'):6}  "
                  f"{wk.count('OVERDUE'):11}")
    overdue = [c for c in cs if st[c["id"]] == "OVERDUE"]
    if overdue:
        print("\nPast due and never ruled:")
        for c in overdue:
            print("  " + one_line(c, today))
    others = [c for c in cs if c["ruling"] and not same(c["ruling"]["by"], c["to"])]
    if others:
        print("\nRuled by someone other than the person whose call it was:")
        for c in others:
            print(f"  {c['id']}  {c['ruling']['event']} by {c['ruling']['by']}; it was {c['to']}'s call")
    print(f"\nSeal: {seal(lines)}  Write it down where no program can change it. Later, "
          f"`verify --seal {seal(lines)}` shows whether these rows are still as they were.")
    return 0


def verify(args, ledger, now, person=None):
    lines, rows = load(ledger)
    bad = 0
    print(f"The ledger's {len(rows)} rows are as they were written. Seal: {seal(lines)}")
    if args.seal:
        count, _, mark = args.seal.partition(":")
        ok = count.isdigit() and mark and 0 < int(count) <= len(lines) and fingerprint(lines[int(count) - 1]).startswith(mark)
        print(f"  seal {args.seal}: " + ("those rows are as they were" if ok else
                                        "DOES NOT MATCH. Rows were removed or rewritten since it was written down"))
        bad += not ok
    for row in rows:
        for f in row.get("files", []) if row["event"] == "PROOF" else []:
            try:
                now_is = hashlib.sha256(Path(f["path"]).read_bytes()).hexdigest()
            except OSError:
                now_is = None
            state = "as it was" if now_is == f["sha256"] else "CHANGED since it was offered" if now_is else "MISSING"
            print(f"  {row['id']} proof file {f['path']}: {state}")
            bad += state != "as it was"
    if args.by:
        if person is None:
            if not at_a_terminal():
                raise LedgerError("checking rulings needs the person's phrase, and nobody is at a terminal to type it")
            person = getpass.getpass
        if key_row(rows, args.by) is None:
            raise LedgerError(f"{args.by} has no ruling phrase, so nothing in the ledger was ruled by {args.by}")
        key = phrase_key(ledger, args.by, person, now)
        if key is None:
            print("That is not the ruling phrase. Nothing was checked.")
            return 2
        forged = strike_forgeries(ledger, args.by, key, now)
        rows = load(ledger)[1]
        mine = sum(1 for r in rows if r["event"] in RULINGS.values() and same(r["by"], args.by) and r["n"] not in struck(rows))
        print(f"  {mine} rulings were made with the phrase of {args.by}. {forged} were forged and are now struck out.")
        bad += forged
    return 1 if bad else 0


def remind(args, ledger, now):
    """For a Claude Code SessionStart hook: put what is owed in front of Claude and the person."""
    try:
        today = now().date()
        open_ = sorted(unruled(commitments(load(ledger)[1])), key=lambda c: c["due"])
        if not open_:
            return 0
        states = [status(c, today) for c in open_]
        me = Path(__file__).resolve()
        text = (f"Kitchen Table commitments: {len(open_)} open, {states.count('OVERDUE')} overdue.\n"
                + "\n".join(one_line(c, today) for c in open_)
                + f"\nYou cannot rule on these, and saying one is done does not make it kept. When you have done what "
                  f"one asks, offer proof:\n  python3 \"{me}\" proof ID --note \"what was done\" [--file PATH]\n"
                  f"To make a new promise, use `promise` in the same program. Only the person it is owed to rules "
                  f"kept, broken or dropped. Tell the person about anything overdue.")
        out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
        waiting = states.count("PROOF OFFERED") + sum(1 for c, s in zip(open_, states) if s == "OVERDUE" and c["proofs"])
        if "OVERDUE" in states or waiting:
            out["systemMessage"] = (f"Kitchen Table commitments: {states.count('OVERDUE')} overdue, {waiting} with proof "
                                    f"waiting for your ruling. See them with: python3 \"{me}\" due")
    except Exception as e:
        why = str(e) if isinstance(e, LedgerError) else f"something unexpected went wrong ({type(e).__name__})"
        msg = f"Kitchen Table commitments could not be read: {why}"
        out = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}, "systemMessage": msg}
    print(json.dumps(out))
    return 0


def main(argv=None, person=None, now=None):
    now = now or (lambda: datetime.datetime.now().astimezone())
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--ledger", default=os.environ.get("KTC_COMMITMENTS", DEFAULT_LEDGER),
                        help=f"the ledger file (or set KTC_COMMITMENTS; default {DEFAULT_LEDGER})")
    ap = argparse.ArgumentParser(prog="commitments", description="Promises with an owner, a date and proof, "
                                                                  "ruled on by a person.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("promise", parents=[common], help="write a promise down")
    p.add_argument("words")
    p.add_argument("--by", required=True, help="who is promising")
    p.add_argument("--to", required=True, help="whose call it is whether it was kept")
    p.add_argument("--due", required=True, help="a date like 2027-01-15, or +7 for seven days from today")
    p.add_argument("--proof", required=True, help="what will show it was kept")
    p = sub.add_parser("proof", parents=[common], help="offer proof; this does not mark it kept")
    p.add_argument("id")
    p.add_argument("--note")
    p.add_argument("--file", action="append", default=[], help="a file that shows it; its fingerprint is recorded")
    p.add_argument("--by", default="", help="who is offering it")
    for verb in RULINGS:
        p = sub.add_parser(verb, parents=[common], help=f"a person rules it {verb}")
        p.add_argument("id")
        p.add_argument("--by", required=True, help="the person ruling; never the one who promised")
        p.add_argument("--why", help="the reason" + (" (required)" if verb == "dropped" else ""))
        if verb == "kept":
            p.add_argument("--saw", help="what you saw yourself, when no proof was offered")
            p.add_argument("--again", type=int, metavar="DAYS", help="make the same promise again, due in DAYS days")
    sub.add_parser("due", parents=[common], help="what is open, waiting or overdue")
    p = sub.add_parser("report", parents=[common], help="kept, broken and never ruled, week by week")
    p.add_argument("--weeks", type=int, help="show only the last N weeks")
    p = sub.add_parser("verify", parents=[common], help="check the ledger and the proof files were not changed")
    p.add_argument("--seal", help="a seal written down earlier, as N:FINGERPRINT")
    p.add_argument("--by", help="a person checks, with their ruling phrase, that every ruling in their name is theirs")
    sub.add_parser("remind", parents=[common], help="a Claude Code SessionStart hook")
    args = ap.parse_args(argv)
    ledger = Path(args.ledger).expanduser()
    try:
        if args.verb in RULINGS:
            return rule(args, ledger, now, person)
        if args.verb == "verify":
            return verify(args, ledger, now, person)
        return {"promise": promise, "proof": proof, "due": due, "report": report, "verify": verify,
                "remind": remind}[args.verb](args, ledger, now)
    except LedgerError as e:
        print(f"commitments: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"commitments: a file could not be used ({e.strerror or type(e).__name__})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
