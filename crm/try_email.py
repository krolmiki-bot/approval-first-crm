"""Queue local plain-text sources against a synthetic CRM contact."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

from crm.review import clean, format_show
from crm.review_queue import ReviewQueue, proposal_id_for
from crm.rules import RulesProvider
from crm.schema import Record
from crm.store import SqliteStore

DB = Path("out/try.sqlite")
STARTING_RECORD = Record(
    contact_id="CONTACT-001", company_id="COMPANY-001", stage="new",
    next_step="no_action", due_date="2026-02-01", updated_on="2026-01-01",
)


def read_source(option, filename):
    path = Path(filename)
    try:
        if not path.is_file():
            raise ValueError(f"{option} must point to an existing regular file: {path}")
        body = path.read_text(encoding="utf-8-sig").strip()
    except UnicodeError as exc:
        raise ValueError(f"{option} must be a UTF-8 text file: {path}") from exc
    except OSError as exc:
        raise ValueError(f"Could not read {option}: {exc}") from exc
    if not body:
        raise ValueError(f"{option} is empty: {path}")
    if "\x00" in body:
        raise ValueError(f"{option} must be plain text: {path}")
    return body


def queue_message(email, note):
    bodies = {"email": email}
    if note is not None:
        bodies["note"] = note

    # Repeating the same inputs opens the same proposal, even after a decision.
    encoded = json.dumps(bodies, sort_keys=True).encode("utf-8")
    fingerprint = hashlib.sha256(encoded).hexdigest()[:24]
    case_id = f"TRY-{fingerprint}"
    date = dt.date.today().isoformat()
    sources = [
        {"source_id": f"{case_id}-{kind}", "kind": kind, "date": date, "body": body}
        for kind, body in bodies.items()
    ]
    case = {"case_id": case_id, "contact_id": STARTING_RECORD.contact_id,
            "reference_date": date, "sources": sources}

    DB.parent.mkdir(parents=True, exist_ok=True)
    with SqliteStore(DB) as store:
        queue = ReviewQueue(store)
        with store.transaction():
            dataset = queue.get_meta("set")
            if dataset not in (None, "try"):
                raise ValueError(f"{DB} is already in use by another review queue")
            if dataset is None:
                if store.list_records():
                    raise ValueError(f"{DB} already contains CRM records")
                # Seed the fictional contact once. Later submissions only add proposals.
                store.write_record(STARTING_RECORD)
                queue.set_meta("set", "try")
        queue.ingest([case], RulesProvider())
        return queue.get(proposal_id_for(case_id))


def main():
    try:
        email_path = os.environ.get("CRM_TRY_EMAIL")
        if not email_path:
            raise ValueError("Set EMAIL to a UTF-8 text file, e.g. make try EMAIL=examples/email.txt")
        email = read_source("EMAIL", email_path)
        note_path = os.environ.get("CRM_TRY_NOTE")
        note = read_source("NOTE", note_path) if note_path else None
        item = queue_message(email, note)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"try: {clean(exc)}", file=sys.stderr)
        return 2

    print(f"Local review queue: {DB} (synthetic contact)")
    print(format_show(item))
    print("This command made no decision and applied no proposed values to the CRM.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
