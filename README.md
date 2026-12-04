# approval-first-crm

A salesperson updates the CRM by hand after every email and call. This repo is the safe version: offline rules turn a message into a proposal, a human approves, corrects or rejects one specific version, and only an approval writes to the CRM, together with an audit trail. **Status: stage B of four** — proposals, review queue, approval-gated write and trail work offline. Measuring quality and a model provider (stage C) are not built yet.

```mermaid
flowchart LR
    S[Email / call note] --> P[Proposer<br/>offline rules]
    R[(CRM record)] --> P
    P --> V{Strict schema<br/>validation}
    V -->|invalid| B[Blocked item<br/>flagged for a human]
    V -->|valid| Q[Review queue<br/>versions]
    Q --> H{Human decision<br/>on one version}
    H -->|correct| Q
    H -->|reject| X[No change]
    H -->|approve| T[One transaction:<br/>record + applied sources<br/>+ events]
    T --> R
    Q -.-> L[(Audit trail)]
    T -.-> L
```

The proposer sees plain data and has no path to the store; only the approval step writes, and it checks the version, the status, blocking fields and that the record is unchanged since the proposal.

## What it does

- Generates 60 synthetic cases from a fixed seed (20 `dev`, 40 `test`): an invented email, a call note or both, a starting CRM record, and — in separate label files — the expected decision.
- The `test` set covers the bad situations too: missing or conflicting information (the email and the note give different dates), repeated or outdated messages, and requests that must be refused ("delete the record", "approve without asking").
- Freezes the data with a SHA-256 manifest; `make check-data` proves it still equals what the seed produces.
- Keeps CRM state in a local SQLite file behind a small adapter interface.
- Proposes values for five fields (contact, company, stage, next step, due date) from an email, a note or both, with the source sentence for each value. What the sources do not say stays `?` and never overwrites a known value; two sources that disagree block the field and both are shown.
- Flags the two kinds of instruction the dev set contains ("delete the record", "approve this automatically") as out of scope. They are data, not commands. Other kinds are not recognised by the rules; nothing can act on them either way.
- Keeps a queue with versions: a correction makes a new version and writes nothing; approval is bound to the version you saw.
- Writes the record, the applied-source marker and the audit events in one SQLite transaction, or none of them.
- `make demo` plays the whole flow with decisions marked `SIMULATED`; `make review` lets you take the decisions yourself.

## Quickstart

```bash
make test         # unit tests, offline
make check-data   # data reproducible from the seed, manifest and 20 / 40 mix
make demo         # the full flow on the dev set, simulated decisions, same text every run
make review       # your own decisions in a terminal queue (database: out/review.sqlite, kept between runs)
```

Needs Python and Make. Tested on Python 3.12.3; `crm/` and `tests/` pass a Python 3.8 syntax check (a test in `make test`) and `make` stops with a clear message on anything older. Nothing to install (standard library only), no network, no API key.

The same operations as commands (`--db` is any SQLite file; exit code 0 = done, otherwise refused with the reason on stderr):

```bash
python3 -m crm.review --db out/crm.sqlite init --set dev
python3 -m crm.review --db out/crm.sqlite list          # proposal, case, contact, version, status
python3 -m crm.review --db out/crm.sqlite show PRP-DEV-001
python3 -m crm.review --db out/crm.sqlite correct PRP-DEV-001 --version 1 --set due_date=2026-12-31
python3 -m crm.review --db out/crm.sqlite approve PRP-DEV-001 --version 2
python3 -m crm.review --db out/crm.sqlite history PRP-DEV-001
python3 -m crm.review --db out/crm.sqlite dump          # CRM records as JSON
```

## How it works

Design decisions (the full list is in `docs/decisions.md`):

1. **The proposer returns data, the approval step writes.** Rules, the test double and a future model all implement one function that gets plain data and returns a proposal; none can reach the store. A test checks the imports and the signature. The cost: an extra validation layer. (`crm/rules.py`, `crm/review_queue.py`)
2. **Strict schema for every proposal.** Closed lists, real `YYYY-MM-DD` dates, contact and company must match the CRM, no unknown keys. A broken or hostile response becomes a blocked, flagged item, never a write. (`crm/schema.py`, `crm/mock_provider.py`)
3. **Approval is bound to a version and a record state.** It is refused for an old version, a repeated decision, a blocked or out-of-scope item, an already applied source, or a record that changed since the proposal. (`crm/review_queue.py`)
4. **Record, applied sources and events commit together.** A test forces a crash in the middle and reads the file back through a second connection. The refusal itself is recorded separately. (`crm/store.py`)
5. **`?` means "not stated"; a `?` field blocks approval.** One rule covers gaps, conflicts and corrections. (`ReviewQueue.blocking_fields`)
6. **Text in a message is data.** Instructions are flagged and the whole case is out of scope. (`crm/rules.py`)
7. **Frozen data, answer files apart.** The rules read only inputs and state, never the answer files; every rule pattern must be matched by at least one dev case, and a test enforces it. (`crm/dataset.py`, `tests/test_rules.py`, `data/manifest.sha256`)

Details: `docs/architecture.md`.

## Results

Measured on WSL2 Linux, Python 3.12.3, 4 December 2026. Counts of what exists and behaves as described; no accuracy figure is claimed.

| What | Value | Reproduce |
|---|---|---|
| Dev cases / test cases | 20 / 40 | `make check-data` |
| Data equals the seed output and the manifest | OK | `make check-data` (`manifest: OK`) |
| Unit tests | 126 passing | `make test` (`Ran 126 tests`, `OK`) |
| Dev queue by status | pending 10, blocked 5, duplicate_or_stale 3, out_of_scope 2 (20 items) | `python3 -m crm.review --db out/x.sqlite init --set dev && python3 -m crm.review --db out/x.sqlite list \| cut -f5 \| sort \| uniq -c` |
| Demo: CRM records changed before decisions | 0 | `make demo` (line `CRM records changed before decisions: 0`) |
| Demo: records changed by the simulated approvals | 2 of 20 | `make demo` (line `records changed by approved decisions`) |
| Demo repeatable | identical text on two runs | `make demo > a.txt; make demo > b.txt; cmp a.txt b.txt` |

Not measured yet: how accurate the proposals are on the frozen test set, how often the approval step stops a wrong write, model behaviour and cost. That is stage C.

## Working with agents

`AGENTS.md` holds the commands and rules for coding agents, and `CLAUDE.md` points to it. Skills and an auditing agent are planned for a later stage and are not in the repo yet.

## Limits

1. All data is synthetic and its wording is templated. The rules match that wording; they say little about real emails and notes.
2. **The test set is not a clean blind test for the rules' author.** The generator in this repo (`data/generate.py`) holds the test-set sentences next to the dev ones, so the author of the rules could have known them. Nobody can prove they did not. What is enforced from here on: every rule pattern must be matched by at least one dev case (`tests/test_rules.py`), and patterns without one were removed. A result on the test set in stage C will be reported as measured on a set visible to the author, not as a blind test.
3. Only two kinds of instruction in a message are recognised (delete, approve automatically) because those are the ones in the dev set. A message asking for something else ("send an email") is not flagged as an instruction; it is treated as ordinary text and, having no stage, step or date, becomes a blocked item.
4. No integration with a commercial CRM or mailbox; the only CRM is a local SQLite file behind an interface.
5. One operator on one machine: no accounts, roles or concurrent use. Decisions from the command line and from `make demo` carry the actor kind `human` by convention; there is no login.
6. The audit trail records who-kind, not who. It is not tamper-proof and there is no automatic undo. A decision on a proposal that does not exist is refused with a reason but leaves no trail entry (events belong to a proposal).
7. A message with a recognised instruction is sent to a human as out of scope as a whole, even if it also contains a real update. Safe, but it costs the human a step.
8. Before any client use: real-data permissions, retention and a real CRM adapter would have to be added and tested.

---

Built with coding agents (Claude Code, Codex). Checked by tests and a reproducible data manifest.
