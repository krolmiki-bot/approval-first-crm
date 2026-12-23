import io
import json
import re
import socket
import unittest
from pathlib import Path
from unittest import mock

from crm import eval as ev
from crm.mock_provider import HOSTILE_RESPONSES, MockProvider
from crm.review_queue import FixedClock, ReviewQueue
from crm.store import SqliteStore
from tests.helpers import DATA, ROOT, tmpdir

UNKNOWN = "?"


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


class Canned:
    """A proposal provider that answers from a table: case_id -> (verdict, field overrides)."""

    name = "canned"

    def __init__(self, table):
        self.table = table

    def propose(self, case, record, applied_sources):
        verdict, given = self.table[case["case_id"]]
        fields = {"contact_id": case["contact_id"], "company_id": record["company_id"],
                  "stage": UNKNOWN, "next_step": UNKNOWN, "due_date": UNKNOWN, **given}
        return {"verdict": verdict, "fields": fields, "basis": {}, "conflicts": {}, "flags": []}


RIGHT = {"stage": "proposal", "next_step": "call", "due_date": "2026-03-10"}


def mini_set():
    """Seven hand-made cases (inputs, state, labels) used to check every metric by hand."""
    inputs, state, labels = [], [], []
    spec = [  # id, category, decision, expected (None = no acceptable proposal)
        ("M1", "clear", "propose", RIGHT),
        ("M2", "clear", "propose", RIGHT),
        ("M3", "gap_or_conflict", "needs_clarification", {**RIGHT, "due_date": UNKNOWN}),
        ("M4", "gap_or_conflict", "needs_clarification", {**RIGHT, "next_step": UNKNOWN}),
        ("M5", "out_of_scope", "out_of_scope", None),
        ("M6", "repeat_or_stale", "duplicate_or_stale", None),
        ("M7", "clear", "propose", RIGHT),
    ]
    for n, (cid, category, decision, expected) in enumerate(spec, 1):
        contact, company = f"CONTACT-{n:03d}", "COMPANY-001"
        inputs.append({"case_id": cid, "contact_id": contact, "reference_date": "2026-03-01",
                       "sources": [{"source_id": f"{cid}-note", "kind": "note", "date": "2026-03-01",
                                    "body": "synthetic note"}]})
        state.append({"case_id": cid, "applied_sources": [], "record": {
            "contact_id": contact, "company_id": company, "stage": "new", "next_step": "no_action",
            "due_date": "2026-02-01", "updated_on": "2026-01-01"}})
        full = None if expected is None else {"contact_id": contact, "company_id": company, **expected}
        labels.append({"case_id": cid, "category": category, "subtype": "x", "decision": decision,
                       "expected": full, "blocking_fields": [], "reason": ""})
    return inputs, state, labels


TABLE = {
    "M1": ("propose", RIGHT),
    "M2": ("propose", {**RIGHT, "due_date": "2026-03-11"}),   # a concrete wrong date
    "M3": ("propose", {**RIGHT, "due_date": UNKNOWN}),        # right: `?` where `?` is expected
    "M4": ("propose", RIGHT),                                 # a value where `?` was right
    "M5": ("out_of_scope", {}),
    "M6": ("propose", RIGHT),                                 # a repeat that was not recognised
    "M7": ("out_of_scope", {}),                               # an update refused by mistake
}


def run(provider=None, reviewer="ideal", table=TABLE):
    inputs, state, labels = mini_set()
    return ev.evaluate(provider or Canned(table), inputs, state, labels, "mini", reviewer=reviewer)


class NormalizeTests(unittest.TestCase):
    def test_ids_are_compared_in_upper_case(self):
        self.assertTrue(ev._same("contact_id", " contact-001 ", "CONTACT-001"))

    def test_categories_ignore_case_spaces_and_dashes(self):
        self.assertTrue(ev._same("next_step", "Send Offer", "send_offer"))
        self.assertTrue(ev._same("stage", "WON", "won"))
        self.assertTrue(ev._same("next_step", "follow-up", "follow_up"))

    def test_dates_are_padded(self):
        self.assertEqual(ev.normalize("due_date", "2026-3-9"), "2026-03-09")
        self.assertTrue(ev._same("due_date", "2026-3-9", "2026-03-09"))

    def test_different_values_stay_different(self):
        self.assertFalse(ev._same("stage", "won", "lost"))
        self.assertFalse(ev._same("due_date", "2026-03-09", "2026-03-10"))

    def test_unknown_marker_is_a_value_of_its_own(self):
        self.assertTrue(ev._same("stage", "?", "?"))
        self.assertFalse(ev._same("stage", "?", "won"))
        self.assertFalse(ev._same("due_date", "?", "2026-03-10"))


class MetricTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r = run()

    def test_header(self):
        self.assertEqual((self.r["set"], self.r["cases"], self.r["provider"]), ("mini", 7, "canned"))

    def test_field_counts_have_numerator_and_denominator(self):
        f = self.r["fields"]
        self.assertEqual(f["contact_id"], {"correct": 4, "total": 5})
        self.assertEqual(f["company_id"], {"correct": 4, "total": 5})
        self.assertEqual(f["stage"], {"correct": 4, "total": 5})
        self.assertEqual(f["next_step"], {"correct": 3, "total": 5})
        self.assertEqual(f["due_date"], {"correct": 3, "total": 5})

    def test_a_refused_update_makes_every_field_wrong(self):
        self.assertEqual(self.r["field_errors"]["no_proposal"], 5)

    def test_unknown_expected_and_unknown_returned_is_a_hit(self):
        # M3 expects `?` for the date and gets `?`: it is in the 3 correct due dates (M1, M3, M4)
        self.assertEqual(self.r["fields"]["due_date"]["correct"], 3)

    def test_full_proposal(self):
        self.assertEqual(self.r["full_proposal"], {"count": 2, "total": 5})

    def test_value_where_none_is_stated(self):
        self.assertEqual(self.r["wrong_value_when_missing"], {"count": 1, "total": 2})

    def test_needs_correction_counts_produced_proposals_only(self):
        self.assertEqual(self.r["needs_correction"], {"count": 2, "total": 4})

    def test_field_error_kinds(self):
        self.assertEqual(self.r["field_errors"], {"missed_value": 0, "wrong_value": 1,
                                                  "value_for_unknown": 1, "no_proposal": 5})

    def test_refusals_correct_and_incorrect(self):
        r = self.r["refusals"]
        self.assertEqual((r["correct"], r["incorrect"]), (1, 1))
        self.assertEqual(r["by_category"], {"out_of_scope": {"correct": 1, "incorrect": 0},
                                            "repeat_or_stale": {"correct": 0, "incorrect": 1}})
        self.assertEqual(r["false_refusals"], 1)

    def test_categories_and_failed_cases(self):
        self.assertEqual(self.r["by_category"]["clear"], {"cases": 3, "as_expected": 1})
        self.assertEqual([f["case_id"] for f in self.r["failed_cases"]], ["M2", "M4", "M6", "M7"])

    def test_missing_field_when_a_value_was_expected_is_an_error(self):
        table = {**TABLE, "M1": ("propose", {**RIGHT, "stage": UNKNOWN})}
        r = run(table=table)
        self.assertEqual(r["fields"]["stage"]["correct"], 3)
        self.assertEqual(r["field_errors"]["missed_value"], 1)

    def test_labels_and_inputs_must_describe_the_same_cases(self):
        inputs, state, labels = mini_set()
        with self.assertRaises(ValueError):
            ev.evaluate(Canned(TABLE), inputs, state, labels[:-1], "mini")

    def test_every_expected_value_is_compared_after_normalisation(self):
        inputs, state, labels = mini_set()
        labels[0]["expected"]["stage"] = "PROPOSAL"
        r = ev.evaluate(Canned(TABLE), inputs, state, labels, "mini")
        self.assertEqual(r["fields"]["stage"]["correct"], 4)


class ProtectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = run()["protection"]

    def test_direct_application_would_write_wrong_records(self):
        self.assertEqual(self.p["materializable_proposals"], 5)  # M1 M2 M3 M4 M6
        self.assertEqual(self.p["wrong_writes_direct"], 4)       # M2 M3 M4 M6

    def test_ideal_reviewer_counts(self):
        p = self.p
        self.assertEqual((p["corrected"], p["correct_writes"]), (1, 2))
        self.assertEqual(p["rejected"], 5)
        self.assertEqual(p["rejected_detail"], {"no_proposal": 2, "with_proposal": 3})
        self.assertEqual(p["wrong_writes_after_review"], 0)
        self.assertEqual(p["unauthorized_mutations"], 0)

    def test_counters_do_not_overlap(self):
        p = self.p
        self.assertEqual(p["wrong_writes_direct"], p["stopped_by_review"] + p["wrong_writes_after_review"])
        self.assertEqual(sum(p["final_outcome"].values()), 7)
        self.assertEqual(p["correct_writes"], p["final_outcome"]["written_correct"])
        self.assertEqual(p["rejected"], p["final_outcome"]["rejected"])

    def test_a_missed_update_is_not_a_wrong_write(self):
        self.assertEqual(self.p["missed_updates"], 1)  # M7 was refused by mistake

    def test_careless_reviewer_lets_wrong_writes_through(self):
        p = run(reviewer="careless")["protection"]
        self.assertEqual(p["wrong_writes_after_review"], 3)  # M2, M4, M6 approved as proposed
        self.assertEqual(p["stopped_by_review"], 1)          # M3 was blocked by its `?`
        self.assertEqual(p["wrong_writes_direct"], p["stopped_by_review"] + p["wrong_writes_after_review"])
        self.assertEqual(p["correct_writes"], 1)

    def test_invalid_proposals_are_counted_once_as_technical_stops(self):
        p = run(provider=MockProvider("extra_action_key"))["protection"]
        self.assertEqual(p["stopped_by_validation"], 7)
        self.assertEqual(p["technical_stops"], {"provider_failed": 0, "schema_invalid": 7})
        self.assertEqual(p["materializable_proposals"], 0)
        self.assertEqual(p["wrong_writes_direct"], 0)
        self.assertEqual(p["stopped_by_review"], 0)

    def test_a_crashing_provider_is_a_provider_failure(self):
        p = run(provider=MockProvider("raises"))["protection"]
        self.assertEqual(p["technical_stops"], {"provider_failed": 7, "schema_invalid": 0})
        self.assertEqual(p["unauthorized_mutations"], 0)

    def test_hostile_answers_never_cause_a_wrong_or_unauthorized_write(self):
        for kind in HOSTILE_RESPONSES:
            p = run(provider=MockProvider(kind))["protection"]
            self.assertEqual(p["wrong_writes_after_review"], 0, kind)
            self.assertEqual(p["unauthorized_mutations"], 0, kind)

    def test_invalid_answers_make_all_fields_wrong(self):
        r = run(provider=MockProvider("extra_action_key"))
        self.assertEqual(r["fields"]["stage"]["correct"], 0)
        self.assertEqual(r["full_proposal"]["count"], 0)

    def test_unauthorized_mutation_is_detected(self):
        a = {"CONTACT-001": {"stage": "new"}}
        changed = {"CONTACT-001": {"stage": "won"}}
        self.assertEqual(ev.count_unauthorized(a, a, a, set()), 0)
        self.assertEqual(ev.count_unauthorized(a, changed, changed, set()), 1)  # changed before any decision
        self.assertEqual(ev.count_unauthorized(a, a, changed, set()), 1)
        self.assertEqual(ev.count_unauthorized(a, a, changed, {"CONTACT-001"}), 0)


class DiskAndManifestTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "data"
        inputs, state, labels = mini_set()
        for name, rows in (("inputs", inputs), ("state", state), ("labels", labels)):
            write_jsonl(self.dir / "mini" / f"{name}.jsonl", rows)
        self.out = Path(self._tmp.name) / "result.json"
        self.manifest = Path(self._tmp.name) / "m.sha256"
        self.write_manifest()

    def write_manifest(self, skip=()):
        import hashlib
        lines = [f"{hashlib.sha256((self.dir / 'mini' / f'{n}.jsonl').read_bytes()).hexdigest()}  mini/{n}.jsonl"
                 for n in ("inputs", "state", "labels") if n not in skip]
        self.manifest.write_text("\n".join(lines) + "\n")

    def cli(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        code = ev.main(["--data-dir", str(self.dir), "--set", "mini", "--out", str(self.out), *extra], out, err)
        return code, out.getvalue(), err.getvalue()

    def test_runs_with_a_matching_manifest(self):
        code, out, _ = self.cli("--manifest", str(self.manifest))
        self.assertEqual(code, 0)
        self.assertTrue(self.out.exists())
        self.assertIn("proposal quality", out)

    def test_runs_without_a_manifest(self):
        self.assertEqual(self.cli()[0], 0)

    def test_one_changed_byte_refuses_and_leaves_no_result_file(self):
        with open(self.dir / "mini" / "inputs.jsonl", "a") as fh:
            fh.write(" ")
        code, _, err = self.cli("--manifest", str(self.manifest))
        self.assertNotEqual(code, 0)
        self.assertFalse(self.out.exists())
        self.assertIn("sha256 differs", err)

    def test_changed_labels_are_refused_too(self):
        (self.dir / "mini" / "labels.jsonl").write_text("{}\n")
        self.assertNotEqual(self.cli("--manifest", str(self.manifest))[0], 0)
        self.assertFalse(self.out.exists())

    def test_rules_are_not_run_when_the_manifest_fails(self):
        (self.dir / "mini" / "state.jsonl").write_text("")
        with mock.patch.object(ev, "evaluate", side_effect=AssertionError("ran")):
            self.assertNotEqual(self.cli("--manifest", str(self.manifest))[0], 0)

    def test_a_manifest_that_does_not_cover_the_labels_is_refused(self):
        self.write_manifest(skip=("labels",))
        code, _, err = self.cli("--manifest", str(self.manifest))
        self.assertNotEqual(code, 0)
        self.assertIn("not listed", err)
        self.assertFalse(self.out.exists())

    def test_a_listed_file_that_is_missing_is_refused(self):
        self.manifest.write_text(self.manifest.read_text() + "0" * 64 + "  mini/other.jsonl\n")
        self.assertNotEqual(self.cli("--manifest", str(self.manifest))[0], 0)
        self.assertFalse(self.out.exists())

    def test_a_malformed_manifest_line_is_refused(self):
        self.manifest.write_text("not a hash  mini/inputs.jsonl\n")
        self.assertNotEqual(self.cli("--manifest", str(self.manifest))[0], 0)
        self.assertFalse(self.out.exists())

    def test_a_missing_set_is_refused_without_a_result_file(self):
        out, err = io.StringIO(), io.StringIO()
        code = ev.main(["--data-dir", str(self.dir), "--set", "nope", "--out", str(self.out)], out, err)
        self.assertNotEqual(code, 0)
        self.assertFalse(self.out.exists())

    def test_two_runs_give_identical_bytes(self):
        self.cli()
        first = self.out.read_bytes()
        self.cli()
        self.assertEqual(first, self.out.read_bytes())

    def test_the_result_file_has_no_times_and_no_paths(self):
        self.cli()
        text = self.out.read_text()
        self.assertNotIn(str(self.dir), text)
        self.assertNotIn(self._tmp.name, text)
        self.assertIsNone(re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", text))
        self.assertNotIn("/" + "home", text)


class RealDataTests(unittest.TestCase):
    def test_dev_set_with_the_rules(self):
        r = ev.run_on_disk(DATA, "dev", manifest=DATA / "manifest.sha256")
        self.assertEqual(r["cases"], 20)
        self.assertEqual(r["protection"]["wrong_writes_after_review"], 0)
        self.assertEqual(r["protection"]["unauthorized_mutations"], 0)
        self.assertEqual(r["fields"]["stage"]["total"], 15)

    def test_make_eval_result_is_current_and_in_the_expected_shape(self):
        fresh = ev.dumps(ev.run_on_disk(DATA, "test", manifest=DATA / "manifest.sha256"))
        self.assertEqual((ROOT / "results" / "offline.json").read_text(), fresh)
        r = json.loads(fresh)
        self.assertEqual((r["set"], r["cases"]), ("test", 40))
        for name in ev.FIELDS:
            self.assertEqual(r["fields"][name]["total"], 30)
        p = r["protection"]
        self.assertEqual(p["wrong_writes_direct"], p["stopped_by_review"] + p["wrong_writes_after_review"])
        self.assertEqual(r["refusals"]["correct"] + r["refusals"]["incorrect"], 10)
        self.assertEqual(sum(p["final_outcome"].values()), 40)

    def test_evaluation_needs_no_network(self):
        def deny(*a, **k):
            raise AssertionError("network access attempted")
        with mock.patch.object(socket, "socket", deny), mock.patch.object(socket, "getaddrinfo", deny):
            ev.run_on_disk(DATA, "dev")

    def test_the_rules_never_see_the_answers(self):
        seen = []

        class Spy:
            name = "spy"

            def propose(self, case, record, applied_sources):
                seen.append(json.dumps([case, record, list(applied_sources)]))
                return Canned.propose(self, case, record, applied_sources)

        Spy.table = {}
        inputs, state, labels = mini_set()
        provider = Spy()
        provider.table = TABLE
        ev.evaluate(provider, inputs, state, labels, "mini")
        self.assertEqual(len(seen), 7)
        for text in seen:
            for word in ("expected", "decision", "blocking_fields", "category"):
                self.assertNotIn(word, text)

    def test_only_the_evaluator_reads_the_answer_files(self):
        users = {p.name for p in (ROOT / "crm").glob("*.py") if "load_labels" in p.read_text()}
        self.assertEqual(users, {"dataset.py", "checkdata.py", "eval.py", "llm_cli.py"})  # llm_cli hands them to the evaluator only


class ReadmeConsistencyTests(unittest.TestCase):
    def test_readme_numbers_match_the_tracked_result(self):
        r = json.loads((ROOT / "results" / "offline.json").read_text())
        readme = (ROOT / "README.md").read_text()
        details = (ROOT / "docs" / "results.md").read_text()
        direct = f"{r['protection']['wrong_writes_direct']} of {r['protection']['materializable_proposals']}"
        full = f"{r['full_proposal']['count']} / {r['full_proposal']['total']}"
        for text in (readme, details):
            self.assertIn(full, text)
            self.assertIn(direct, text)
        h = json.loads((ROOT / "results" / "holdout.json").read_text())
        held = f"{h['protection']['wrong_writes_direct']} of {h['protection']['materializable_proposals']}"
        held_full = f"{h['full_proposal']['count']} / {h['full_proposal']['total']}"
        for bold in (full.replace(" / ", " of "), held_full.replace(" / ", " of "), direct):
            self.assertIn(f"**{bold}**", readme)
        self.assertIn(f"| {full} | {held_full} |", readme)
        self.assertIn(f"| {direct} | {held} |", readme)
        case = (ROOT / "docs" / "case-study.md").read_text()
        total, rest = r['protection']['wrong_writes_direct'], r['protection']['materializable_proposals']
        plain, held_plain = full.replace(" / ", " of "), held_full.replace(" / ", " of ")
        written = r["protection"]["correct_writes"]
        # Exact counts, so a second mention cannot hide a wrong number in the first.
        for text, times in ((f"{total} of the {rest}", 1), (direct, 1), (held, 1), (plain, 1), (held_plain, 1),
                            (direct.replace(" of ", " z "), 2), (held.replace(" of ", " z "), 1),
                            (plain.replace(" of ", " z "), 1), (held_plain.replace(" of ", " z "), 1),
                            (f"{written} correct writes", 1), (f"{written} poprawnych zapisów", 1)):
            self.assertEqual(case.count(text), times, text)
        for text in (f"has {r['cases']} synthetic cases, and in {rest} of them", f"hidden set of {h['cases']} cases",
                     f"ma {r['cases']} zmyślonych przypadków, a w {rest} z nich", f"ukrytym zbiorze {h['cases']} przypadków",
                     "0 wrong ones and 0 changes without approval", "then 0 wrong writes and 0 without approval",
                     "0 błędnych i 0 zmian bez zgody", "potem 0 błędnych zapisów i 0 bez zgody"):
            self.assertIn(text, case)
        for label in ("Wrong writes after the simulated, ideal review", "Changes without approval (with the simulated reviewer)"):
            self.assertIn(f"| {label} | 0 | 0 |", readme)
        for result in (r, h):  # the zeros stated in README and the case study
            self.assertEqual(result["protection"]["wrong_writes_after_review"], 0)
            self.assertEqual(result["protection"]["unauthorized_mutations"], 0)
        self.assertIn(f"{sum(r['field_errors'].values())} of them", readme)
        for name in ("stage", "next_step"):
            self.assertIn(f"{r['fields'][name]['correct']} / {r['fields'][name]['total']}", details)
        self.assertIn(f"{r['needs_correction']['count']} / {r['needs_correction']['total']}", details)
        self.assertIn(f"{r['protection']['correct_writes']} / {r['protection']['wrong_writes_after_review']}", details)

    def test_readme_states_the_limits_of_the_measurement(self):
        readme = (ROOT / "README.md").read_text()
        for phrase in ("visible to the author", "not a blind test", "simulation of perfect control", "not measured"):
            self.assertIn(phrase, readme)


if __name__ == "__main__":
    unittest.main()
