# Worked run: refresh-eval

How it was produced: the steps of `.agents/skills/refresh-eval/SKILL.md` were followed once, step by step by an AI agent (the project lead), in a fresh `git clone` of commit `c423e96` (no `.venv`, no `out/`), offline and without an API key. With the rules frozen nothing is expected to move, so the expected result is an empty diff; that is what the run shows.

| Step | Command | Output |
|---|---|---|
| 1 Start clean | `git status --short`; `git rev-parse --short HEAD` | empty; `c423e96` |
| 2 Manifest first | `make check-data` | `manifest: OK` |
| 3 Keep a copy | `mkdir -p out && cp results/offline.json out/offline.before.json` | copied |
| 4 Measure twice | `make eval` ×2, `cmp out/offline.run1.json results/offline.json` | identical bytes |
| 5 Compare | `git diff --stat results/offline.json` | empty: README test-set numbers stay |
| 6 Holdout | `make eval-holdout`; `git diff --stat results/holdout.json`; `git diff e4dfc02 HEAD -- crm/rules.py` | rc 0; both empty |
| 7 README | — | no number moved, no edit |
| 8 Re-check | `make test`; `git status --short` | `Ran 244 tests`, `OK`; empty |

Raw log:

```text
## 1
c423e96
## 2
manifest: OK
## 3
copied
## 4
identical bytes
## 5
(empty diff)
## 6
rc=0
(holdout and rules: empty diff)
## 8
Ran 244 tests in 2.804s
OK
```
