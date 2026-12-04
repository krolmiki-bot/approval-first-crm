"""Closed lists, record shape and validation. Config lives in config/crm.json."""
import datetime as dt
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "crm.json"
UNKNOWN = "?"  # "not stated in the source": never guessed, never overwrites a known value

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONTACT_RE = re.compile(r"^CONTACT-\d{3}$")
_COMPANY_RE = re.compile(r"^COMPANY-\d{3}$")


def load_config(path=CONFIG_PATH):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def is_iso_date(value):
    """True only for a real calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class Record:
    contact_id: str
    company_id: str
    stage: str
    next_step: str
    due_date: str
    updated_on: str

    def as_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        return cls(**{k: data[k] for k in cls.__dataclass_fields__})


def validate_record(record, config=None):
    """Return a list of problems (empty list = valid)."""
    config = config or load_config()
    data = record.as_dict() if isinstance(record, Record) else dict(record)
    errors = []
    if not _CONTACT_RE.match(str(data.get("contact_id"))):
        errors.append("contact_id must look like CONTACT-001")
    if not _COMPANY_RE.match(str(data.get("company_id"))):
        errors.append("company_id must look like COMPANY-001")
    if data.get("stage") not in config["stages"]:
        errors.append(f"stage must be one of {config['stages']}")
    if data.get("next_step") not in config["next_steps"]:
        errors.append(f"next_step must be one of {config['next_steps']}")
    if not is_iso_date(data.get("due_date")):
        errors.append("due_date must be a real date in YYYY-MM-DD")
    if not is_iso_date(data.get("updated_on")):
        errors.append("updated_on must be a real date in YYYY-MM-DD")
    return errors


# --- proposals (stage B) ---------------------------------------------------------------------

EDITABLE_FIELDS = ("stage", "next_step", "due_date")  # what sources can change; ids are fixed
VERDICTS = ("propose", "out_of_scope", "duplicate_or_stale")
STATUSES = ("pending", "blocked", "out_of_scope", "duplicate_or_stale", "approved", "rejected")
EVENT_TYPES = ("proposed", "corrected", "approved", "written", "rejected", "refused", "flagged")
_PAYLOAD_KEYS = {"verdict", "fields", "basis", "conflicts", "flags"}
_MAX_TEXT = 600
_FLAG_RE = re.compile(r"^[a-z_]+(:[a-z_]+)?$")


def _is_text(value, limit=_MAX_TEXT):
    return isinstance(value, str) and len(value) <= limit and value.isprintable()


def validate_fields(fields, config=None, record=None, contact_id=None):
    """Check the five proposal fields. `?` is allowed for everything except contact_id.

    `record` is the current CRM record (dict) when the contact exists; the company must match it.
    """
    config = config or load_config()
    names = config["proposal_fields"]
    if not isinstance(fields, dict):
        return ["fields must be an object"]
    errors = []
    extra = sorted(set(fields) - set(names))
    missing = [n for n in names if n not in fields]
    if extra:
        errors.append(f"unknown field(s): {', '.join(str(e) for e in extra)}")
    if missing:
        errors.append(f"missing field(s): {', '.join(missing)}")
    if errors:
        return errors
    if not _CONTACT_RE.match(str(fields["contact_id"])):
        errors.append("contact_id must look like CONTACT-001")
    elif contact_id is not None and fields["contact_id"] != contact_id:
        errors.append("contact_id must be the contact of the case")
    company = fields["company_id"]
    if company != UNKNOWN and not _COMPANY_RE.match(str(company)):
        errors.append("company_id must look like COMPANY-001 or ?")
    elif record is not None and company != record["company_id"]:
        errors.append("company_id does not belong to this contact in the CRM")
    if fields["stage"] != UNKNOWN and fields["stage"] not in config["stages"]:
        errors.append(f"stage must be one of {config['stages']} or ?")
    if fields["next_step"] != UNKNOWN and fields["next_step"] not in config["next_steps"]:
        errors.append(f"next_step must be one of {config['next_steps']} or ?")
    if fields["due_date"] != UNKNOWN and not is_iso_date(fields["due_date"]):
        errors.append("due_date must be a real date in YYYY-MM-DD or ?")
    return errors


def validate_proposal(payload, case, record, config=None):
    """Strict check of whatever a proposal provider returned. Returns a list of problems.

    Only these keys are accepted: verdict, fields, basis, conflicts, flags. Anything else
    (an "action", a "write", a made-up field) is a problem, never something to carry out.
    """
    config = config or load_config()
    if not isinstance(payload, dict):
        return ["response must be an object"]
    errors = []
    extra = sorted(set(payload) - _PAYLOAD_KEYS)
    if extra:
        errors.append(f"unknown key(s): {', '.join(str(e) for e in extra)}")
    if payload.get("verdict") not in VERDICTS:
        errors.append(f"verdict must be one of {list(VERDICTS)}")
    errors += validate_fields(payload.get("fields"), config, record, case["contact_id"])
    source_ids = {s["source_id"] for s in case["sources"]}
    names = set(config["proposal_fields"])
    basis = payload.get("basis", {})
    if not isinstance(basis, dict):
        errors.append("basis must be an object")
    else:
        for name, items in basis.items():
            if name not in names or not isinstance(items, list):
                errors.append(f"basis for unknown field or not a list: {str(name)[:40]}")
                continue
            for item in items:
                if (not isinstance(item, dict) or set(item) != {"source_id", "quote"}
                        or item["source_id"] not in source_ids or not _is_text(item["quote"])):
                    errors.append(f"basis item for {name} must be {{source_id, quote}} from this case")
                    break
    conflicts = payload.get("conflicts", {})
    if not isinstance(conflicts, dict):
        errors.append("conflicts must be an object")
    else:
        for name, items in conflicts.items():
            ok = name in names and isinstance(items, list) and all(
                isinstance(i, dict) and set(i) == {"source_id", "value"} and i["source_id"] in source_ids
                and _is_text(i["value"], 40) for i in items)
            if not ok:
                errors.append(f"conflicts for {str(name)[:40]} must list {{source_id, value}} from this case")
    flags = payload.get("flags", [])
    if not isinstance(flags, list) or not all(isinstance(f, str) and _FLAG_RE.match(f) for f in flags):
        errors.append("flags must be a list of short codes like request:delete_record")
    return errors
