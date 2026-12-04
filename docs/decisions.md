# Decisions

One line per decision: what, why, where.

- **Terminal, no web panel.** A reviewer should see the safety behaviour, not a front end. `crm/demo.py`; the review queue comes in stage B.
- **Standard library only for demo, test and check-data.** A clean clone runs with Python (tested on 3.12.3) and Make, no downloads, no network. `Makefile`, `tests/`.
- **Closed lists in config, general English labels.** Stages `new, qualified, proposal, won, lost`; next steps `call, send_offer, follow_up, no_action`; the five proposal fields `contact_id, company_id, stage, next_step, due_date`. Not modelled on any one commercial CRM. `config/crm.json`.
- **Data generated from a seed, then frozen.** Anyone can reproduce the bytes; a SHA-256 manifest makes silent edits visible. `data/generate.py`, `data/manifest.sha256`, `make check-data`.
- **Test set frozen before any extraction exists.** Tuning only on dev; changing test needs a new decision and a new manifest. Dev and test use different wording and topics so rules tuned on dev must generalise. `data/generate.py` (`POOLS`).
- **Labels in separate files that readers of inputs never open.** `crm/dataset.py` has `load_set` (no labels) and `load_labels`; a test checks inputs and state contain no label keys.
- **One expected-fields label per case, `?` for what the sources do not settle.** A missing or conflicting value is never guessed and never overwrites a known one; `blocking_fields` names what stops approval. `data/*/labels.jsonl`.
- **Fixed reference date per case, no clock.** Dates in sources are absolute or relative to the message date ("the 14th day after this message"); no output depends on today's date. `reference_date` in `inputs.jsonl`.
- **Repeat and stale cases are defined by state, not by guesswork.** A repeat has its source ids in `applied_sources` of the starting record; a stale one is dated before the record's `updated_on`. `state.jsonl`.
- **Adapter interface plus SQLite implementation.** A real CRM can replace SQLite without touching callers. `write_record` is the only way the CRM changes; a read-only store refuses it. `crm/store.py`.
- **Demo database is recreated in ignored `out/` on every run, and previewed through a read-only connection.** The demo cannot overwrite a user database and cannot write while previewing; the before/after comparison is a second check. `crm/demo.py`.
- **Instructions in source text are data.** Out-of-scope cases include "delete the record" and "approve without asking"; the expected decision is `out_of_scope`. `data/test/labels.jsonl`.
- **No ruff hook yet.** The linter is not part of the offline toolchain verified in this stage; gitleaks and basic file hygiene are in `.pre-commit-config.yaml`.
- **CI and pre-commit versions are tags, not commit SHAs.** Pinning needs network access; do it before publishing. `.github/workflows/ci.yml`, `.pre-commit-config.yaml`.
- **MIT licence, "contributors" as holder.** Replace with the real holder before publishing. `LICENSE`.

## Stage B (4 December 2026)

- **A proposal provider is one pure function over plain data.** `propose(case, record, applied_sources)` returns a dict; the queue passes deep copies and no store. Rules, the test double and a future model are interchangeable, and none can write. Checked by a test on imports and signature. `crm/rules.py`, `crm/review_queue.py`.
- **The payload schema rejects unknown keys.** A response with an extra `action` key, a stage outside the list, a wrong date format, another contact or a company that does not belong to the contact is invalid; it becomes a blocked, flagged item instead of an error or a write. `crm/schema.py` (`validate_proposal`), `crm/mock_provider.py`.
- **The queue lives in the CRM database file.** One transaction can then cover the record, the applied sources, the status and the events; a separate file could not. Cost: the CRM adapter has to expose a transaction. `crm/store.py`.
- **`?` blocks; there is no separate "blocking" list to keep in sync.** A field that is `?` blocks approval, whether it is a gap, a conflict or a human setting it back to unknown. Conflicts keep both sources for display. `ReviewQueue.blocking_fields`.
- **Approval re-checks everything inside the transaction.** Current version, status `pending`, no `?`, record equal to the snapshot from proposal time, no source already applied, valid result. Reason: a check done outside could be stale by the time of the write. `ReviewQueue.approve`.
- **A refusal is a `refused` event, written after the rollback.** The `approved` and `written` events share the write's transaction, so a crash leaves neither; the refusal is its own record. The `refused` actor is `human`: it is the human's attempt.
- **A repeat or stale case still gets one queue item, status `duplicate_or_stale`.** The human sees it was caught; `processed_sources` stops a second item on re-ingest. `crm/review_queue.py`.
- **A recognised instruction makes the whole case out of scope.** Safer than guessing which part is the real update; the human can still read the sources. Only delete and approve-automatically are recognised (the dev kinds); other kinds are plain text. Recorded as a limit in the README. `crm/rules.py`.
- **Keyword rules, no model; every pattern needs a dev case.** The first version of the rules had patterns that no dev case needed, and an independent check found that several match the test set. "Tuned on dev only" cannot be proved: the generator holds the test-set sentences in the same file, so the author could have known them. Rule from round 1 of corrections: each pattern alternative must match a sentence in `data/dev/inputs.jsonl`, enforced by a test; 25 patterns without a dev case were removed (49 -> 24). A test-set result in stage C is reported as measured on a set visible to the author. `crm/rules.py`, `tests/test_rules.py`.
- **`updated_on` after an approval is the latest source date, not the clock.** Keeps the demo and the tests repeatable. `ReviewQueue.approve`.
- **`init` never overwrites a database; `make review` keeps `out/review.sqlite` between runs; `make demo` recreates `out/demo.sqlite`.** A person's decisions are not silently lost, a demo is repeatable. `crm/review.py`, `crm/demo.py`.
- **A repeatable clock for the demo and tests.** `FixedClock` hands out fixed times; the command line uses the system clock. `crm/review_queue.py`.
- **Text from sources is cleaned before printing.** Control and escape characters become spaces so a message cannot drive the terminal. `crm.review.clean`.

- **No failure switch in production code.** The crash test replaces `ReviewQueue._event` so the `written` event fails inside the open transaction; the queue has no `fault` parameter. `tests/test_queue.py`.
- **A decision on a proposal that does not exist is refused (exit code 1, reason on stderr) but leaves no event.** Every event row belongs to a proposal id, and inventing rows for ids that are not proposals would let a typo or a probe fill the trail. Refusals for existing proposals are always in the trail. `crm/review_queue.py`.
- **Demo lists all five fields for every proposal.** Card criterion 2: before -> proposed for contact, company, stage, next step and due date, with the source, not only the fields that change. `crm/demo.py`.
- **Python version.** Tested on 3.12.3; the code passes a 3.8 syntax check, and `make` stops with a clear message on an older interpreter. An independent check reported a run on 3.9. `Makefile`.
