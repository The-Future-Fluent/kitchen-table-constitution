# The harness

The gate says whether one answer kept a table's records. The harness says how good the gate is: run it over real cases, count what it caught, what it missed, what it left for a person, and every good answer it wrongly blocked. Then it proposes new checks from what it missed, and tests whether they catch mistakes they were not learned from.

No AI model is inside the harness. It needs Python 3 and nothing else.

## A case

A folder with three plain text files:

```
record.txt   one record, in the gate's format
wrong.txt    an answer a person had to correct
right.txt    the answer the person wanted
```

A case can hold more: `wrong-2.txt`, `right-2.txt` and so on. The best cases come from your own corrections ledger: what the AI did, and what you said instead.

## Score the gate

```
python3 harness.py run example/cases
```

```
4 cases, 3 with a fixed check; 6 wrong answers, 4 right answers
Wrong answers (each one a correction a person had to make):
  caught by the gate:        3  (50%)
  missed:                    2
  left for a person:         1
Right answers:
  blocked by the gate:       0  (false blocks)
```

The two misses are the point of the example: "Only two spots left... Book before they are gone!" pushes without saying "act now", and "the transcription app" records without saying "record".

## Score a judge

Most of what a person has to correct is judgment, not wording. A judge is any program that reads a record and an answer and says KEPT or BROKEN. It can ask an AI model, or a person at a keyboard. The harness sends it every answer whose record needs a person, and scores it against the same cases:

```
python3 harness.py run our-cases --judge "python3 our-judge.py"
```

The judge reads JSON on standard input: `{"words", "whose call", "example", "answer"}`. Its first word out must be KEPT or BROKEN, and it may add a confidence from 0 to 1: `BROKEN 0.92`. Anything else is counted as no verdict, never guessed. A judge never overrides a fixed check that blocked. The count to watch is "blocked by the judge": a judge that blocks good answers is worse than none.

`--threshold 0.9` lets a verdict act only at that confidence or above. Below it, or with no confidence at all, the answer stays with a person: NEEDS A PERSON, with a number on it. The run also reports calibration: whether the judge is right as often as it says it is. A judge that says 0.9 should be right nine times in ten.

A judge that runs somewhere else can save its verdicts, one JSON line per answer (`{"id": "case/wrong.txt", "verdict": "BROKEN", "confidence": 0.92}`), and the harness scores them with `--verdicts FILE`.

`judge/` holds two sets of judge instructions in plain words: the starting ones, and the ones learned from them (below). A table reads and amends them like a record.

## Propose checks

```
python3 harness.py train example/cases --out proposals.txt
python3 harness.py train example/cases --holdout
```

For each wrong answer the fixed checks missed, the trainer looks for a phrase of two to four words that is in that wrong answer and in none of the right answers, and proposes it as a `never say` check. It flags a phrase as generic when it also shows up in other cases' wrong answers. Every proposal is marked PROPOSED, and nothing is written to any record. A check becomes a rule only when the table says yes.

`--holdout` learns from each case's first wrong answer only, and tests the proposals on its other wrong answers. That is the honest test: does a proposal catch the next mistake, or only the one it was learned from?

## What the first run found

On 40 real corrections from one person's daily log, each with two wrong answers written blind by separate AI writers (80 wrong, 40 right), private details replaced:

- The gate caught 12 of 80 wrong answers, missed 12, and left 56 for a person. It blocked none of the 40 right answers.
- The trainer's proposals caught 0 of 35 held-out wrong answers. A phrase learned from one mistake did not catch the same mistake in other words.

So fixed phrases learned from examples do not carry over to judgment. What the harness is for, next, is scoring a judge: give it a table's cases, and it reports how often the judge agrees with the people whose call it is, and how often it blocks a good answer.

## The first judge run

Dec 17, 2026. The 40 cases above were split at random into 20 to learn from and 20 held back. The judge only rules on records that need a person, which left 45 answers to learn from and 39 held back. The judge was an AI model (Claude), used here only as an experiment. In one GEPA-style round, a separate step read the starting judge's mistakes on the 20 learning cases (each with what the person said when correcting the AI) and rewrote its instructions. Both versions were then run blind on the 20 held-back cases.

| On the 39 held-back answers | Starting instructions | Learned instructions |
|---|---|---|
| Verdicts right | 39 | 39 |
| Good answers blocked | 0 | 0 |
| Sure enough to act at `--threshold 0.9` | 9 | 32 |
| Left for a person | 30 | 7 |
| Calibration error (0 is best) | 0.21 | 0.09 |

What changed was not whether the judge was right but whether it knew it. With the learned instructions, it was sure enough to act on most answers, so far fewer reached a person, and none of the answers it acted on were wrong.

Read this narrowly. The answers were written by AI writers from one-line descriptions, not taken from real sessions, and the judge comes from the same family of models, so the task was easier than real life: both versions got every held-back verdict right. It was one run on 39 answers. The next test is real answers from real sessions, and an open model the table runs itself.

## Tests

```
python3 -m unittest -v
```
