"""The review queue: proposals, versions, decisions and the audit trail, beside the CRM tables.

Everything that can change the CRM goes through `ReviewQueue.approve`, and only after an
explicit human call. Proposal providers (rules, the test double, a model later) return plain
data; this module validates it and never lets a provider near the store.

Tables (same SQLite file as the CRM, so one transaction can cover both):
  proposals          one row per case: status, current version, CRM record at proposal time
  proposal_versions  every version of the five fields, with the source basis
  processed_sources  source ids already turned into a queue item (makes ingest idempotent)
  events             the audit trail: id, time, actor kind, type, before/after, reason or source
"""
import copy
import datetime as dt
import json

from crm.schema import (EDITABLE_FIELDS, UNKNOWN, Record, load_config, validate_fields,
                        validate_proposal, validate_record)

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals (
    proposal_id     TEXT PRIMARY KEY,
    case_id         TEXT NOT NULL,
    contact_id      TEXT NOT NULL,
    status          TEXT NOT NULL,
    current_version INTEGER NOT NULL,
    as_of           TEXT NOT NULL,
    record_snapshot TEXT,
    sources         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS proposal_versions (
    proposal_id TEXT NOT NULL,
    version     INTEGER NOT NULL,
    author      TEXT NOT NULL,
    fields      TEXT NOT NULL,
    basis       TEXT NOT NULL,
    conflicts   TEXT NOT NULL,
    flags       TEXT NOT NULL,
    PRIMARY KEY (proposal_id, version)
);
CREATE TABLE IF NOT EXISTS processed_sources (
    source_id   TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    actor_kind  TEXT NOT NULL CHECK (actor_kind IN ('human', 'system')),
    type        TEXT NOT NULL CHECK (type IN
                ('proposed', 'corrected', 'approved', 'written', 'rejected', 'refused', 'flagged')),
    proposal_id TEXT NOT NULL,
    version     INTEGER,
    before      TEXT,
    after       TEXT,
    detail      TEXT NOT NULL DEFAULT ''
);
"""
_DECIDABLE = ("pending", "blocked", "out_of_scope", "duplicate_or_stale")  # a human may still reject these


class Refused(Exception):
    """A decision was not carried out. The reason is for the human; the CRM is unchanged."""


def system_clock():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FixedClock:
    """A repeatable clock for demos and tests: start time plus a fixed step per call."""

    def __init__(self, start="2026-12-04T09:00:00Z", step_seconds=60):
        self._now = dt.datetime.strptime(start, "%Y-%m-%dT%H:%M:%SZ")
        self._step = dt.timedelta(seconds=step_seconds)

    def __call__(self):
        value = self._now.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._now += self._step
        return value


def _dumps(value):
    return json.dumps(value, sort_keys=True)


def _loads(text):
    return json.loads(text) if text is not None else None


def proposal_id_for(case_id):
    return f"PRP-{case_id}"


class ReviewQueue:
    def __init__(self, store, clock=None, config=None, fault=None):
        """`fault` is a test hook: called inside the approval transaction after the record is
        written and before commit, so a test can simulate a crash at the worst moment."""
        self.store = store
        self.clock = clock or system_clock
        self.config = config or load_config()
        self._fault = fault
        self._conn = store.connection
        if not store.read_only:
            with self._conn:
                self._conn.executescript(SCHEMA)

    # ---- meta ------------------------------------------------------------------------------
    def get_meta(self, key):
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key, value):
        with self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # ---- audit trail -----------------------------------------------------------------------
    def _event(self, conn, actor, etype, pid, version, before=None, after=None, detail=""):
        conn.execute(
            "INSERT INTO events (at, actor_kind, type, proposal_id, version, before, after, detail) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (self.clock(), actor, etype, pid, version,
             _dumps(before) if before is not None else None,
             _dumps(after) if after is not None else None, detail))

    def history(self, pid):
        if not self._exists(pid):
            raise Refused(f"unknown proposal {pid}")
        rows = self._conn.execute(
            "SELECT event_id, at, actor_kind, type, version, before, after, detail FROM events "
            "WHERE proposal_id = ? ORDER BY event_id", (pid,)).fetchall()
        return [{"event_id": f"E{r[0]:04d}", "at": r[1], "actor": r[2], "type": r[3], "version": r[4],
                 "before": _loads(r[5]), "after": _loads(r[6]), "detail": r[7]} for r in rows]

    def _exists(self, pid):
        return self._conn.execute("SELECT 1 FROM proposals WHERE proposal_id = ?", (pid,)).fetchone() is not None

    # ---- ingest ----------------------------------------------------------------------------
    def ingest(self, cases, provider):
        """Turn cases into queue items. Idempotent: a case whose sources were already processed
        (or whose proposal exists) is skipped. Nothing here can change a CRM record."""
        created, skipped = [], 0
        for case in cases:
            pid = proposal_id_for(case["case_id"])
            source_ids = [s["source_id"] for s in case["sources"]]
            seen = self._conn.execute(
                f"SELECT 1 FROM processed_sources WHERE source_id IN ({','.join('?' * len(source_ids))})",
                source_ids).fetchone()
            if seen or self._exists(pid):
                skipped += 1
                continue
            self._create(pid, case, provider)
            created.append(pid)
        return {"created": created, "skipped": skipped}

    def _create(self, pid, case, provider):
        record = self.store.get_record(case["contact_id"])
        record_dict = record.as_dict() if record else None
        applied = self.store.applied_sources(case["contact_id"])
        problems = []
        try:  # the provider gets copies of plain data: no store, no connection, no queue
            payload = provider.propose(copy.deepcopy(case), copy.deepcopy(record_dict), tuple(applied))
            problems = validate_proposal(payload, case, record_dict, self.config)
        except Exception as exc:  # a broken provider is a blocked item, not a crash
            payload, problems = None, [f"provider failed: {type(exc).__name__}"]
        if problems:
            payload = {"verdict": "propose", "flags": ["invalid_response"], "basis": {}, "conflicts": {},
                       "fields": {"contact_id": case["contact_id"],
                                  "company_id": record_dict["company_id"] if record_dict else UNKNOWN,
                                  **{f: UNKNOWN for f in EDITABLE_FIELDS}}}
        fields = payload["fields"]
        verdict = payload["verdict"]
        if verdict == "propose":
            status = "blocked" if UNKNOWN in fields.values() else "pending"
        else:
            status = verdict
        flags = list(payload.get("flags", []))
        as_of = max(s["date"] for s in case["sources"])
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO proposals (proposal_id, case_id, contact_id, status, current_version, as_of, "
                "record_snapshot, sources) VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
                (pid, case["case_id"], case["contact_id"], status, as_of,
                 _dumps(record_dict) if record_dict else None, _dumps(case["sources"])))
            conn.execute(
                "INSERT INTO proposal_versions (proposal_id, version, author, fields, basis, conflicts, flags) "
                "VALUES (?, 1, 'system', ?, ?, ?, ?)",
                (pid, _dumps(fields), _dumps(payload.get("basis", {})), _dumps(payload.get("conflicts", {})),
                 _dumps(flags)))
            for sid in (s["source_id"] for s in case["sources"]):
                conn.execute("INSERT INTO processed_sources (source_id, proposal_id) VALUES (?, ?)", (sid, pid))
            before = {k: record_dict[k] for k in self.config["proposal_fields"]} if record_dict else None
            self._event(conn, "system", "proposed", pid, 1, before, fields,
                        "sources: " + ", ".join(s["source_id"] for s in case["sources"]))
            if status != "pending":
                note = "; ".join(flags + problems)
                self._event(conn, "system", "flagged", pid, 1, detail=f"status {status}: {note}")

    # ---- reading ---------------------------------------------------------------------------
    def list_items(self):
        rows = self._conn.execute(
            "SELECT proposal_id, case_id, contact_id, current_version, status FROM proposals "
            "ORDER BY proposal_id").fetchall()
        return [{"proposal_id": r[0], "case_id": r[1], "contact_id": r[2], "version": r[3], "status": r[4]}
                for r in rows]

    def get(self, pid):
        row = self._conn.execute(
            "SELECT proposal_id, case_id, contact_id, status, current_version, as_of, record_snapshot, sources "
            "FROM proposals WHERE proposal_id = ?", (pid,)).fetchone()
        if not row:
            raise Refused(f"unknown proposal {pid}")
        item = {"proposal_id": row[0], "case_id": row[1], "contact_id": row[2], "status": row[3],
                "version": row[4], "as_of": row[5], "snapshot": _loads(row[6]), "sources": _loads(row[7])}
        item.update(self._version(self._conn, pid, row[4]))
        current = self.store.get_record(item["contact_id"])
        item["record_changed"] = (current.as_dict() if current else None) != item["snapshot"]
        item["blocking"] = self.blocking_fields(item["fields"]) if item["status"] in ("pending", "blocked") else []
        return item

    @staticmethod
    def blocking_fields(fields):
        """A field that is still unknown blocks approval. One rule for gaps, conflicts and corrections."""
        return [f for f in ("company_id", *EDITABLE_FIELDS) if fields[f] == UNKNOWN]

    def _version(self, conn, pid, version):
        row = conn.execute(
            "SELECT author, fields, basis, conflicts, flags FROM proposal_versions "
            "WHERE proposal_id = ? AND version = ?", (pid, version)).fetchone()
        return {"author": row[0], "fields": _loads(row[1]), "basis": _loads(row[2]),
                "conflicts": _loads(row[3]), "flags": _loads(row[4])}

    # ---- decisions -------------------------------------------------------------------------
    def _decide(self, pid, version, action):
        """Run `action(conn)` in one transaction. Any refusal or failure rolls everything back,
        then the attempt is written to the trail on its own."""
        if not self._exists(pid):
            raise Refused(f"unknown proposal {pid}")
        try:
            with self.store.transaction() as conn:
                return action(conn)
        except Refused as exc:
            self._log_refusal(pid, version, str(exc))
            raise
        except Exception as exc:
            reason = f"write failed and was rolled back: {type(exc).__name__}"
            self._log_refusal(pid, version, reason)
            raise Refused(reason) from exc

    def _log_refusal(self, pid, version, reason):
        with self.store.transaction() as conn:
            self._event(conn, "human", "refused", pid, version, detail=reason)

    def correct(self, pid, version, changes):
        """Create version N+1 with the given field changes. Writes nothing to the CRM."""
        def action(conn):
            row = self._locked(conn, pid, version)
            if row["status"] not in ("pending", "blocked"):
                raise Refused(f"cannot correct a proposal that is {row['status']}")
            old = self._version(conn, pid, version)
            new_fields = dict(old["fields"])
            for name, value in changes.items():
                if name not in new_fields:
                    raise Refused(f"unknown field {name!r}; fields are {', '.join(new_fields)}")
                new_fields[name] = value
            if new_fields == old["fields"]:
                raise Refused("no change: the values are the same as in this version")
            snapshot = _loads(row["record_snapshot"])
            errors = validate_fields(new_fields, self.config, snapshot, row["contact_id"])
            if errors:
                raise Refused("; ".join(errors))
            basis = dict(old["basis"])
            conflicts = {k: v for k, v in old["conflicts"].items() if k not in changes}
            flags = [f for f in old["flags"] if f.split(":")[-1] not in changes or ":" not in f]
            for name, value in changes.items():
                if old["fields"][name] != value:
                    basis[name] = [{"source_id": "reviewer", "quote": f"set by the reviewer: {value}"}]
            new_version = version + 1
            status = "blocked" if UNKNOWN in new_fields.values() else "pending"
            conn.execute(
                "INSERT INTO proposal_versions (proposal_id, version, author, fields, basis, conflicts, flags) "
                "VALUES (?, ?, 'human', ?, ?, ?, ?)",
                (pid, new_version, _dumps(new_fields), _dumps(basis), _dumps(conflicts), _dumps(flags)))
            conn.execute("UPDATE proposals SET current_version = ?, status = ? WHERE proposal_id = ?",
                         (new_version, status, pid))
            self._event(conn, "human", "corrected", pid, new_version, old["fields"], new_fields,
                        f"version {version} -> {new_version}; status {status}")
            return new_version
        return self._decide(pid, version, action)

    def reject(self, pid, reason):
        reason = (reason or "").strip()

        def action(conn):
            row = self._locked(conn, pid, None)
            if not reason or len(reason) > 300 or not reason.isprintable():
                raise Refused("a reason of 1-300 printable characters is required")
            if row["status"] not in _DECIDABLE:
                raise Refused(f"cannot reject a proposal that is {row['status']}")
            conn.execute("UPDATE proposals SET status = 'rejected' WHERE proposal_id = ?", (pid,))
            self._event(conn, "human", "rejected", pid, row["current_version"], detail=reason)
        self._decide(pid, None, action)

    def approve(self, pid, version):
        """Write the proposal to the CRM, only if every check passes. The record change, the applied
        sources, the status and the `approved` and `written` events commit together or not at all."""
        def action(conn):
            row = self._locked(conn, pid, version)
            status = row["status"]
            if status in ("approved", "rejected"):
                raise Refused(f"already {status}; a decision is not repeated")
            if status != "pending":
                extra = ""
                if status == "blocked":
                    fields = self._version(conn, pid, row["current_version"])["fields"]
                    extra = f" (blocking fields: {', '.join(self.blocking_fields(fields))})"
                raise Refused(f"status is {status}, not pending{extra}")
            fields = self._version(conn, pid, version)["fields"]
            blocking = self.blocking_fields(fields)
            if blocking:
                raise Refused(f"blocking fields: {', '.join(blocking)}")
            snapshot = _loads(row["record_snapshot"])
            current = self.store.get_record(row["contact_id"])
            if snapshot is None or current is None or current.as_dict() != snapshot:
                raise Refused("the CRM record changed since the proposal was made; review it again")
            errors = validate_fields(fields, self.config, snapshot, row["contact_id"])
            sources = _loads(row["sources"])
            applied = set(self.store.applied_sources(row["contact_id"]))
            if any(s["source_id"] in applied for s in sources):
                errors.append("a source of this proposal was already applied")
            new = Record(contact_id=current.contact_id, company_id=current.company_id,
                         stage=current.stage if fields["stage"] == UNKNOWN else fields["stage"],
                         next_step=current.next_step if fields["next_step"] == UNKNOWN else fields["next_step"],
                         due_date=current.due_date if fields["due_date"] == UNKNOWN else fields["due_date"],
                         updated_on=row["as_of"])
            errors += validate_record(new, self.config)
            if errors:
                raise Refused("; ".join(errors))
            self._event(conn, "human", "approved", pid, version, snapshot_fields(snapshot, self.config), fields,
                        "explicit approval of this version")
            self.store.write_record(new, source_ids=[s["source_id"] for s in sources])
            conn.execute("UPDATE proposals SET status = 'approved' WHERE proposal_id = ?", (pid,))
            self._event(conn, "system", "written", pid, version, snapshot, new.as_dict(),
                        "applied sources: " + ", ".join(s["source_id"] for s in sources))
            if self._fault:
                self._fault()
        self._decide(pid, version, action)

    def _locked(self, conn, pid, version):
        """Re-read the proposal inside the transaction and check the version is the current one."""
        row = conn.execute(
            "SELECT status, current_version, as_of, record_snapshot, sources, contact_id FROM proposals "
            "WHERE proposal_id = ?", (pid,)).fetchone()
        info = dict(zip(("status", "current_version", "as_of", "record_snapshot", "sources", "contact_id"), row))
        if version is not None and version != info["current_version"]:
            raise Refused(f"version {version} is not the current version (current: v{info['current_version']})")
        return info


def snapshot_fields(snapshot, config):
    return {k: snapshot[k] for k in config["proposal_fields"]} if snapshot else None
