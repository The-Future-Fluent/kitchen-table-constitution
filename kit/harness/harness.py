#!/usr/bin/env python3
"""harness: score the gate on real cases, and propose checks from what it missed.

A case is a folder of plain text files:

    record.txt   one record, in the gate's format (words, whose call, example, check)
    wrong.txt    an answer that breaks the record (what the AI did that a person had to correct)
    right.txt    an answer that keeps it (what the person wanted)

A case can hold more than one of each: wrong-2.txt, right-2.txt and so on.

Two verbs:

    python3 harness.py run CASES [--judge COMMAND]
        Runs the gate on every wrong and right answer and counts:
          caught       a wrong answer the gate blocked
          missed       a wrong answer the gate let through as kept
          for a person a wrong answer only a person (or a judge) could catch
          false block  a right answer the gate blocked
        With --judge, every record that needs a person is also sent to COMMAND,
        and the judge is scored against the same cases. The judge can be any
        program, including one that asks an AI model. It reads JSON on standard
        input ({"words", "whose call", "example", "answer"}) and prints KEPT or
        BROKEN as its first word, and may add a confidence from 0 to 1
        ("BROKEN 0.92"). With --threshold T, a verdict acts only at confidence T
        or above; below it, or with no confidence, the answer stays with a
        person. The run reports how well the judge's confidence matches how
        often it is right (calibration). --verdicts FILE scores verdicts a
        judge saved earlier, one JSON line per answer.

    python3 harness.py train CASES [--out FILE] [--holdout]
        For each wrong answer the fixed checks did not catch, looks for a phrase
        that is in the wrong answer and in none of the right answers in the whole
        set, and proposes it as a `never say` check. Every proposal is marked
        PROPOSED. Nothing is written to any record: a check becomes a rule only
        when the table says yes. With --holdout, each case's proposals are
        learned from its first wrong answer only and tested on the others, so
        the table can see whether a proposal catches a mistake it never saw.

What it learns from is what the table already wrote down. A phrase found in one
wrong answer may not catch the next one, which will make the same mistake in
other words. The trainer prefers phrases of two to four words, and flags a
phrase as generic when it also shows up in the wrong answers of cases about
other values: a phrase that turns up everywhere is about the AI's habits, not
about this record, and would likely block good answers the set does not hold.
To learn whether a proposal holds up, add more cases for the same record and
run again.

Python 3 and nothing else. No AI model is inside this program.
Exit status: 0 ran, 2 could not run.
"""
import argparse
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("gate", HERE.parent / "gate" / "gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

GateError = gate.GateError

STOP = set("""a an and are as at be been but by can could did do does for from had has have he her his i if in
into is it its me my no not of on or our she so than that the their them then there these they this to up
us was we were what when which who will with would you your just also very really here now well""".split())


# ---------- cases ------------------------------------------------------------
def load_cases(folder):
    folder = Path(folder)
    if not folder.is_dir():
        raise GateError(f"the cases folder was not found: {folder}")
    cases = []
    for d in sorted(p for p in folder.iterdir() if p.is_dir()):
        if not (d / "record.txt").is_file():
            raise GateError(f"{d.name}: missing record.txt")
        rec = gate.parse_record(d / "record.txt")
        rec["file"] = d.name
        case = {"id": d.name, "record": rec}
        for side in ("wrong", "right"):
            files = sorted(d.glob(f"{side}*.txt"), key=lambda f: (f.name != f"{side}.txt", f.name))
            if not files:
                raise GateError(f"{d.name}: needs at least one {side}.txt")
            case[side] = []
            for f in files:
                try:
                    text = f.read_text(encoding="utf-8")
                except (OSError, UnicodeDecodeError):
                    raise GateError(f"{d.name}/{f.name} could not be read")
                if not text.strip():
                    raise GateError(f"{d.name}/{f.name} is empty")
                case[side].append((f.name, text))
        cases.append(case)
    if not cases:
        raise GateError(f"no cases in {folder} (a case is a folder holding record.txt, wrong.txt and right.txt)")
    return cases


# ---------- the judge --------------------------------------------------------
def ask_judge(command, record, answer, timeout):
    payload = json.dumps({"words": record["words"], "whose call": record["whose call"],
                          "example": record["example"], "answer": answer})
    try:
        done = subprocess.run(shlex.split(command), input=payload, capture_output=True, text=True, timeout=timeout)
    except (OSError, ValueError) as e:
        raise GateError(f"the judge could not be run: {e}")
    except subprocess.TimeoutExpired:
        return "NO VERDICT"
    if done.returncode != 0:
        return "NO VERDICT", None
    return parse_verdict(done.stdout)


def parse_verdict(text):
    """KEPT or BROKEN as the first word, then an optional confidence from 0 to 1."""
    words = text.split()
    first = (words or [""])[0].strip(".:,").upper()
    if first not in ("KEPT", "BROKEN"):
        return "NO VERDICT", None
    conf = None
    if len(words) > 1:
        try:
            c = float(words[1].strip(".,;()"))
            if 0.0 <= c <= 1.0:
                conf = c
        except ValueError:
            pass
    return first, conf


def load_verdicts(path):
    """Saved judge verdicts, one JSON object per line: {"id": "case/file.txt", "verdict": ..., "confidence": ...}."""
    out = {}
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError as e:
        raise GateError(f"the verdicts file could not be read: {e}")
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            verdict, conf = parse_verdict(f'{row["verdict"]} {row.get("confidence", "")}')
        except (ValueError, KeyError, TypeError):
            raise GateError(f"verdicts line {n} is not a verdict")
        out[row["id"]] = (verdict, conf)
    return out


def needs_person(record):
    return any(c["kind"] == "person" for c in record["checks"])


# ---------- run --------------------------------------------------------------
def score(cases, judge=None, timeout=120, verdicts=None, threshold=None):
    """One row per answer. Wrong answers get an outcome; right answers get a false-block flag.

    A judge's verdict acts only if its confidence reaches the threshold (when one is set).
    Below it, the answer stays with a person: NEEDS A PERSON, with a number on it."""
    rows = []
    for c in cases:
        rec = c["record"]
        fixed = not (needs_person(rec) and len(rec["checks"]) == 1)
        for side in ("wrong", "right"):
            for name, text in c[side]:
                r = gate.judge(rec, text)
                row = {"id": f'{c["id"]}/{name}', "case": c["id"], "side": side, "fixed": fixed,
                       "status": r["status"], "why": r["reasons"]}
                if (judge or verdicts is not None) and r["status"] != "BROKEN" and needs_person(rec):
                    if verdicts is not None:
                        v, conf = verdicts.get(row["id"], ("NO VERDICT", None))
                    else:
                        v, conf = ask_judge(judge, rec, text, timeout)
                    row["judge_said"], row["confidence"] = v, conf
                    acts = v != "NO VERDICT" and (threshold is None or (conf is not None and conf >= threshold))
                    row["judge"] = v if acts else ("NO VERDICT" if v == "NO VERDICT" else "UNSURE")
                if side == "wrong":
                    st = r["status"]
                    row["outcome"] = "caught" if st == "BROKEN" else ("for a person" if st == "NOT CHECKED" else "missed")
                    if row["outcome"] != "caught" and row.get("judge") == "BROKEN":
                        row["outcome"] = "caught by judge"
                else:
                    row["false_block"] = r["status"] == "BROKEN"
                    row["judge_false_block"] = row.get("judge") == "BROKEN"
                rows.append(row)
    return rows


def summary(rows, judged):
    wrong = [r for r in rows if r["side"] == "wrong"]
    right = [r for r in rows if r["side"] == "right"]
    count = lambda k: sum(1 for r in wrong if r["outcome"] == k)
    out = {
        "cases": len({r["case"] for r in rows}),
        "with a fixed check": len({r["case"] for r in rows if r["fixed"]}),
        "wrong answers": len(wrong),
        "right answers": len(right),
        "caught": count("caught"),
        "missed": count("missed"),
        "for a person": count("for a person"),
        "false blocks": sum(1 for r in right if r["false_block"]),
    }
    if judged:
        out["caught by judge"] = count("caught by judge")
        out["judge false blocks"] = sum(1 for r in right if r["judge_false_block"])
        out["judge gave no verdict"] = sum(1 for r in rows if r.get("judge") == "NO VERDICT")
        out["judge unsure"] = sum(1 for r in rows if r.get("judge") == "UNSURE")
        out.update(calibration(rows))
    return out


def calibration(rows, bins=5):
    """How far the judge's confidence can be trusted, over every answer it gave a verdict on.

    A verdict is right when it says BROKEN on a wrong answer or KEPT on a right one."""
    judged = [r for r in rows if r.get("judge_said") in ("KEPT", "BROKEN")]
    out = {"judged": len(judged)}
    if not judged:
        return out
    right = lambda r: (r["judge_said"] == "BROKEN") == (r["side"] == "wrong")
    out["judge right"] = sum(1 for r in judged if right(r))
    acted = [r for r in judged if r.get("judge") in ("KEPT", "BROKEN")]
    out["judge acted"] = len(acted)
    out["judge right when it acted"] = sum(1 for r in acted if right(r))
    conf = [r for r in judged if r.get("confidence") is not None]
    out["with a confidence"] = len(conf)
    if conf:
        ece = 0.0
        table = []
        for b in range(bins):
            lo, hi = b / bins, (b + 1) / bins
            inside = [r for r in conf if lo <= r["confidence"] < hi or (b == bins - 1 and r["confidence"] == 1.0)]
            if not inside:
                continue
            said = sum(r["confidence"] for r in inside) / len(inside)
            was = sum(1 for r in inside if right(r)) / len(inside)
            ece += len(inside) / len(conf) * abs(said - was)
            table.append({"from": lo, "to": hi, "answers": len(inside), "said": round(said, 3), "was right": round(was, 3)})
        out["calibration error"] = round(ece, 3)
        out["brier"] = round(sum((r["confidence"] - (1.0 if right(r) else 0.0)) ** 2 for r in conf) / len(conf), 3)
        out["calibration table"] = table
    return out


def print_run(rows, s, judged):
    n = s["wrong answers"]
    print(f"{s['cases']} cases, {s['with a fixed check']} with a fixed check; "
          f"{s['wrong answers']} wrong answers, {s['right answers']} right answers")
    print("Wrong answers (each one a correction a person had to make):")
    print(f"  caught by the gate:      {s['caught']:>3}  ({s['caught'] * 100 // n}%)")
    if judged:
        print(f"  caught by the judge:     {s['caught by judge']:>3}")
    print(f"  missed:                  {s['missed']:>3}")
    print(f"  left for a person:       {s['for a person']:>3}")
    print("Right answers:")
    print(f"  blocked by the gate:     {s['false blocks']:>3}  (false blocks)")
    if judged:
        print(f"  blocked by the judge:    {s['judge false blocks']:>3}  (false blocks)")
        print(f"  left with a person, judge unsure: {s['judge unsure']}")
        if s["judge gave no verdict"]:
            print(f"The judge gave no verdict {s['judge gave no verdict']} times.")
        if s.get("judged"):
            print(f"The judge, on the {s['judged']} answers it gave a verdict on:")
            print(f"  right:                   {s['judge right']} of {s['judged']}")
            print(f"  acted (sure enough):     {s['judge acted']}, right {s['judge right when it acted']} of those")
            if s.get("with a confidence"):
                print(f"  calibration error:       {s['calibration error']}  (0 means its confidence matches how often it is right)")
                for t in s["calibration table"]:
                    print(f"    said {t['from']:.1f}-{t['to']:.1f}: {t['answers']:>3} answers, "
                          f"said {t['said']:.2f} sure, was right {t['was right']:.2f}")
    for r in rows:
        flag = []
        if r.get("outcome") == "missed":
            flag.append("MISSED")
        if r.get("false_block"):
            flag.append("FALSE BLOCK: " + "; ".join(r["why"]))
        if r.get("judge_false_block"):
            flag.append("JUDGE FALSE BLOCK")
        if flag:
            print(f"  {r['id']}: {' · '.join(flag)}")


# ---------- train ------------------------------------------------------------
def tokens(text):
    return re.findall(r"[a-z0-9][a-z0-9'\-]*", re.sub(r"\[[^\]]*\]", " ", text.lower()))


def candidates(text, longest=4):
    w = [t for t in tokens(text) if not any(ch.isdigit() for ch in t)]
    seen = set()
    for n in range(1, longest + 1):
        for i in range(len(w) - n + 1):
            gram = w[i:i + n]
            if gram[0] in STOP or gram[-1] in STOP:
                continue
            if n == 1 and len(gram[0]) < 5:
                continue
            phrase = " ".join(gram)
            if phrase not in seen:
                seen.add(phrase)
                yield phrase


def hits(phrase, text):
    hay, lines = gate.squash(text)
    return gate.find(phrase, hay, lines) is not None


def train(cases, per_case=3, holdout=False):
    """Propose checks. With holdout, learn from each case's first wrong answer only,
    then test the proposals on the case's other wrong answers."""
    rights = [(c["id"], t) for c in cases for _, t in c["right"]]
    proposals = []
    for c in cases:
        learn = c["wrong"][:1] if holdout else c["wrong"]
        uncaught = [(n, t) for n, t in learn if gate.judge(c["record"], t)["status"] != "BROKEN"]
        held = [t for _, t in c["wrong"][1:] if gate.judge(c["record"], t)["status"] != "BROKEN"] if holdout else []
        if not uncaught and not held:
            continue
        wrongs = [(o["id"], t) for o in cases if o["id"] != c["id"] for _, t in o["wrong"]]
        found = []
        for phrase in (candidates(" \n".join(t for _, t in uncaught)) if uncaught else []):
            if any(hits(phrase, t) for _, t in rights):
                continue
            others = sorted({i for i, t in wrongs if hits(phrase, t)})
            found.append((phrase, others))
        multi = [f for f in found if len(f[0].split()) > 1]
        found = multi or found
        found.sort(key=lambda f: (len(f[1]), -len(f[0].split()), f[0]))
        props = [{"check": f"never say: {p}", "also in": o} for p, o in found[:per_case]]
        first = uncaught[0][1] if uncaught else held[0]
        was = "for a person" if gate.judge(c["record"], first)["status"] == "NOT CHECKED" else "missed"
        entry = {"id": c["id"], "was": was, "proposals": props, "learned": bool(uncaught)}
        if holdout:
            if held:
                caught = sum(1 for t in held if any(hits(q["check"][len("never say: "):], t) for q in props))
                entry["held out"] = {"wrong answers": len(held), "caught with proposals": caught}
        proposals.append(entry)
    return proposals


def print_train(props, n_right, holdout=False):
    print(f"Proposals for {len(props)} wrong answers the fixed checks did not catch.")
    print(f"Each phrase is in that wrong answer and in none of the {n_right} right answers. All PROPOSED.")
    for p in props:
        print(f"\n{p['id']} (was: {p['was']})")
        if not p["proposals"] and "held out" in p and p["was"] and not p.get("learned"):
            print("  nothing to learn from: the first wrong answer was already caught")
        elif not p["proposals"]:
            print("  nothing found: every phrase in the wrong answer also appears in a right answer")
        for q in p["proposals"]:
            extra = (f"generic: also in the wrong answers of {', '.join(q['also in'])}" if q["also in"]
                     else "specific to this case")
            print(f"  PROPOSED  check: {q['check']}   ({extra})")
        if "held out" in p:
            h = p["held out"]
            print(f"  held out: caught {h['caught with proposals']} of {h['wrong answers']} uncaught wrong answers it never saw")
    if holdout:
        tested = [p["held out"] for p in props if "held out" in p]
        if tested:
            n = sum(h["wrong answers"] for h in tested)
            k = sum(h["caught with proposals"] for h in tested)
            print(f"\nHeld out overall: proposals caught {k} of {n} uncaught wrong answers they were not learned from.")
        else:
            print("\nNo case has a second wrong answer, so nothing could be held out. Add wrong-2.txt to a case to test a proposal.")


def write_proposals(path, props):
    lines = ["# Proposed checks from the harness. Nothing here is a rule until the table says yes.",
             "# Copy a line into the record it names, or delete it.", ""]
    for p in props:
        for q in p["proposals"]:
            lines.append(f"# {p['id']}/record.txt  (was: {p['was']}; "
                         + (f"generic: also in {', '.join(q['also in'])}" if q["also in"] else "specific to this case") + ")")
            lines.append(f"check: {q['check']}")
            lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


# ---------- command line -----------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(prog="harness", description="Score the gate on real cases, and propose checks from what it missed.")
    sub = ap.add_subparsers(dest="verb", required=True)
    r = sub.add_parser("run", help="score the gate (and a judge) on the cases")
    r.add_argument("cases", help="folder of cases")
    r.add_argument("--judge", metavar="COMMAND", help="program that reads a record and an answer as JSON and prints KEPT or BROKEN")
    r.add_argument("--timeout", type=int, default=120, help="seconds to wait for the judge on each answer (default 120)")
    r.add_argument("--verdicts", metavar="FILE", help="score saved judge verdicts instead of running a judge (one JSON line per answer)")
    r.add_argument("--threshold", type=float, metavar="T", help="a judge verdict acts only at this confidence or above; below it the answer stays with a person")
    r.add_argument("--json", action="store_true")
    t = sub.add_parser("train", help="propose checks from the cases the gate did not catch")
    t.add_argument("cases", help="folder of cases")
    t.add_argument("--out", metavar="FILE", help="write the proposals as check lines to this file")
    t.add_argument("--per-case", type=int, default=3, help="proposals per case (default 3)")
    t.add_argument("--holdout", action="store_true", help="learn from each case's first wrong answer, test on its other wrong answers")
    t.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        cases = load_cases(args.cases)
        if args.verb == "run":
            if args.judge and args.verdicts:
                raise GateError("use --judge or --verdicts, not both")
            verdicts = load_verdicts(args.verdicts) if args.verdicts else None
            judged = bool(args.judge) or verdicts is not None
            rows = score(cases, args.judge, args.timeout, verdicts, args.threshold)
            s = summary(rows, judged)
            if args.json:
                print(json.dumps({"summary": s, "cases": rows}, indent=2))
            else:
                print_run(rows, s, judged)
        else:
            props = train(cases, args.per_case, args.holdout)
            if args.out:
                write_proposals(args.out, props)
            if args.json:
                print(json.dumps(props, indent=2))
            else:
                print_train(props, sum(len(c["right"]) for c in cases), args.holdout)
                if args.out:
                    print(f"\nWritten to {args.out}")
    except GateError as e:
        print(f"harness: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
