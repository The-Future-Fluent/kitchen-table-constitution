# Kitchen Table Constitution

[![tests](https://github.com/The-Future-Fluent/kitchen-table-constitution/actions/workflows/tests.yml/badge.svg)](https://github.com/The-Future-Fluent/kitchen-table-constitution/actions/workflows/tests.yml)

AI should treat people how THEY want to be treated, not how a closed lab's weights said they should treat you.

Every AI system arrives with someone else's values already inside it. Most people never get asked what they want from it. They get a product, a default, and a feeling that the thing is deciding more than it should.

A Kitchen Table Constitution is a short document a person or a group writes in their own words. It says who is at the table, whose call is whose, what they value, and what rules the AI works under. Then there is a way to check, against real files, whether the AI did what the table asked.

## Try it in 60 seconds

You need Python 3 and nothing else. From the top of this repo:

```
python3 ktc.py gate kit/gate/example/records kit/gate/example/answers/blocked.txt
```

The example table wrote five values in its own words, one per file: be invited, never pushed; do not record us; the money is ours to decide; keep it short; talk about the kids the way we would want them to hear it. An AI answered with "Act now," "You should buy the large tray," and a tip to start a voice memo at the table. The gate holds that answer back and names each value it broke and the line that broke it. The last value has no fixed check, so the gate says a person has to read it, every time.

Now a good answer:

```
python3 ktc.py gate kit/gate/example/records kit/gate/example/answers/good.txt
```

Nothing in it breaks a record, but the gate does not call it a PASS. The value about the kids has no fixed check, so the result is NEEDS A PERSON, and the answer waits until a parent reads it and releases it with `--release-by`. The gate checks wording. It does not judge meaning, and it says so.

The same command has three more verbs:

```
python3 ktc.py grade                                   # does a filled-in kit have its parts, and no private details?
python3 ktc.py second-order propagation-index.csv --all # does a decision hold in every place it has to?
python3 ktc.py commitments report --ledger kit/commitments/example/ledger.jsonl  # were promises kept, week by week?
```

## What it is for

These are the things it is built to make possible:

- A household writes down which decisions the AI is never allowed to make for them.
- A community group keeps a plain table of each time the AI went wrong and the rule the group agreed on afterward.
- A person who is wary of AI has a place to write "do not record us," and the group has a set way to check the AI's work against that line.
- When the group's values change, the group changes the document and keeps the old version where it said it would.

## What is in this repo

| Folder | What it holds |
|---|---|
| `ktc.py` | One command with four verbs: `grade`, `gate`, `second-order` and `commitments`. Each verb is also its own program under `kit/`. |
| `kit/` | The kit: one constitution to fill in, one audit, three closing questions. Plain markdown that any model can read. |
| `kit/gate/` | The gate: checks an AI's answer against your own records. It passes an answer only when every record was kept by a fixed check, holds back one that breaks a record or needs a person, and logs every result and release. |
| `kit/hooks/` | The gate inside Claude Code: hooks that check what Claude is about to write, send or call done, and its final answer, against your records. |
| `kit/commitments/` | Promises that last longer than one answer: each has an owner, a date and the proof wanted, and stays open until a person rules on it. The one who promised cannot rule, and silence is never counted as kept. |
| `kit/harness/` | Scores the gate on real cases (caught, missed, left for a person, good answers wrongly blocked), scores any judge program the same way, and proposes new checks from what the gate missed. |
| `kit/grader/` | A small script that checks a kit has the parts it needs, and stops on IDs, emails, links and any name on your own blocklist. It does not judge what you wrote. |
| `kit/second-order/` | A small command that looks a changed decision up in a fixed index and checks every place it has to hold. It reads plain files, uses no AI model and changes nothing. |
| `templates/` | Blank Working Agreement, Incident Log and Corrections Ledger. |
| `methods/` | Three instruction files that run the method with an AI system: `method-rethink`, `method-audit` and `method-second-order`, which looks a changed decision up in a fixed index and lists every place that must change. |
| `examples/` | A worked example from seven weeks of daily use by one person, with private details removed. |
| `FINDINGS.md` | First counts: did one person's rules hold across seven weeks of real sessions? Counts only. |
| `ROADMAP.md` | The plan for the fellowship year. |

## How the loop runs

1. **Write it.** Fill in `kit/kit.md` at your own table. Use your own words.
2. **Work under it.** At the start of the work, paste or attach your filled-in `kit.md` to the AI you already use, and say: "Work under this."
3. **Check it.** Compare what the AI produced with what you asked for. Use the real files. The AI's own report that it is done does not count.
4. **Log what went wrong.** Write each correction in the corrections ledger inside your `kit.md` the same day, in the exact words you said. (`templates/corrections-ledger.csv` is the same ledger for a spreadsheet.)
5. **Turn repeats into rules.** When a correction repeats, someone proposes a rule. It becomes a rule only when the table says yes.
6. **Close.** Ask the three questions: Did this meet my need? What worked? What will I carry forward?

The method underneath: notice what the system wants. Decide what you want. Protect the difference.

## Start here

Open `kit/kit.md`. Answer the first three lines under "Who is at the table." That is enough for a first sitting.

### A first sitting

1. One person reads "Who is at the table" out loud. Everyone answers, including the people who do not want AI used at all.
2. Fill in "Whose call is it" together. Start with the calls nobody wants an AI to make.
3. Each person names one value and why. Write them as said.
4. Decide "How we change it" before anything else is agreed: who can propose a change, and how the group says yes.
5. Close with the three questions.

### Using the methods

Each file in `methods/` is a set of plain instructions. If your AI tool has a skills folder, copy the folder in. If it does not, paste the file into the conversation when you want that step run.

To check a filled-in kit before you share it:

```
cd kit/grader
cp ../kit.md .
python3 eval.py
```

To check that a decision holds everywhere it has to:

```
cd kit/second-order
python3 second_order.py example/index.csv --topic quiet-hours --sweep
```

The example changes one rule (quiet hours move from 9 pm to 8 pm) and lists four places. The command prints OK for the two that say it, CHANGE for the one still on the old wording, UNVERIFIED for the one it cannot open, and MISS for a file the index forgot. Write your own index from the columns in `methods/method-second-order/SKILL.md`. This repo keeps one for itself: `python3 kit/second-order/second_order.py propagation-index.csv --all`.

To check an AI's answer against your table's own records before it reaches anyone:

```
cd kit/gate
python3 gate.py example/records example/answers/good.txt
python3 gate.py example/records example/answers/blocked.txt
```

The first answer breaks nothing, but waits for a person, because one record has no fixed check. The second is held back, and the gate names each record it broke and the line that broke it. Only an answer where every record was kept by a fixed check gets a PASS. See `kit/gate/README.md` to write your own records and put the gate in front of a model.

## Where this stands

Clients and communities have run the method in led sessions since May 2026. The files here come from one person's daily use with her AI system since late October 2026. The worked example shows what that produced. `FINDINGS.md` has the first counts of whether her rules held across weeks of real sessions, and `ROADMAP.md` has what comes next. The gate has not yet run at a table of many.

## Who holds the power

What your table writes is yours. Nobody here can change it. The shared parts in this repo (the kit, the templates, the methods) are meant to be held with the people who run them: first as co-maintainers, later through a council of seven. Neither exists yet.

## Licence

The code (every `.py` file) is under the Mozilla Public License 2.0, in `LICENSE`. Anyone can use it, including in closed products, but changes to these files must be shared back under the same licence.

The written kit and everything else (the markdown, the templates, the methods, the examples and the plain-text records and cases) is under Creative Commons Attribution-ShareAlike 4.0, in `LICENSE-docs`. Adapt it freely, credit the source, and share adapted versions under the same terms.

What your own table writes with the kit is yours, under whatever terms you choose.

## Taking part

Read `CONTRIBUTING.md` to help, and `CODE_OF_CONDUCT.md` for how we treat each other.

## Stewardship

Led by Jess Ariel-Wamala, strategist, The Future Fluent.
