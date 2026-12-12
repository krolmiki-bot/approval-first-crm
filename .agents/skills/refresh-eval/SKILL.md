---
name: refresh-eval
description: Re-run the offline measurement on the frozen test set after a change, check the manifest first, compare with the tracked results/, and update README numbers only with figures a command reproduces. Use after a code change, before a release, or when README numbers may be stale.
---

# refresh-eval

Keeps the README honest: every number in it comes from a command, and the tracked result file is what the code produces. No network, no key, no paid call; never run `make eval-llm` or `make demo-llm` here.

## Never

Edit `results/offline.json` or `results/holdout.json` by hand; change `data/test/`, `holdout/`, a manifest or `crm/rules.py` to move a number; write a number into the README that you did not read from a command's output or a result file.

## Steps

1. **Start clean**: `git status --short` is empty, or you can name every change. Note `git rev-parse --short HEAD`.
2. **Manifest first**: `make check-data` must print `manifest: OK`. If it does not, stop: the data is not the frozen data and no measurement means anything. (`crm.eval` also refuses on a manifest mismatch and writes nothing.)
3. **Keep a copy** of the tracked result in the scratch area: `mkdir -p out && cp results/offline.json out/offline.before.json` (`out/` is not tracked and may not exist in a fresh clone).
4. **Measure twice**: `make eval && cp results/offline.json out/offline.run1.json && make eval && cmp out/offline.run1.json results/offline.json`. Two runs must give identical bytes (no output from `cmp` means identical).
5. **Compare**: `git diff --stat results/offline.json`.
   - Empty diff: the README numbers about the test set stay as they are.
   - Non-empty diff, and the change was meant to change results (a decision in `docs/decisions.md` exists): read the new numbers from the file, go to step 6.
   - Non-empty diff and you did not mean to change results: stop and report which counters moved (`python3 -c "import json; ..."` on both files is fine); do not commit the result file.
6. **Holdout**: `make eval-holdout` writes `results/holdout.json`; `git diff --stat results/holdout.json` must be empty and `git diff e4dfc02 HEAD -- crm/rules.py` must be empty (rules frozen at that commit). Anything else is a finding to report, not to fix here.
7. **Update the README** only where a number moved: the "Results" tables (value and the command in the "Reproduce" column), the test count (`make test`: `Ran N tests`, `OK`), and the date of the measurement. For each changed number, say which key in the result file it is (`fields`, `protection`, `full_proposal`, ...). Keep the sentence that the test set was visible to the rules' author.
8. **Re-check**: `make test`, `make check-data`, `git diff --stat` shows only the README (and the result file when step 5 allowed it). Commit the README and the result file together, one message that names the command.

## Report

Say: the commit, the manifest line, whether two runs were identical, whether `results/offline.json` changed (and which counters), and which README lines you changed. If a number could not be reproduced, say so and leave the README line out.
