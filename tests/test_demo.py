import io
import re
import shutil
import socket
import unittest
from pathlib import Path
from unittest import mock

from crm import demo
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

    def test_demo_changes_no_records_and_says_so_last(self):
        changed, text = run_demo(self.db)
        self.assertEqual(changed, 0)
        self.assertEqual(text.splitlines()[-1], "CRM records changed: 0")

    def test_demo_database_matches_frozen_start_state(self):
        run_demo(self.db)
        with SqliteStore(self.db, read_only=True) as store:
            self.assertEqual(len(store.list_records()), 20)

    def test_demo_does_not_touch_the_network(self):
        run_demo(self.db)  # _no_network raises if anything opens a socket

    def test_demo_output_is_identical_between_runs_and_has_no_timestamps(self):
        _, first = run_demo(self.db)
        _, second = run_demo(self.db)
        self.assertEqual(first, second)
        self.assertIsNone(re.search(r"\d{2}:\d{2}", first))

    def test_demo_shows_the_five_fields_and_the_proposed_column(self):
        _, text = run_demo(self.db)
        for word in ("contact", "company", "stage", "next_step", "due_date", "proposed"):
            self.assertIn(word, text)
        self.assertIn("stage B", text)

    def test_demo_recreates_its_own_database_every_time(self):
        self.db.write_bytes(b"leftover bytes that are not a database")
        changed, _ = run_demo(self.db)
        self.assertEqual(changed, 0)
        with SqliteStore(self.db, read_only=True) as store:
            self.assertEqual(len(store.list_records()), 20)

    def test_demo_never_reads_labels(self):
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
