import os
import subprocess
import sys
import unittest
from pathlib import Path

from crm.review_queue import ReviewQueue
from crm.store import SqliteStore
from tests.helpers import ROOT, tmpdir
from tests.test_cli import cli


class TryEmailTests(unittest.TestCase):
    def setUp(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.db = self.directory / "out" / "try.sqlite"
        self.email = self.directory / "email with spaces and $(error path expanded).txt"
        self.email.write_text("The proposal is with them for review. Send the revised offer.",
                              encoding="utf-8")

    def run_try(self, *args):
        return subprocess.run(
            ["make", "-f", str(ROOT / "Makefile"), f"PYTHON={sys.executable}", "try", *args],
            cwd=self.directory, env={**os.environ, "PYTHONPATH": str(ROOT), "EMAIL": "", "NOTE": ""},
            capture_output=True, text=True,
        )

    def test_try_queues_email_and_note_with_evidence_until_explicit_approval(self):
        note = self.directory / "call note.txt"
        note.write_text("The due date is 2027-01-15.", encoding="utf-8")
        args = (f"EMAIL={self.email}", f"NOTE={note}")
        result = self.run_try(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status pending", result.stdout)
        self.assertIn('email: "The proposal is with them for review."', result.stdout)
        self.assertIn('note: "The due date is 2027-01-15."', result.stdout)

        with SqliteStore(self.db, read_only=True) as store:
            queue = ReviewQueue(store)
            [item] = queue.list_items()
            pid = item["proposal_id"]
            record = store.get_record(item["contact_id"])
            self.assertEqual(record.stage, "new")
            self.assertNotEqual(record.due_date, "2027-01-15")
            self.assertEqual(store.applied_sources(record.contact_id), ())
            self.assertEqual([event["type"] for event in queue.history(pid)], ["proposed"])

        code, _, error = cli(self.db, "approve", pid, "--version", "1")
        self.assertEqual(code, 0, error)
        retry = self.run_try(*args)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertIn("status approved", retry.stdout)
        with SqliteStore(self.db, read_only=True) as store:
            self.assertEqual(len(ReviewQueue(store).list_items()), 1)
            approved_record = store.get_record(record.contact_id)
            self.assertEqual(approved_record.due_date, "2027-01-15")

        self.email.write_text("Deal won. Have a call on 2027-02-01.", encoding="utf-8")
        new_input = self.run_try(f"EMAIL={self.email}")
        self.assertEqual(new_input.returncode, 0, new_input.stderr)
        self.assertIn("status pending", new_input.stdout)
        with SqliteStore(self.db, read_only=True) as store:
            self.assertEqual(len(ReviewQueue(store).list_items()), 2)
            self.assertEqual(store.get_record(record.contact_id), approved_record)

    def test_try_accepts_email_alone_and_blocks_unknown_fields(self):
        result = self.run_try(f"EMAIL={self.email}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("status blocked", result.stdout)
        self.assertIn("blocking fields (approval refused until corrected): due_date", result.stdout)

    def test_try_rejects_bad_inputs_without_creating_a_database(self):
        blank = self.directory / "blank.txt"
        blank.write_text(" \n\t", encoding="utf-8")
        invalid = self.directory / "invalid.txt"
        invalid.write_bytes(b"\xff")
        for args, message in (
            ((), "Set EMAIL"),
            (("EMAIL=missing.txt",), "EMAIL"),
            ((f"EMAIL={self.directory}",), "regular file"),
            ((f"EMAIL={blank}",), "empty"),
            ((f"EMAIL={invalid}",), "UTF-8"),
            ((f"EMAIL={self.email}", "NOTE=missing.txt"), "NOTE"),
        ):
            with self.subTest(args=args):
                result = self.run_try(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(self.db.exists())
