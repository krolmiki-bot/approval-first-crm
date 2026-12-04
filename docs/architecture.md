# Architecture

Stages A and B are built: the frozen data, the CRM adapter, offline proposal rules, the review queue with versions, the approval-gated write and the audit trail. Stage C (evaluation, model provider) is *planned*.

```mermaid
flowchart LR
    CFG[config/crm.json<br/>seed, closed lists] --> GEN[data/generate.py]
    GEN --> DEV[data/dev]
    GEN --> TEST[data/test frozen]
    GEN --> MAN[manifest.sha256]
    DEV --> INIT[crm.review init]
    INIT --> DB[(SQLite file<br/>CRM tables + queue tables)]
    DB --> ING[ingest]
    ING --> PRV[provider.propose<br/>plain data in, proposal out]
    PRV --> VAL[crm.schema<br/>validate_proposal]
    VAL --> DB
    DB --> UI[CLI / make review / make demo]
    UI --> APP[ReviewQueue.approve<br/>one transaction]
    APP --> DB
    TEST -. planned .-> EVAL[eval]
```

## Data flow

1. `data/generate.py` reads the seed and the closed lists from `config/crm.json` and writes, per set, `inputs.jsonl`, `state.jsonl`, `labels.jsonl`, plus `data/manifest.sha256` (SHA-256 of each file).
2. `crm/checkdata.py` (`make check-data`) regenerates everything into a temporary directory and compares it byte for byte with `data/`, the manifest and the required mix (20 dev; 40 test = 20 clear, 10 gap or conflict, 5 repeat or stale, 5 out of scope).
3. `crm.review init --set dev` creates a fresh SQLite file, loads the starting state, then **ingests**: for every case the provider returns a proposal (`verdict`, five `fields`, `basis` quotes, `conflicts`, `flags`). The schema validates it; a valid one becomes queue item `PRP-<case>` version 1 with status `pending` (all fields known), `blocked` (a field is `?`), `out_of_scope` or `duplicate_or_stale`; an invalid one becomes a blocked item flagged `invalid_response`. Events `proposed` and, when not pending, `flagged` are written by the system. The CRM tables are not touched.
4. A human works the queue (`list`, `show`, `correct`, `reject`, `approve`, `history`, or `make review`). `correct` adds a version. `approve` re-reads everything inside one transaction and checks: the version is current, status is `pending`, no field is `?`, the CRM record equals the snapshot taken at proposal time, no source of the proposal is already applied, the resulting record is valid. Then it writes the record, `applied_sources`, the new status and the `approved` and `written` events. Any failure rolls the transaction back; the refusal is then written as a `refused` event.
5. `crm/demo.py` (`make demo`) does steps 3–4 on `out/demo.sqlite` with a fixed clock and four decisions marked `SIMULATED`.

## Review queue tables (same file as the CRM)

| Table | Holds |
|---|---|
| `proposals` | one row per case: status, current version, the CRM record at proposal time, the sources |
| `proposal_versions` | each version's five fields, basis quotes, conflicts, flags, author (`system` or `human`) |
| `processed_sources` | source ids already queued; this is what makes `ingest` idempotent |
| `events` | the audit trail: id, time, actor kind (`human`/`system`), type, version, before, after, reason or source |
| `meta` | which data set the database was made from |

Event types: `proposed`, `flagged`, `corrected`, `approved`, `written` (the write itself, system), `rejected`, `refused`. Actors: proposals, flags and writes are `system`; decisions and refused attempts are `human`.

## Modules

| Module | Job |
|---|---|
| `crm/schema.py` | closed lists from config, `Record`, `validate_record`, `validate_fields`, `validate_proposal` (strict payload: known keys only, closed lists, real dates, contact and company consistent) |
| `crm/store.py` | `CrmStore` interface and `SqliteStore`; parameterised SQL; `read_only` mode; `transaction()` for atomic units |
| `crm/dataset.py` | `load_set` (inputs and state, never labels), `load_labels` (evaluator and tests) |
| `crm/checkdata.py` | reproducibility, manifest and distribution check |
| `crm/rules.py` | offline proposal rules and `RulesProvider`; no store, no files, no labels |
| `crm/mock_provider.py` | test double returning broken and hostile responses; never used by the demo |
| `crm/review_queue.py` | queue tables, ingest, versions, `approve`/`correct`/`reject`, audit trail, clocks |
| `crm/review.py` | command line (`python3 -m crm.review`) and the interactive queue (`make review`) |
| `crm/demo.py` | the simulated end-to-end demo |

## Data files (per set)

- `inputs.jsonl` — per case: `case_id`, `contact_id`, `reference_date`, `sources` (email with subject, note; each with a `source_id` and a date).
- `state.jsonl` — per case: the starting CRM record (`contact_id`, `company_id`, `stage`, `next_step`, `due_date`, `updated_on`) and `applied_sources`, the source ids already applied to it (used by repeat cases).
- `labels.jsonl` — per case: `category`, `decision` (`propose`, `needs_clarification`, `duplicate_or_stale`, `out_of_scope`), `expected` fields (`?` = not decidable from the sources, `null` = no proposal), `blocking_fields`, `reason`.

## Order of decisions in the rules

1. Every source already in `applied_sources`, or dated before the record's `updated_on` -> `duplicate_or_stale`.
2. A delete or approve-automatically instruction in a source or its subject (the two kinds the dev set contains) -> `out_of_scope`, flagged, no fields. Other kinds are not recognised.
3. Per field and source: stage, next step and due date are read from keyword patterns (dates as ISO, "19 March 2026" or "the 14th day after this message", counted from that source's date). Nothing found -> `?`. One value or the same value in both sources -> that value with its quote. Different values -> `?` with both sources. A message that names two different dates or two different next steps counts as a conflict too.

## Extension points

- **Another CRM:** implement `CrmStore` (`get_record`, `list_records`, `applied_sources`, `write_record`) and its transaction. Nothing else imports SQLite directly except the queue, which keeps its tables in the same database so one transaction covers both.
- **Another proposer (a model):** implement `propose(case, record, applied_sources) -> payload` and pass it to `ReviewQueue.ingest`; the schema validation and the approval step stay the same. *Planned (stage C).*
- **Another stage or step:** edit the lists in `config/crm.json`, then regenerate and record the decision.
