# Worked run: `add-dev-case`

One real run of the skill in `.agents/skills/add-dev-case/SKILL.md`, on 12 December 2026, by an AI agent (offline, no key). The skill was followed step by step; this page is the log.

## Goal

Add one new synthetic dev case of the kind `clear` (stage, next step and date all stated, one source, a call note) without touching the frozen data.

## What was done

1. **Read** `AGENTS.md` and the existing data. The next free numbers: case `DEVX-001`, contact `CONTACT-201`, company `COMPANY-101`, source `DEVX-001-note`. None of them occurs in `data/dev` or `data/test`.
2. **Case**, in `tests/extra_dev/dev/` (new files, same layout as `data/dev/`):
   - `inputs.jsonl`: a call note dated 2026-05-12: "Call note: They accepted and signed the quote for the invoice checking service. Next step: a call on 2026-05-26."
   - `state.jsonl`: starting record `proposal` / `follow_up` / due 2026-05-10, last updated 2026-04-20, no applied sources.
   - `labels.jsonl`: expected `won` / `call` / `2026-05-26`.
3. **Why not `data/dev/`**: the folder is generated and frozen by a manifest, and `make check-data` demands exactly 20 cases there. The extra set leaves `data/manifest.sha256`, `data/test/`, `holdout/` and `crm/rules.py` as they were.
4. **Tests**: new file `tests/test_extra_dev.py`, 7 tests: the three files line up; ids and sentences do not collide with the frozen sets; the data is synthetic (no e-mail, phone, link, path or forbidden word); the rules give the labelled proposal with a source for each field and it is valid under the strict schema; the case goes through the real queue (initial state unchanged while pending, after `approve` exactly stage, next step, due date and `updated_on` change).

## Commands and results

```text
$ python3 -m unittest tests.test_extra_dev
Ran 7 tests in 0.131s
OK

$ make test
Ran 244 tests in 32.171s        (237 before this run)
OK

$ make check-data
dev: 20 cases
test: 40 cases (clear 20, gap_or_conflict 10, repeat_or_stale 5, out_of_scope 5)
manifest: OK

$ make eval && git status --short -- results data holdout crm/rules.py
                                 (empty: results/offline.json is byte-identical)

$ python3 -m crm.eval --data-dir tests/extra_dev --set dev --out out/extra-dev-eval.json
  all five fields right: 1 / 1
  correct writes: 1; wrong writes after review: 0; unauthorized mutations: 0
```

## What this shows and what it does not

- The skill produces a case, a test and a clean diff that touches no frozen file.
- The extra case was written to be one the current rules read correctly. It says nothing about the quality of the rules (see the Results tables in the README for that) and it is not part of any measurement.
