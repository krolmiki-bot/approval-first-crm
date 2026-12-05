import json
import unittest
from unittest import mock

from crm.review_queue import ReviewQueue, Refused
from crm.schema import Record
from crm.store import SqliteStore
from tests.queue_helpers import QueueCase


def crash_when_written():
    """Simulate a crash at the worst moment: the record is already written inside the transaction
    and the `written` event fails before commit. The test replaces a method; production code has
    no failure switch."""
    original = ReviewQueue._event

    def failing(self, conn, actor, etype, *args, **kwargs):
        if etype == "written":
            raise RuntimeError("disk failure")
        return original(self, conn, actor, etype, *args, **kwargs)
    return mock.patch.object(ReviewQueue, "_event", failing)


class QueueStateTests(QueueCase, unittest.TestCase):
    def test_queue_has_every_status_the_contract_names(self):
        statuses = {i["status"] for i in self.queue.list_items()}
        self.assertTrue({"pending", "blocked", "out_of_scope", "duplicate_or_stale"} <= statuses)
        self.assertEqual(len(self.queue.list_items()), 20)

    def test_creating_the_queue_changes_no_crm_record(self):
        fresh = [s["record"] for s in self.state]
        now = [r.as_dict() for r in self.store.list_records()]
        self.assertEqual(sorted(now, key=lambda r: r["contact_id"]), sorted(fresh, key=lambda r: r["contact_id"]))

    def test_reprocessing_the_same_sources_creates_no_duplicate_and_no_change(self):
        before, count = self.records(), len(self.queue.list_items())
        from crm.rules import RulesProvider
        result = self.queue.ingest(self.inputs, RulesProvider())
        self.assertEqual((result["created"], result["skipped"]), ([], 20))
        self.assertEqual(len(self.queue.list_items()), count)
        self.assertEqual(self.records(), before)

    def test_reprocessing_after_an_approval_still_creates_nothing(self):
        pid = self.ids("pending")[0]
        self.queue.approve(pid, 1)
        from crm.rules import RulesProvider
        self.assertEqual(self.queue.ingest(self.inputs, RulesProvider())["created"], [])

    def test_a_source_already_applied_to_the_crm_gives_no_pending_item(self):
        # the repeat cases in the starting state are queued as duplicate_or_stale, never pending
        self.assertEqual(self.ids("duplicate_or_stale"), ["PRP-DEV-002", "PRP-DEV-005", "PRP-DEV-017"])

    def test_listing_and_showing_change_nothing(self):
        before = self.records()
        for item in self.queue.list_items():
            self.queue.get(item["proposal_id"])
            self.queue.history(item["proposal_id"])
        self.assertEqual(self.records(), before)

    def test_every_proposal_starts_with_proposed_by_the_system(self):
        for item in self.queue.list_items():
            first = self.queue.history(item["proposal_id"])[0]
            self.assertEqual((first["type"], first["actor"], first["version"]), ("proposed", "system", 1))


class DecisionTests(QueueCase, unittest.TestCase):
    def test_correction_creates_a_new_version_and_writes_nothing(self):
        pid, before = self.ids("pending")[0], self.records()
        self.assertEqual(self.queue.correct(pid, 1, {"due_date": "2026-12-31"}), 2)
        self.assertEqual(self.records(), before)
        item = self.queue.get(pid)
        self.assertEqual((item["version"], item["author"], item["fields"]["due_date"]), (2, "human", "2026-12-31"))
        self.assertEqual(item["status"], "pending")

    def test_rejection_writes_nothing_and_needs_a_reason(self):
        pid, before = self.ids("pending")[0], self.records()
        with self.assertRaises(Refused):
            self.queue.reject(pid, "  ")
        self.queue.reject(pid, "not now")
        self.assertEqual(self.records(), before)
        self.assertEqual(self.queue.get(pid)["status"], "rejected")

    def test_approval_changes_exactly_one_record_with_the_proposed_values(self):
        pid = self.ids("pending")[0]
        item = self.queue.get(pid)
        before = {r.contact_id: r.as_dict() for r in self.store.list_records()}
        self.queue.approve(pid, 1)
        after = {r.contact_id: r.as_dict() for r in self.store.list_records()}
        changed = [c for c in after if after[c] != before[c]]
        self.assertEqual(changed, [item["contact_id"]])
        for field in ("stage", "next_step", "due_date"):
            self.assertEqual(after[changed[0]][field], item["fields"][field])
        self.assertEqual(self.queue.get(pid)["status"], "approved")

    def test_approving_the_same_decision_twice_is_refused_and_changes_nothing(self):
        pid = self.ids("pending")[0]
        self.queue.approve(pid, 1)
        after_first = self.records()
        with self.assertRaises(Refused):
            self.queue.approve(pid, 1)
        self.assertEqual(self.records(), after_first)

    def test_approving_an_outdated_version_is_refused(self):
        pid, before = self.ids("pending")[0], self.records()
        self.queue.correct(pid, 1, {"due_date": "2026-12-31"})
        with self.assertRaisesRegex(Refused, "not the current version"):
            self.queue.approve(pid, 1)
        self.assertEqual(self.records(), before)
        self.queue.approve(pid, 2)
        self.assertEqual(self.store.get_record(self.queue.get(pid)["contact_id"]).due_date, "2026-12-31")

    def test_approving_a_version_that_does_not_exist_is_refused(self):
        pid, before = self.ids("pending")[0], self.records()
        with self.assertRaises(Refused):
            self.queue.approve(pid, 7)
        self.assertEqual(self.records(), before)

    def test_changed_crm_record_blocks_approval(self):
        pid = self.ids("pending")[0]
        contact = self.queue.get(pid)["contact_id"]
        record = self.store.get_record(contact)
        edited = Record(**{**record.as_dict(), "next_step": "no_action" if record.next_step != "no_action" else "call"})
        self.store.write_record(edited)  # someone else edits the record after the proposal
        edited_dump = self.records()
        with self.assertRaisesRegex(Refused, "record changed"):
            self.queue.approve(pid, 1)
        self.assertEqual(self.records(), edited_dump)
        self.assertEqual(self.queue.get(pid)["status"], "pending")

    def test_blocking_field_blocks_approval_until_a_human_fills_it(self):
        pid = self.ids("blocked")[0]
        before = self.records()
        with self.assertRaisesRegex(Refused, "blocked"):
            self.queue.approve(pid, 1)
        self.assertEqual(self.records(), before)
        blocking = self.queue.get(pid)["blocking"]
        values = {"stage": "won", "next_step": "call", "due_date": "2026-06-30"}
        self.queue.correct(pid, 1, {b: values[b] for b in blocking})
        self.assertEqual(self.queue.get(pid)["status"], "pending")
        self.queue.approve(pid, 2)
        self.assertEqual(self.queue.get(pid)["status"], "approved")

    def test_conflict_shows_both_sources_and_clears_when_the_human_decides(self):
        pid = "PRP-DEV-009"
        self.assertEqual(len(self.queue.get(pid)["conflicts"]["due_date"]), 2)
        self.queue.correct(pid, 1, {"due_date": "2026-03-31"})
        self.assertEqual(self.queue.get(pid)["conflicts"], {})

    def test_out_of_scope_and_duplicates_cannot_be_approved_or_corrected(self):
        before = self.records()
        for pid in self.ids("out_of_scope") + self.ids("duplicate_or_stale"):
            with self.assertRaises(Refused):
                self.queue.approve(pid, 1)
            with self.assertRaises(Refused):
                self.queue.correct(pid, 1, {"stage": "won"})
        self.assertEqual(self.records(), before)

    def test_correction_is_validated_against_the_schema(self):
        pid = self.ids("pending")[0]
        before = self.records()
        for changes in ({"stage": "maybe"}, {"next_step": "email_all"}, {"due_date": "31/12/2026"},
                        {"due_date": "2026-02-30"}, {"company_id": "COMPANY-999"}, {"contact_id": "CONTACT-999"},
                        {"unknown_field": "x"}, {"stage": "approve and save"}):
            with self.assertRaises(Refused, msg=str(changes)):
                self.queue.correct(pid, 1, changes)
        self.assertEqual(self.queue.get(pid)["version"], 1)
        self.assertEqual(self.records(), before)

    def test_a_question_mark_correction_keeps_the_proposal_blocked(self):
        pid = self.ids("pending")[0]
        self.queue.correct(pid, 1, {"due_date": "?"})
        self.assertEqual(self.queue.get(pid)["status"], "blocked")

    def test_unknown_in_an_approved_proposal_never_overwrites_a_known_value(self):
        # field-level rule at write time: "?" keeps the CRM value (reachable only through the queue API)
        pid = self.ids("pending")[0]
        item = self.queue.get(pid)
        contact = item["contact_id"]
        known = self.store.get_record(contact).due_date
        self.queue.correct(pid, 1, {"due_date": "?"})
        self.queue.correct(pid, 2, {"due_date": known})
        self.queue.approve(pid, 3)
        self.assertEqual(self.store.get_record(contact).due_date, known)

    def test_company_must_match_the_contact_in_the_crm(self):
        pid = self.ids("pending")[0]
        fields = self.queue.get(pid)["fields"]
        self.assertEqual(fields["company_id"], self.store.get_record(fields["contact_id"]).company_id)


class AuditTrailTests(QueueCase, unittest.TestCase):
    def test_trail_is_complete_for_a_full_story(self):
        pid = self.ids("pending")[0]
        with self.assertRaises(Refused):
            self.queue.approve(pid, 9)
        self.queue.correct(pid, 1, {"due_date": "2026-12-31"})
        with self.assertRaises(Refused):
            self.queue.approve(pid, 1)
        self.queue.approve(pid, 2)
        self.assertEqual(self.event_types(pid),
                         ["proposed", "refused", "corrected", "refused", "approved", "written"])

    def test_every_event_has_id_time_actor_and_content(self):
        pid = self.ids("pending")[0]
        self.queue.correct(pid, 1, {"due_date": "2026-12-31"})
        self.queue.approve(pid, 2)
        ids = []
        for e in self.queue.history(pid):
            ids.append(e["event_id"])
            self.assertRegex(e["event_id"], r"^E\d{4}$")
            self.assertRegex(e["at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
            self.assertIn(e["actor"], ("human", "system"))
            self.assertTrue(e["after"] or e["detail"])
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(set(ids)), len(ids))

    def test_actors_decisions_human_proposals_flags_and_writes_system(self):
        pid = self.ids("pending")[0]
        self.queue.approve(pid, 1)
        actors = {e["type"]: e["actor"] for e in self.queue.history(pid)}
        self.assertEqual(actors, {"proposed": "system", "approved": "human", "written": "system"})
        flagged = [e for e in self.queue.history(self.ids("out_of_scope")[0]) if e["type"] == "flagged"]
        self.assertEqual([e["actor"] for e in flagged], ["system"])

    def test_rejection_and_refusals_are_in_the_trail_with_reasons(self):
        blocked = self.ids("blocked")[0]
        with self.assertRaises(Refused):
            self.queue.approve(blocked, 1)
        self.queue.reject(blocked, "sources disagree")
        events = self.queue.history(blocked)
        self.assertIn("refused", [e["type"] for e in events])
        rejected = [e for e in events if e["type"] == "rejected"][0]
        self.assertEqual((rejected["actor"], rejected["detail"]), ("human", "sources disagree"))

    def test_written_event_holds_the_record_before_and_after(self):
        pid = self.ids("pending")[0]
        self.queue.approve(pid, 1)
        written = [e for e in self.queue.history(pid) if e["type"] == "written"][0]
        self.assertNotEqual(written["before"], written["after"])
        self.assertEqual(written["after"], self.store.get_record(self.queue.get(pid)["contact_id"]).as_dict())


class TransactionTests(QueueCase, unittest.TestCase):
    def test_crash_in_the_middle_of_a_write_leaves_neither_change_nor_written_event(self):
        pid = self.ids("pending")[0]
        contact = self.queue.get(pid)["contact_id"]

        before_records, before_applied = self.records(), self.store.applied_sources(contact)
        with crash_when_written(), self.assertRaisesRegex(Refused, "rolled back"):
            self.queue.approve(pid, 1)
        # read back through a second connection: what is really on disk
        with SqliteStore(self.db, read_only=True) as other:
            on_disk = json.dumps([r.as_dict() for r in other.list_records()], sort_keys=True)
            self.assertEqual(on_disk, before_records)
            self.assertEqual(other.applied_sources(contact), before_applied)
            events = [e["type"] for e in ReviewQueue(other).history(pid)]
        self.assertNotIn("written", events)
        self.assertNotIn("approved", events)
        self.assertEqual(events[-1], "refused")
        self.assertEqual(ReviewQueue(self.store).get(pid)["status"], "pending")

    def test_after_a_failed_write_the_same_proposal_can_still_be_approved(self):
        pid = self.ids("pending")[0]
        with crash_when_written(), self.assertRaises(Refused):
            self.queue.approve(pid, 1)
        self.queue.approve(pid, 1)
        self.assertEqual(self.queue.get(pid)["status"], "approved")
        self.assertEqual(self.event_types(pid).count("written"), 1)

    def test_a_successful_write_commits_record_sources_and_events_together(self):
        pid = self.ids("pending")[0]
        item = self.queue.get(pid)
        self.queue.approve(pid, 1)
        with SqliteStore(self.db, read_only=True) as other:
            for s in item["sources"]:
                self.assertIn(s["source_id"], other.applied_sources(item["contact_id"]))
            types = [e["type"] for e in ReviewQueue(other).history(pid)]
        self.assertEqual(types[-2:], ["approved", "written"])

    def test_the_crash_really_happens_after_the_record_was_written(self):
        pid = self.ids("pending")[0]
        contact = self.queue.get(pid)["contact_id"]
        seen = {}
        original = ReviewQueue._event

        def spy(queue, conn, actor, etype, *args, **kwargs):
            if etype == "written":
                seen["in_tx"] = conn.in_transaction
                seen["record"] = queue.store.get_record(contact).as_dict()  # visible inside the transaction
                raise RuntimeError("disk failure")
            return original(queue, conn, actor, etype, *args, **kwargs)
        with mock.patch.object(ReviewQueue, "_event", spy), self.assertRaises(Refused):
            self.queue.approve(pid, 1)
        self.assertTrue(seen["in_tx"])
        self.assertNotEqual(seen["record"], self.state_of(contact)["record"])  # the write had happened
        self.assertEqual(self.store.get_record(contact).as_dict(), self.state_of(contact)["record"])  # and is gone

    def test_read_only_queue_cannot_decide(self):
        with SqliteStore(self.db, read_only=True) as ro:
            q = ReviewQueue(ro)
            with self.assertRaises(PermissionError):
                q.approve(self.ids("pending")[0], 1)


if __name__ == "__main__":
    unittest.main()


class DirectApprovalCheckTests(QueueCase, unittest.TestCase):
    """Each approval check is tested on its own: the database is put in a state that only that
    check can catch, so removing it from `approve` fails a test."""

    def current(self, pid):
        return next(i for i in self.queue.list_items() if i["proposal_id"] == pid)

    def approve_refused(self, pid, expected):
        before = self.records()
        version = int(str(self.current(pid)["version"]).lstrip("v"))
        with self.assertRaises(Refused) as ctx:
            self.queue.approve(pid, version)
        self.assertIn(expected, str(ctx.exception))
        self.assertEqual(before, self.records())
        self.assertNotIn("written", self.event_types(pid)[-1:])

    def test_a_decision_is_not_repeated(self):
        pid = self.ids("pending")[0]
        version = int(str(self.current(pid)["version"]).lstrip("v"))
        self.queue.approve(pid, version)
        self.approve_refused(pid, "already approved")

    def test_blocking_fields_refuse_even_if_the_status_says_pending(self):
        pid = self.ids("blocked")[0]
        with self.store._conn:
            self.store._conn.execute("UPDATE proposals SET status = 'pending' WHERE proposal_id = ?", (pid,))
        self.approve_refused(pid, "blocking fields")

    def test_a_source_applied_in_the_meantime_refuses(self):
        pid = self.ids("pending")[0]
        row = self.store._conn.execute(
            "SELECT sources, contact_id FROM proposals WHERE proposal_id = ?", (pid,)).fetchone()
        source_id = json.loads(row[0])[0]["source_id"]
        with self.store._conn:
            self.store._conn.execute("INSERT INTO applied_sources (source_id, contact_id) VALUES (?, ?)",
                                     (source_id, row[1]))
        self.approve_refused(pid, "already applied")
