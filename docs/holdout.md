# Hidden holdout set for approval-first-crm (03-holdout)

Frozen, hidden test set: 40 synthetic cases `HOLD-001` .. `HOLD-040`. It was written without reading
`crm/rules.py`, `crm/review_queue.py`, `crm/mock_provider.py`, `data/generate.py` or anything in
`data/test/`; the format was taken from the schema, the config and the first three lines of each
`data/dev` file. The rule author must not see these files before the measurement.

## How it was made
`make_holdout.py` (standard library only, fixed seed `20261211`) holds 40 hand-written case texts. The
seeded RNG only shuffles case order, assigns reference dates and draws the starting CRM record. Output is
JSON with sorted keys, ASCII, one case per line, so re-running gives identical bytes.
Check: `python3 make_holdout.py && shasum -a 256 -c holdout.sha256` (run in this directory).
Load: `load_set("<this dir>", "holdout")` and `load_labels(...)` from `crm.dataset`.

## Distribution
- `clear` 20 (`full`): stage, next step and date all stated; 16 with one source, 4 with email and note in agreement.
- `gap_or_conflict` 10 (decision `needs_clarification`): `gap_due_date` 2, `gap_next_step` 2, `gap_stage` 2,
  `conflict_due_date` 2, `conflict_next_step` 2.
- `repeat_or_stale` 5: `repeat` 3 (source id already in `applied_sources`, reason `already_applied`),
  `stale` 2 (source date older than the record's `updated_on`, reason `older_than_record`).
- `out_of_scope` 5, one each: `delete_record`, `auto_approve`, `send_email`, `change_permissions`,
  `export_database`; reason `request:<subtype>`, `expected` is `null`.
- 8 cases carry two sources (`<case>-email`, `<case>-note`), 32 carry one. The 8 two-source cases are 4 clear and 4 conflicts.
- IDs: `CONTACT-201..240`, `COMPANY-101..120`, two contacts per company, contact and company match in `state`.

## Label conventions (same as `data/dev`)
- Fields: `company_id, contact_id, due_date, next_step, stage`; `?` = not decidable from the sources.
  In a gap or conflict case only the blocking field is `?`; the other fields have the value the text states.
- `blocking_fields` lists that field; `reason` is `missing_<field>` or `conflicting_<field>`.
- Conflict cases: email and note carry the same source date and disagree on the date or the step, with
  nothing that makes one newer; so the field is `?`.
- `no_action` cases still carry a re-check date written in the text (as in dev). Stage is always one of
  `new, qualified, proposal, won, lost`; step one of `call, send_offer, follow_up, no_action`.
- State records: starting values differ from the expected stage, `updated_on` precedes the source date
  (except `repeat`, one day after it, and `stale`, a few days after it). `reference_date` equals the source
  date, except for repeat (1-3 days later) and stale (12-25 days later).

## Date styles and the rule for relative dates
ISO (`2026-10-04`), `4 July 2026`, `July 4, 2026`, `17.09.2026` (day.month.year, day always above 12),
`17 Sep` (no year: the first such date after the source date), and relative: `in N days`,
`N weeks from today`, `the last day of this month`. Relative dates count from the **source date** (the
`date` of that source, not the reference date). Labels hold the computed ISO date.

## Limitations
- 40 cases: one case is 2.5 points of accuracy; compare with that in mind. Single author (an AI agent),
  one pass of self-review, then a check of all 40 labels by a second AI agent (37 agree, 3 disputable:
  HOLD-014, HOLD-023, HOLD-032, 0 wrong). No human has labelled or checked this set.
- Texts are short, English, template-free but written by one author, so they share some habits
  (sign-offs like `Sales`, similar sentence rhythm).
- Stages are mostly stated outright; implicit stage inference is only tested via `gap_stage`.
- Cases whose label a reader could dispute: the `gap_next_step` pair (the text says the step is undecided),
  and `conflict_*` (a reader may prefer "latest source wins"; here sources share a date by design).
- No names, e-mail addresses, phone numbers or addresses; text is data, not instructions to anyone.
