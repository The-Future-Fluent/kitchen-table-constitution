# Kitchen Table Constitution

AI should treat people how THEY want to be treated, not how a closed lab's weights said they should.

Every AI system arrives with someone else's values already inside it. Most people never get asked what they want from it. They get a product, a default, and a feeling that the thing is deciding more than it should.

A Kitchen Table Constitution is a short document a person or a group writes in their own words. It says who is at the table, whose call is whose, what they value, and what rules the AI works under. Then there is a way to check, against real files, whether the AI did what the table asked.

## What changes for the people who use it

- A household knows which decisions the AI is never allowed to make for them.
- A community group can see, in a plain table, each time the AI went wrong and the rule the group agreed on afterward.
- A person who is wary of AI has a place to write "do not record us" and a way to check that it held.
- When the group's values change, the document changes with them. The old version is kept.

## What is in this repo

| Folder | What it holds |
|---|---|
| `kit/` | The kit: one constitution to fill in, one audit, three closing questions. Plain markdown that any model can read. |
| `kit/grader/` | A small script that checks a kit for the parts it needs and for private details before it is shared. |
| `templates/` | Blank Working Agreement, Incident Log and Corrections Ledger. |
| `skills/` | Two skills that run the method with an AI system: `method-rethink` and `method-audit`. |
| `examples/` | A worked example from seven weeks of daily use by one person, with private details removed. |
| `docs/` | What is in this repo, what was left out, and what is still open. |

## How the loop runs

1. **Write it.** Fill in `kit/kit.md` at your own table. Use your own words.
2. **Work under it.** Give the constitution to the AI you already use, at the start of the work.
3. **Check it.** Compare what the AI produced with what you asked for. Use the real files. The AI's own report that it is done does not count.
4. **Log what went wrong.** Write each correction in the ledger the same day, in the exact words you said.
5. **Turn repeats into rules.** When a correction repeats, someone proposes a rule. It becomes a rule only when the table says yes.
6. **Close.** Ask the three questions: Did this meet my need? What worked? What will I carry forward?

The method underneath: notice what the system wants. Decide what you want. Protect the difference.

## Start here

Open `kit/kit.md`. Answer the first three lines under "Who is at the table." That is enough for a first sitting.

To check a filled-in kit before you share it:

```
cd kit/grader
cp ../kit.md .
python eval.py
```

## Where this stands

The method has run every day for one person since October 2026. The worked example shows what that produced. It has not yet run at a table of many. That is the next piece of work, and it will be done with the communities who run it.

## Who holds the power

The people who use a constitution own it. Nobody here can change what your table wrote. The shared parts in this repo (the kit, the templates, the skills) are meant to pass to the people who run them: first as co-maintainers, later through a steward body.

## Licence

Not chosen yet. See `LICENSE-PENDING.md`.

## Stewardship

Started by Jess Ariel-Wamala at The Future Fluent.
