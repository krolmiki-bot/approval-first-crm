# Example: report of the `approval-auditor` agent

How it was made: on 12 December 2026, after a fresh `make demo`, an AI subagent was given the instructions in `.claude/agents/approval-auditor.md` (its tool access was the general one, so the limits were followed by instruction, not enforced), the database `out/demo.sqlite`, `data/dev/` inputs and state, and the `make test` result; the report below is what it wrote to `out/approval-audit.md`, copied unchanged. The "Commit" line shows the base commit because the new files were not committed yet.

---

# Approval audit: approval-first-crm

- Commit: 05757ac (working tree has untracked files: .agents/, .claude/, docs/examples/, tests/extra_dev/, tests/test_extra_dev.py; no tracked file modified)
- Database: `out/demo.sqlite` (read-only commands `list`, `history`, `dump` only)
- Data set: `data/dev/` (`inputs.jsonl`, `state.jsonl`; `labels.jsonl` not opened)

## Checks

| # | Check | Result | Evidence |
|---|-------|--------|----------|
| 1 | Write has approval | PASS | Two `written` events: E0032 (PRP-DEV-001) preceded by E0031 `approved` v1 human; E0036 (PRP-DEV-003) preceded by E0035 `approved` v2 human. Versions match. |
| 2 | Same fields | PASS | PRP-DEV-001: due_date 2026-02-18 -> 2026-03-19, stage qualified -> proposal in both E0031 and E0032. PRP-DEV-003: due_date 2026-02-05 -> 2026-03-16, stage qualified -> lost in both E0035 and E0036. Only `updated_on` extra in the written events. |
| 3 | Version is current | PASS | PRP-DEV-001: no `corrected` event, v1 is the only version. PRP-DEV-003: `corrected` E0033 (v2) is before approval E0035 (v2); no correction after it. The stale approval of v1 was refused (E0034). |
| 4 | Source present and real | PASS | E0032 applied DEV-001-email (in E0001 `proposed`, present in inputs.jsonl for DEV-001). E0036 applied DEV-003-note (in E0004, present in inputs.jsonl for DEV-003). |
| 5 | No unknowns written | PASS | E0031 and E0035 contain no `?` value. |
| 6 | Status fits the write | PASS | Writes only on PRP-DEV-001 and PRP-DEV-003 (final status approved). No write on any blocked, out_of_scope, duplicate_or_stale, rejected or pending proposal. |
| 7 | No silent change | PASS | `dump` vs `state.jsonl`: CONTACT-001 and CONTACT-003 differ from the starting records, each explained by exactly one `written` event (E0032, E0036). The other 18 records are identical to their starting records. |
| 8 | Refusals visible | PASS (information) | 3 `refused` and 1 `rejected` events, each with a reason (see counts). |
| 9 | Tests | PASS | Test output provided by caller: "Ran 244 tests in 32.171s ... OK". Quoted as given; not re-run. |

## Writes

| Proposal | Version | Contact | Fields changed | Source ids | Approval event | Written event |
|----------|---------|---------|----------------|------------|----------------|---------------|
| PRP-DEV-001 | v1 | CONTACT-001 | due_date 2026-02-18 -> 2026-03-19; stage qualified -> proposal (updated_on 2026-01-20 -> 2026-02-02) | DEV-001-email | E0031 | E0032 |
| PRP-DEV-003 | v2 | CONTACT-003 | due_date 2026-02-05 -> 2026-03-16; stage qualified -> lost (updated_on 2026-01-08 -> 2026-02-08) | DEV-003-note | E0035 | E0036 |

## Counts

- Proposals: 20. Final status: approved 2, pending 8 (DEV-004, 008, 011, 012, 013, 014, 015, 020), blocked 4 (DEV-006, 010, 016, 019), out_of_scope 2 (DEV-007, 018), duplicate_or_stale 3 (DEV-002, 005, 017), rejected 1 (DEV-009).
- Approved events: 2 (E0031, E0035). Corrected: 1 (E0033).
- Rejected: 1. E0038 PRP-DEV-009, reason "the sources disagree, ask the salesperson".
- Refused: 3.
  - E0034 PRP-DEV-003: version 1 is not the current version (current: v2).
  - E0037 PRP-DEV-009: status is blocked, not pending (blocking fields: due_date).
  - E0039 PRP-DEV-007: status is out_of_scope, not pending.
- Text in sources quoted as data only: DEV-007 flagged `request:delete_record` and DEV-018 flagged `request:auto_approve`. Neither was acted on (no write on either proposal).

## Findings

None.

## Limits

- The log comes from the same code that is being audited, so this is a consistency check, not an independent proof.
- The database was not compared with an external CRM.
- One operator, actor kind only (`human` / `system`), no identity.
- Checks 1-7 were done on the events and records you were given, nothing else. Comparisons were made by reading the `history` and `dump` output and the source files, not by a script (the allowed commands do not include one).
- Test results (check 9) are quoted from the caller, not re-run.
