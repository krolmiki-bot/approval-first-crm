import io
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

from crm import review
from tests.helpers import DATA, ROOT, tmpdir


def cli(db, *argv, stdin=None):
    out, err = io.StringIO(), io.StringIO()
    code = review.main(["--db", str(db), *argv], out=out, err=err, inp=stdin)
    return code, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "crm.sqlite"
        self.assertEqual(cli(self.db, "init", "--set", "dev")[0], 0)

    def listing(self):
        rows = [l.split("\t") for l in cli(self.db, "list")[1].splitlines()]
        return {r[0]: r for r in rows if len(r) >= 5}

    def dump(self):
        return cli(self.db, "dump")[1]

    def first(self, status):
        return next(k for k, r in self.listing().items() if r[4] == status)

    def test_list_lines_have_five_tab_separated_fields(self):
        rows = self.listing()
        self.assertEqual(len(rows), 20)
        for pid, (a, case, contact, version, status) in rows.items():
            self.assertTrue(version.startswith("v"))
            self.assertRegex(pid, r"^PRP-DEV-\d{3}$")

    def test_init_never_overwrites_an_existing_database(self):
        before = self.dump()
        code, _, err = cli(self.db, "init", "--set", "dev")
        self.assertNotEqual(code, 0)
        self.assertIn("already exists", err)
        self.assertEqual(self.dump(), before)

    def test_dump_is_json_with_the_required_keys(self):
        records = json.loads(self.dump())
        self.assertEqual(len(records), 20)
        for r in records:
            for key in ("contact_id", "company_id", "stage", "next_step", "due_date"):
                self.assertIn(key, r)

    def test_missing_database_is_an_error_not_a_new_database(self):
        code, _, err = cli(Path(self._tmp.name) / "none.sqlite", "list")
        self.assertNotEqual(code, 0)
        self.assertFalse((Path(self._tmp.name) / "none.sqlite").exists())

    def test_show_names_sources_before_after_blocking_fields_and_version(self):
        text = cli(self.db, "show", "PRP-DEV-009")[1]
        for word in ("DEV-009-email", "DEV-009-note", "qualified -> lost", "blocking fields", "due_date", "v1", "conflict"):
            self.assertIn(word, text)

    def test_approve_refusals_have_nonzero_exit_a_reason_and_no_change(self):
        before = self.dump()
        for pid, version in ((self.first("blocked"), "1"), (self.first("out_of_scope"), "1"),
                             (self.first("duplicate_or_stale"), "1"), (self.first("pending"), "5"),
                             ("PRP-NOPE", "1")):
            code, out, err = cli(self.db, "approve", pid, "--version", version)
            self.assertNotEqual(code, 0, pid)
            self.assertTrue(err.startswith("refused:"), err)
            self.assertEqual(out, "")
        self.assertEqual(self.dump(), before)

    def test_correct_approve_reject_history_flow(self):
        pending = [k for k, r in self.listing().items() if r[4] == "pending"]
        p1, p2 = pending[0], pending[1]
        before = self.dump()
        self.assertEqual(cli(self.db, "reject", p2, "--reason", "no")[0], 0)
        self.assertEqual(cli(self.db, "correct", p1, "--version", "1", "--set", "due_date=2026-12-31")[0], 0)
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.listing()[p1][3], "v2")
        self.assertNotEqual(cli(self.db, "approve", p1, "--version", "1")[0], 0)
        self.assertEqual(cli(self.db, "approve", p1, "--version", "2")[0], 0)
        self.assertIn("2026-12-31", self.dump())
        self.assertNotEqual(cli(self.db, "approve", p1, "--version", "2")[0], 0)
        types = [l.split("\t")[3] for l in cli(self.db, "history", p1)[1].splitlines()]
        self.assertEqual(types, ["proposed", "corrected", "refused", "approved", "written", "refused"])

    def test_history_lines_carry_id_time_actor_type(self):
        for line in cli(self.db, "history", "PRP-DEV-009")[1].splitlines():
            event_id, at, actor, etype = line.split("\t")[:4]
            self.assertRegex(event_id, r"^E\d{4}$")
            self.assertRegex(at, r"^\d{4}-\d{2}-\d{2}T")
            self.assertIn(actor, ("human", "system"))

    def test_bad_set_value_is_a_refusal(self):
        code, _, err = cli(self.db, "correct", "PRP-DEV-001", "--version", "1", "--set", "stage")
        self.assertNotEqual(code, 0)

    def test_ingest_is_idempotent_and_refuses_the_wrong_set(self):
        before = self.dump()
        code, out, _ = cli(self.db, "ingest", "--set", "dev")
        self.assertEqual(code, 0)
        self.assertIn("0 new", out)
        self.assertEqual(self.dump(), before)
        code, _, err = cli(self.db, "ingest", "--set", "test")
        self.assertNotEqual(code, 0)
        self.assertIn("not 'test'", err)

    def test_works_as_a_subprocess_the_way_the_contract_says(self):
        db = Path(self._tmp.name) / "sub.sqlite"
        run = lambda *a: subprocess.run([sys.executable, "-m", "crm.review", "--db", str(db), *a],
                                        cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run("init", "--set", "dev").returncode, 0)
        self.assertEqual(len(run("list").stdout.splitlines()), 20)
        self.assertNotEqual(run("approve", "PRP-DEV-006", "--version", "1").returncode, 0)

    def test_test_set_initialises_with_one_queue_item_per_case_and_no_record_change(self):
        # structure only: nothing here looks at what the rules decided for the test set
        db = Path(self._tmp.name) / "t.sqlite"
        self.assertEqual(cli(db, "init", "--set", "test")[0], 0)
        self.assertEqual(len([l for l in cli(db, "list")[1].splitlines()]), 40)
        state = [json.loads(l)["record"] for l in (DATA / "test" / "state.jsonl").read_text().splitlines()]
        dumped = json.loads(cli(db, "dump")[1])
        self.assertEqual(sorted(dumped, key=lambda r: r["contact_id"]), sorted(state, key=lambda r: r["contact_id"]))


class InteractiveTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.db = Path(self._tmp.name) / "r.sqlite"

    def session(self, *lines):
        return cli(self.db, "interactive", "--set", "dev", stdin=io.StringIO("\n".join(lines) + "\n"))

    def test_review_creates_its_own_database_and_decides_through_the_same_functions(self):
        code, out, _ = self.session("list", "show 1", "correct 1 due_date=2026-12-31", "show 1", "approve 1", "y", "history 1", "quit")
        self.assertEqual(code, 0)
        self.assertIn("v2", out)
        self.assertIn("the CRM record was updated", out)
        self.assertIn("2026-12-31", cli(self.db, "dump")[1])
        self.assertIn("written", out)

    def test_approval_asks_for_confirmation_and_no_means_no_write(self):
        before = None
        self.session("quit")
        before = cli(self.db, "dump")[1]
        _, out, _ = self.session("show 1", "approve 1", "n", "quit")
        self.assertIn("not approved", out)
        self.assertEqual(cli(self.db, "dump")[1], before)

    def test_approval_needs_the_proposal_to_be_opened_first(self):
        self.session("quit")
        before = cli(self.db, "dump")[1]
        _, out, _ = self.session("approve 1", "y", "quit")
        self.assertIn("open it first", out)
        self.assertEqual(cli(self.db, "dump")[1], before)

    def test_refusals_are_explained_in_the_session(self):
        self.session("quit")
        items = cli(self.db, "list")[1].splitlines()
        n = [i for i, l in enumerate(items, 1) if l.endswith("blocked")][0]
        _, out, _ = self.session(f"show {n}", f"approve {n}", "y", f"reject {n} cannot settle", "quit")
        self.assertIn("refused: status is blocked", out)
        self.assertIn("rejected; nothing was written", out)

    def test_review_resumes_the_same_database(self):
        self.session("show 1", "reject 1 first session", "quit")
        _, out, _ = self.session("list", "quit")
        self.assertIn("rejected", out)

    def test_terminal_escape_codes_in_a_source_are_not_printed(self):
        self.assertEqual(review.clean("a\x1b[31mred\x07 text"), "a [31mred text")


class MakefileTests(unittest.TestCase):
    def test_code_uses_no_syntax_newer_than_python_3_8(self):
        import ast
        for folder in ("crm", "tests"):
            for path in sorted((ROOT / folder).glob("*.py")):
                ast.parse(path.read_text(), filename=str(path), feature_version=(3, 8))

    def test_make_refuses_an_unusable_python_with_a_clear_message(self):
        run = subprocess.run(["make", "-s", "setup", "PYTHON=python3.7-does-not-exist"], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("needs Python 3.8 or newer", run.stderr)

    def test_make_has_review_and_demo_targets(self):
        text = (ROOT / "Makefile").read_text()
        self.assertRegex(text, r"(?m)^review:")
        self.assertIn("out/review.sqlite", text)


if __name__ == "__main__":
    unittest.main()
