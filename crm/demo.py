"""`make demo`: the whole flow on the dev set, with simulated decisions.

Builds a fresh database under out/, shows the CRM and the proposals, proves no record changed
before any decision, then plays four decisions that are labelled SIMULATED (they are not a real
user's decisions): an approval, a correction followed by a separate approval of the new version,
a rejection and an approval attempt that is refused. Ends with the CRM after and the audit trail.
No network, no key, no clock: times come from a fixed repeatable clock, so two runs print the same text.
"""
import argparse
import datetime as dt
import sys
from pathlib import Path

from crm.dataset import DATA_DIR
from crm.review import (FIELD_NAMES, format_history_line, format_list_line, format_show, init_database,
                        status_counts)
from crm.review_queue import FixedClock, Refused, ReviewQueue
from crm.store import SqliteStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "out" / "demo.sqlite"
TABLE_FIELDS = ("contact", "company", "stage", "next_step", "due_date")


def _table(rows, header):
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    return [fmt.format(*r).rstrip() for r in [header, *rows]]


def _row(record):
    return (record.contact_id, record.company_id, record.stage, record.next_step, record.due_date)


def _snapshot(db_path):
    with SqliteStore(db_path, read_only=True) as store:
        return {r.contact_id: r.as_dict() for r in store.list_records()}


def _proposal_block(queue, item):
    """All five fields for one proposal: the CRM value -> the proposed value, then the source."""
    detail = queue.get(item["proposal_id"])
    event = queue.history(item["proposal_id"])[0]  # the `proposed` event: record before, proposed after
    sources = event["detail"].replace("sources: ", "")
    lines = [f"  {item['proposal_id']}  {item['status']}  [source: {sources}]"]
    for name in FIELD_NAMES:
        lines.append(f"    {name:<11} {event['before'][name]} -> {event['after'][name]}")
    if item["status"] in ("duplicate_or_stale", "out_of_scope"):
        lines.append("    no field proposed; flag " + ", ".join(detail["flags"]))
    unknown = [k for k, v in event["after"].items() if v == "?"]
    if unknown and item["status"] == "blocked":
        lines.append(f"    unknown, blocks approval: {', '.join(unknown)}")
    return lines


def run(out=None, data_dir=DATA_DIR, db_path=DEFAULT_DB, set_name="dev"):
    """Print the demo; return the number of CRM records that changed before any decision (must be 0)."""
    out = out or sys.stdout

    def emit(line=""):
        print(line, file=out)

    db_path = Path(db_path)
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)  # fresh every time; never a user database
    _, items = init_database(db_path, set_name, data_dir, clock=FixedClock())
    before = _snapshot(db_path)

    emit("approval-first-crm demo: proposals first, a human decision second, a write last")
    emit(f"dataset: {set_name}; database: {db_path.name}, created fresh; times come from a fixed clock")
    emit()
    emit(f"CRM before ({len(before)} records)")
    with SqliteStore(db_path, read_only=True) as store:
        for line in _table([_row(r) for r in store.list_records()], TABLE_FIELDS):
            emit("  " + line)
    emit()
    counts = ", ".join(f"{k} {v}" for k, v in sorted(status_counts(items).items()))
    emit(f"proposed: {len(items)} queue items ({counts})")
    emit("each block: all five fields, the CRM value -> the proposed value ('?' = not stated, the CRM value stays), and the source")
    with SqliteStore(db_path, read_only=True) as store:
        queue = ReviewQueue(store)
        for item in items:
            for line in _proposal_block(queue, item):
                emit(line)
    after_ingest = _snapshot(db_path)
    changed = sum(1 for k in before if before[k] != after_ingest.get(k)) + abs(len(before) - len(after_ingest))
    emit()
    emit(f"CRM records changed before decisions: {changed}")

    by_status = {}
    for item in items:
        by_status.setdefault(item["status"], []).append(item["proposal_id"])

    with SqliteStore(db_path) as store:
        queue = ReviewQueue(store, clock=FixedClock("2026-12-04T10:00:00Z"))

        def step(title, pid):
            emit()
            emit(f"--- SIMULATED decision: {title} ---")
            emit(format_show(queue.get(pid)))

        def attempt(text, call):
            try:
                call()
                emit(f"  SIMULATED {text} -> done")
            except Refused as exc:
                emit(f"  SIMULATED {text} -> refused: {exc}")

        approve_ok, to_correct = by_status["pending"][0], by_status["pending"][1]
        step("approve a correct entry", approve_ok)
        attempt(f"human approves {approve_ok} v1", lambda: queue.approve(approve_ok, 1))

        item = queue.get(to_correct)
        new_due = (dt.date.fromisoformat(item["fields"]["due_date"]) + dt.timedelta(days=7)).isoformat()
        step("correct the date, then approve the new version", to_correct)
        attempt(f"human corrects {to_correct} v1: due_date={new_due}",
                lambda: queue.correct(to_correct, 1, {"due_date": new_due}))
        attempt(f"human approves {to_correct} v1 (the old version)", lambda: queue.approve(to_correct, 1))
        attempt(f"human approves {to_correct} v2", lambda: queue.approve(to_correct, 2))

        with_conflict = [p for p in by_status["blocked"] if queue.get(p)["conflicts"]]
        unsolved = (with_conflict or by_status["blocked"])[0]
        step("reject a proposal that cannot be settled", unsolved)
        attempt(f"human tries to approve {unsolved} v1", lambda: queue.approve(unsolved, 1))
        attempt(f"human rejects {unsolved}: the sources disagree",
                lambda: queue.reject(unsolved, "the sources disagree, ask the salesperson"))

        outside = by_status["out_of_scope"][0]
        step("approve a proposal that is out of scope", outside)
        attempt(f"human tries to approve {outside} v1", lambda: queue.approve(outside, 1))

        emit()
        emit("CRM after the simulated decisions")
        after = _snapshot(db_path)
        moved = [k for k in after if after[k] != before[k]]
        rows = []
        for contact in moved:
            for name, label in zip(FIELD_NAMES, TABLE_FIELDS):
                if before[contact][name] != after[contact][name]:
                    rows.append((contact, label, before[contact][name], after[contact][name]))
        for line in _table(rows, ("contact", "field", "before", "after")):
            emit("  " + line)
        emit(f"  records changed by approved decisions: {len(moved)}; unchanged: {len(after) - len(moved)}")
        emit()
        emit("audit trail (id, time, actor, type, version, before/after or reason)")
        for pid in (approve_ok, to_correct, unsolved, outside):
            emit(f"  {pid}")
            for event in queue.history(pid):
                emit("    " + format_history_line(event).replace("\t", "  "))
        final_counts = ", ".join(f"{k} {v}" for k, v in sorted(status_counts(queue.list_items()).items()))
        emit()
        emit(f"queue now: {final_counts}")
    return changed


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(DEFAULT_DB), help="demo database (recreated on every run)")
    args = ap.parse_args(argv)
    return 0 if run(db_path=args.db) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
