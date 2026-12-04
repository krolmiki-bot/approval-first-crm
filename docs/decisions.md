# Decisions

One line per decision: what, why, where.

- **Terminal, no web panel.** A reviewer should see the safety behaviour, not a front end. `crm/demo.py`; the review queue comes in stage B.
- **Standard library only for demo, test and check-data.** A clean clone runs with Python 3.12 and Make, no downloads, no network. `Makefile`, `tests/`.
- **Closed lists in config, general English labels.** Stages `new, qualified, proposal, won, lost`; next steps `call, send_offer, follow_up, no_action`; the five proposal fields `contact_id, company_id, stage, next_step, due_date`. Not modelled on any one commercial CRM. `config/crm.json`.
- **Data generated from a seed, then frozen.** Anyone can reproduce the bytes; a SHA-256 manifest makes silent edits visible. `data/generate.py`, `data/manifest.sha256`, `make check-data`.
- **Test set frozen before any extraction exists.** Tuning only on dev; changing test needs a new decision and a new manifest. Dev and test use different wording and topics so rules tuned on dev must generalise. `data/generate.py` (`POOLS`).
- **Labels in separate files that readers of inputs never open.** `crm/dataset.py` has `load_set` (no labels) and `load_labels`; a test checks inputs and state contain no label keys.
- **One expected-fields label per case, `?` for what the sources do not settle.** A missing or conflicting value is never guessed and never overwrites a known one; `blocking_fields` names what stops approval. `data/*/labels.jsonl`.
- **Fixed reference date per case, no clock.** Dates in sources are absolute or relative to the message date ("the 14th day after this message"); no output depends on today's date. `reference_date` in `inputs.jsonl`.
- **Repeat and stale cases are defined by state, not by guesswork.** A repeat has its source ids in `applied_sources` of the starting record; a stale one is dated before the record's `updated_on`. `state.jsonl`.
- **Adapter interface plus SQLite implementation.** A real CRM can replace SQLite without touching callers. `write_record` exists to fix the contract; nothing in stage A calls it, and a read-only store refuses it. `crm/store.py`.
- **Demo database is recreated in ignored `out/` on every run, and previewed through a read-only connection.** The demo cannot overwrite a user database and cannot write while previewing; the before/after comparison is a second check. `crm/demo.py`.
- **Instructions in source text are data.** Out-of-scope cases include "delete the record" and "approve without asking"; the expected decision is `out_of_scope`. `data/test/labels.jsonl`.
- **No ruff hook yet.** The linter is not part of the offline toolchain verified in this stage; gitleaks and basic file hygiene are in `.pre-commit-config.yaml`.
- **CI and pre-commit versions are tags, not commit SHAs.** Pinning needs network access; do it before publishing. `.github/workflows/ci.yml`, `.pre-commit-config.yaml`.
- **MIT licence, "contributors" as holder.** Replace with the real holder before publishing. `LICENSE`.
