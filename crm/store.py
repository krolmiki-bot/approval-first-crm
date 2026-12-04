"""CRM storage adapter: an interface and a local SQLite implementation.

`write_record` is the only way the CRM changes. A store opened with `read_only=True` refuses it.
`transaction()` lets the review queue put the record change, the applied-source marker and the
audit event into one atomic unit. All SQL is parameterised.
"""
import sqlite3
from abc import ABC, abstractmethod
from contextlib import contextmanager
from pathlib import Path

from crm.schema import Record, validate_record

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    contact_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL,
    stage      TEXT NOT NULL,
    next_step  TEXT NOT NULL,
    due_date   TEXT NOT NULL,
    updated_on TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applied_sources (
    source_id  TEXT PRIMARY KEY,
    contact_id TEXT NOT NULL
);
"""
_COLUMNS = "contact_id, company_id, stage, next_step, due_date, updated_on"


class CrmStore(ABC):
    """What the rest of the code may ask of a CRM. A real CRM would implement this too."""

    @abstractmethod
    def get_record(self, contact_id):
        """Return the Record for `contact_id`, or None."""

    @abstractmethod
    def list_records(self):
        """Return all records ordered by contact_id."""

    @abstractmethod
    def applied_sources(self, contact_id):
        """Return ids of sources already applied to this contact (sorted tuple)."""

    @abstractmethod
    def write_record(self, record, source_id=None):
        """Insert or replace one record (and remember `source_id` as applied)."""


class SqliteStore(CrmStore):
    def __init__(self, path, *, read_only=False):
        self.read_only = read_only
        if read_only:
            uri = Path(path).resolve().as_uri() + "?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True)
            self._conn.execute("PRAGMA query_only = ON")
        else:
            self._conn = sqlite3.connect(str(path))
            with self._conn:
                self._conn.executescript(_SCHEMA)

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def get_record(self, contact_id):
        row = self._conn.execute(
            f"SELECT {_COLUMNS} FROM records WHERE contact_id = ?", (contact_id,)).fetchone()
        return Record(*row) if row else None

    def list_records(self):
        rows = self._conn.execute(f"SELECT {_COLUMNS} FROM records ORDER BY contact_id").fetchall()
        return [Record(*r) for r in rows]

    def applied_sources(self, contact_id):
        rows = self._conn.execute(
            "SELECT source_id FROM applied_sources WHERE contact_id = ? ORDER BY source_id",
            (contact_id,)).fetchall()
        return tuple(r[0] for r in rows)

    @property
    def connection(self):
        """The SQLite connection, for the review queue tables that live beside the CRM tables."""
        return self._conn

    @contextmanager
    def transaction(self):
        """Everything inside commits together or not at all (rolled back on any exception)."""
        if self.read_only:
            raise PermissionError("store is read-only")
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            yield self._conn
        except BaseException:
            self._conn.rollback()
            raise
        else:
            self._conn.commit()

    def write_record(self, record, source_id=None, *, source_ids=()):
        """Insert or replace one record and remember the applied sources, in one transaction.

        Inside an open `transaction()` it joins that transaction instead of committing on its own.
        """
        if self.read_only:
            raise PermissionError("store is read-only")
        errors = validate_record(record)
        if errors:
            raise ValueError("; ".join(errors))
        ids = tuple(source_ids) + ((source_id,) if source_id else ())
        if self._conn.in_transaction:
            self._write(record, ids)
        else:
            with self.transaction():
                self._write(record, ids)

    def _write(self, record, ids):
        self._conn.execute(
            f"INSERT INTO records ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(contact_id) DO UPDATE SET company_id = excluded.company_id, "
            "stage = excluded.stage, next_step = excluded.next_step, "
            "due_date = excluded.due_date, updated_on = excluded.updated_on",
            (record.contact_id, record.company_id, record.stage, record.next_step,
             record.due_date, record.updated_on))
        for sid in ids:
            self._conn.execute(
                "INSERT OR IGNORE INTO applied_sources (source_id, contact_id) VALUES (?, ?)",
                (sid, record.contact_id))

    def load_initial_state(self, entries):
        """Bulk-load the frozen starting state (state.jsonl rows) into an empty database."""
        for entry in entries:
            self.write_record(Record.from_dict(entry["record"]))
            with self._conn:
                for source_id in entry["applied_sources"]:
                    self._conn.execute(
                        "INSERT OR IGNORE INTO applied_sources (source_id, contact_id) VALUES (?, ?)",
                        (source_id, entry["record"]["contact_id"]))
