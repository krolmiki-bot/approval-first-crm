import contextlib
import io
import shutil
import unittest
from pathlib import Path

from crm import checkdata
from tests.helpers import DATA, generate_into, tmpdir


class CheckDataTests(unittest.TestCase):
    def test_check_data_passes_on_repo_data(self):
        lines, ok = checkdata.check(DATA)
        self.assertTrue(ok, lines)
        self.assertEqual(lines, ["dev: 20 cases",
                                 "test: 40 cases (clear 20, gap_or_conflict 10, repeat_or_stale 5, out_of_scope 5)",
                                 "manifest: OK"])

    def test_check_data_fails_when_a_data_file_is_changed(self):
        with tmpdir() as t:
            shutil.copytree(DATA, t, dirs_exist_ok=True)
            path = Path(t) / "test" / "inputs.jsonl"
            path.write_bytes(path.read_bytes().replace(b"qualified", b"qualifieD", 1))
            lines, ok = checkdata.check(t)
            self.assertFalse(ok)
            self.assertIn("manifest: MISMATCH", lines)

    def test_check_data_fails_when_distribution_is_wrong_even_with_fresh_manifest(self):
        with tmpdir() as t:
            shutil.copytree(DATA, t, dirs_exist_ok=True)
            labels = Path(t) / "test" / "labels.jsonl"
            labels.write_text(labels.read_text().replace('"category": "clear"', '"category": "out_of_scope"', 1))
            lines, ok = checkdata.check(t)
            self.assertFalse(ok)
            self.assertTrue(any("clear 19" in l for l in lines), lines)

    def test_check_data_cli_exit_code_nonzero_on_mismatch(self):
        with tmpdir() as t:
            shutil.copytree(DATA, t, dirs_exist_ok=True)
            (Path(t) / "manifest.sha256").write_text("0" * 64 + "  dev/inputs.jsonl\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(checkdata.main(["--data-dir", t]), 1)


if __name__ == "__main__":
    unittest.main()
