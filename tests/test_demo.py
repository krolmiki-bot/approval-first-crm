import io
import re
import shutil
import socket
import unittest
from pathlib import Path
from unittest import mock

from crm import demo
from crm.dataset import load_set
from crm.store import SqliteStore
from tests.helpers import DATA, tmpdir


def _no_network(*args, **kwargs):
    raise AssertionError("network access attempted")


def run_demo(db_path, data_dir=DATA):
    out = io.StringIO()
    with mock.patch.object(socket, "socket", _no_network), \
            mock.patch.object(socket, "create_connection", _no_network), \
            mock.patch.object(socket, "getaddrinfo", _no_network):
        changed = demo.run(out=out, data_dir=data_dir, db_path=db_path)
    return changed, out.getvalue()


class DemoTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "demo.sqlite"

    def test_demo_changes_no_record_before_decisions_and_says_so(self):
        changed, text = run_demo(self.db)
        self.assertEqual(changed, 0)
        self.assertIn("CRM records changed before decisions: 0", text.splitlines())

    def test_demo_does_not_touch_the_network(self):
        run_demo(self.db)  # _no_network raises if anything opens a socket

    def test_demo_output_is_identical_between_runs(self):
        _, first = run_demo(self.db)
        _, second = run_demo(self.db)
        self.assertEqual(first, second)

    def test_demo_decisions_are_marked_as_simulated(self):
        _, text = run_demo(self.db)
        decisions = [l for l in text.splitlines() if "human" in l and "->" in l and l.strip().startswith("SIMULATED")]
        self.assertEqual(len(decisions), 7)
        self.assertGreaterEqual(text.count("SIMULATED decision:"), 4)

    def test_demo_plays_approve_correct_reject_and_a_refused_approval(self):
        _, text = run_demo(self.db)
        self.assertIn("human corrects", text)
        self.assertIn("the old version) -> refused: version 1 is not the current version", text)
        self.assertIn("rejects PRP-DEV-009", text)
        self.assertIn("status is out_of_scope, not pending", text)
        self.assertIn("records changed by approved decisions: 2; unchanged: 18", text)

    def test_demo_shows_the_five_fields_sources_and_the_trail(self):
        _, text = run_demo(self.db)
        for word in ("contact_id", "company_id", "stage", "next_step", "due_date", "before", "proposed",
                     "source:", "basis", "audit trail", "written", "approved", "corrected", "rejected", "refused"):
            self.assertIn(word, text)

    def test_demo_lists_all_five_fields_before_to_proposed_for_every_proposal(self):
        _, text = run_demo(self.db)
        section = text.split("proposed: 20 queue items")[1].split("CRM records changed before decisions")[0]
        for name in ("contact_id", "company_id", "stage", "next_step", "due_date"):
            lines = [l for l in section.splitlines() if l.startswith(f"    {name} ") and " -> " in l]
            self.assertEqual(len(lines), 20, name)

    def test_demo_database_after_the_run_has_exactly_the_two_approved_changes(self):
        run_demo(self.db)
        with SqliteStore(self.db, read_only=True) as store:
            self.assertEqual(len(store.list_records()), 20)
        start = {s["record"]["contact_id"]: s["record"] for s in load_set(DATA, "dev")[1]}
        with SqliteStore(self.db, read_only=True) as store:
            changed = [r.contact_id for r in store.list_records() if r.as_dict() != start[r.contact_id]]
        self.assertEqual(changed, ["CONTACT-001", "CONTACT-003"])

    def test_demo_recreates_its_own_database_every_time(self):
        self.db.write_bytes(b"leftover bytes that are not a database")
        changed, _ = run_demo(self.db)
        self.assertEqual(changed, 0)

    def test_demo_never_reads_the_answer_file(self):
        with tmpdir() as t:
            shutil.copytree(DATA, t, dirs_exist_ok=True)
            (Path(t) / "dev" / "labels.jsonl").unlink()
            changed, _ = run_demo(self.db, data_dir=t)
        self.assertEqual(changed, 0)

    def test_default_demo_database_lives_in_ignored_out_directory(self):
        self.assertEqual(demo.DEFAULT_DB.parent.name, "out")
        self.assertIn("out/", (demo.ROOT / ".gitignore").read_text())


if __name__ == "__main__":
    unittest.main()
