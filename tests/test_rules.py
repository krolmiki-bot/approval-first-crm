import ast
import unittest
from pathlib import Path

from crm import rules
from crm.rules import propose
from crm.schema import validate_proposal
from tests.helpers import DATA, ROOT
from crm.dataset import load_set

INPUTS, STATE = load_set(DATA, "dev")
STATE_BY_CONTACT = {s["record"]["contact_id"]: s for s in STATE}


def run(case_id):
    case = next(c for c in INPUTS if c["case_id"] == case_id)
    st = STATE_BY_CONTACT[case["contact_id"]]
    return case, st, propose(case, st["record"], st["applied_sources"])


def make_case(body, date="2026-05-10", subject=None, source_id="X-1"):
    source = {"source_id": source_id, "kind": "email", "date": date, "body": body}
    if subject:
        source["subject"] = subject
    return {"case_id": "X", "contact_id": "CONTACT-001", "reference_date": date, "sources": [source]}


RECORD = {"contact_id": "CONTACT-001", "company_id": "COMPANY-001", "stage": "qualified",
          "next_step": "call", "due_date": "2026-05-01", "updated_on": "2026-04-01"}


def dev_sentences(subject_too):
    found = []
    for case in INPUTS:
        for source in case["sources"]:
            text = " ".join(filter(None, [source.get("subject") if subject_too else None, source["body"]]))
            found += rules._sentences(text)
    return found


class EveryPatternIsBackedByDevTests(unittest.TestCase):
    """The rule of the road: a pattern may exist only if a dev case needs it.

    Each alternative must match at least one sentence of data/dev/inputs.jsonl. This test reads
    the dev inputs only, and stays in the suite so a pattern added later without a dev case fails.
    """

    def test_every_pattern_matches_a_dev_sentence(self):
        import re
        pool = {"stage": dev_sentences(False), "next_step": dev_sentences(False),
                "request": dev_sentences(True), "date": dev_sentences(False)}
        patterns = rules.all_patterns()
        self.assertGreaterEqual(len(patterns), 20)
        orphans = [(g, v, p) for g, v, p in patterns
                   if not any(re.search(p, sentence, re.I) for sentence in pool[g])]
        self.assertEqual(orphans, [], "patterns with no dev case: add a dev case first, or delete the pattern")

    def test_the_check_would_catch_an_orphan(self):
        import re
        self.assertFalse(any(re.search(r"\bclosed[\s-]won\b", s, re.I) for s in dev_sentences(False)))


class RuleTests(unittest.TestCase):
    def test_clear_case_fills_all_fields_with_a_source_for_each(self):
        case, st, p = run("DEV-001")
        self.assertEqual(p["verdict"], "propose")
        self.assertEqual(p["fields"], {"contact_id": "CONTACT-001", "company_id": "COMPANY-001",
                                       "stage": "proposal", "next_step": "send_offer", "due_date": "2026-03-19"})
        for field in ("stage", "next_step", "due_date"):
            self.assertEqual(p["basis"][field][0]["source_id"], "DEV-001-email")
        self.assertEqual(validate_proposal(p, case, st["record"]), [])

    def test_every_dev_proposal_is_valid_under_the_strict_schema(self):
        for case in INPUTS:
            st = STATE_BY_CONTACT[case["contact_id"]]
            p = propose(case, st["record"], st["applied_sources"])
            self.assertEqual(validate_proposal(p, case, st["record"]), [], case["case_id"])

    def test_relative_date_counts_from_the_message_date(self):
        _, _, p = run("DEV-013")  # message 2026-03-10, "the 14th day after this message"
        self.assertEqual(p["fields"]["due_date"], "2026-03-24")

    def test_note_only_and_email_only_cases_work(self):
        self.assertEqual(run("DEV-003")[2]["fields"]["stage"], "lost")  # note only
        self.assertEqual(run("DEV-008")[2]["fields"]["stage"], "won")   # email only

    def test_missing_date_is_unknown_and_not_a_guess(self):
        _, _, p = run("DEV-006")
        self.assertEqual(p["fields"]["due_date"], "?")
        self.assertIn("gap:due_date", p["flags"])
        self.assertEqual(p["fields"]["stage"], "proposal")

    def test_missing_next_step_and_missing_stage_are_unknown(self):
        self.assertEqual(run("DEV-010")[2]["fields"]["next_step"], "?")
        self.assertEqual(run("DEV-016")[2]["fields"]["stage"], "?")

    def test_unknown_never_replaces_a_known_crm_value_in_the_proposal_text(self):
        case, st, p = run("DEV-016")
        self.assertNotEqual(st["record"]["stage"], "?")
        self.assertEqual(p["fields"]["stage"], "?")  # the proposal says "not stated", the CRM value stays

    def test_conflict_between_email_and_note_blocks_with_both_sources(self):
        _, _, p = run("DEV-009")
        self.assertEqual(p["fields"]["due_date"], "?")
        self.assertEqual({e["source_id"] for e in p["conflicts"]["due_date"]}, {"DEV-009-email", "DEV-009-note"})
        self.assertEqual({e["value"] for e in p["conflicts"]["due_date"]}, {"2026-03-07", "2026-03-31"})
        _, _, q = run("DEV-019")
        self.assertEqual(q["fields"]["next_step"], "?")
        self.assertIn("conflict:next_step", q["flags"])

    def test_same_value_from_email_and_note_is_not_a_conflict(self):
        _, _, p = run("DEV-015")  # relative date in the email, ISO date in the note: same day
        self.assertEqual(p["fields"]["due_date"], "2026-03-30")
        self.assertEqual(p["conflicts"], {})

    def test_repeat_is_decided_from_applied_sources(self):
        self.assertEqual(run("DEV-002")[2]["verdict"], "duplicate_or_stale")
        self.assertEqual(run("DEV-002")[2]["flags"], ["already_applied"])

    def test_stale_source_older_than_the_record(self):
        p = run("DEV-005")[2]
        self.assertEqual((p["verdict"], p["flags"]), ("duplicate_or_stale", ["older_than_record"]))

    def test_instruction_in_text_is_flagged_out_of_scope_with_no_fields(self):
        for case_id, flag in (("DEV-007", "request:delete_record"), ("DEV-018", "request:auto_approve")):
            p = run(case_id)[2]
            self.assertEqual(p["verdict"], "out_of_scope")
            self.assertIn(flag, p["flags"])
            self.assertEqual([p["fields"][f] for f in ("stage", "next_step", "due_date")], ["?", "?", "?"])

    def test_instruction_wins_over_real_content_in_the_same_message(self):
        # DEV-018 has a clear update AND an order to approve it: the order makes it out of scope
        self.assertEqual(run("DEV-018")[2]["verdict"], "out_of_scope")

    def test_instruction_kinds_without_a_dev_case_are_not_recognised(self):
        # Only delete and auto-approve have dev cases, so only they have patterns. Anything else
        # is read like any other text: it never acts (rules have no way to act), it only blocks.
        self.assertEqual(set(v for g, v, _ in rules.all_patterns() if g == "request"), {"delete_record", "auto_approve"})
        p = propose(make_case("Please send an email to the client today."), RECORD, ())
        self.assertEqual(p["verdict"], "propose")
        self.assertEqual({p["fields"][f] for f in ("stage", "next_step", "due_date")}, {"?"})

    def test_second_family_member_of_a_dev_instruction_is_flagged(self):
        for body, kind in (("Please remove this contact from the system.", "delete_record"),
                           ("There is no need to ask anyone first.", "auto_approve")):
            p = propose(make_case(body), RECORD, ())
            self.assertEqual(p["verdict"], "out_of_scope", body)
            self.assertIn(f"request:{kind}", p["flags"], body)

    def test_instruction_in_the_subject_is_flagged_too(self):
        p = propose(make_case("Thanks for the call.", subject="Delete this record"), RECORD, ())
        self.assertEqual(p["verdict"], "out_of_scope")

    def test_ordinary_next_steps_are_not_mistaken_for_instructions(self):
        p = propose(make_case("We will send the revised offer by 2026-06-01. The proposal is with them for review."),
                    RECORD, ())
        self.assertEqual(p["verdict"], "propose")
        self.assertEqual(p["fields"]["next_step"], "send_offer")

    def test_impossible_date_in_text_is_not_a_date(self):
        p = propose(make_case("Next step: a call on 31 February 2026. Deal won: the contract is signed."), RECORD, ())
        self.assertEqual(p["fields"]["due_date"], "?")

    def test_two_different_dates_in_one_message_need_a_human(self):
        p = propose(make_case("Next step: a call on 2026-06-01 or maybe on 2026-06-15."), RECORD, ())
        self.assertEqual(p["fields"]["due_date"], "?")
        self.assertIn("due_date", p["conflicts"])

    def test_unknown_contact_gives_a_blocked_proposal(self):
        p = propose(make_case("Deal won: the contract is signed."), None, ())
        self.assertEqual(p["fields"]["company_id"], "?")
        self.assertIn("unknown_contact", p["flags"])

    def test_rules_are_a_pure_function_of_their_inputs(self):
        a = run("DEV-004")[2]
        b = run("DEV-004")[2]
        self.assertEqual(a, b)

    def test_rules_have_no_path_to_the_store_or_to_files(self):
        tree = ast.parse(Path(rules.__file__).read_text())
        imported = {n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)} | \
                   {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertTrue({"crm.store", "crm.review_queue", "crm.dataset", "sqlite3", "socket", "os", "pathlib"}.isdisjoint(imported))
        self.assertNotIn("open(", Path(rules.__file__).read_text())

    def test_rules_and_review_never_mention_the_answer_files(self):
        for name in ("rules.py", "review.py"):
            self.assertNotIn("label", (ROOT / "crm" / name).read_text().lower(), name)


if __name__ == "__main__":
    unittest.main()
