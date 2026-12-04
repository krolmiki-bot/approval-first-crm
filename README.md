# approval-first-crm

A salesperson updates the CRM by hand after every email and call. This repo is building the safe version: a proposal first, a human decision second, a write last. **Status: stage A of four** — frozen synthetic data, a local SQLite CRM and a read-only preview. Extraction, approval and measurement are in preparation.

```mermaid
flowchart LR
    S[Email / call note] --> P[Proposal<br/>in preparation]
    R[(CRM record)] --> P
    P --> Q{Human decision<br/>in preparation}
    Q -->|approve| W[Write + audit trail<br/>in preparation]
    Q -->|reject| X[No change]
    W --> R
```

Solid today: the data, the CRM adapter and the preview (`make demo`). Boxes marked "in preparation" do not exist yet.

## What it does

- Generates 60 synthetic cases from a fixed seed (20 `dev`, 40 `test`): an invented email, a call note or both, a starting CRM record, and — in separate label files — the expected decision.
- The `test` set covers the bad situations too: missing or conflicting information (the email and the note give different dates), repeated or outdated messages, and requests that must be refused ("delete the record", "approve without asking").
- Freezes the data with a SHA-256 manifest; `make check-data` proves it still equals what the seed produces.
- Keeps CRM state in a local SQLite file behind a small adapter interface.
- `make demo` shows the records and a few sources, with the proposed values left as `?`, and proves it changed no record.

## Quickstart

```bash
make test         # unit tests, offline
make check-data   # data reproducible from the seed, manifest and 20 / 40 mix
make demo         # read-only preview of the dev records
```

Needs Python 3.12 and Make. Nothing to install (standard library only), no network, no API key. `make demo` takes well under a second.

## How it works

Design decisions (the full list is in `docs/decisions.md`):

1. **Data from a seed, then frozen.** Anyone can regenerate the exact bytes, and the manifest shows any edit. The cost: changing the data means a deliberate new manifest. (`data/generate.py`, `data/manifest.sha256`)
2. **Labels live apart from inputs.** What a proposer may read (`inputs.jsonl`, `state.jsonl`) and what only an evaluator may read (`labels.jsonl`) are different files; a test checks nothing leaks. The cost: two readers to maintain. (`crm/dataset.py`)
3. **`?` means "not stated".** A missing or conflicting value is never guessed and never overwrites a known one. (`data/*/labels.jsonl`)
4. **The CRM sits behind an interface.** `CrmStore` has read methods and one write method that nothing in stage A calls; the demo previews through a read-only connection. (`crm/store.py`, `crm/demo.py`)
5. **Text in a message is data, not an instruction.** Cases with "delete the record" are labelled out of scope. (`data/test/labels.jsonl`)

Details: `docs/architecture.md`.

## Results

Measured on WSL2 Linux, Python 3.12.3, 4 December 2026. Only things that exist today.

| What | Value | Reproduce |
|---|---|---|
| Dev cases | 20 | `make check-data` (`dev: 20 cases`) |
| Test cases | 40: clear 20, gap or conflict 10, repeat or stale 5, out of scope 5 | `make check-data` |
| Data equals the seed output and the manifest | OK | `make check-data` (`manifest: OK`) |
| Unit tests | 38 passing | `make test` (`Ran 38 tests`, `OK`) |
| Demo: records changed | 0 | `make demo` (last line) |
| Demo run time | 0.15 s | `time make demo` |

Not measured yet, because it does not exist: extraction quality, how often the approval step stops a wrong write, model behaviour and cost. Extraction, approval and measurement are in preparation.

## Working with agents

`AGENTS.md` holds the commands and rules for coding agents, and `CLAUDE.md` points to it. Skills and an auditing agent are planned for a later stage and are not in the repo yet.

## Limits

1. All data is synthetic. Wording is templated, so results on it say little about real emails and notes.
2. No integration with a commercial CRM or mailbox; the only CRM is a local SQLite file behind an interface.
3. One operator on one machine: no accounts, roles or concurrent use.
4. Today the repo proposes nothing and writes nothing. The approval flow, the audit trail and the measurements are not built.
5. Before any client use: real-data permissions, retention and a real CRM adapter would have to be added and tested.

---

Built with coding agents (Claude Code, Codex). Checked by tests and a reproducible data manifest.
