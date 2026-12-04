import unittest
from pathlib import Path

from crm.dataset import load_set
from crm.schema import Record, is_iso_date, load_config, validate_record
from crm.store import CrmStore, SqliteStore
from tests.helpers import DATA, tmpdir


def sample(**over):
    base = dict(contact_id="CONTACT-001", company_id="COMPANY-001", stage="qualified",
                next_step="call", due_date="2026-03-01", updated_on="2026-02-01")
    base.update(over)
    return Record(**base)


class AdapterContractTests(unittest.TestCase):
    """Contract any CrmStore must satisfy; run here against SQLite on a temporary database."""

    def setUp(self):
        self._tmp = tmpdir()
        self.path = Path(self._tmp.name) / "t.sqlite"
        self.store = SqliteStore(self.path)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(self.store.close)

    def test_is_a_crm_store(self):
        self.assertIsInstance(self.store, CrmStore)

    def test_empty_store_lists_nothing_and_get_returns_none(self):
        self.assertEqual(self.store.list_records(), [])
        self.assertIsNone(self.store.get_record("CONTACT-404"))

    def test_load_initial_state_roundtrip_and_order(self):
        _, state = load_set(DATA, "dev")
        self.store.load_initial_state(reversed(state))
        records = self.store.list_records()
        self.assertEqual(len(records), 20)
        self.assertEqual([r.contact_id for r in records], sorted(r.contact_id for r in records))
        self.assertEqual(self.store.get_record("CONTACT-001").as_dict(), state[0]["record"])

    def test_applied_sources_are_loaded_with_state(self):
        _, state = load_set(DATA, "dev")
        self.store.load_initial_state(state)
        applied = {e["record"]["contact_id"]: tuple(sorted(e["applied_sources"])) for e in state}
        for cid, expected in applied.items():
            self.assertEqual(self.store.applied_sources(cid), expected)
        self.assertTrue(any(applied.values()))

    def test_write_then_read_and_replace(self):
        self.store.write_record(sample(), source_id="SRC-1")
        self.store.write_record(sample(stage="won"))
        self.assertEqual(self.store.get_record("CONTACT-001").stage, "won")
        self.assertEqual(len(self.store.list_records()), 1)
        self.assertEqual(self.store.applied_sources("CONTACT-001"), ("SRC-1",))

    def test_invalid_record_is_rejected_and_nothing_is_stored(self):
        for bad in (sample(stage="maybe"), sample(next_step="email_all"), sample(due_date="2026-02-30"),
                    sample(due_date="01/03/2026"), sample(contact_id="Somebody")):
            with self.assertRaises(ValueError):
                self.store.write_record(bad)
        self.assertEqual(self.store.list_records(), [])

    def test_queries_are_parameterised(self):
        self.store.write_record(sample())
        self.assertIsNone(self.store.get_record("CONTACT-001' OR '1'='1"))
        self.assertEqual(self.store.applied_sources("x'; DROP TABLE records; --"), ())
        self.assertEqual(len(self.store.list_records()), 1)

    def test_read_only_store_reads_but_refuses_writes(self):
        self.store.write_record(sample())
        with SqliteStore(self.path, read_only=True) as ro:
            self.assertEqual(ro.get_record("CONTACT-001").stage, "qualified")
            with self.assertRaises(PermissionError):
                ro.write_record(sample(stage="won"))
            with self.assertRaises(Exception):
                ro._conn.execute("DELETE FROM records")
        self.assertEqual(self.store.get_record("CONTACT-001").stage, "qualified")


class SchemaTests(unittest.TestCase):
    def test_config_closed_lists(self):
        cfg = load_config()
        self.assertEqual(cfg["stages"], ["new", "qualified", "proposal", "won", "lost"])
        self.assertEqual(cfg["next_steps"], ["call", "send_offer", "follow_up", "no_action"])
        self.assertEqual(cfg["proposal_fields"], ["contact_id", "company_id", "stage", "next_step", "due_date"])

    def test_iso_date_check(self):
        self.assertTrue(is_iso_date("2026-12-04"))
        for bad in ("2026-13-01", "2026-2-1", "04.12.2026", "", None, 20261204):
            self.assertFalse(is_iso_date(bad), bad)

    def test_validate_record_accepts_a_good_record(self):
        self.assertEqual(validate_record(sample()), [])


if __name__ == "__main__":
    unittest.main()
