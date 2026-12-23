# Approval-first CRM

For sales and support teams that want human approval before AI-proposed changes reach the CRM.
This demo drafts changes with source quotes and applies only the version a person approves.
It does not connect to a live CRM or mailbox.

**What it shows:** no CRM record changes until a person approves a specific version, and the log ties each write to that version.
**What it does not show:** good reading of emails. The drafts come from simple offline keyword rules, not a language model, so most need a person to fill in or fix a field (see [Results](#results)).

**Po polsku.** To pokaz samej bramki zatwierdzania: program proponuje zmianę w danych klienta z cytatem z maila, a zapisuje dopiero wersję zatwierdzoną przez człowieka. Czyta tylko angielskie przykłady i zwykle wymaga poprawki. Nie łączy się z prawdziwym CRM ani skrzynką.

Built by AI coding agents to one person's acceptance criteria ([who did what](#who-did-what)) · [Case study, EN/PL](docs/case-study.md)

## The problem

If a draft goes straight into the CRM, a bad interpretation can become a customer record.

**Run `make demo` to see `CRM records changed before decisions: 0`.** The demo then shows simulated
decisions and the audit events that connect each write to the version approved.

![Terminal excerpt with the source email, proposed changes and simulated approval](docs/img/review.png)

## Quickstart

```sh
git clone https://github.com/krolmiki-bot/approval-first-crm.git
cd approval-first-crm
make quickstart
```

`make quickstart` runs the demo and the offline evaluation. Clone plus quickstart took about **1 second**
on an Apple M5 Mac (2026-12-16). Requires Git, Make and Python 3.8+ (see `make test`).
After cloning, the demo and evaluation run offline with the standard library and no API key or installation cost.
Run `make review` for an interactive queue of synthetic cases in `out/review.sqlite`.

## Try it on your own email

```sh
make try EMAIL=examples/email.txt
make try EMAIL="your email.txt" NOTE="your call note.txt"
```

The offline rules recognise a limited set of English phrases. On other emails, expect `?` fields for a person to fill in.
Use UTF-8 message bodies. The rules treat them as received today and use a single fictional contact.
The command shows the proposed fields and their source quotes and saves the item in `out/try.sqlite`.
Identical text opens its existing item. Local SQLite stores the input text, so use redacted copies for the trial.
To inspect the queue or take an explicit decision, use the commands below.

## What it does

- Reads an email and optional call note, quotes the evidence for proposed fields, and flags gaps or conflicts.
- Keeps an editable review queue. Correction creates a new version, and approval applies only the current version.
- Records the approved change and its audit events in the same SQLite transaction.
- Uses 60 synthetic cases (20 dev, 40 test) for the demo and evaluation. Run `make check-data` to verify the fixtures and manifest.

![Event log showing the proposed, approved and written events for the same version](docs/img/audit.png)

Regenerate the screenshots with Chrome and `python3 scripts/screenshots.py`. Use `CHROME_BIN` to specify the executable.

## How it works

```mermaid
flowchart LR
    S[Email or note] --> P[Offline rules] --> Q[Validated proposal in queue]
    Q --> H{Human decision on a version}
    H -->|correct| Q
    H -->|reject| X[No record change]
    H -->|approve| T[One transaction: record, applied sources, audit events]
```

- **Drafting and writing use separate paths.** The rules receive plain data and return a proposal. Only the review queue can apply it.
- **Validation blocks unknown values.** A `?` field stays blocked until resolved; strict dates, closed lists and fixed identifiers limit what can apply.
- **Approval checks the version and record state.** An old correction or a changed record needs another review.
- **Record and audit events commit together.** Tests force a transaction failure and read the database back through another connection.

See [architecture](docs/architecture.md) and [design decisions](docs/decisions.md) for the data model and tradeoffs.

### Terminal commands

```sh
python3 -m crm.review --db out/try.sqlite list
python3 -m crm.review --db out/try.sqlite show PROPOSAL_ID
python3 -m crm.review --db out/try.sqlite approve PROPOSAL_ID --version VERSION
python3 -m crm.review --db out/try.sqlite history PROPOSAL_ID
```

Replace `PROPOSAL_ID` and `VERSION` with the ID and numeric version shown in the queue.
The same CLI exposes `correct`, `reject` and `dump`. Run `python3 -m crm.review --db out/try.sqlite --help` for the commands.

## Results

The rules got all five fields right in **3 of 30** test proposals and **2 of 30** holdout proposals.
Applying every draft without review would have left a wrong or incomplete record in **28 of 34** cases, mostly because the draft missed a field. The 34 are the 30 expected-proposal cases plus 4 instructions that were not recognised; the count runs on a copy and nothing is executed.
In short: the rules rarely fill every field, and nothing reaches the record without approval of the current version.
The simulated reviewer uses the answer key, making this a simulation of perfect control, not a measure of human accuracy.

Measured on WSL2 Linux, Python 3.12.3, on 4 December 2026.
The frozen synthetic set was visible to the author of the rules, so it was not a blind test.
The separate holdout was hidden before measurement.

| What | Test set | Hidden holdout | Reproduce |
|---|---:|---:|---|
| All five fields right | 3 / 30 | 2 / 30 | `make eval`, `make eval-holdout` |
| Wrong or incomplete records if every draft were applied | 28 of 34 | 28 of 32 | same |
| Wrong writes after the simulated, ideal review | 0 | 0 | same |
| Changes without approval (with the simulated reviewer) | 0 | 0 | same |

[All metrics, field by field](docs/results.md), with the command and JSON field for each.

The wrong test fields (47 of them) were all unknown stages or next steps. None of the 20 clear test
cases was fully right (`make eval`, `by_category`). Four of five instructions went to the blocked queue
without an instruction flag. The evaluator's direct-write counter is a simulation on a copy.
See [metric definitions](docs/architecture.md) for how it counts validation, review and writes.

### Hidden holdout set

The holdout had 40 synthetic cases in the same 20 / 10 / 5 / 5 mix as the test set. A separate AI
agent wrote it and another checked the labels (37 agreed, 3 disputable, 0 wrong). No human labelled
it. Its manifest preceded the first run; the rules were frozen at `e4dfc02`.
[Holdout methodology and label checks](docs/holdout.md) · Reproduce with `make eval-holdout`.

## Model path (not measured)

`make eval-llm` and `make demo-llm` use the same queue and validation with `claude-haiku-5-5` and report `not measured` without a key.
No key was used in this repo and no paid call was made, so the live request shape and cost remain unverified.

`make cost-estimate` gives **$0.0186 for 40 cases**, offline. See [design decisions](docs/decisions.md) and `config/llm.json` for assumptions and the run limit.
The code estimates the full run before calling, tracks reported usage, and blocks invalid responses in the queue.

## Working with agents

The owner accepted the scope and build stages. Coding agents built and tested the project with unit tests, stage gates and offline measurements. Independent agents reviewed the stages.

- Ask Codex or Claude Code to use `add-dev-case` to add a synthetic dev case and test. [Worked example](docs/examples/add-dev-case-run.md).
- Ask Codex or Claude Code to use `refresh-eval` to check the manifest and compare repeated results. [Worked example](docs/examples/refresh-eval-run.md).
- Ask Claude Code to use `approval-auditor` on `out/demo.sqlite` after `make demo` to match writes to approvals. [Example report](docs/examples/approval-audit-example.md).

## Security

- Bundled fixtures are synthetic. Keep real personal and customer data out of fixtures.
- `make demo`, `make review`, `make try` and `make eval` run offline. `make setup-llm` downloads the optional Anthropic SDK into the local `.venv`.
- `make demo-llm` and `make eval-llm` send synthetic message text, source metadata and selected CRM state to the paid Anthropic API by default. The CLI reads the key only from the `ANTHROPIC_API_KEY` environment variable.
- Demo and review queues use Git-ignored SQLite files under `out/`. `make try` saves the input text there too, so use redacted copies.
- Applying a proposal requires explicit approval of the current version and a matching record snapshot. The write and its audit events commit together.
- The pre-commit hook runs Gitleaks and fails if Gitleaks is not installed. CI runs tests and fixture checks.
- See [Limits](#limits) for local access and audit trail constraints.

## Limits

- Synthetic, English fixtures cover limited wording. The frozen test set was visible to the rules author,
  and the holdout was checked by AI agents. Neither measures accuracy on real emails.
- The rules recognise only the dev set's delete and auto-approve instruction patterns. Source text cannot
  execute actions. Recognised instructions send the entire case to a person, even if it includes a real update.
- The simulated reviewer has the answers. Its write results do not measure human accuracy.
- Local SQLite, one operator, no login or roles. The audit trail records actor kind and version. It is editable
  by anyone with database access and has no automatic undo. The audit agent checks consistency of that same log.
- Before a client rollout, validate on representative messages and add a real adapter, access controls and retention.

## Who did what

- **The owner (a person):** chose the task, wrote down the acceptance criteria and the limits (synthetic data only, no paid calls without a go-ahead, nothing published without a named approval), and accepted each build stage.
- **AI agents:** Claude Code agents built the project and its tests, data generator, gates, skills, auditing agent and documentation. Separate agents wrote and checked the hidden holdout set, and independent agents reviewed the build stages. Codex updated the README, added the quickstart and captured the demo.
- **Checked by:** the unit tests, the stage gates, the data manifest and the reproducible results above. No person reviewed the code line by line, and no person labelled or checked the holdout set.
