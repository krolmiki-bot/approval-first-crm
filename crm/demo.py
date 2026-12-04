"""`make demo`: read-only preview of the frozen dev cases and the CRM records.

Loads the dev starting state into a fresh SQLite file under out/, shows sources
and records through a read-only connection, and proves nothing changed.
No network, no key, no clock: two runs print identical text.
"""
import argparse
import sys
from pathlib import Path

from crm.dataset import DATA_DIR, load_set
from crm.store import SqliteStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "out" / "demo.sqlite"
FIELDS = ("contact", "company", "stage", "next_step", "due_date")
SHOWN_KINDS = ("email", "note", "email+note")  # one example case of each


def _kind(case):
    return "+".join(sorted(s["kind"] for s in case["sources"]))


def _row(record):
    return (record.contact_id, record.company_id, record.stage, record.next_step, record.due_date)


def _snapshot(db_path):
    with SqliteStore(db_path, read_only=True) as store:
        records = store.list_records()
        return [(r.as_dict(), store.applied_sources(r.contact_id)) for r in records]


def _table(rows, header):
    widths = [max(len(str(x)) for x in col) for col in zip(header, *rows)]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    return [fmt.format(*r).rstrip() for r in [header, *rows]]


def _quote(text, limit=360):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + " ..."


def run(out=None, data_dir=DATA_DIR, db_path=DEFAULT_DB, set_name="dev"):
    """Print the demo; return the number of CRM records that changed (must be 0)."""
    out = out or sys.stdout

    def emit(line=""):
        print(line, file=out)

    inputs, state = load_set(data_dir, set_name)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-journal", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)  # fresh every time; never a user database
    with SqliteStore(db_path) as writer:
        writer.load_initial_state(state)

    before = _snapshot(db_path)
    emit("approval-first-crm - stage A demo: read-only preview, no proposals yet")
    emit(f"dataset: {set_name}, {len(inputs)} synthetic cases, fixed reference dates")
    emit(f"database: {db_path.name}, created fresh, {len(before)} records loaded")
    emit()
    emit(f"CRM records ({len(before)})")
    for line in _table([_row_of(r) for r, _ in before], FIELDS):
        emit("  " + line)
    shown = []
    for kind in SHOWN_KINDS:
        match = next((c for c in inputs if _kind(c) == kind), None)
        if match:
            shown.append(match)
    with SqliteStore(db_path, read_only=True) as store:
        for number, case in enumerate(shown, 1):
            emit()
            emit(f"[{number}/{len(shown)}] {case['case_id']} - sources: {_kind(case).replace('+', ' + ')}"
                 f" - reference date {case['reference_date']}")
            for source in case["sources"]:
                subject = f" - {source['subject']}" if source.get("subject") else ""
                emit(f"  source {source['kind']} ({source['date']}){subject}")
                emit(f"    > {_quote(source['body'])}")
            record = store.get_record(case["contact_id"])
            emit(f"  record {record.contact_id}")
            rows = [(f, v, "?") for f, v in zip(FIELDS, _row(record))]
            for line in _table(rows, ("field", "current", "proposed")):
                emit("    " + line)
            emit("    (proposed values arrive in stage B; every proposal is \"?\" until then)")
    after = _snapshot(db_path)
    changed = sum(1 for a, b in zip(before, after) if a != b) + abs(len(before) - len(after))
    emit()
    emit(f"records before: {len(before)}, after: {len(after)}")
    emit(f"CRM records changed: {changed}")
    return changed


def _row_of(record_dict):
    return (record_dict["contact_id"], record_dict["company_id"], record_dict["stage"],
            record_dict["next_step"], record_dict["due_date"])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=str(DEFAULT_DB), help="demo database (recreated on every run)")
    args = ap.parse_args(argv)
    return 0 if run(db_path=args.db) == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
