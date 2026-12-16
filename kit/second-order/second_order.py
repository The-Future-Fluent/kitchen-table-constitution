#!/usr/bin/env python3
"""second-order: look a changed decision up in a fixed index and check every place.

A decision is made in one place and has to hold in many. This reads an index
(one row per place), takes the rows for one topic, opens each place and reports:

  OK          the place says what it must say
  CHANGE      the wording it must carry is missing, or the old wording is still there
  UNVERIFIED  the place could not be opened or the row cannot be checked

With --sweep it also searches every other text file under the root for the old
wording and reports each hit that the index does not list (MISS).

It only reads. It changes nothing. It needs Python 3 and nothing else.

Index columns (CSV, header row required):
  topic_key, layer, place, must_say, find_it, old_text, edit_route, whose_edit,
  last_verified, notes

  place     a file path under the root
  must_say  one short line for people: what the place has to say
  find_it   exact text that is in the place when it is up to date
  old_text  optional: exact text that must be gone (the wording before the change)

Matching ignores spacing and line breaks, so a sentence that wraps in the file
still matches. It does not ignore letter case or punctuation: wording is the point.

Exit status: 0 every row OK and no misses, 1 something needs a person, 2 the
index or the arguments could not be used.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

REQUIRED = ["topic_key", "place", "must_say", "find_it"]
TEXT_SUFFIXES = {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".html", ".py", ""}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}
MAX_BYTES = 2_000_000


def load_index(path):
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                raise ValueError("the index is empty")
            fields = [(h or "").strip() for h in reader.fieldnames]
            missing = [c for c in REQUIRED if c not in fields]
            if missing:
                raise ValueError("the index is missing columns: " + ", ".join(missing))
            rows = []
            for n, raw in enumerate(reader, start=2):
                row = {(k or "").strip(): (v or "").strip() for k, v in raw.items() if k is not None}
                if not any(row.values()):
                    continue
                row["_line"] = n
                rows.append(row)
            return rows
    except OSError as e:
        raise ValueError(f"the index could not be opened: {e.strerror or e}")
    except UnicodeDecodeError:
        raise ValueError("the index is not plain text")
    except csv.Error as e:
        raise ValueError(f"the index could not be read as CSV: {e}")


def read_text(path):
    """Return (text, None) or (None, reason)."""
    try:
        if path.stat().st_size > MAX_BYTES:
            return None, "file too large to check"
        return path.read_text(encoding="utf-8"), None
    except FileNotFoundError:
        return None, "file not found"
    except IsADirectoryError:
        return None, "the place is a folder, not a file"
    except UnicodeDecodeError:
        return None, "not a plain text file"
    except OSError as e:
        return None, e.strerror or "could not be opened"


def squash(text):
    """Collapse every run of spaces and line breaks to one space, and remember
    which line each kept character came from. A sentence that wraps across two
    lines in the file still matches the same sentence written on one line."""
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
        out.append(ch)
        lines.append(line)
    return "".join(out), lines


def line_of(text, needle):
    """Line number where the needle starts, or None. Spacing is ignored; letter case is not."""
    hay, lines = squash(text)
    want, _ = squash(needle)
    if not want:
        return None
    i = hay.find(want)
    return lines[i] if i >= 0 else None


def resolve(root, place):
    """A place must stay inside the root. Return a Path or None."""
    if not place:
        return None
    p = Path(place)
    if p.is_absolute():
        return None
    full = (root / p).resolve()
    try:
        full.relative_to(root)
    except ValueError:
        return None
    return full


def check_row(root, row):
    out = {
        "topic_key": row.get("topic_key", ""),
        "layer": row.get("layer", ""),
        "place": row.get("place", ""),
        "must_say": row.get("must_say", ""),
        "whose_edit": row.get("whose_edit", ""),
        "edit_route": row.get("edit_route", ""),
        "index_line": row["_line"],
    }
    find_it, old = row.get("find_it", ""), row.get("old_text", "")
    if not find_it:
        return {**out, "status": "UNVERIFIED", "why": "the row has no find_it text"}
    path = resolve(root, out["place"])
    if path is None:
        return {**out, "status": "UNVERIFIED", "why": "the place is empty or outside the root"}
    text, reason = read_text(path)
    if text is None:
        return {**out, "status": "UNVERIFIED", "why": reason}
    new_line = line_of(text, find_it)
    has_new = new_line is not None
    old_line = line_of(text, old) if old else None
    if has_new and old_line is None:
        return {**out, "status": "OK", "why": f"line {new_line} says it"}
    why = []
    if not has_new:
        why.append(f'missing: "{find_it}"')
    if old_line is not None:
        why.append(f'old wording on line {old_line}: "{old}"')
    return {**out, "status": "CHANGE", "why": "; ".join(why)}


def sweep(root, rows, index_path):
    """Find the old wording in files the index does not list for that topic."""
    wanted = {}
    for r in rows:
        if r.get("old_text"):
            wanted.setdefault(r["old_text"], set())
    listed = {}
    for r in rows:
        p = resolve(root, r.get("place", ""))
        if p is not None and r.get("old_text"):
            listed.setdefault(r["old_text"], set()).add(p)
    if not wanted:
        return []
    misses = []
    skip = {index_path.resolve()}
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.resolve() in skip:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        text, _ = read_text(path)
        if text is None:
            continue
        for old in wanted:
            if path.resolve() in listed.get(old, set()):
                continue
            n = line_of(text, old)
            if n is not None:
                misses.append({
                    "status": "MISS",
                    "place": str(path.relative_to(root)),
                    "why": f'old wording on line {n}: "{old}" (not in the index)',
                })
    return misses


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="second-order",
        description="Look a changed decision up in a fixed index and check every place it has to hold.",
    )
    ap.add_argument("index", help="the index file (CSV)")
    ap.add_argument("--topic", action="append", default=[], help="topic key to check; repeat for several")
    ap.add_argument("--all", action="store_true", help="check every row in the index")
    ap.add_argument("--list", action="store_true", help="list the topic keys and stop")
    ap.add_argument("--root", default=None, help="folder the places are under (default: the index's folder)")
    ap.add_argument("--sweep", action="store_true", help="also search other files for the old wording")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    args = ap.parse_args(argv)

    index_path = Path(args.index)
    try:
        rows = load_index(index_path)
    except ValueError as e:
        print(f"second-order: {e}", file=sys.stderr)
        return 2
    root = Path(args.root).resolve() if args.root else index_path.resolve().parent
    if not root.is_dir():
        print(f"second-order: the root is not a folder: {root}", file=sys.stderr)
        return 2

    keys = sorted({r["topic_key"] for r in rows if r.get("topic_key")})
    if args.list:
        for k in keys:
            n = sum(1 for r in rows if r.get("topic_key") == k)
            print(f"{k}  ({n} place{'' if n == 1 else 's'})")
        return 0
    if not args.topic and not args.all:
        print("second-order: name a topic with --topic, or use --all. Topics: " + ", ".join(keys), file=sys.stderr)
        return 2
    unknown = [t for t in args.topic if t not in keys]
    if unknown:
        print("second-order: no rows for: " + ", ".join(unknown) + ". Topics: " + ", ".join(keys), file=sys.stderr)
        return 2

    picked = rows if args.all else [r for r in rows if r.get("topic_key") in args.topic]
    results = [check_row(root, r) for r in picked]
    misses = sweep(root, picked, index_path) if args.sweep else []
    count = {s: sum(1 for r in results if r["status"] == s) for s in ("OK", "CHANGE", "UNVERIFIED")}
    count["MISS"] = len(misses)

    if args.json:
        print(json.dumps({"root": str(root), "results": results, "misses": misses, "count": count}, indent=2))
    else:
        for r in results:
            print(f'{r["status"]:<11}{r["place"]}')
            print(f'           must say: {r["must_say"]}')
            print(f'           {r["why"]}')
            if r["status"] != "OK" and (r["whose_edit"] or r["edit_route"]):
                print(f'           whose edit: {r["whose_edit"] or "not set"} · route: {r["edit_route"] or "not set"}')
        for m in misses:
            print(f'{m["status"]:<11}{m["place"]}')
            print(f'           {m["why"]}')
        print(f'\n{len(results)} place{"" if len(results) == 1 else "s"} checked: {count["OK"]} OK, {count["CHANGE"]} CHANGE, '
              f'{count["UNVERIFIED"]} UNVERIFIED' + (f', {count["MISS"]} MISS' if args.sweep else ""))
    return 0 if count["CHANGE"] == count["UNVERIFIED"] == count["MISS"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
