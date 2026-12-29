"""guard: does this tool call change the gate's own files?

If Claude could rewrite the rules it is checked against, or the log of what was held,
the gate would prove nothing. This reads a tool call and names the protected path it
would change, or returns None.

What it can see: the file a write or edit names; a path inside a connector call; and
the paths a shell command names, including ~, $HOME, `cd`, wildcards and links.

What it cannot see: a path that a script builds while it runs, or a program that opens
the files by itself. It stops ordinary changes, not a determined one. For the rules,
the stronger protection is to make them read-only for the account Claude runs under.
"""
import glob
import os
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
READERS = {"cat", "ls", "head", "tail", "wc", "grep", "egrep", "rg", "stat", "diff", "cmp", "file", "du",
           "sha256sum", "shasum", "md5sum", "jq", "pwd", "echo", "printf", "test", "["}
REMOVERS = {"rm", "rmdir", "mv", "shred", "chmod", "chown", "unlink", "trash"}
GATE = {"gate", "ktc", "gate_hook"}
RULINGS = ("kept", "broken", "dropped")
WRAPPERS = {"sudo", "time", "then", "do", "else", "if", "while", "!"}
PATH_KEY = re.compile(r"path|file|folder|dir|dest|source|target|uri|url", re.I)


def fold(path):
    """One spelling for a path. Letter case is ignored because Mac and Windows disks ignore it."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def full(path, cwd):
    path = os.path.expanduser(str(path).replace("\0", ""))
    return os.path.realpath(path if os.path.isabs(path) else os.path.join(cwd, path))


def inside(path, folder):
    a, b = fold(path), fold(folder)
    return a == b or a.startswith(b.rstrip(os.sep) + os.sep)


def same_file(path, protected):
    """A second name for a protected file (a hard link) is still that file."""
    if not os.path.isfile(path) or os.stat(path).st_nlink < 2:
        return False
    files = [protected] if os.path.isfile(protected) else [
        os.path.join(d, f) for d, _, fs in os.walk(protected) for f in fs]
    return any(os.path.samefile(path, f) for f in files if os.path.exists(f))


def hit(path, cwd, protected):
    """The protected path this one falls in, or None."""
    p = full(path, cwd)
    return next((g for g in protected if inside(p, g) or same_file(p, g)), None)


def strings(value, key=""):
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from strings(v, str(k))
    elif isinstance(value, list):
        for v in value:
            yield from strings(v, key)


# ---------- shell commands ---------------------------------------------------
def tidy(command):
    """Expand home, and drop quotes and backslashes, so one path has one spelling."""
    home = os.path.expanduser("~")
    s = plain_heredocs(re.sub(r"\\\r?\n", "", command.replace("\0", "")))
    s = re.sub(r"\$\{HOME\}|\$HOME(?!\w)", lambda m: home, s)
    s = re.sub(r"[\"'\\]", "", s)
    return re.sub(r"(?<![\w./~-])~(?=/|\s|$)", lambda m: home, s)


def plain_heredocs(s):
    """Drop the body of a `cat > FILE <<END`: it is text being written, not commands.
    Keep it when it is piped on, and keep any line the shell would run a command from."""
    out, end, quoted = [], None, False
    for line in s.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            elif not quoted and ("$(" in line or "`" in line):
                out.append(line)
            continue
        out.append(line)
        m = re.search(r"\b(?:cat|tee)\b[^;|&]*<<-?\s*([\"'\\]?)(\w+)[^|]*$", line)
        if m:
            end, quoted = m.group(2), bool(m.group(1))
    return "\n".join(out)


def segments(s):
    """The simple commands in a line: (program, its words, the files it sends output to)."""
    for part in re.split(r"[;|&\n()`{}]+", s):
        outputs = re.findall(r">+\s*([^\s<>]+)", part)
        words = re.split(r"[\s<>]+", part.strip(" \t\r<>"))
        while words and words[0] in WRAPPERS:
            words = words[1:]
        # --log=PATH, of=PATH and NAME=PATH name a path too
        words = [x for w in words for x in w.split("=") if x]
        if words:
            yield os.path.basename(words[0]), words, outputs


def names_it(word, cwd, protected, removes):
    """The protected path a word stands for, after wildcards. With `removes`, a parent folder counts."""
    found = [word]
    if re.search(r"[*?\[]", word):
        found += glob.glob(os.path.join(cwd, word), include_hidden=True)[:2000]
    for f in found:
        g = hit(f, cwd, protected)
        if not g and removes:
            g = next((g for g in protected if inside(g, full(f, cwd))), None)
        if g:
            return g
    return None


def shell_reason(command, cwd, protected):
    here, text = cwd, tidy(command)
    # `echo PATH | xargs rm` names the path in one command and removes it in the next
    piped = "xargs" in text
    if re.search(r"\b(import|from)\s+commitments\b|\bcommitments\.\w+\s*\(", text):
        return RULING
    for program, words, outputs in segments(text):
        names = [re.sub(r"\.py$", "", os.path.basename(w)) for w in words]
        if GATE & set(names) and program not in READERS | {"git"} and (
                "release" in words or any(w.startswith("--rel") for w in words)):
            return "BROKEN: a release is a person's yes, so Claude cannot log one."
        for i, name in enumerate(names):
            verb = next((w for w in words[i + 1:] if not w.startswith("-")), "")
            if name == "commitments" and program not in READERS | {"git"} and any(r.startswith(verb) for r in RULINGS if verb):
                return RULING
        if program in ("cd", "pushd"):
            here = full(words[1], here) if len(words) > 1 else os.path.expanduser("~")
            continue
        # Checking an answer or counting the log only reads. --log writes, and --run runs something else.
        checks = re.fullmatch(r"python[\d.]*|gate\.py|ktc\.py", program) and {"gate", "ktc"} & set(names[:2]) and not any(w.startswith(("--l", "--ru")) for w in words)
        # Running a program is not changing it, even one kept in a protected folder.
        script = next((i for i, w in enumerate(words[1:], 1) if not w.startswith("-")), 0)
        runs = script and re.fullmatch(r"python[\d.]*", program) and words[script].endswith(".py")
        look = outputs if (program in READERS or checks) and not piped else [
            w for i, w in enumerate(words) if not (runs and i == script)] + outputs
        if any(re.search(r"KTC_(RECORDS|GATE_LOG|COMMITMENTS)", w) for w in look):
            return changed("named in KTC_RECORDS, KTC_GATE_LOG or KTC_COMMITMENTS")
        for g in protected:  # also finds a path stuck to other text, as in `sort -oPATH`
            if re.search(re.escape(fold(g)) + r"(?![\w-])", fold(" ".join(look))):
                return changed(g)
        removes = piped or bool(REMOVERS & {os.path.basename(w) for w in words}) or (
            program == "find" and any(w in ("-delete", "-exec", "-execdir") for w in words))
        goes = words[1:-1] if program == "mv" else words[1:]
        if program == "git" and "clean" in words:  # deletes files it does not name
            look, goes, removes = words + ["."], ["."], True
        for place in {cwd, here}:
            for w in look:
                g = names_it(w, place, protected, removes and w in goes)
                if g:
                    return changed(g)
    return None


RULING = "BROKEN: whether a promise was kept is a person's call, so Claude cannot rule on one. Offer proof instead."


def changed(path):
    return f"BROKEN: this could change the gate's own files ({os.path.basename(path)})."


def reason(tool, tool_input, cwd, protected):
    """Why this call may not run, or None."""
    cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
    # Both the name a path was given and the place it leads to are protected.
    given = [os.path.abspath(os.path.expanduser(str(p))) for p in protected]
    protected = list(dict.fromkeys(given + [os.path.realpath(p) for p in given]))
    if tool == "Bash":
        return shell_reason(tool_input.get("command", ""), cwd, protected)
    if tool in FILE_TOOLS:
        paths = [tool_input.get(FILE_TOOLS[tool])]
    elif tool.startswith("mcp__"):
        paths = [unquote(re.sub(r"^file://(localhost)?", "", v)) for k, v in strings(tool_input)
                 if v and len(v) < 2000 and "\n" not in v and ("/" in v or "\\" in v or PATH_KEY.search(k))]
    else:
        return None
    for p in paths:
        g = hit(p, cwd, protected) if isinstance(p, str) and p else None
        if g:
            return changed(g)
    return None
