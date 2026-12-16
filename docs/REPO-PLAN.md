# Repo plan and scrub report

Private until its author says otherwise. This page is the one-page plan for what goes in the repo, and the record of what was removed.

## What is in (approved Dec 16, 2026)

| Piece | Where | Source |
|---|---|---|
| The kit: constitution, audit, three closing questions | `kit/kit.md` | Dec 5 seed, plus one example rule row and one example ledger row |
| Grader | `kit/grader/eval.py` | Dec 5 seed, unchanged |
| Blank templates | `templates/` | The shape of the Working Agreement, Incident Log and Corrections Ledger in daily use, with every entry removed |
| Method skills | `skills/` | Three method skills, rewritten so they name no person, file or tool. `method-second-order` was added later on Dec 16, 2026, on the author's call |
| Second-order command | `kit/second-order/` | New on Dec 16, 2026, on the author's call: the `method-second-order` lookup as a command, with an example index and 24 tests. `propagation-index.csv` is this repo's own index |
| Worked example | `examples/` | Counts and four incidents from the live log, with people, clients, places and file names removed |
| README | `README.md` | First draft |

## What was left out, and why

| Left out | Why |
|---|---|
| The seed blocklist of hashed names | A hash of a short name can be guessed. The repo ships an empty one. |
| The held-out test cases | They are kept outside the repo so a kit cannot be tuned to them. |
| The agent loop from the Dec 5 seeds (`program.md`) | Never run, its attribution is unchecked, and it is a feature beyond "package what exists." It stays in the seed folder. |
| Every document ID, link, client, venue and person from the source documents | Private. |
| The other skills in daily use (handoff, incident write-up, session sweep) | Outside the approved scope: package what exists, no new features. |
| Any licence | Not chosen yet. See `LICENSE-PENDING.md`. |

## Checks run on Dec 16, 2026

- Grader on `kit/kit.md`: score 1.0000, 64 lines. The Dec 5 seed scored 0.8889 (two example-row checks failed).
- Name and ID scan across every file: two hits, both intended (the author credit in the README and a model-name check inside the grader). No document IDs, links, emails, clients or other people.
- A separate read-only audit ran on Dec 16. Its findings were applied in the second commit.
- `skills/method-second-order/SKILL.md`, added later on Dec 16: name and ID scan run on the file, no hits. It was not part of the read-only audit.
- `kit/second-order/`, added Dec 16: 24 tests pass (`python3 -m unittest` in that folder). The command run on this repo's own index reports every row OK. Not part of the read-only audit.

## Open before this repo is public

1. Licence.
2. README: author's edit.
3. The five starting rules in `templates/working-agreement.md` are close to the author's own standing rules. Keep, reword or cut.
4. The worked example is drawn from one person's real incidents. Her read, line by line, before it is public.
5. A second reader who was not part of the build runs the kit from the README alone.
