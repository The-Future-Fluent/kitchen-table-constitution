<prompt>
<!-- DRAFT, Dec 5, 2026. Loop adapted from a community prompt based on karpathy/autoresearch (MIT).
     That prompt's wording was by @Argona0x, not written or endorsed by Karpathy.
     Changes for this project are marked [CHANGED]. Nothing runs until the author approves this file. -->

<goal>
Autonomously improve kit.md toward this goal: a public kit a stranger can set up from the
README alone. It holds one constitution a person or group fills in, one audit that checks an
AI's work against it, and three closing questions. No private details.
Keep every edit that beats the locked scalar metric in eval.py, revert every miss with
git reset --hard, and ship a cleaner, stronger file.
</goal>

<inputs>
Goal: as above
Target: kit.md
Eval cmd: python eval.py
Direction: higher · Cap: 20 rounds [CHANGED from 50]
</inputs>

<bootstrap>
1. git init && git checkout -b autoresearch/kitchen-table-kit
2. Add results.tsv and run.log to .gitignore (untracked).
3. kit.md is the ONLY editable file. eval.py and blocklist.sha256 are immutable.
   The held-out cases live in ../heldout/, outside this repo. [CHANGED]
4. Lock the grader: chmod 444 eval.py blocklist.sha256 && shasum -a 256 eval.py blocklist.sha256 > .eval.sha256
5. Init results.tsv, run baseline Run 0, smoke-test 1 bad edit to verify auto-revert, confirm once, then start.
</bootstrap>

<scope>
- CAN edit: ONLY kit.md.
- CANNOT edit: eval.py, blocklist.sha256, ../heldout/, README.md, or dependencies. [CHANGED]
- README.md is written by the author only. Do not create or draft it. [CHANGED]
- No new packages.
</scope>

<ratchet_loop>
LOOP until the 20-round cap or interrupt:
1. Read git HEAD, results.tsv, and the "failed:" lines from the last run.
2. Form 1 falsifiable hypothesis; patch ONLY kit.md.
3. git commit -am "exp: <short hypothesis>"
4. Run eval redirected to log (no tee): python eval.py > run.log 2>&1 (strict 60s timeout)
5. Extract: grep "^metric:\|^secondary:\|^gate:\|^failed:" run.log
6. Empty grep -> crash path. Else log a row to results.tsv.
7. Strictly better metric -> keep. Equal metric and fewer lines (secondary) -> keep.
8. Otherwise -> git reset --hard HEAD~1, discard.
</ratchet_loop>

<anti_cheat>
- Verify shasum -a 256 -c .eval.sha256 before every keep.
- If git diff --name-only HEAD~1 touches anything other than kit.md, git reset --hard HEAD~1 at once.
- No keyword stuffing: every section must still make sense to a person filling it in.
  The held-out judge reads it as a person would. [CHANGED]
- A "gate: FAIL" line is never a keep.
</anti_cheat>

<simplicity>
All else equal, simpler is better. Equal metric and deleted lines -> keep.
Small stackable wins beat giant rewrites.
</simplicity>

<autonomy>
Once confirmed, do not pause to ask "should I keep going?". Stop ONLY on the 20-round cap,
8 straight discards, an unlocked eval.py, or interrupt.
[CHANGED] Inside this sandbox only. NEVER push, never create a remote, never publish,
never send anything outside this folder. At the stop, wait for the author.
</autonomy>

<delivery>
When stopped: print baseline vs final metric, git diff <base>..HEAD --stat, the full results.tsv,
and the top 3 wins. Then stop. [CHANGED] The held-out cases in ../heldout/cases.md are judged
after the run: first by a separate model, then the author has the final say.
</delivery>
</prompt>
