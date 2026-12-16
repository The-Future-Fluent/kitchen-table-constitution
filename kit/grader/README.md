# The grader

`eval.py` checks that a `kit.md` still has every part it needs before you share it. It prints a score from 0 to 1 and lists each check that failed. It checks shape, not content: a kit with every answer left blank can still score 1.

## Run it

```
cp ../kit.md .
python3 eval.py
```

It needs Python 3 and nothing else.

## What it checks

- The kit has its parts: who is at the table, whose call is it, values with a why, rules with a why and a status, how the group changes it, the audit, the ledger, the incident log, and the three closing questions word for word.
- There is one filled-in rule row and one filled-in ledger row, so a new reader can see what a row looks like.
- The writing is plain: short sentences, a reading level of grade 7 or below, and nothing written for one AI model only.

## The privacy gate

If the gate fails, the score is 0. It fails when the kit holds:

- a name on your blocklist
- a long ID-shaped string
- an email address
- a web link

`blocklist.sha256` ships empty. To block a name without writing it down anywhere, add its SHA-256 hash, one per line. Use lower case, and one, two or three words:

```
printf '%s' "the name" | shasum -a 256
```

With an empty blocklist the gate cannot catch a name. Keep your own blocklist out of any public copy of this repo. A hash of a short name can be guessed.

