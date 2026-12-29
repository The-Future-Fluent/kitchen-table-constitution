#!/usr/bin/env python3
"""ktc: the Kitchen Table Constitution kit, one command with four verbs.

    python3 ktc.py grade  [KIT]              check a filled-in kit has its parts and holds no private details
    python3 ktc.py gate   RECORDS [ANSWER]   check an AI's answer against your table's records
    python3 ktc.py second-order INDEX ...    check a decision holds in every place it has to
    python3 ktc.py commitments VERB ...      keep promises until a person rules on them

Run any verb with --help for its options. Each verb is also its own program
under kit/, and works the same way run from there. Python 3 and nothing else.
"""
import importlib.util
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KIT = ROOT / "kit"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def grade(argv):
    """Run the locked grader on a kit file without copying anything by hand."""
    if argv and argv[0] in ("-h", "--help"):
        print("usage: ktc.py grade [KIT] [--blocklist FILE]\n\n"
              "Checks that KIT (default kit/kit.md) has every part it needs, and fails on\n"
              "IDs, emails, links and any name on the blocklist (default kit/grader/blocklist.sha256).\n"
              "Prints a score from 0 to 1 and each check that failed. It checks shape, not content.")
        return 0
    blocklist = KIT / "grader" / "blocklist.sha256"
    if "--blocklist" in argv:
        i = argv.index("--blocklist")
        if i + 1 >= len(argv):
            print("ktc grade: --blocklist needs a file", file=sys.stderr)
            return 2
        blocklist = Path(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
    kit = Path(argv[0]) if argv else KIT / "kit.md"
    for p, what in ((kit, "kit"), (blocklist, "blocklist")):
        if not p.is_file():
            print(f"ktc grade: the {what} was not found: {p}", file=sys.stderr)
            return 2
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(kit, Path(tmp) / "kit.md")
        shutil.copy(blocklist, Path(tmp) / "blocklist.sha256")
        done = subprocess.run([sys.executable, str(KIT / "grader" / "eval.py")], cwd=tmp,
                              capture_output=True, text=True)
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    if done.returncode != 0:
        return 2
    metric = next((l.split(":", 1)[1].strip() for l in done.stdout.splitlines() if l.startswith("metric:")), "0")
    return 0 if float(metric) == 1.0 else 1


def gate(argv):
    return load("gate", KIT / "gate" / "gate.py").main(argv)


def second_order(argv):
    return load("second_order", KIT / "second-order" / "second_order.py").main(argv)


def commitments(argv):
    return load("commitments", KIT / "commitments" / "commitments.py").main(argv)


VERBS = {"grade": grade, "gate": gate, "second-order": second_order, "commitments": commitments}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
        return 0
    verb, rest = argv[0], argv[1:]
    if verb not in VERBS:
        print(f"ktc: unknown verb {verb!r}. The verbs are: {', '.join(VERBS)}", file=sys.stderr)
        return 2
    return VERBS[verb](rest)


if __name__ == "__main__":
    sys.exit(main())
