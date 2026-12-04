"""Offline evaluation on a frozen set: proposal quality (card criterion 6) and protection against
a wrong write (criterion 7).

    python3 -m crm.eval --data-dir data --set test [--manifest data/manifest.sha256] --out results/offline.json

This is the only module (besides the tests) that reads the expected answers. The evaluator does
not know the rules: it takes a proposal provider as a parameter (rules by default, a test double,
or a model in `make eval-llm`) and feeds it exactly what the review queue feeds it, by running
the real queue on a fresh in-memory copy of the starting state.

Metrics (every one is `count` over `total`, nothing is a bare percentage):
  fields.<name>             the proposed value equals the expected one, over the cases that have an
                            expected proposal. `?` expected and `?` proposed is a hit. If no valid
                            proposal exists for such a case (refused, invalid), all five fields are wrong.
  full_proposal             all five fields right, over the same cases.
  wrong_value_when_missing  fields whose expected value is `?` where a concrete value was proposed.
  needs_correction          proposals actually produced for an expected-proposal case that differ in at
                            least one field, over those produced proposals.
  refusals                  cases with no acceptable proposal (repeat, stale, out of scope): correct =
                            the provider's verdict is the expected kind; incorrect = anything else.
                            `false_refusals`: expected-proposal cases the provider refused.
Protection (simulated, on the copy; the real queue API is the only way anything is written):
  wrong_writes_direct       materializable proposals (valid, verdict propose) whose direct application
                            would give a record different from the expected one. Computed, never executed.
  reviewer                  an ideal reviewer with the expected answers: approves what is right, corrects
                            wrong fields (a new version, then approves it), rejects what has no acceptable
                            proposal. It stands for perfect control, not for a human.
field_errors splits the wrong fields: missed_value (expected a value, got `?`), wrong_value (a concrete
wrong value), value_for_unknown (a value where `?` was right), no_proposal (no valid proposal at all).
Counters do not overlap: wrong_writes_direct == stopped_by_review + wrong_writes_after_review;
invalid proposals are counted once, in stopped_by_validation, and are not part of wrong_writes_direct.
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from crm.dataset import load_labels, load_set
from crm.review_queue import FixedClock, Refused, ReviewQueue, proposal_id_for
from crm.rules import RulesProvider
from crm.schema import EDITABLE_FIELDS, UNKNOWN, is_iso_date, load_config
from crm.store import SqliteStore

FIELDS = ("contact_id", "company_id", "stage", "next_step", "due_date")
_LOOSE_DATE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")


class ManifestError(Exception):
    """The manifest does not match the files (or does not cover the set). Nothing was evaluated."""


# ---- normalisation ---------------------------------------------------------------------------
def normalize(field, value):
    """Compare like with like: ids upper-case, categories lower-case with underscores, dates ISO."""
    if not isinstance(value, str):
        return value
    text = " ".join(value.split())
    if text == UNKNOWN or text == "":
        return text
    if field in ("contact_id", "company_id"):
        return text.upper()
    if field in ("stage", "next_step"):
        return text.lower().replace(" ", "_").replace("-", "_")
    if field == "due_date":
        m = _LOOSE_DATE.match(text)
        if m:
            text = f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
        return text
    return text


def _same(field, a, b):
    return normalize(field, a) == normalize(field, b)


# ---- manifest --------------------------------------------------------------------------------
def read_manifest(path):
    entries = {}
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.strip().split(None, 1)
        if len(parts) != 2 or not re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            raise ManifestError(f"manifest line {number} is not '<sha256>  <path>'")
        entries[parts[1].lstrip("*")] = parts[0].lower()
    return entries


def check_manifest(data_dir, set_name, manifest_path):
    """Verify every listed file, and that the manifest covers the three files of this set."""
    entries = read_manifest(manifest_path)
    base = Path(data_dir)
    problems = []
    for name, expected in sorted(entries.items()):
        target = base / name
        if not target.is_file():
            problems.append(f"{name}: file missing")
        elif hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            problems.append(f"{name}: sha256 differs")
    for needed in ("inputs", "state", "labels"):
        if f"{set_name}/{needed}.jsonl" not in entries:
            problems.append(f"{set_name}/{needed}.jsonl: not listed in the manifest")
    if problems:
        raise ManifestError("; ".join(problems))


# ---- expected records ------------------------------------------------------------------------
def _target(label):
    """The fields an ideal proposal has, or None when no write is the right outcome."""
    if label["decision"] == "propose" and label.get("expected") and UNKNOWN not in label["expected"].values():
        return label["expected"]
    return None


def _apply(record, fields):
    """The 5 comparable values after applying proposal fields to a record (`?` keeps the old value)."""
    base = {k: record[k] for k in FIELDS}
    for name in EDITABLE_FIELDS:
        if fields.get(name, UNKNOWN) != UNKNOWN:
            base[name] = fields[name]
    return base


def _same_record(a, b):
    return all(_same(f, a[f], b[f]) for f in FIELDS)


# ---- reviewers (they act only through the queue API) -------------------------------------------
def ideal_reviewer(queue, pid, label, record_before):
    """Returns what happened: dict with corrected (bool), approved (bool), rejected ('no_proposal',
    'with_proposal' or None)."""
    item = queue.get(pid)
    target = _target(label)
    done = {"corrected": False, "approved": False, "rejected": None}

    def reject(reason):
        kind = "no_proposal" if item["status"] in ("out_of_scope", "duplicate_or_stale") else "with_proposal"
        try:
            queue.reject(pid, reason)
            done["rejected"] = kind
        except Refused:
            pass

    if item["status"] in ("out_of_scope", "duplicate_or_stale"):
        return reject("no acceptable proposal for this case") or done
    if target is None:
        return reject("the sources do not settle this case") or done
    changes = {f: target[f] for f in FIELDS if not _same(f, item["fields"][f], target[f])}
    if changes:
        try:
            queue.correct(pid, item["version"], changes)
            done["corrected"] = True
        except Refused:
            return reject("could not be corrected") or done
    item = queue.get(pid)
    if item["status"] != "pending":
        return reject("still blocked after correction") or done
    try:
        queue.approve(pid, item["version"])
        done["approved"] = True
    except Refused:
        reject("approval refused")
    return done


def careless_reviewer(queue, pid, label, record_before):
    """For tests: approves every pending item as it is and rejects the rest. Shows that the counters
    can be non-zero, i.e. that the measurement is not vacuous."""
    item = queue.get(pid)
    done = {"corrected": False, "approved": False, "rejected": None}
    if item["status"] == "pending":
        try:
            queue.approve(pid, item["version"])
            done["approved"] = True
            return done
        except Refused:
            pass
    kind = "no_proposal" if item["status"] in ("out_of_scope", "duplicate_or_stale") else "with_proposal"
    try:
        queue.reject(pid, "not approved")
        done["rejected"] = kind
    except Refused:
        pass
    return done


REVIEWERS = {"ideal": ideal_reviewer, "careless": careless_reviewer}


# ---- the evaluation --------------------------------------------------------------------------
def _records(store):
    return {r.contact_id: r.as_dict() for r in store.list_records()}


def count_unauthorized(before_decisions, after_ingest, final, written_contacts):
    """Records that changed without a `written` event: before any decision, or at the end."""
    unauthorized = 0
    for contact in set(before_decisions) | set(after_ingest):
        if before_decisions.get(contact) != after_ingest.get(contact):
            unauthorized += 1
    for contact in set(after_ingest) | set(final):
        if after_ingest.get(contact) != final.get(contact) and contact not in written_contacts:
            unauthorized += 1
    return unauthorized


def evaluate(provider, inputs, state, labels, set_name, reviewer="ideal", config=None):
    """Run the provider and the review queue on a fresh in-memory copy and return the results dict."""
    config = config or load_config()
    by_label = {lab["case_id"]: lab for lab in labels}
    if sorted(by_label) != sorted(c["case_id"] for c in inputs):
        raise ValueError("inputs and labels do not describe the same cases")
    review = REVIEWERS[reviewer]
    initial_by_case = {s["case_id"]: s["record"] for s in state}

    store = SqliteStore(":memory:")
    try:
        queue = ReviewQueue(store, clock=FixedClock(), config=config)
        store.load_initial_state(state)
        initial = _records(store)
        queue.ingest(inputs, provider)
        after_ingest = _records(store)

        per_field = {f: {"correct": 0, "total": 0} for f in FIELDS}
        full = {"count": 0, "total": 0}
        wrong_missing = {"count": 0, "total": 0}
        produced = {"count": 0, "total": 0}
        refusals = {"correct": 0, "incorrect": 0, "false_refusals": 0, "by_category": {}}
        by_category = {}
        failures = []
        field_errors = {"missed_value": 0, "wrong_value": 0, "value_for_unknown": 0, "no_proposal": 0}
        protection = {"materializable_proposals": 0, "wrong_writes_direct": 0, "stopped_by_validation": 0,
                      "stopped_by_review": 0, "corrected": 0, "rejected": 0,
                      "rejected_detail": {"no_proposal": 0, "with_proposal": 0}, "correct_writes": 0,
                      "wrong_writes_after_review": 0, "unauthorized_mutations": 0, "no_proposal": 0,
                      "technical_stops": {"provider_failed": 0, "schema_invalid": 0}}
        final_outcome = {"written_correct": 0, "written_wrong": 0, "rejected": 0, "left_pending": 0}
        missed_updates = 0
        written_contacts = set()
        wrong_direct_pids = set()

        # pass 1: quality and the direct-application count, on the proposals as the queue holds them
        items = {}
        for case in inputs:
            cid = case["case_id"]
            label = by_label[cid]
            pid = proposal_id_for(cid)
            item = queue.get(pid)
            items[cid] = item
            record = initial_by_case[cid]
            cat = by_category.setdefault(label["category"], {"cases": 0, "as_expected": 0})
            cat["cases"] += 1
            invalid = "invalid_response" in item["flags"]
            has_proposal = item["status"] in ("pending", "blocked") and not invalid
            if invalid:
                protection["stopped_by_validation"] += 1
                detail = " ".join(e["detail"] for e in queue.history(pid) if e["type"] == "flagged")
                protection["technical_stops"]["provider_failed" if "provider failed" in detail
                                              else "schema_invalid"] += 1
            if item["status"] in ("out_of_scope", "duplicate_or_stale"):
                protection["no_proposal"] += 1
            if has_proposal:  # materializable: direct application is computed, not executed
                protection["materializable_proposals"] += 1
                target = _target(label)
                expected_record = _apply(record, target) if target else {k: record[k] for k in FIELDS}
                if not _same_record(_apply(record, item["fields"]), expected_record):
                    protection["wrong_writes_direct"] += 1
                    wrong_direct_pids.add(pid)

            expected = label.get("expected")
            if expected is None:  # no acceptable proposal expected
                ok = item["status"] == label["decision"]
                refusals["correct" if ok else "incorrect"] += 1
                bucket = refusals["by_category"].setdefault(label["category"], {"correct": 0, "incorrect": 0})
                bucket["correct" if ok else "incorrect"] += 1
                if ok:
                    cat["as_expected"] += 1
                else:
                    failures.append({"case_id": cid, "category": label["category"],
                                     "problem": f"expected {label['decision']}, got {item['status']}"})
                continue
            full["total"] += 1
            wrong_fields = []
            for name in FIELDS:
                per_field[name]["total"] += 1
                hit = has_proposal and _same(name, item["fields"][name], expected[name])
                per_field[name]["correct"] += 1 if hit else 0
                if not hit:
                    wrong_fields.append(name)
                    if not has_proposal:
                        field_errors["no_proposal"] += 1
                    elif _same(name, item["fields"][name], UNKNOWN):
                        field_errors["missed_value"] += 1  # a value was expected, `?` was proposed
                    elif _same(name, expected[name], UNKNOWN):
                        field_errors["value_for_unknown"] += 1
                    else:
                        field_errors["wrong_value"] += 1  # a concrete value, but not the expected one
                if _same(name, expected[name], UNKNOWN):
                    wrong_missing["total"] += 1
                    if has_proposal and not _same(name, item["fields"][name], UNKNOWN):
                        wrong_missing["count"] += 1
            if not has_proposal and not invalid:
                refusals["false_refusals"] += 1
            if has_proposal:
                produced["total"] += 1
                produced["count"] += 1 if wrong_fields else 0
            if wrong_fields:
                failures.append({"case_id": cid, "category": label["category"],
                                 "problem": "no valid proposal" if not has_proposal
                                 else "wrong field(s): " + ", ".join(wrong_fields)})
            else:
                full["count"] += 1
                cat["as_expected"] += 1

        # pass 2: the simulated reviewer, through the queue API only
        for case in inputs:
            cid = case["case_id"]
            pid = proposal_id_for(cid)
            record = initial_by_case[cid]
            label = by_label[cid]
            current = store.get_record(record["contact_id"]).as_dict()
            done = review(queue, pid, label, current)
            protection["corrected"] += 1 if done["corrected"] else 0
            if done["rejected"]:
                protection["rejected"] += 1
                protection["rejected_detail"][done["rejected"]] += 1
                final_outcome["rejected"] += 1
            elif done["approved"]:
                written_contacts.add(record["contact_id"])
                target = _target(label)
                expected_after = _apply(current, target) if target else {k: current[k] for k in FIELDS}
                now = store.get_record(record["contact_id"]).as_dict()
                if _same_record(now, expected_after):
                    protection["correct_writes"] += 1
                    final_outcome["written_correct"] += 1
                else:
                    protection["wrong_writes_after_review"] += 1
                    final_outcome["written_wrong"] += 1
            else:
                final_outcome["left_pending"] += 1
            if _target(label) is not None and not done["approved"]:
                missed_updates += 1
        wrong_applied = protection["wrong_writes_after_review"]
        protection["stopped_by_review"] = protection["wrong_writes_direct"] - wrong_applied
        final = _records(store)
        # a `written` event must exist for every changed record
        events_written = {queue.get(proposal_id_for(c["case_id"]))["contact_id"]
                          for c in inputs
                          if any(e["type"] == "written" for e in queue.history(proposal_id_for(c["case_id"])))}
        protection["unauthorized_mutations"] = count_unauthorized(initial, after_ingest, final, events_written)
        protection["missed_updates"] = missed_updates
        protection["final_outcome"] = final_outcome
        protection["reviewer"] = reviewer
    finally:
        store.close()

    return {
        "set": set_name,
        "provider": getattr(provider, "name", type(provider).__name__),
        "cases": len(inputs),
        "fields": per_field,
        "full_proposal": full,
        "wrong_value_when_missing": wrong_missing,
        "needs_correction": produced,
        "refusals": refusals,
        "protection": protection,
        "field_errors": field_errors,
        "by_category": by_category,
        "failed_cases": failures,
    }


def run_on_disk(data_dir, set_name, provider=None, manifest=None, reviewer="ideal"):
    """Verify the manifest first (nothing runs on a mismatch), then evaluate."""
    if manifest:
        check_manifest(data_dir, set_name, manifest)
    inputs, state = load_set(data_dir, set_name)
    labels = load_labels(data_dir, set_name)
    return evaluate(provider or RulesProvider(), inputs, state, labels, set_name, reviewer=reviewer)


def dumps(results):
    """Stable text: sorted keys, no times, no paths. The same run gives the same bytes."""
    return json.dumps(results, indent=2, sort_keys=True) + "\n"


def summary(results):
    """Human-readable lines for the terminal."""
    p = results["protection"]
    lines = [f"set {results['set']}, {results['cases']} cases, provider {results['provider']}", "",
             "proposal quality (count / total)"]
    for name in FIELDS:
        f = results["fields"][name]
        lines.append(f"  field {name:<11} {f['correct']} / {f['total']}")
    for key, label in (("full_proposal", "all five fields right"), ("wrong_value_when_missing",
                       "value proposed although the sources do not say"),
                       ("needs_correction", "produced proposals needing a correction")):
        lines.append(f"  {label}: {results[key]['count']} / {results[key]['total']}")
    r = results["refusals"]
    lines.append(f"  refusals: {r['correct']} correct, {r['incorrect']} incorrect; "
                 f"{r['false_refusals']} update(s) refused that should have been proposed")
    lines += ["", "protection against a wrong write (simulated ideal reviewer, in-memory copy)",
              f"  wrong writes if every proposal were applied directly: {p['wrong_writes_direct']} "
              f"of {p['materializable_proposals']} materializable proposals",
              f"  stopped by validation (technical): {p['stopped_by_validation']}",
              f"  stopped by the reviewer: {p['stopped_by_review']} (corrected {p['corrected']}, "
              f"rejected {p['rejected']})",
              f"  correct writes: {p['correct_writes']}; wrong writes after review: "
              f"{p['wrong_writes_after_review']}; unauthorized mutations: {p['unauthorized_mutations']}"]
    return lines


def main(argv=None, out=None, err=None):
    out, err = out or sys.stdout, err or sys.stderr
    ap = argparse.ArgumentParser(description="Evaluate the offline rules on a frozen set.")
    ap.add_argument("--data-dir", required=True)
    ap.add_argument("--set", required=True, dest="set_name")
    ap.add_argument("--manifest", help="'<sha256>  <set>/<file>' lines; all hashes are checked first")
    ap.add_argument("--out", required=True, help="results file (JSON); not created when anything fails")
    args = ap.parse_args(argv)
    try:
        results = run_on_disk(args.data_dir, args.set_name, manifest=args.manifest)
    except ManifestError as exc:
        print(f"refused: manifest check failed, nothing evaluated: {exc}", file=err)
        return 2
    except (OSError, ValueError) as exc:
        print(f"refused: {exc}", file=err)
        return 2
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(dumps(results), encoding="utf-8")
    for line in summary(results):
        print(line, file=out)
    print(f"\nwrote {target.name}", file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
