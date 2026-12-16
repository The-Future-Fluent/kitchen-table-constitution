# Repo plan and scrub report

Private until its author says otherwise. This page is the one-page plan for what goes in the repo, and the record of what was removed.

## What is in (approved Dec 16, 2026)

| Piece | Where | Source |
|---|---|---|
| The kit: constitution, audit, three closing questions | `kit/kit.md` | Dec 5 seed, plus one example rule row and one example ledger row |
| Grader and its loop | `kit/grader/` | Dec 5 seeds, unchanged |
| Blank templates | `templates/` | The shape of the Working Agreement, Incident Log and Corrections Ledger in daily use, with every entry removed |
| Method skills | `skills/` | The two installed method skills, rewritten so they name no person, file or tool |
| Worked example | `examples/` | Counts and four incidents from the live log, with people, clients, places and file names removed |
| README | `README.md` | First draft |

## What was left out, and why

| Left out | Why |
|---|---|
| The seed blocklist of hashed names | A hash of a short name can be guessed. The repo ships an empty one. |
| The held-out test cases | They are kept outside the repo so the loop cannot be tuned to them. |
| Every document ID, link, client, venue and person from the source documents | Private. |
| The other skills in daily use (handoff, incident write-up, session sweep) | Outside the approved scope: package what exists, no new features. |
| Any licence | Not chosen yet. See `LICENSE-PENDING.md`. |

## Checks run on Dec 16, 2026

- Grader on `kit/kit.md`: score 1.0000, 64 lines. The Dec 5 seed scored 0.8889 (two example-row checks failed).
- Name and ID scan across every file: three hits, all intended (the author credit in the README, a model-name check inside the grader, and the attribution in `program.md`). No document IDs, links, emails, clients or other people.
- `program.md` has not been run. Nothing in this repo was produced by that loop.

## Open before this repo is public

1. Licence.
2. README: author's edit.
3. The attribution at the top of `kit/grader/program.md` has not been checked against its source.
4. The worked example is drawn from one person's real incidents. Her read, line by line, before it is public.
5. A second reader who was not part of the build runs the kit from the README alone.
