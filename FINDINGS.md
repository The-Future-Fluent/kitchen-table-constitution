# Findings: do a person's own rules hold over weeks?

One person wrote rules for her AI system after things went wrong, starting in late October 2026. These are the first counts of whether those rules held in her later sessions, checked against the real chats and the AI's real tool calls, never against the AI's own report. The chats are private and are not in this repo. Only counts are here.

Checked Dec 17, 2026, on her claude.ai chat history, Nov 1 to Dec 17 (97 chats).

## 1. One rule, every chat: held 163 times, broke 16

On Nov 3 she set a rule about how the AI reads her documents: use the tool that reads the full text, and use the editor's reader only when an edit follows. Every chat after Nov 3 can be checked by machine, so no sample was needed.

| Across 90 chats after Nov 3 | Count |
|---|---|
| Uses the rule allows (the read was followed by an edit to the same document) | 163 |
| Uses that broke it (read only) | 16 |
| … of those, in chats that had loaded the instructions carrying the rule | 9 |
| … in chats that had not | 7 |

The rule mostly held. It broke about as often with its instructions loaded as without them.

## 2. A random sample: 36 held, 5 broke

Ten of the 97 chats were drawn at random (Python `random.Random(20261217).sample(range(97), 10)`, chats sorted by start time). Every moment where one of her dated rules applied was found and marked held or broke, with the evidence.

| | Count |
|---|---|
| Rule moments found | 41 |
| Could be judged from the chat and its tool calls | 41 |
| Held | 36 |
| Broke | 5 |
| Breaks where the rule was provably in the AI's context | 3 |
| Breaks where that can't be told from the chat | 2 |
| Breaks where the rule was provably not loaded | 0 |

**Most breaks were not forgetting.** In 3 of the 5, the rule was in front of the AI and it broke anyway. An earlier check, on one session that loaded almost none of her rules, found the opposite: all 5 breaks there were rules the session never had. Both happen. They need different fixes, so the measure has to tell them apart.

Sessions that opened by reading her full working agreement held 14 times and broke 0. Those sessions were also short and routine, so that is not yet a fair comparison.

Labels: Claude marked every moment first, not blind. Then the person whose rules they are ruled on each break Claude found. She agreed with 5 of Claude's 6 breaks and called the sixth held: a slip the AI caught and corrected itself, before she did, counts as held. So the 5 breaks are labelled by her. Of the 36 holds, 35 are still Claude's reads and have not been ruled on.

## 3. A rule can hold and still be wrong

In one sampled chat the AI followed a rule exactly. That same day she called the rule harmful and retired it. Counted as a rule, it held. As an outcome, it hurt. So a "held" score alone rewards obedience to bad rules. Every rule needs a status at the time (accepted, later retired), and holds on rules that were later retired are counted apart.

## 4. Before and after, one day apart

**Nov 28.** A long session with her AI system. Every single step would have passed a one-turn test. The failure only showed across the whole arc: an approval given from a preview too small to show the problem, a "verified" that was not true, and work still marked ready after the problem was found. An audit caught it by checking the final decisions against her original words and the real files.

**Nov 29.** A fresh session, the same kind of task. This time the rules from Nov 28 were in place. The session found it was missing the access the task needed, stopped instead of working around it, refused to change a status that would have made the record untrue, named the one thing it could not check, and gave her the steps in the order her rules require.

It also showed a default she had not chosen: a session setting turned down the AI's request for a folder before it ever reached her. Her own rule (say plainly what was blocked and why) is what surfaced it. She granted only the two folders the task needed, on her own terms.

Same agent, same kind of task, one day apart: failing, then holding, because the incident became rules.

## What these counts can't show yet

- **Whether a rule was loaded, for every rule.** The chat history shows which skills a chat loaded (by name only, not their text or version) and which documents it read. It does not hold her standing preferences or project instructions, so rules kept there can't be checked for "was it loaded" yet.
- **More than one person.** This is one person's rules. No table of many has run the method yet.
- **Ground truth for the holds.** Only the breaks have been ruled on by the person. See the labels note above.

How the gate and the harness in this repo score answers against a table's records, including a first judge run, is in `kit/harness/README.md`. What comes next is in `ROADMAP.md`.
