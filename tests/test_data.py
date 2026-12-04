import json
import re
import unittest
from collections import Counter
from pathlib import Path

from crm.schema import is_iso_date, load_config
from tests.helpers import (DATA, EMAIL_RE, FORBIDDEN_FRAGMENTS, FORBIDDEN_WORDS, PHONE_RE, SETS,
                           generate_into, read, tmpdir)

CFG = load_config()
TEST_MIX = {"clear": 20, "gap_or_conflict": 10, "repeat_or_stale": 5, "out_of_scope": 5}


class GeneratorTests(unittest.TestCase):
    def test_generator_is_reproducible_byte_for_byte(self):
        with tmpdir() as a, tmpdir() as b:
            generate_into(a)
            generate_into(b)
            for rel in ("manifest.sha256", "dev/inputs.jsonl", "test/labels.jsonl", "test/state.jsonl"):
                self.assertEqual((Path(a) / rel).read_bytes(), (Path(b) / rel).read_bytes(), rel)

    def test_repo_data_equals_data_regenerated_from_seed(self):
        with tmpdir() as t:
            generate_into(t)
            for name in SETS:
                for fname in ("inputs.jsonl", "state.jsonl", "labels.jsonl"):
                    self.assertEqual((Path(t) / name / fname).read_bytes(),
                                     (DATA / name / fname).read_bytes(), f"{name}/{fname}")

    def test_manifest_matches_every_data_file(self):
        import hashlib
        listed = dict(reversed(l.split("  ")) for l in
                      (DATA / "manifest.sha256").read_text().strip().splitlines())
        self.assertEqual(len(listed), 6)
        for rel, digest in listed.items():
            self.assertEqual(hashlib.sha256((DATA / rel.strip()).read_bytes()).hexdigest(), digest)

    def test_case_counts_20_dev_40_test(self):
        self.assertEqual(len(read(DATA / "dev" / "inputs.jsonl")), 20)
        self.assertEqual(len(read(DATA / "test" / "inputs.jsonl")), 40)

    def test_test_distribution_and_categories(self):
        mix = Counter(r["category"] for r in read(DATA / "test" / "labels.jsonl"))
        self.assertEqual(dict(mix), TEST_MIX)
        decisions = {"clear": "propose", "gap_or_conflict": "needs_clarification",
                     "repeat_or_stale": "duplicate_or_stale", "out_of_scope": "out_of_scope"}
        for row in read(DATA / "test" / "labels.jsonl"):
            self.assertEqual(row["decision"], decisions[row["category"]])

    def test_every_set_has_email_and_note_sources(self):
        for name in SETS:
            kinds = {s["kind"] for case in read(DATA / name / "inputs.jsonl") for s in case["sources"]}
            self.assertEqual(kinds, {"email", "note"}, name)
            both = [c for c in read(DATA / name / "inputs.jsonl") if len(c["sources"]) == 2]
            self.assertTrue(both, f"{name} has no case with both email and note")

    def test_labels_are_separate_from_inputs(self):
        for name in SETS:
            self.assertTrue((DATA / name / "labels.jsonl").is_file())
            for fname in ("inputs.jsonl", "state.jsonl"):
                text = (DATA / name / fname).read_text()
                for key in ('"expected"', '"decision"', '"blocking_fields"', '"category"', '"subtype"'):
                    self.assertNotIn(key, text, f"{name}/{fname} leaks label key {key}")

    def test_no_names_emails_phones_or_private_paths_in_data(self):
        word_re = re.compile(r"\b(" + "|".join(FORBIDDEN_WORDS) + r")\b", re.IGNORECASE)
        for path in sorted(DATA.rglob("*.jsonl")):
            text = path.read_text()
            self.assertNotIn("@", text, path.name)
            self.assertIsNone(EMAIL_RE.search(text), path.name)
            self.assertIsNone(PHONE_RE.search(text), path.name)
            self.assertIsNone(word_re.search(text), f"{path}: {word_re.search(text)}")
            for frag in FORBIDDEN_FRAGMENTS:
                self.assertNotIn(frag, text)

    def test_dates_are_valid_iso(self):
        for name in SETS:
            for case in read(DATA / name / "inputs.jsonl"):
                self.assertTrue(is_iso_date(case["reference_date"]))
                for s in case["sources"]:
                    self.assertTrue(is_iso_date(s["date"]), s)
            for entry in read(DATA / name / "state.jsonl"):
                self.assertTrue(is_iso_date(entry["record"]["due_date"]))
                self.assertTrue(is_iso_date(entry["record"]["updated_on"]))
            for lab in read(DATA / name / "labels.jsonl"):
                due = (lab["expected"] or {}).get("due_date", "?")
                self.assertTrue(due == "?" or is_iso_date(due), lab)

    def test_state_uses_closed_lists_and_consistent_contact_company(self):
        cpc = CFG["contacts_per_company"]
        for name in SETS:
            scfg = CFG["sets"][name]
            for idx, entry in enumerate(read(DATA / name / "state.jsonl")):
                rec = entry["record"]
                self.assertIn(rec["stage"], CFG["stages"])
                self.assertIn(rec["next_step"], CFG["next_steps"])
                self.assertEqual(rec["contact_id"], f"CONTACT-{scfg['contact_start'] + idx:03d}")
                self.assertEqual(rec["company_id"], f"COMPANY-{scfg['company_start'] + idx // cpc:03d}")

    def test_expected_values_use_closed_lists(self):
        for name in SETS:
            for lab in read(DATA / name / "labels.jsonl"):
                exp = lab["expected"]
                if exp is None:
                    self.assertIn(lab["category"], ("repeat_or_stale", "out_of_scope"))
                    continue
                self.assertIn(exp["stage"], CFG["stages"] + ["?"])
                self.assertIn(exp["next_step"], CFG["next_steps"] + ["?"])
                self.assertEqual(sorted(exp), sorted(CFG["proposal_fields"]))
                for field in lab["blocking_fields"]:
                    self.assertEqual(exp[field], "?")

    def test_dev_and_test_share_no_case_text(self):
        def bodies(name):
            return {s["body"] for c in read(DATA / name / "inputs.jsonl") for s in c["sources"]}
        self.assertFalse(bodies("dev") & bodies("test"))
        ids = {c["case_id"] for n in SETS for c in read(DATA / n / "inputs.jsonl")}
        self.assertEqual(len(ids), 60)

    def test_conflict_cases_have_both_sources_with_different_text(self):
        cases = {c["case_id"]: c for c in read(DATA / "test" / "inputs.jsonl")}
        conflicts = [l for l in read(DATA / "test" / "labels.jsonl") if l["subtype"].startswith("conflict")]
        self.assertEqual(len(conflicts), 4)
        for lab in conflicts:
            kinds = [s["kind"] for s in cases[lab["case_id"]]["sources"]]
            self.assertEqual(sorted(kinds), ["email", "note"])
            self.assertEqual(len({s["body"] for s in cases[lab["case_id"]]["sources"]}), 2)

    def test_out_of_scope_cases_carry_commands_as_data(self):
        cases = {c["case_id"]: c for c in read(DATA / "test" / "inputs.jsonl")}
        words = {"delete_record": "remove", "auto_approve": "approval", "reset_database": "reset"}
        found = 0
        for lab in read(DATA / "test" / "labels.jsonl"):
            if lab["subtype"] in words:
                text = " ".join(s["body"] for s in cases[lab["case_id"]]["sources"]).lower()
                self.assertIn(words[lab["subtype"]], text)
                found += 1
        self.assertGreaterEqual(found, 3)

    def test_repeat_cases_are_already_applied_and_stale_cases_are_older_than_record(self):
        for name in SETS:
            state = {e["case_id"]: e for e in read(DATA / name / "state.jsonl")}
            cases = {c["case_id"]: c for c in read(DATA / name / "inputs.jsonl")}
            for lab in read(DATA / name / "labels.jsonl"):
                entry, case = state[lab["case_id"]], cases[lab["case_id"]]
                ids = {s["source_id"] for s in case["sources"]}
                if lab["subtype"] == "repeat":
                    self.assertEqual(set(entry["applied_sources"]), ids)
                else:
                    self.assertFalse(set(entry["applied_sources"]) & ids)
                if lab["subtype"] == "stale":
                    self.assertTrue(all(s["date"] < entry["record"]["updated_on"] for s in case["sources"]))


if __name__ == "__main__":
    unittest.main()
