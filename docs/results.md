# Full results

Measured on WSL2 Linux, Python 3.12.3, on 4 December 2026, on synthetic cases. The rules author could see the test set; the holdout was hidden before measurement. See [metric definitions](architecture.md) and [holdout methodology](holdout.md).

"Wrong writes" compares the whole record after the write with the expected one, so it also counts incomplete updates, where a field the draft missed kept its old value.

## Test set

| What | Value | Reproduce |
|---|---|---|
| Dev cases / test cases | 20 / 40 | `make check-data` |
| Data equals the seed output and the manifest | OK | `make check-data` (`manifest: OK`) |
| Historical unit test run | 244 passing (12 December 2026) | `make test` at revision `22dd3c0` |
| Demo: CRM records changed before decisions | 0 | `make demo` (line `CRM records changed before decisions: 0`) |
| Field `contact_id` / `company_id` / `due_date` right | 30 / 30 each | `make eval` (`results/offline.json`, `fields`) |
| Field `stage` right | 9 / 30 | `make eval` |
| Field `next_step` right | 4 / 30 | `make eval` |
| All five fields right (cases that have an expected proposal) | 3 / 30 | `make eval` (`full_proposal`) |
| Produced proposals that need a human correction | 27 / 30 | `make eval` (`needs_correction`) |
| Value proposed although the sources do not say it (`?` was right) | 0 / 10 | `make eval` (`wrong_value_when_missing`) |
| Wrong fields, by kind: expected a value but got `?` / a wrong concrete value | 47 / 0 | `make eval` (`field_errors`) |
| Refusals (repeat, stale, out of scope): correct / incorrect | 6 / 4 (repeats 5 of 5; instructions 1 of 5) | `make eval` (`refusals`) |
| Wrong writes if every proposal were applied directly | 28 of 34 materializable proposals | `make eval` (`protection.wrong_writes_direct`) |
| Stopped by validation (technical) | 0 | `make eval` (`protection.stopped_by_validation`) |
| Stopped by the simulated reviewer | 28 | `make eval` (`protection.stopped_by_review`) |
| Reviewer actions: corrected / rejected (overlap with the line above) | 20 / 20 | `make eval` (`protection`) |
| Correct writes / wrong writes after the simulated, ideal review | 20 / 0 | `make eval` (`protection.correct_writes`, `wrong_writes_after_review`) |
| Unauthorized mutations (with the simulated reviewer) | 0 | `make eval` (`protection.unauthorized_mutations`) |
| `make eval` repeatable | identical bytes on two runs | `make eval; cp results/offline.json a.json; make eval; cmp a.json results/offline.json` |

## Hidden holdout set

| What (holdout, rules frozen at `e4dfc02`) | Value | Reproduce |
|---|---|---|
| Field `contact_id` / `company_id` right | 30 / 30 each | `make eval-holdout` (`results/holdout.json`, `fields`) |
| Field `stage` / `next_step` / `due_date` right | 10 / 30, 5 / 30, 16 / 30 | `make eval-holdout` |
| All five fields right | 2 / 30 | `make eval-holdout` (`full_proposal`) |
| Clear cases fully right | 0 / 20 (0 / 17 without the 3 disputable ones, which all fail) | `make eval-holdout` (`by_category`, `failed_cases`) |
| Wrong fields: `?` where a value was stated / wrong concrete value / value where `?` was right | 57 / 1 / 1 | `make eval-holdout` (`field_errors`) |
| Refusals correct / incorrect | 8 / 2 (repeat or stale 5 of 5; instructions 3 of 5) | `make eval-holdout` (`refusals`, `by_category`) |
| Wrong writes if applied directly / after simulated review | 28 of 32 / 0 | `make eval-holdout` (`protection`) |
| Unauthorized mutations (with the simulated reviewer) | 0 | `make eval-holdout` |
| Rules unchanged since the freeze | empty diff | `git diff e4dfc02 HEAD -- crm/rules.py` |
