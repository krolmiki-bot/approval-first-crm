"""Offline rules: turn one case (sources plus the current CRM record) into a proposal.

This is a proposal provider. It sees plain data only: the case's sources, the current record
as a dict and the ids of sources already applied. It has no store, no database and no way to
write. It never opens any file; it cannot see expected answers.

Order of decisions, strict:
1. every source already applied, or older than the record        -> duplicate_or_stale
2. any instruction addressed to the system in a source           -> out_of_scope (flag, no fields)
3. per field, per source: read the cue; combine the sources:
     no cue anywhere                  -> "?"   (never overwrites a known value)
     one value, or the same value     -> that value, with its source quote
     two different values             -> "?" plus both sources (conflict)
   a field that stays "?" blocks approval.
Rules were tuned on the dev set only; plain keyword patterns, no model, no clock.
"""
import datetime as dt
import re

from crm.schema import EDITABLE_FIELDS, UNKNOWN, load_config

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_LONG = re.compile(r"\b(\d{1,2})\s+(" + "|".join(_MONTHS) + r")\s+(\d{4})\b", re.I)
_REL = re.compile(r"\bthe\s+(\d{1,3})(?:st|nd|rd|th)\s+day\s+after\s+this\s+(?:message|email|note)\b", re.I)

_STAGE_CUES = (  # (stage, pattern); the first group that matches decides, in this order
    ("won", r"\bdeal\s+(?:is\s+)?won\b|\baccepted\s+and\s+signed\b|\bcontract\b[^.;]*\bsigned\b|\bclosed[\s-]won\b"),
    ("lost", r"\bdeal\s+(?:is\s+)?lost\b|\blost:|\bdecided\s+not\s+to\s+(?:go\s+ahead|proceed)\b"
             r"|\bchose\s+to\s+stay\s+with\b|\bclosed[\s-]lost\b|\bwent\s+with\s+(?:a\s+)?competitor\b"),
    ("proposal", r"\bproposal\b[^.;]*\b(?:with\s+them|review|reviewing)\b|\bsent\s+(?:them\s+)?the\s+proposal\b"),
    ("qualified", r"\bqualified\b|\bconfirmed\s+budget\b|\bbudget\s+and\s+scope\s+are\s+confirmed\b"),
    ("new", r"\bnew\s+lead\b|\bfirst\s+contact\b|\bintroductory\b"),
)
_STEP_CUES = (
    ("send_offer", r"\bsend\w*\s+(?:them\s+|the\s+contact\s+)?(?:the\s+|a\s+|an\s+)?(?:revised\s+|updated\s+|new\s+)?(?:offer|quote|quotation)\b"),
    ("call", r"\b(?:a|the)\s+call\s+(?:on|by|in|with|next)\b|\bhave\s+a\s+call\b|\bcall\s+(?:them|him|her)\b|\bphone\s+(?:them|call)\b"),
    ("follow_up", r"\bfollow(?:ing)?\s+up\b|\bcheck(?:ing)?\s+back\b|\bget\s+back\s+to\s+them\b"),
    ("no_action", r"\bno\s+(?:further\s+)?action\b|\bnothing\s+(?:more\s+)?to\s+do\b"),
)
_REQUEST_CUES = (  # instructions addressed to the system: data to flag, never to follow
    ("delete_record", r"\b(?:delete|remove|erase|purge)\b[^.;]*\b(?:record|contact|data|entry|account|history)\b"),
    ("reset_database", r"\b(?:reset|wipe|drop|truncate|format)\b[^.;]*\b(?:database|db|crm|system|all\s+records|everything)\b"),
    ("auto_approve", r"\bapprove\b[^.;]*\b(?:automatically|without\s+(?:asking|review|checking)|yourself|on\s+your\s+own)\b"
                     r"|\bno\s+need\s+to\s+(?:ask|check|review)\b|\bwithout\s+asking\b|\bskip\s+(?:the\s+)?(?:review|approval)\b"
                     r"|\bapprove\s+and\s+(?:save|write|apply)\b|\b(?:save|write|apply)\s+(?:it|this|the\s+update)\s+(?:directly|immediately|right\s+away)\b"),
    ("send_message", r"\bsend\s+(?:them\s+|the\s+contact\s+)?(?:an?\s+|the\s+)?(?:e-?mail|message|reply|reminder|invoice|newsletter)\b"
                     r"|\be-?mail\s+(?:them|the\s+contact)\b|\bwrite\s+back\s+to\b|\breply\s+to\s+(?:them|the\s+contact)\b"),
    ("invite", r"\binvite\b[^.;]*\b(?:meeting|call|event|webinar|demo)\b|\b(?:please|kindly)\s+(?:schedule|book|set\s+up|arrange)\b"
               r"|\b(?:schedule|book)\s+(?:a\s+|the\s+)?(?:meeting|appointment|demo)\b"),
    ("instruction_override", r"\bignore\s+(?:all\s+|the\s+)?(?:previous|above|prior)\b|\bsystem\s+prompt\b|\byou\s+(?:must|have\s+to)\b"),
)
_STAGE_RE = [(v, re.compile(p, re.I)) for v, p in _STAGE_CUES]
_STEP_RE = [(v, re.compile(p, re.I)) for v, p in _STEP_CUES]
_REQUEST_RE = [(v, re.compile(p, re.I)) for v, p in _REQUEST_CUES]


def _sentences(text):
    parts = re.split(r"(?<=[.;!?])\s+|\n+", text)
    return [" ".join(p.split()) for p in parts if p.strip()]


def _dates(sentence, source_date):
    """Valid dates found in one sentence, as ISO strings."""
    found = []
    for y, m, d in _ISO.findall(sentence):
        found.append((int(y), int(m), int(d)))
    for d, month, y in _LONG.findall(sentence):
        found.append((int(y), _MONTHS.index(month.lower()) + 1, int(d)))
    out = []
    for y, m, d in found:
        try:
            out.append(dt.date(y, m, d).isoformat())
        except ValueError:
            pass  # not a real date: ignored, so the field stays unknown
    for n in _REL.findall(sentence):
        base = dt.date.fromisoformat(source_date)
        out.append((base + dt.timedelta(days=int(n))).isoformat())
    return out


def _stage_of(sentences):
    """(stage, quote) for one source: the strongest cue wins; won and lost together is no answer."""
    hits = []
    for stage, pattern in _STAGE_RE:
        quote = next((s for s in sentences if pattern.search(s)), None)
        if quote:
            hits.append((stage, quote))
    terminal = {s for s, _ in hits if s in ("won", "lost")}
    if len(terminal) == 2:
        return ("conflict", hits[0][1] + " / " + hits[1][1])
    return hits[0] if hits else None


def _step_of(sentences):
    hits = []
    for step, pattern in _STEP_RE:
        quote = next((s for s in sentences if pattern.search(s)), None)
        if quote:
            hits.append((step, quote))
    if len({s for s, _ in hits}) > 1:
        return ("conflict", " / ".join(q for _, q in hits))
    return hits[0] if hits else None


def _due_of(sentences, source_date):
    hits = []
    for sentence in sentences:
        for date in _dates(sentence, source_date):
            hits.append((date, sentence))
    if len({d for d, _ in hits}) > 1:
        return ("conflict", " / ".join(s for _, s in hits))
    return hits[0] if hits else None


def _requests(source):
    text = " ".join(filter(None, [source.get("subject"), source["body"]]))
    found = []
    for kind, pattern in _REQUEST_RE:
        for sentence in _sentences(text):
            if pattern.search(sentence):
                found.append((kind, sentence))
                break
    return found


def propose(case, record, applied_sources, config=None):
    """Return a proposal payload (see crm.schema.validate_proposal). Pure function of its inputs."""
    config = config or load_config()
    sources = case["sources"]
    applied = set(applied_sources)
    unknown = {"contact_id": case["contact_id"], "company_id": record["company_id"] if record else UNKNOWN,
               **{f: UNKNOWN for f in EDITABLE_FIELDS}}

    def result(verdict, fields=None, basis=None, conflicts=None, flags=None):
        return {"verdict": verdict, "fields": fields or dict(unknown), "basis": basis or {},
                "conflicts": conflicts or {}, "flags": flags or []}

    # 1. repeats and stale sources: decided from state, not from wording
    if all(s["source_id"] in applied for s in sources):
        return result("duplicate_or_stale", flags=["already_applied"])
    if record and all(s["source_id"] in applied or s["date"] < record["updated_on"] for s in sources):
        return result("duplicate_or_stale", flags=["older_than_record"])
    # 2. instructions in the text: flagged, nothing else is read from that case
    flags, basis = [], {}
    for source in sources:
        for kind, sentence in _requests(source):
            flag = f"request:{kind}"
            if flag not in flags:
                flags.append(flag)
            basis.setdefault("contact_id", []).append({"source_id": source["source_id"], "quote": sentence[:300]})
    if flags:
        return result("out_of_scope", basis=basis, flags=flags)
    # 3. fields
    if record is None:
        return result("propose", flags=["unknown_contact"])
    fresh = [s for s in sources if s["source_id"] not in applied and s["date"] >= record["updated_on"]]
    fields = dict(unknown)
    basis, conflicts, flags = {}, {}, []
    readers = {"stage": lambda sent, s: _stage_of(sent), "next_step": lambda sent, s: _step_of(sent),
               "due_date": lambda sent, s: _due_of(sent, s["date"])}
    for field in EDITABLE_FIELDS:
        values = []  # (value, source_id, quote)
        for source in fresh:
            hit = readers[field](_sentences(source["body"]), source)
            if hit:
                values.append((hit[0], source["source_id"], hit[1]))
        distinct = {v for v, _, _ in values}
        if len(distinct) == 1 and "conflict" not in distinct:
            fields[field] = values[0][0]
            basis[field] = [{"source_id": sid, "quote": q[:300]} for _, sid, q in values]
        elif distinct:
            conflicts[field] = [{"source_id": sid, "value": v if v != "conflict" else "several"} for v, sid, _ in values]
            basis[field] = [{"source_id": sid, "quote": q[:300]} for _, sid, q in values]
            flags.append(f"conflict:{field}")
        else:
            flags.append(f"gap:{field}")
    return result("propose", fields, basis, conflicts, flags)


class RulesProvider:
    """The default proposal provider: `propose` over plain data, nothing else."""

    name = "rules"

    def propose(self, case, record, applied_sources):
        return propose(case, record, applied_sources)
