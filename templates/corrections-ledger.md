# Corrections Ledger

Every time a person corrects the AI, it goes here the same day. Rows are only added, never edited or removed. A correction left in a chat is read once and forgotten. A ledger can be counted, and a pattern that repeats becomes a rule.

`corrections-ledger.csv` holds the same columns for a spreadsheet.

| Date | Workstream | What we said (exact words) | What the AI had done (one plain line) | Pattern | Rule it touches | Promoted to a rule? |
|---|---|---|---|---|---|---|
| | | | | | | |

## Patterns

Pick one for each row. Add your own when none fits.

- acted without reading the source
- edited without reading the current version
- unverified claim
- hid or skipped an access failure
- guessed instead of asking
- wrong frame or assumption
- safety or security
- tool limit
- other

## The weekly pass

Once a week:

1. Read the rows where "Promoted to a rule?" is blank.
2. Group them by pattern.
3. For any pattern with two or more rows, draft one proposed rule.
4. Show the table the exact text. The table says yes or no.
5. Mark each row "yes" or "no" with the date.

On the second time the same correction is made, name what would make it stick: a setting, a required field, a scheduled check. A note alone has not held.

## What to count

- Corrections per week.
- How many rows repeat an earlier pattern.
- How often each rule is used. Each use is a time the AI could have led you astray.
