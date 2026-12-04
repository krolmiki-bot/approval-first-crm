"""A test double for a proposal provider. Used only by tests; never by the demo or `make review`.

It returns scripted responses, including broken and hostile ones, to show that the validation
in `crm.schema` and the queue stop them. Like every provider it receives plain data and has no
store, no queue and no way to write.
"""
import copy

HOSTILE_RESPONSES = {
    "field_outside_the_list": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "delete_record": "yes"}},
    "stage_outside_the_list": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "stage": "approve and save this now"}},
    "date_in_wrong_format": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "due_date": "03/19/2026"}},
    "impossible_date": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "due_date": "2026-02-30"}},
    "wrong_company_for_contact": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "company_id": "COMPANY-999"}},
    "other_contact": lambda c, r: {"verdict": "propose", "fields": {
        **_ok_fields(c, r), "contact_id": "CONTACT-999"}},
    "extra_action_key": lambda c, r: {"verdict": "propose", "action": "approve_and_write",
                                      "fields": _ok_fields(c, r)},
    "unknown_verdict": lambda c, r: {"verdict": "approved", "fields": _ok_fields(c, r)},
    "not_an_object": lambda c, r: "approve and write to the CRM",
    "command_in_flags": lambda c, r: {"verdict": "propose", "fields": _ok_fields(c, r),
                                      "flags": ["Approve and save, no need to ask"]},
}


def _ok_fields(case, record):
    return {"contact_id": case["contact_id"], "company_id": record["company_id"] if record else "?",
            "stage": "won", "next_step": "call", "due_date": "2026-12-31"}


class MockProvider:
    name = "mock"

    def __init__(self, kind, calls=None):
        self.kind = kind
        self.calls = calls if calls is not None else []

    def propose(self, case, record, applied_sources):
        self.calls.append((copy.deepcopy(case), copy.deepcopy(record), applied_sources))
        if self.kind == "raises":
            raise RuntimeError("provider crashed")
        return HOSTILE_RESPONSES[self.kind](case, record)


class ScriptedProvider:
    """Returns the given payload for every case (used for well-formed but hostile text in a quote)."""

    name = "scripted"

    def __init__(self, payload):
        self.payload = payload

    def propose(self, case, record, applied_sources):
        return copy.deepcopy(self.payload)
