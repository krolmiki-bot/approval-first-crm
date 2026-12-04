import json
from pathlib import Path

from crm.dataset import load_set
from crm.review import init_database
from crm.review_queue import FixedClock, ReviewQueue
from crm.store import SqliteStore
from tests.helpers import DATA, tmpdir


class QueueCase:
    """Mixin: a fresh dev database in a temporary folder, a writable store and a queue."""

    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "crm.sqlite"
        init_database(self.db, "dev", DATA, clock=FixedClock())
        self.store = SqliteStore(self.db)
        self.addCleanup(self.store.close)
        self.queue = ReviewQueue(self.store, clock=FixedClock("2026-12-04T10:00:00Z"))
        self.inputs, self.state = load_set(DATA, "dev")

    def records(self):
        return json.dumps([r.as_dict() for r in self.store.list_records()], sort_keys=True)

    def ids(self, status):
        return [i["proposal_id"] for i in self.queue.list_items() if i["status"] == status]

    def event_types(self, pid):
        return [e["type"] for e in self.queue.history(pid)]

    def case(self, case_id):
        return next(c for c in self.inputs if c["case_id"] == case_id)

    def state_of(self, contact_id):
        return next(s for s in self.state if s["record"]["contact_id"] == contact_id)
