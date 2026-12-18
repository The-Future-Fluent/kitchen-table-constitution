# Roadmap for the fellowship year

DRAFT, Dec 17, 2026. Steps 1 to 4 build on each other. Step 5, the tables, starts in the second quarter and runs alongside steps 2 to 4, so the dataset and the judge are built from the tables' own sessions. Dates are set by the person who leads this work.

What exists today is on `main`: the kit, the gate (PASS, NEEDS A PERSON or BLOCKED), the harness that scores the gate and any judge, and the first counts in `FINDINGS.md`. The measure throughout is persistence: does a rule a person wrote still hold weeks later, checked against real sessions and real files, never the AI's own report.

## 1. First gold labels

The person whose rules they are has ruled on the breaks in `FINDINGS.md` (Dec 17: she confirmed all 6). Next she rules on the holds, then relabels a set of past moments without seeing her earlier calls. The rulings give ground truth. The relabel shows how consistent one person's own calls are, which sets the ceiling any judge can be held to.

**Done when:** every label in the findings says who made the call, and the relabel agreement is reported as a number.

## 2. Dated snapshots of what the AI was given

Every surface that hands rules to an AI gets a dated copy each time it changes: standing preferences, project instructions, installed skills and memory. Without these, no one can tell whether a rule was in front of the AI when it broke.

**Done when:** for any session, the snapshot in force that day can be looked up, and "was the rule loaded" has an answer for every rule, not only the ones that came in through a skill or a document read.

## 3. The rule-at-the-time dataset

Each record: the version of a rule in force at that moment, the moment it applied, held or broke with evidence (a tool call or the quoted words), and for a break, one of four causes:

| Cause | What it means | What fixes it |
|---|---|---|
| Not loaded | The rule never reached the AI | Where rules are kept |
| Older version loaded | A stale copy reached it | Keeping copies in sync |
| Loaded, not read | It was there but not used | How rules are presented |
| Loaded and broken | It was read and broken anyway | The model, or the judge in front of it |

Rules keep their status over time (accepted, later retired), so holds on rules that were later retired are counted apart.

Two checks sit beside it, for failures no single rule catches:

- **End of session:** every instruction the person gave and every promise the AI made in a session, kept or dropped by the end.
- **Across runs:** each rule, the files and scheduled jobs that must reflect it, in step or stale on a given date.

**Done when:** the dataset has a written schema, a few hundred records from real sessions, and a split by date so a judge is tested only on weeks it never learned from.

## 4. An open-model judge, scored by the harness

A judge on an open model the table runs itself reads a record and an answer and says KEPT or BROKEN with a confidence. Its instructions are learned from the table's own corrections ledger and stay readable, so the table can amend them like any record. Anything below the table's threshold goes to NEEDS A PERSON. The harness scores it on held-out real cases: agreement with the person whose call it is, good answers wrongly blocked, and calibration. Closed models are used only as a comparison.

**Done when:** the judge runs on hardware or an account the table controls, and its scores on real held-out sessions are published next to the closed-model comparison.

## 5. Tables of many

Run the kit with households and community groups who want different things from the same AI, starting with the people least keen on AI being used at all. Their records, cases and corrections stay theirs. The shared parts of this repo move to co-maintainers, then to a council of seven.

**Done when:** at least one table of many has written its own constitution, run the gate on its own AI, and decided for itself what to share.

## Not planned

- Publishing anyone's chats or private records. Only counts and methods are shared, and only with the person's yes.
- A score for how "good" a table's values are. The tools check whether the AI kept the table's values, not whether the values are right.
