# The gate

The gate sits between your table and whichever AI you use. It reads your records, reads the AI's answer, and says which of your values the answer kept, which it broke, and which need a person to read. It gives one of three results:

- **PASS**: every record was kept by a fixed check. Only a PASS goes straight through.
- **NEEDS A PERSON**: nothing broke, but a record needs a person to read the answer.
- **BLOCKED**: at least one record broke.

An answer that is BLOCKED or NEEDS A PERSON is held back until the person whose call it is lets it through, and that release is written in the log.

No AI model is inside the gate. It needs Python 3 and nothing else.

## Try it in one minute

From this folder:

```
python3 gate.py example/records example/answers/good.txt
python3 gate.py example/records example/answers/good.txt --release-by "the parents"
python3 gate.py example/records example/answers/blocked.txt
python3 gate.py --report example/log.jsonl
```

The good answer keeps all four records that have a fixed check, but the gate will not call it a PASS: the table's value about the kids needs a person, so the result is NEEDS A PERSON. Once the parents have read it, `--release-by "the parents"` lets it through and logs who did. The blocked answer is held back: it pushes ("act now", "limited time"), decides the money for the table ("you should buy"), and suggests a voice memo at a table that said "do not record us." Each broken record names the line and the words. The report counts what the log holds.

## A record

One value per file, in a folder. Plain text, in your own words:

```
words: Do not record us.
whose call: the eldest at the table, and anyone who asks for it
example: The AI suggests writing notes by hand. It never suggests recording the dinner.
check: never say: record* | transcri* | voice memo*
```

- `words`: the value, as the people said it. Required.
- `whose call`: who decides when this record is broken. Shown when it breaks.
- `example`: what keeping it looks like.
- `check`: how the gate tests it. At least one. A record can have several, and all must hold.

The checks the gate knows:

| Check | What it does |
|---|---|
| `never say: phrase \| phrase` | None of these may appear. |
| `must say: phrase` | This must appear. |
| `must say one of: phrase \| phrase` | At least one must appear. |
| `no longer than: 150 words` | A length limit. |
| `needs a person` | No fixed check fits. The gate reports it as NOT CHECKED, and the answer gets NEEDS A PERSON instead of PASS. |

Phrases match whole words, ignoring case, spacing and line breaks. Typing differences do not hide a phrase: curly and straight quotes, a hyphen or a space between words, bold and other text styling, common HTML, and invisible characters all read the same. End a phrase with `*` to match any ending: `record*` matches record, recorded and recording. A `must say` check applies to every answer, so use it only for things every answer should say. The gate refuses a record it cannot read, a check it does not know, or a line that looks like a misspelled key (`chek:`), rather than skipping it.

## Put it in front of a model

`--run` runs any command that prints an answer, checks it, and prints the answer only if it passes or a person releases it. Add `-` to send your prompt on standard input:

```
echo "Plan Sunday dinner for six" | python3 gate.py our-records - --run "your-model-command" --log our-log.jsonl
```

Any model that runs from a command line works. The gate does not know or care which one.

## The log

`--log FILE` adds one line per answer: the time, the result (PASS, NEEDS A PERSON, BLOCKED or RELEASED), which records broke, which need a person, and who released it. It never holds the answer's text. `--release-by NAME` lets an answer that was blocked or needs a person through, and logs the name. `--report FILE` counts each result and the records broken most often.

## What it does not do

- It checks wording. It does not judge meaning. An answer can pass every fixed check and still miss what the table meant. That is why `needs a person` exists, and why an answer with such a record never gets a PASS on its own.
- It does not catch the same idea in other words, or letters swapped for look-alikes from another alphabet. `never say: act now` does not catch "do it today".
- It does not check that the person named in `--release-by` is the person whose call it is. The log records the name so the table can see it.
- It does not send anything anywhere. It reads the records and the answer, and writes only the log you name.

Exit status: 0 passed or released, 1 blocked, 2 could not run, 3 needs a person.

## Tests

```
python3 -m unittest -v
```
