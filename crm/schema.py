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
