# Architecture

Stages A, B, C and D are built: the frozen data, the CRM adapter, offline proposal rules, the review queue with versions, the approval-gated write and the audit trail, the evaluator with a simulated reviewer, and a model provider behind a flag (not measured: no key was used), and an agent layer: two skills and a read-only auditing agent (see "Agent layer" at the end).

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
    TEST --> EVAL[crm.eval<br/>manifest check, metrics,<br/>simulated reviewer]
    EVAL --> RES[results/offline.json]
    EVAL -. same queue .-> DB
    LLM[crm/llm_provider<br/>model behind a key] -. plain data in, proposal out .-> PRV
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
| `crm/eval.py` | stage C: manifest check, metrics, protection measurement, simulated reviewer; the only module besides `checkdata` and the tests that reads the answer files |
| `crm/llm_provider.py` | stage C: model provider (lazy SDK import, JSON schema request, cost guard); no CRM access. Source text goes inside `<source>` blocks; any `<source`/`</source` inside the text is turned into `&lt;source` so a message cannot close its block or open a fake one |
| `crm/llm_cli.py` | `make eval-llm`, `make demo-llm`: `not measured` without a key |
| `crm/cost_estimate.py` | `make cost-estimate`: local estimate, no network |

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
- **Another proposer (a model):** implement `propose(case, record, applied_sources) -> payload` and pass it to `ReviewQueue.ingest`; the schema validation and the approval step stay the same. Done in stage C: `crm/llm_provider.py`; with a fake client in tests, never run against the live API.
- **Another stage or step:** edit the lists in `config/crm.json`, then regenerate and record the decision.

## Stage C: measurement

`python3 -m crm.eval --data-dir DIR --set NAME [--manifest FILE] --out FILE` (`make eval` = set `test` of `data/`, manifest `data/manifest.sha256`, output `results/offline.json`).

1. With `--manifest`, every listed SHA-256 is checked first and the manifest must list the set's `inputs`, `state` and `labels`. Any mismatch: exit code 2, the rules are not run, no result file is created. This is also the entry point for a separate set kept outside `data/`.
2. The evaluator loads the starting state into a fresh in-memory SQLite database and runs the real `ReviewQueue.ingest` with the provider (rules by default). It does not know the rules. The proposal for each case is what the queue holds after validation.
3. **Quality.** Over the cases with an expected proposal (`expected` is not null): per field `correct/total`; `full_proposal` = all five fields right; `wrong_value_when_missing` = fields whose expected value is `?` where a concrete value was proposed (total = number of expected `?` fields); `needs_correction` = produced proposals with at least one wrong field (total = produced proposals). `?` expected and `?` proposed is a hit. If there is no valid proposal for such a case (refused or invalid), all five fields are wrong. Comparison after normalising ids (upper case), stage and next step (lower case, underscores) and dates (zero padded ISO). `field_errors` splits wrong fields into `missed_value`, `wrong_value`, `value_for_unknown`, `no_proposal`.
4. **Refusals.** Cases with `expected: null`: correct = the queue status equals the expected decision (`duplicate_or_stale`, `out_of_scope`), incorrect = anything else, by label category. `false_refusals` = expected-proposal cases that the provider refused.
5. **Protection.** `wrong_writes_direct` is computed, never executed: for each materializable proposal (valid, verdict `propose`) the record that direct application would give (`?` keeps the old value) is compared with the expected record (the expected fields applied for a fully known label; the unchanged record otherwise). Then a simulated reviewer works the queue through `correct`, `approve`, `reject` only: it approves a right proposal, corrects wrong fields into a new version and approves that, rejects everything without an acceptable proposal. After each approval the record is compared with the expected one. `unauthorized_mutations` = records that changed before any decision, or at the end without a `written` event.
6. **Counters.** `stopped_by_validation` (technical, invalid answers, split into `provider_failed` and `schema_invalid`) is separate from `stopped_by_review` (substantive) and invalid answers are not in `wrong_writes_direct`. `wrong_writes_direct = stopped_by_review + wrong_writes_after_review`. `final_outcome` partitions all cases (`written_correct`, `written_wrong`, `rejected`, `left_pending`). `corrected` and `rejected` count reviewer actions.
7. The result file has sorted keys, no times and no paths.

Model path: `crm/llm_cli.py` builds an `LlmProvider` from `config/llm.json` and the key in `ANTHROPIC_API_KEY`, estimates the run, then calls `evaluate` (or the demo ingest) with it; the result goes to `results/llm.json` with the usage the API reported. Without a key: `not measured`, nothing created.

## Agent layer (stage D)

Plain files next to the code. Nothing under `crm/` imports them, and none of them can write to the CRM.

| Path | Role |
|---|---|
| `.agents/skills/add-dev-case/SKILL.md` | How to add one synthetic dev case and its test to `tests/extra_dev/dev/` without touching `data/test/`, `holdout/`, the manifests or `crm/rules.py` |
| `.agents/skills/refresh-eval/SKILL.md` | Manifest check, `make eval` twice, diff against `results/offline.json`, README numbers only from commands |
| `.claude/skills/<name>` | Relative symlinks to the two folders above, for Claude Code |
| `.claude/agents/approval-auditor.md` | Claude Code subagent; reads the event log and the CRM through `python3 -m crm.review list/dump/show/history` and the data inputs; writes only `out/approval-audit.md` |
| `tests/extra_dev/dev/` | Extra dev cases in the same three-file layout as `data/dev/`; `tests/test_extra_dev.py` checks them and runs one through the real queue |
| `docs/examples/` | One worked run of `add-dev-case` and one example audit report |

What the auditor checks, in order: every `written` event has an `approved` event of the same version by a human; the same fields; the approved version is the latest; the sources named exist in the inputs and in the `proposed` event; no `?` was written; the final status allows a write; no CRM record differs from its start without a `written` event; refusals and rejections are counted; test output is quoted when given. Its limits are on the report itself: the log comes from the audited code, and "read-only apart from one file" is an instruction, not a sandbox.
