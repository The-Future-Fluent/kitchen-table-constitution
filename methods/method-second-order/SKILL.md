---
name: "method-second-order"
description: "Run whenever a core document changes (the record of decisions, the constitution, a style guide, a playbook, a skill) or the person asks where a change propagates: look the change up in the propagation index and list every place that must change."
---

# method-second-order

A decision is made in one place and has to hold in many. A rule changes in the record of decisions, and the constitution, a style guide, three instruction files, a spreadsheet header and a scheduled task all still say the old thing.

What goes wrong: the list of places is rebuilt from memory each time, so a place is missed; a place is marked fine because it "probably" matches; the AI reports a change as applied when one layer still says the old rule.

What works: a fixed index that is the list. One row per place. The lookup is the floor: every row is checked, none skipped. Judgment only adds rows; it never replaces the lookup.

## The index (one home)

One table, kept where the group keeps its working files: a spreadsheet tab or a plain text file. One row per place a decision has to hold. Columns:

| Column | What goes in it |
|---|---|
| Topic key | A short name for the subject, so one change can be matched to its rows |
| Layer | Where the place sits, in the order changes are carried: record of decisions, constitution, style guide, playbooks, skills, sheets, files, public pages, routines |
| Place | The document and section, sheet and column, or file |
| What it must say | One short line. The rule itself stays in its source |
| Find it | Exact search text, so the place can be found and checked without guessing |
| Edit route | How a change is made there: edit in place, a proposed line, or a new version |
| Whose edit | The person or role whose words these are |
| Last verified | The date someone last checked the real thing |
| Notes | Anything a new reader needs |

An example row:

| Topic key | Layer | Place | What it must say | Find it | Edit route | Whose edit | Last verified |
|---|---|---|---|---|---|---|---|
| quiet-hours | skills | The weekly-summary instruction file, step 3 | No messages are sent after 8 pm | "after 8 pm" | Proposed line | The person who wrote the file | 2026-12-16 |

For plain files, `kit/second-order/second_order.py` runs steps 3 to 5 as a command: it takes the index and a topic and prints OK, CHANGE or UNVERIFIED for each place, and MISS for a file the index does not list. Its index adds one column, Old text: the wording that must be gone.

## When it runs

Before calling any of these done, run this without being asked:

- a decision is written or changed in the record of decisions;
- the constitution, a style guide or a playbook is edited;
- an instruction file or a scheduled task's instructions change;
- the person asks "where does this propagate" or asks for second-order effects.

If another step changes a rule (an incident write-up, a rethink, an audit), it runs this before it says "applied".

## Steps

1. **Name the change** in one line, with the person's words quoted and the decision entry if one exists.
2. **Pick topic keys.** Read the whole index, every run. Match the change to existing keys. A change can hit several. If none fits, make a new key and say so.
3. **Look up.** Take every row with those keys. That list is the floor.
4. **Check each place against the real thing**, using the Find-it text: read the section, the column, the file. Mark each row: OK (already says it), CHANGE (exact before and after line), or UNVERIFIED (could not open; say what was tried). Never mark OK from memory.
5. **Look for misses.** Search the same Find-it text across the other core documents and instruction files. Any hit not in the index becomes a new row. Report it as added. The index only grows by evidence.
6. **Route each CHANGE** by its Edit route and Whose edit:
   - a working document the AI drafted: edit in place, show before and after, read it back;
   - a layer the group has agreed to change only by an explicit call (the constitution, a style guide, instruction files): only with that call, logged in the record of decisions;
   - a person's own words: give them the exact line. Never overwrite.
7. **Write it where it shows.** The decision entry lists "Carried into" and "Not yet carried into", naming every row by place. The index gets a new Last verified date for each row checked.
8. **Report** in one table: place, status (OK, CHANGED, line given, UNVERIFIED), before and after. Then: rows added to the index, sources read (N of M), assumptions.

## Don't

- Skip a row because it "probably" matches.
- Decide a change that is the person's call, or rewrite their words.
- Rebuild the list from memory when the index exists. If the index cannot be opened, say so and stop.
- Copy rule text into the index beyond the short "What it must say". The source holds the rule.
