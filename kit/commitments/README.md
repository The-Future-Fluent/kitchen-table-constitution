# Commitments: promises that last longer than one answer

The gate checks one answer at a time. A promise lasts longer: "I will open every source before I plan", "the draft is with you by Friday". An AI can say that, mean it, and be gone by the next session. Nothing is left to hold it to.

This keeps each promise in a ledger until a person rules on it, however many sessions or weeks that takes.

```
cd kit/commitments
python3 commitments.py report --ledger example/ledger.jsonl
```

The example is eight promises over four invented weeks at one table. One has proof but no ruling, so the report counts it as past due and never ruled.

## A commitment

Every commitment has four parts, and the program refuses one that is missing any:

- **who** is promising (`--by`)
- **whose call** it is whether it was kept (`--to`). Never the same as who promised.
- **a date** (`--due`), as `2027-01-15` or `+7` for seven days from today
- **the proof wanted** (`--proof`): what will show it was kept

```
python3 commitments.py promise "Open every source on the list before proposing a plan" \
    --by "the assistant" --to "the parents" --due +7 \
    --proof "the list, with each source marked opened or could not open"
```

## What happens to it

| Step | Who can do it | Command |
|---|---|---|
| Promise | anyone | `promise` |
| Offer proof | anyone | `proof c3 --note "what was done" --file PATH` |
| Rule it kept, broken or dropped | a person at a terminal, with their ruling phrase. Never the one who promised. | `kept c3 --by NAME`, `broken`, `dropped --why "..."` |

Proof is not a ruling. A commitment with proof is waiting for a person, and stays that way until one rules.

**Silence is not kept.** A commitment past its date with no ruling is OVERDUE, and the report counts it as past due and never ruled. The date does this, so nobody has to remember to check.

`kept c3 --by NAME --again 7` rules it kept and makes the same promise again, due in seven days. Use that for a promise that is meant to go on.

## The ruling phrase

The first time a person rules, they choose a phrase. They type it each time they rule. It is never stored, and every ruling is signed with it.

That is what stops the one who did the work from marking its own work kept:

- With no terminal, the program refuses to rule at all. An AI's shell tool has none.
- A ruling written straight into the ledger file by a name with no phrase is refused the moment the ledger is read.
- A ruling written into the file under a name that has a phrase counts only until that person next types it. Then it is found, struck out for good, and the person is told. `verify --by NAME` checks any time.

## Across sessions

`remind` is a Claude Code SessionStart hook. At the start of every session it puts each open commitment in front of Claude, with what proof is wanted, and tells you when something is overdue or waiting for your ruling. [`../hooks/settings.example.json`](../hooks/settings.example.json) has it set up, next to the gate.

The same hooks stop Claude from ruling by shell command and from writing to the ledger file.

## Over weeks

```
python3 commitments.py due       what is open, waiting or overdue
python3 commitments.py report    kept, kept late, broken and never ruled, by the week each was due
python3 commitments.py verify    was a row or a proof file changed?
```

`report` ends with a seal: the number of rows and a short fingerprint. Write it down where no program can change it. `verify --seal N:FINGERPRINT` later shows whether those rows are still as they were.

Each row carries its own fingerprint and the fingerprint of the row before it. A row changed, added or removed by hand is found the next time any command reads the ledger, and every command refuses until that is dealt with. When you offer a file as proof, its fingerprint is recorded, and `verify` says if the file was changed or is gone.

The ledger is `~/.ktc/commitments.jsonl` unless you name another with `--ledger` or `KTC_COMMITMENTS`. The example's ruling phrase is `kitchen table`, so you can try `verify --by "the parents"` on a copy.

## What it does not do

- It does not judge whether a promise was kept. A person does. The program keeps the promise, the proof and the ruling, and counts.
- It does not know who is typing. A ruling proves someone knew the phrase, so do not type it where an AI can read it: not in a chat, not in a file.
- It cannot spot a forged ruling until the person next types their phrase. Until then the forged ruling counts.
- It cannot stop someone who can change files from rewriting the whole ledger from the first row. The seal, written down elsewhere, shows that it happened. A person's phrase will also stop working, which is the other sign.
- A forgotten phrase cannot be recovered or reset. Start a new ledger and keep the old one.
- It does not catch a promise made only in conversation. A promise counts when it is in the ledger.
- The ledger holds the words of each promise and each note. Keep it as private as they are.

Exit status: 0 fine, 1 something is overdue or was changed, 2 could not run, 3 something waits for a person.

## Tests

```
python3 -m unittest -v
```
