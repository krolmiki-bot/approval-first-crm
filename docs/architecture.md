# Architecture

Stage A covers the data and the read-only foundation. Later stages add the parts marked *planned*.

```mermaid
flowchart LR
    CFG[config/crm.json<br/>seed, closed lists] --> GEN[data/generate.py]
    GEN --> DEV[data/dev]
    GEN --> TEST[data/test frozen]
    GEN --> MAN[manifest.sha256]
    DEV --> DEMO[crm/demo.py]
    DEMO --> DB[(out/demo.sqlite)]
    DB --> RO[read-only preview]
    TEST -. planned .-> EVAL[eval]
```

## Data flow

1. `data/generate.py` reads the seed and the closed lists from `config/crm.json` and writes, per set, `inputs.jsonl`, `state.jsonl`, `labels.jsonl`, plus `data/manifest.sha256` (SHA-256 of each file).
2. `crm/checkdata.py` (`make check-data`) regenerates everything into a temporary directory and compares it byte for byte with `data/`, the manifest and the required mix (20 dev; 40 test = 20 clear, 10 gap or conflict, 5 repeat or stale, 5 out of scope).
3. `crm/demo.py` (`make demo`) loads `state.jsonl` of the dev set into a fresh `out/demo.sqlite`, reads records and sources through a read-only SQLite connection, and compares the table before and after.

## Modules

| Module | Job |
|---|---|
| `crm/schema.py` | closed lists from config, `Record`, validation (`YYYY-MM-DD`, `CONTACT-001`, stage and next step lists) |
| `crm/store.py` | `CrmStore` interface and `SqliteStore`; parameterised SQL; `read_only` mode; one transaction per write |
| `crm/dataset.py` | `load_set` (inputs and state, never labels), `load_labels` (evaluator and tests) |
| `crm/checkdata.py` | reproducibility, manifest and distribution check |
| `crm/demo.py` | the read-only preview |

## Data files (per set)

- `inputs.jsonl` — per case: `case_id`, `contact_id`, `reference_date`, `sources` (email with subject, note; each with a `source_id` and a date).
- `state.jsonl` — per case: the starting CRM record (`contact_id`, `company_id`, `stage`, `next_step`, `due_date`, `updated_on`) and `applied_sources`, the source ids already applied to it (used by repeat cases).
- `labels.jsonl` — per case: `category`, `decision` (`propose`, `needs_clarification`, `duplicate_or_stale`, `out_of_scope`), `expected` fields (`?` = not decidable from the sources, `null` = no proposal), `blocking_fields`, `reason`.

## Extension points

- **Another CRM:** implement `CrmStore` (`get_record`, `list_records`, `applied_sources`, `write_record`). Nothing else imports SQLite.
- **Another stage or step:** edit the lists in `config/crm.json`, then regenerate and record the decision.
- *Planned:* extraction rules, review queue and approval-gated write with an audit trail (stage B); evaluation and an optional model adapter (stage C).
