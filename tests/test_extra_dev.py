"""Extra synthetic dev cases added with the `add-dev-case` skill.

They live in tests/extra_dev/dev/ (same layout as data/dev/) so that the frozen data, its manifest
and `make check-data` stay exactly as they are. Nothing here is a test set and nothing is used to tune
`crm/rules.py`; a case here records what the current rules do, or is a known miss.
"""
import re
import unittest
from pathlib import Path

from crm.dataset import load_labels, load_set
from crm.review import init_database
from crm.review_queue import FixedClock, ReviewQueue
from crm.rules import propose
from crm.schema import validate_proposal
from crm.store import SqliteStore
from tests.helpers import (DATA, EMAIL_RE, FORBIDDEN_FRAGMENTS, FORBIDDEN_WORDS, PHONE_RE, ROOT, read,
                           tmpdir)

EXTRA = ROOT / "tests" / "extra_dev"
INPUTS, STATE = load_set(EXTRA, "dev")
LABELS = {row["case_id"]: row for row in load_labels(EXTRA, "dev")}
STATE_BY_CASE = {s["case_id"]: s for s in STATE}


class ExtraDevData(unittest.TestCase):
    def test_three_files_line_up_one_to_one(self):
        ids = [c["case_id"] for c in INPUTS]
        self.assertEqual(ids, [s["case_id"] for s in STATE])
        self.assertEqual(sorted(ids), sorted(LABELS))
        self.assertEqual(len(ids), len(set(ids)))

    def test_ids_do_not_collide_with_the_frozen_sets(self):
        taken_cases, taken_sources, taken_contacts = set(), set(), set()
        for name in ("dev", "test"):
            for case in read(DATA / name / "inputs.jsonl"):
                taken_cases.add(case["case_id"])
                taken_contacts.add(case["contact_id"])
                taken_sources |= {s["source_id"] for s in case["sources"]}
        for case in INPUTS:
            self.assertTrue(case["case_id"].startswith("DEVX-"), case["case_id"])
            self.assertNotIn(case["case_id"], taken_cases)
            self.assertNotIn(case["contact_id"], taken_contacts)
            for source in case["sources"]:
                self.assertNotIn(source["source_id"], taken_sources)

    def test_no_sentence_is_copied_from_the_frozen_sets(self):
        frozen = set()
        for name in ("dev", "test"):
            for case in read(DATA / name / "inputs.jsonl"):
                for source in case["sources"]:
                    frozen |= {" ".join(p.split()) for p in re.split(r"(?<=[.;!?])\s+|\n+", source["body"])}
        for case in INPUTS:
            for source in case["sources"]:
                for part in re.split(r"(?<=[.;!?])\s+|\n+", source["body"]):
                    self.assertNotIn(" ".join(part.split()), frozen, "write new wording; do not copy")

    def test_data_is_synthetic_only(self):
        text = "\n".join(p.read_text(encoding="utf-8") for p in (EXTRA / "dev").glob("*.jsonl"))
        self.assertIsNone(EMAIL_RE.search(text))
        self.assertIsNone(PHONE_RE.search(text))
        for word in FORBIDDEN_WORDS:
            self.assertIsNone(re.search(r"\b" + re.escape(word) + r"\b", text, re.I), word)
        for fragment in FORBIDDEN_FRAGMENTS:
            self.assertNotIn(fragment, text)


class ExtraDevRules(unittest.TestCase):
    def test_rules_give_the_labelled_proposal_for_a_clear_case(self):
        for case in INPUTS:
            label = LABELS[case["case_id"]]
            if label["category"] != "clear":
                continue
            st = STATE_BY_CASE[case["case_id"]]
            p = propose(case, st["record"], st["applied_sources"])
            self.assertEqual(p["verdict"], "propose", case["case_id"])
            self.assertEqual(p["fields"], label["expected"], case["case_id"])
            self.assertEqual(validate_proposal(p, case, st["record"]), [], case["case_id"])
            for field in ("stage", "next_step", "due_date"):
                self.assertTrue(p["basis"][field], f"{case['case_id']}: no source for {field}")

    def test_devx_001_is_read_as_a_won_deal_with_a_call(self):
        case = INPUTS[0]
        p = propose(case, STATE[0]["record"], STATE[0]["applied_sources"])
        self.assertEqual((p["fields"]["stage"], p["fields"]["next_step"], p["fields"]["due_date"]),
                         ("won", "call", "2026-05-26"))
        self.assertEqual(p["basis"]["stage"][0]["source_id"], "DEVX-001-note")


class ExtraDevThroughTheQueue(unittest.TestCase):
    """The new case goes through the real queue: nothing is written until a human approves it."""

    def test_proposal_waits_then_approval_writes_exactly_the_proposed_fields(self):
        with tmpdir() as tmp:
            db = Path(tmp) / "crm.sqlite"
            init_database(db, "dev", EXTRA, clock=FixedClock())
            with SqliteStore(db) as store:
                queue = ReviewQueue(store, clock=FixedClock("2026-12-12T10:00:00Z"))
                before = store.get_record("CONTACT-201").as_dict()
                self.assertEqual(before, STATE[0]["record"])
                self.assertEqual(queue.get("PRP-DEVX-001")["status"], "pending")
                self.assertEqual(store.get_record("CONTACT-201").as_dict(), before)
                queue.approve("PRP-DEVX-001", 1)
                after = store.get_record("CONTACT-201").as_dict()
            changed = {k for k in after if after[k] != before[k]}
            self.assertEqual(changed, {"stage", "due_date", "next_step", "updated_on"})
            self.assertEqual((after["stage"], after["next_step"], after["due_date"]),
                             ("won", "call", "2026-05-26"))


if __name__ == "__main__":
    unittest.main()
