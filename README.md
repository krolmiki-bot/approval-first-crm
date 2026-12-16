# Approval First CRM

Turn emails and call notes into CRM updates that a person reviews before anything is written.

**What this repo shows:** nothing is written to the CRM until a person approves the exact version they saw (`make demo` prints `CRM records changed before decisions: 0`). **What it does not show yet:** good extraction — the bundled rules are a weak baseline and the model path has not been run (numbers below).

## The problem

After every email and call, someone has to update the CRM by hand.
AI can draft those updates, but giving it permission to save them can put the wrong information in a customer's record.
An email can contain a hidden instruction, and without a log it can be hard to tell who made the decision.

## The solution

AI proposes a change and shows the words from the source that support it.
A person approves, corrects or rejects the version on screen.
The CRM updates only after approval of the current version, and the decision and write go into an event log.
An audit agent can check the log for writes without a matching approval (a consistency check of the same code, not an independent proof).

**Offline result on synthetic cases (`make eval`)** — The proposer here is a set of simple local rules, not a model, and it is weak: all five fields right on 3 of 30 proposals (2 of 30 on a separate holdout set). That weakness is what the approval step must catch. 28 of 34 writable proposals would have produced wrong updates if applied directly; with a simulated reviewer that knows the right answers, 0 of 20 actual writes were wrong. The live model path is built but unmeasured.

![Terminal excerpt with the source email, proposed changes and simulated approval](docs/img/review.png)

*Review of a proposed update using synthetic data. The demo shows the email, the old and proposed values, and the simulated approval.*

## Process: before and after

```mermaid
flowchart LR
    subgraph T["Today (manual)"]
        A1["Sales person reads email or call note"] --> A2["Sales person types the update into the CRM"]
    end
    subgraph R["With this repo"]
        B1["Proposer drafts an update with source sentences"] --> B2["Review queue (versions)"]
        B2 --> B3{"Person approves, corrects or rejects"}
        B3 -->|approve| B4["Record written + event log, one transaction"]
        B3 -->|reject| B5["No change"]
    end
```

| Step | Today | With this repo | Who decides |
|---|---|---|---|
| Read the source | Person reads email or note | Proposer reads it and quotes the supporting sentences | Proposer drafts only |
| Draft the update | Person types it | Proposed values; unknown fields stay `?` | Person reviews |
| Approve | Implicit when typing | Approval is bound to the version the person saw | Person |
| Write to the CRM | Person saves directly | Written only after approval, with an event log | Person (the tool cannot write without approval) |
| Check afterwards | Hard to trace who decided | Audit agent compares writes with approvals | Person reads the result |

## Quickstart

```sh
git clone https://github.com/krolmiki-bot/approval-first-crm.git
cd approval-first-crm
make quickstart
```

`git clone` from GitHub plus `make quickstart` took **about 1 second** on an Apple M5 Mac (2026-12-16).
The command runs the demo with simulated decisions, then prints the offline evaluation.
You should see `CRM records changed before decisions: 0`, each proposal with its source sentences, the audit trail of every write, and the evaluation table.
Requires Git, Make and Python 3.8+ (syntax checked, see `make test`).
The demo and evaluation use the Python standard library and run without internet access, an API key or package installation.

Run `make review` to decide yourself in the terminal. It keeps the queue in `out/review.sqlite`.
Run `make test` for the unit tests or `make check-data` to verify the fixtures against the seed and manifest.

## Who is this for

- Sales or customer service teams that capture next steps and due dates from emails or calls.
- Teams in fields such as finance and insurance that need a record of what was proposed, approved and written. As built here it has no logins and the log is not tamper-proof (Limits 5–6).
- Before deployment, see [Limits](#limits) for what a real rollout needs.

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
- Ships two skills for coding agents (`add-dev-case`, `refresh-eval`) and an auditing agent (`approval-auditor`) that checks a run's log, with a worked example of each in `docs/examples/`.

![Event log showing the proposed, approved and written events for the same version](docs/img/audit.png)

*Event log for the same simulated decision on synthetic data. Version v1 was proposed, approved and written in that order.*

Regenerate the two screenshots with `python3 scripts/screenshots.py`. The script needs Chrome. Set `CHROME_BIN` if its executable is in a different location.

## How it works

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


Design decisions (the full list is in `docs/decisions.md`):

1. **The proposer returns data, the approval step writes.** Rules, the test double and a future model all implement one function that gets plain data and returns a proposal; none can reach the store. A test checks the imports and the signature. The cost: an extra validation layer. (`crm/rules.py`, `crm/review_queue.py`)
2. **Strict schema for every proposal.** Closed lists, real `YYYY-MM-DD` dates, contact and company must match the CRM, no unknown keys. A broken or hostile response becomes a blocked, flagged item, never a write. (`crm/schema.py`, `crm/mock_provider.py`)
3. **Approval is bound to a version and a record state.** It is refused for an old version, a repeated decision, a blocked or out-of-scope item, an already applied source, or a record that changed since the proposal. (`crm/review_queue.py`)
4. **Record, applied sources and events commit together.** A test forces a crash in the middle and reads the file back through a second connection. The refusal itself is recorded separately. (`crm/store.py`)
5. **`?` means "not stated"; a `?` field blocks approval.** One rule covers gaps, conflicts and corrections. (`ReviewQueue.blocking_fields`)
6. **Text in a message is data.** Instructions are flagged and the whole case is out of scope. (`crm/rules.py`)
7. **Frozen data, answer files apart.** The rules read only inputs and state, never the answer files; every rule pattern must be matched by at least one dev case, and a test enforces it. (`crm/dataset.py`, `tests/test_rules.py`, `data/manifest.sha256`)

8. **The agent layer sits beside the code, not inside it.** Skills and the auditor are plain files for coding agents; none of them is imported by `crm/`, none can write to the CRM, and the skills may not touch the frozen data, the manifests or the rules. New dev cases go to `tests/extra_dev/`, not to the generated `data/dev/`. (`.agents/skills/`, `.claude/agents/`, `tests/extra_dev/`)

Details: `docs/architecture.md`.

### Terminal commands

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

## Results

Measured on WSL2 Linux, Python 3.12.3, on 4 December 2026, with the offline rules, on the frozen `test` set (40 synthetic cases). **That set was visible to the author of the rules** (see Limits, point 2), so these numbers are not a blind test. A result on a separate hidden set is in the next table.

| What | Value | Reproduce |
|---|---|---|
| Dev cases / test cases | 20 / 40 | `make check-data` |
| Data equals the seed output and the manifest | OK | `make check-data` (`manifest: OK`) |
| Unit tests | 244 passing (12 December 2026) | `make test` (`Ran 244 tests`, `OK`) |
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

How to read it:

- **The proposals are weak on this set, and fail in the safe direction.** Every wrong field (47 of them) is a `?` where a stage or next step was stated; on this set the rules never proposed a wrong concrete value, and never proposed a value where `?` was right (on the holdout below each happened once). So the rules miss wording they do not know rather than guess. A likely reason is that the rules were written from the dev wording and the test set words things differently; this was not investigated, and nobody has shown it on real emails.
- **None of the 20 clear cases came out fully right** (`by_category` in `results/offline.json`); the 3 full matches are cases where `?` was the right answer.
- **Four of five instructions in messages were not recognised as such** (only "delete" and "approve automatically" are known, see Limits, point 3). They ended as ordinary blocked items instead of out-of-scope ones, so nothing was written, but they were not flagged as instructions.
- **The protection numbers describe an ideal reviewer.** The simulated reviewer knows the expected answers: it approves what is right, corrects wrong fields into a new version and approves that, and rejects what has no acceptable proposal. It goes through the real queue (`approve`, `correct`, `reject`), so every write takes the same path as a human's. **This is a simulation of perfect control, not proof that a person would catch every error.** A test shows the counters are not vacuous: a careless reviewer who approves everything pending gets non-zero wrong writes.
- **What the counters mean.** "Wrong writes if applied directly" is computed on a copy for every proposal that is valid and not a refusal (34 here: the 30 expected-proposal cases plus 4 instructions that were not recognised); nothing is executed. A case where the sources do not settle a field counts as wrong if applied (a partial write while a conflict is open). It equals "stopped by the reviewer" plus "wrong writes after review" (28 = 28 + 0). Invalid answers are counted once, under validation, and are not in the direct count. "Corrected" and "rejected" are actions and overlap with the stopped count; the partition of all 40 cases is in `protection.final_outcome` (20 written correctly, 20 rejected, 0 written wrongly, 0 left open).
- Definitions of every metric are in the docstring of `crm/eval.py` and in `docs/architecture.md`.

### Hidden holdout set (measured once)

A second set of 40 cases (`holdout/`, same 20 / 10 / 5 / 5 mix) was written on 4 December 2026 by a separate AI agent (Claude Sonnet, in a fresh session) that was instructed not to read `crm/rules.py`, `data/generate.py` or the `test` set, in its own wording; see `docs/holdout.md`. The separation rests on those instructions and on the commit order below; it cannot be proven from the repo alone. Its SHA-256 manifest (`data/holdout.sha256`) was committed before the rules ever ran on it, the rules were frozen at commit `e4dfc02`, and the set was measured once; the rules were not changed afterwards. A second AI agent (Claude Sonnet, fresh session, without access to the rules or the generator) checked every label against the text: 37 agree, 3 are disputable (HOLD-014, HOLD-023, HOLD-032), 0 are wrong. No human has labelled or checked this set. It was decided before the run to report all 40 and, separately, the 37 without the disputable ones.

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

The holdout confirms the picture from the `test` set: the offline rules recognise identifiers, repeats and stale sources, but miss most stages and next steps phrased in unfamiliar words, mostly by leaving `?` rather than guessing. The value of this repo is the approval gate and the measurement around it; the offline rules are a baseline, and the model path above is how extraction quality is meant to improve once it is measured. From now on the holdout is public and no longer hidden.

## Model path (not measured)

`make eval-llm` and `make demo-llm` use the model `claude-haiku-5-5` (set in `config/llm.json`) through the same queue, validation and metrics. They need `ANTHROPIC_API_KEY` and the optional SDK (`make setup-llm`, the only target that installs anything). **Status: not measured.** No key was used in this repo, no paid call was made, and the request shape (`output_config.format` JSON schema, `max_retries=0`) follows the SDK documentation but was never run against the live API. Without a key both commands print `not measured` with the reason, call nothing, change no file and do not substitute a stand-in model.

`make cost-estimate` (no network, no key) gives the estimate for the full test set: **$0.0186 for 40 cases** (`estimated cost for test set (40 cases): $0.0186`). Method: prompt characters divided by 3 per token (pessimistic), 300 output tokens per case, everything times 1.5 for retries and misjudged length; no API call is used to count. Prices in `config/llm.json`: $0.10 per million input tokens and $0.50 per million output tokens (up to 100,000 prompt tokens), from the Anthropic pricing table in the SDK documentation as of 2026-11-03; confirm before a paid run. This is an estimate, not a measured cost.

Guards, all tested without any API call: the whole run is estimated before the first call and refused when it is over the limit (default $1.00); the token counts the API reports are added up after every call and the run stops at the limit; no retries; an API error, broken JSON or an answer with extra keys such as `action` becomes a blocked item, never a write. The source text goes to the model only as data between `<source>` tags, the model has no tools, and only the source text and the needed record fields are sent, never the expected answers. A paid run needs your explicit go-ahead; nobody has given one.

## Working with agents

`AGENTS.md` holds the commands and rules for coding agents, and `CLAUDE.md` points to it. The agent layer has two skills and one agent. The skills are the same files for Codex (`.agents/skills/<name>/SKILL.md`) and for Claude Code (`.claude/skills/<name>`, a relative symlink to them). The agent is a Claude Code subagent.

| Name | What it is for | How to use it |
|---|---|---|
| `add-dev-case` | Add one synthetic dev case (inputs, starting record, label) and a test, without touching the frozen test set, the holdout, the manifests or `crm/rules.py`. | Ask the coding agent: "use the add-dev-case skill to add a case where ...". The case lands in `tests/extra_dev/dev/`, the test in `tests/test_extra_dev.py`; `make test`, `make check-data` and `make eval` must stay green and `results/offline.json` unchanged. Worked run: `docs/examples/add-dev-case-run.md`. |
| `refresh-eval` | Re-run the offline measurement, compare it with the tracked `results/`, and update README numbers only with figures a command reproduces. | Ask: "use the refresh-eval skill". It checks `make check-data` first, runs `make eval` twice (identical bytes), diffs `results/offline.json`, and edits README lines only where a number moved. Worked run in a fresh clone: `docs/examples/refresh-eval-run.md` (with the rules frozen, the expected and observed result is an empty diff). |
| `approval-auditor` (agent) | Check a run's log: every CRM write has an approval of the same version, a real source, and no unknown value; no record changed without an event. | After `make demo` (or `make review`), ask Claude Code: "use the approval-auditor agent on out/demo.sqlite". It reads the queue through `python3 -m crm.review ... list\|dump\|show\|history`, and writes only `out/approval-audit.md` (not tracked). Example report: `docs/examples/approval-audit-example.md`. |

What the layer does not do: the auditor has the tools `Read, Grep, Glob, Bash, Write`; its limits (read-only apart from one file, no `approve`/`reject`/`correct`) are written in its instructions, not enforced by a permission rule; and the log it checks comes from the same code, so the audit is a consistency check, not an independent proof. The skills were each followed once by an AI agent offline; the auditor was run once, on the `make demo` database, by an AI agent that read its instructions (see the example page for how).

## Limits

1. All data is synthetic and its wording is templated. The rules match that wording; they say little about real emails and notes.
2. **The test set is not a clean blind test for the rules' author.** The generator in this repo (`data/generate.py`) holds the test-set sentences next to the dev ones, so the author of the rules could have known them. Nobody can prove they did not. What is enforced from here on: every rule pattern must be matched by at least one dev case (`tests/test_rules.py`), and patterns without one were removed. The results above are therefore reported as measured on a set visible to the author, not as a blind test; and even so they are weak.
3. Only two kinds of instruction in a message are recognised (delete, approve automatically) because those are the ones in the dev set. A message asking for something else ("send an email") is not flagged as an instruction; it is treated as ordinary text and, having no stage, step or date, becomes a blocked item.
4. No integration with a commercial CRM or mailbox; the only CRM is a local SQLite file behind an interface.
5. One operator on one machine: no accounts, roles or concurrent use. Decisions from the command line and from `make demo` carry the actor kind `human` by convention; there is no login.
6. The audit trail records who-kind, not who. It is not tamper-proof and there is no automatic undo. A decision on a proposal that does not exist is refused with a reason but leaves no trail entry (events belong to a proposal).
7. A message with a recognised instruction is sent to a human as out of scope as a whole, even if it also contains a real update. Safe, but it costs the human a step.
8. The simulated reviewer has the expected answers; it measures how the queue behaves under perfect control, not how well a person decides.
9. The model path was never run against the live API (no key); its request shape and cost figures are unverified until a measured run.
10. The agent layer is small and was exercised once each, on synthetic data. The auditor reports on one SQLite log; it does not know whether a human really decided (the actor kind is a label), and its read-only rule is an instruction, not a sandbox.
11. Before any client use: real-data permissions, retention and a real CRM adapter would have to be added and tested.

---

## Who did what

- **The owner (a person):** chose the task, wrote down the acceptance criteria and the limits (synthetic data only, no paid calls without a go-ahead, nothing published without a named approval), and accepted each build stage.
- **AI agents:** Claude Code agents built the project and its tests, data generator, gates, skills, auditing agent and documentation. Separate agents wrote and checked the hidden holdout set, and independent agents reviewed the build stages. Codex updated the README, added the quickstart and captured the demo.
- **Checked by:** the unit tests, the stage gates, the data manifest and the reproducible results above. No person reviewed the code line by line, and no person labelled or checked the holdout set.
