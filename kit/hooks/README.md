# The gate inside Claude Code

These hooks put the gate between Claude Code and the world. Before Claude writes a file, sends something through a connector or marks a task done, the gate reads the words it is about to write and checks them against your records. When Claude finishes its turn, the gate reads the final answer.

| Result | Before an action (PreToolUse) | The final answer (Stop) |
|---|---|---|
| **PASS** | Nothing changes. Claude Code's own permission rules apply as usual. | Nothing changes. |
| **NEEDS A PERSON** | Claude Code asks you before the action runs, and says which record needs you and whose call it is. Saying yes is the release, and the log records it under the name you set with `--person`. | You are told which records need you to read the answer. Log your release with `gate_hook.py release --by NAME`. |
| **BLOCKED** | The action does not run. Claude is told which record broke, on which line, and with which words. | Claude is sent back once to rewrite the answer. If the rewrite still breaks a record, you are told, and the log says BLOCKED. |

Every result goes to the gate's log, in the same format as `gate.py --log`. The log holds results, never the words that were checked. No AI model is inside the hooks. They need Python 3 and nothing else.

## What it checks

| Claude Code tool | Words the gate reads |
|---|---|
| `Write` | the whole file |
| `Edit`, `MultiEdit` | only the new text, never the text it replaces |
| `NotebookEdit` | the new cell |
| `mcp__…` (connectors: email, Slack, docs) | every piece of text in the call, leaving out ids, paths and links |
| `TodoWrite`, `TaskUpdate` | only items being marked done: a "done" claim |
| The final answer | the last thing Claude says in the turn |

Connector calls that only read, such as a mail search, are checked too, because the matcher catches every `mcp__` tool. If that gets in the way, list only the tools that send in the matcher, such as `mcp__Gmail__send_message`. Claude Code's own reads, searches and other tools are left alone and not logged. `Bash` is not checked by default because shell commands are full of words that are not speech; add `Bash` to the matcher if you want it.

## Set it up

1. Put this repo somewhere on your computer. The example below assumes `~/kitchen-table-constitution`.
2. Make a folder for the records you want Claude Code held to, such as `~/.ktc/records`, and write them the way the [gate's README](../gate/README.md#a-record) says. `example/records/` has four to start from.
3. Copy the `hooks` block from [`settings.example.json`](settings.example.json) into your **user** settings, `~/.claude/settings.json`. If that file already has a `hooks` block, add these three entries to it rather than replacing it. Change `YOUR NAME` to the name you want logged when you say yes.
4. Start Claude Code and run `/hooks` to see the three hooks listed.

Put the hooks in user settings, not in a project's `.claude/settings.json`: Claude Code ignores hooks in a project folder it has not been told to trust.

To try it, ask Claude to write a note that says "Act now, limited time!" The example records block it, and Claude is told why. Then count what the log holds:

```
python3 ~/kitchen-table-constitution/kit/gate/gate.py --report ~/.ktc/gate-log.jsonl
```

To turn the gate off, remove the three entries from `~/.claude/settings.json`.

## Write records for what Claude Code does

The hooks check every file Claude writes, including code, so a record has to make sense there too:

- `never say:` works well: a phrase you never want written or sent.
- `must say:` and `must say one of:` apply to every file, edit and message, so almost every edit would break them. Keep those for records you use with `gate.py` on answers only.
- `no longer than:` applies to each file and each edit. A limit of 150 words will block most files.
- A record with `check: needs a person` makes every checked action wait for you, until there is a judge that can read meaning. That is honest, and it is a lot of prompts. Start with the fixed checks, and add judgment records when you are ready to read each one.

## What it does not do

- It checks wording, not meaning. Until a judge model is plugged in, every record that needs judgment returns NEEDS A PERSON.
- The Stop hook cannot take back words already on the screen. Claude Code shows the answer as it is written, so for a final answer the gate can send Claude back to fix it and tell you, but it cannot hide it. Actions are different: a held action has not run.
- A yes at the prompt is logged under the `--person` name. The gate does not know who pressed the key.
- If the records cannot be read, the PreToolUse hook blocks the action rather than let it through unchecked, and the example settings block the action if the hook itself fails to run (`"onFailure": "block"`).
- A hook that answers PASS does not approve anything. It only stays out of the way.

## Options

```
python3 gate_hook.py pre     --records DIR --log FILE [--person NAME]
python3 gate_hook.py post    --log FILE [--person NAME]
python3 gate_hook.py stop    --records DIR --log FILE
python3 gate_hook.py release --log FILE --by NAME
```

`--records` can also come from `KTC_RECORDS`, `--log` from `KTC_GATE_LOG` (default `~/.ktc/gate-log.jsonl`) and `--person` from `KTC_PERSON`. A held action's details wait in `FILE.pending.json` until it runs.

## Tests

```
python3 -m unittest -v
```

The tests send the same JSON Claude Code sends and read what the hooks print back.
