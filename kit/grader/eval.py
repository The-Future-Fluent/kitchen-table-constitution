"""Locked grader for kit.md. DRAFT seed, Dec 5, 2026.

Prints two machine-readable lines:
  metric: <float 0-1>   share of checks passed (higher is better)
  secondary: <int>      line count of kit.md (lower is better on ties)

The confidentiality gate is hard: if it fails, metric is 0.
Blocked names are stored only as SHA-256 hashes in blocklist.sha256,
so the grader can check for them without anyone reading the names.
"""
import hashlib
import re
import sys
from pathlib import Path

KIT = Path("kit.md")
BLOCKLIST = Path("blocklist.sha256")

CLOSING = ["Did this meet my need?", "What worked?", "What will I carry forward?"]
STATUSES = ["PROPOSED", "ACCEPTED", "VERIFIED", "DECLINED"]


def words(text):
    return re.findall(r"[a-z0-9][a-z0-9\-]*", text.lower())


def confidentiality_ok(text):
    hashes = {h.strip() for h in BLOCKLIST.read_text().split() if h.strip()}
    w = words(text)
    for n in (1, 2, 3):
        for i in range(len(w) - n + 1):
            gram = " ".join(w[i:i + n])
            if hashlib.sha256(gram.encode()).hexdigest() in hashes:
                return False, "blocked name found"
    if re.search(r"[A-Za-z0-9_\-]{25,}", text):
        return False, "ID-shaped string found"
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text):
        return False, "email address found"
    if re.search(r"https?://", text):
        return False, "link found (links belong in the README)"
    return True, ""


def checks(text):
    low = text.lower()
    return {
        "has who-is-at-the-table section": "who is at the table" in low,
        "has whose-call-is-it section": "whose call is it" in low,
        "decision shape present": all(s in text for s in ["My view", "For / Against", "What would change my mind", "Your call"]),
        "values have a why": "why" in low and "value" in low,
        "rules table has a why column": bool(re.search(r"\|\s*#\s*\|\s*Rule\s*\|\s*Why", text)),
        "rule statuses defined": all(s in text for s in STATUSES),
        "group can amend it": "how we change it" in low,
        "audit checks real files, not the AI's claims": "real files" in low and "claims" in low,
        "corrections ledger present": "corrections ledger" in low,
        "incident log present": "incident log" in low,
        "rule needs a human yes": "says yes" in low or "say yes" in low,
        "closing questions word for word": all(q in text for q in CLOSING),
        "plain markdown, no model-specific syntax": not re.search(r"<\w+>|\{\{|\bclaude\b|\bgemini\b|\bgpt\b|\bchatgpt\b", low),
        "worked example: a filled-in rule row": worked_example(text),
        "worked example: a filled-in ledger row": filled_row(text, "Corrections ledger"),
        "short sentences: average 15 words or fewer": avg_sentence(text) <= 15,
        "no sentence over 25 words": max_sentence(text) <= 25,
        "plain reading level: grade 7 or below": grade_level(text) <= 7,
    }


def prose(text):
    keep = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith(("|", "#"))]
    return " ".join(l.lstrip("-0123456789. ") for l in keep)


def sentences(text):
    return [s for s in re.split(r"(?<=[.?!:])\s+", prose(text)) if len(words(s)) > 0]


def avg_sentence(text):
    s = sentences(text)
    return sum(len(words(x)) for x in s) / max(len(s), 1)


def max_sentence(text):
    return max((len(words(x)) for x in sentences(text)), default=0)


def syllables(word):
    groups = re.findall(r"[aeiouy]+", word)
    n = len(groups) - (1 if word.endswith("e") and len(groups) > 1 else 0)
    return max(n, 1)


def grade_level(text):
    s = sentences(text)
    w = words(prose(text))
    if not s or not w:
        return 99
    syl = sum(syllables(x) for x in w)
    return 0.39 * (len(w) / len(s)) + 11.8 * (syl / len(w)) - 15.59


def table_rows(text, heading):
    part = text.split(heading, 1)
    if len(part) < 2:
        return []
    rows = []
    for line in part[1].splitlines()[1:]:
        if line.startswith("#"):
            break
        if line.startswith("|") and not re.match(r"^\|[\s\-|]+\|$", line):
            rows.append([c.strip() for c in line.strip("|").split("|")])
    return rows[1:]  # drop the header row


def filled_row(text, heading):
    return any(sum(1 for c in r if c and c not in {"PROPOSED"}) >= 3 for r in table_rows(text, heading))


def worked_example(text):
    return filled_row(text, "### Our rules")


def main():
    if not KIT.exists():
        print("metric: 0.0")
        print("secondary: 0")
        print("error: kit.md missing", file=sys.stderr)
        return
    text = KIT.read_text()
    ok, why = confidentiality_ok(text)
    lines = len(text.splitlines())
    if not ok:
        print("metric: 0.0")
        print(f"secondary: {lines}")
        print(f"gate: FAIL ({why})")
        return
    results = checks(text)
    passed = sum(results.values())
    print(f"metric: {passed / len(results):.4f}")
    print(f"secondary: {lines}")
    for name, good in results.items():
        if not good:
            print(f"failed: {name}")


if __name__ == "__main__":
    main()
