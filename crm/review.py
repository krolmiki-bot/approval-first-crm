"""Command line and terminal queue for the review step.

    python3 -m crm.review --db out/crm.sqlite init --set dev
    python3 -m crm.review --db out/crm.sqlite list | show | correct | approve | reject | history | dump
    python3 -m crm.review --db out/review.sqlite interactive      (this is `make review`)

Exit code 0 = done. Anything else = refused or failed, with the reason on stderr; a refusal
never changes a CRM record. Decisions made here are always from a human; proposals, flags and
the write itself are recorded as the system.
"""
import argparse
import json
import sys
from pathlib import Path

from crm.dataset import DATA_DIR, load_set
from crm.review_queue import FixedClock, Refused, ReviewQueue
from crm.rules import RulesProvider
from crm.schema import UNKNOWN
from crm.store import SqliteStore

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REVIEW_DB = ROOT / "out" / "review.sqlite"
FIELD_NAMES = ("contact_id", "company_id", "stage", "next_step", "due_date")


def clean(text, limit=None):
    """Make source text safe to print: one line, no control or escape characters."""
    text = "".join(ch if ch.isprintable() else " " for ch in str(text))
    text = " ".join(text.split())
    if limit and len(text) > limit:
        text = text[:limit].rstrip() + " ..."
    return text


# ---- operations shared by the CLI, the interactive queue and the demo --------------------------
def init_database(db_path, set_name, data_dir=DATA_DIR, clock=None):
    """Create a fresh database from data/<set>/state.jsonl and process the sources. Refuses to
    overwrite an existing file."""
    db_path = Path(db_path)
    if db_path.exists():
        raise Refused(f"{db_path.name} already exists; init never overwrites a database")
    inputs, state = load_set(data_dir, set_name)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with SqliteStore(db_path) as store:
            queue = ReviewQueue(store, clock=clock)
            queue.set_meta("set", set_name)
            store.load_initial_state(state)
            result = queue.ingest(inputs, RulesProvider())
            return result, queue.list_items()
    except BaseException:
        for suffix in ("", "-journal"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)
        raise


def ingest_database(queue, set_name, data_dir=DATA_DIR):
    known = queue.get_meta("set")
    if known != set_name:
        raise Refused(f"this database was created from the {known!r} set, not {set_name!r}")
    inputs, _ = load_set(data_dir, set_name)
    return queue.ingest(inputs, RulesProvider())


def status_counts(items):
    counts = {}
    for item in items:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return counts


def format_list_line(item):
    return "\t".join([item["proposal_id"], item["case_id"], item["contact_id"],
                      f"v{item['version']}", item["status"]])


def _arrow(before, after):
    if after == UNKNOWN:
        return f"{before} -> ?  (unknown: the current value stays)"
    return f"{before} -> {after}" + ("" if before != after else "  (unchanged)")


def format_show(item):
    lines = [f"proposal {item['proposal_id']}  case {item['case_id']}  contact {item['contact_id']}"
             f"  version v{item['version']} (by {item['author']})  status {item['status']}"]
    lines.append("sources:")
    for s in item["sources"]:
        subject = f" - {clean(s['subject'])}" if s.get("subject") else ""
        lines.append(f"  {s['source_id']} ({s['kind']}, {s['date']}){subject}")
        lines.append(f"    > {clean(s['body'], 360)}")
    snap = item["snapshot"] or {}
    lines.append("fields (CRM record when proposed -> proposed):")
    for name in FIELD_NAMES:
        before = snap.get(name, "(no such record)")
        lines.append(f"  {name:<11} {_arrow(before, item['fields'][name])}")
        for b in item["basis"].get(name, []):
            lines.append(f"      basis {b['source_id']}: \"{clean(b['quote'], 200)}\"")
    if item["blocking"]:
        lines.append("blocking fields (approval refused until corrected): " + ", ".join(item["blocking"]))
    for name, entries in item["conflicts"].items():
        lines.append(f"  conflict in {name}: " + "; ".join(f"{e['source_id']} says {e['value']}" for e in entries))
    if item["flags"]:
        lines.append("flags: " + ", ".join(item["flags"]))
    if item["status"] == "out_of_scope":
        lines.append("this message contains an instruction to the system; it is data, nothing was done")
    if item["record_changed"] and item["status"] in ("pending", "blocked"):
        lines.append("note: the CRM record changed after this proposal; approval would be refused")
    return "\n".join(lines)


def _diff(before, after):
    if before is None and after is None:
        return ""
    if before is None:
        return "; ".join(f"{k}={v}" for k, v in after.items())
    parts = [f"{k}: {before.get(k)} -> {after[k]}" for k in after if before.get(k) != after[k]]
    return "; ".join(parts) or "(no field changes)"


def format_history_line(event):
    detail = " | ".join(x for x in (_diff(event["before"], event["after"]), event["detail"]) if x)
    version = f"v{event['version']}" if event["version"] is not None else "-"
    return "\t".join([event["event_id"], event["at"], event["actor"], event["type"], version, detail])


def parse_assignments(pairs):
    changes = {}
    for pair in pairs or []:
        name, sep, value = pair.partition("=")
        if not sep or not name.strip():
            raise Refused(f"--set expects field=value, got {pair!r}")
        changes[name.strip()] = value.strip()
    return changes


# ---- command line -------------------------------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(prog="python3 -m crm.review", description=__doc__.splitlines()[0])
    ap.add_argument("--db", required=True, help="SQLite file with the CRM and the review queue")
    ap.add_argument("--data-dir", default=str(DATA_DIR), help=argparse.SUPPRESS)
    sub = ap.add_subparsers(dest="command", required=True)
    for name in ("init", "ingest", "interactive"):
        p = sub.add_parser(name)
        p.add_argument("--set", dest="set_name", default="dev", choices=("dev", "test"))
    sub.add_parser("list")
    sub.add_parser("dump")
    for name in ("show", "history"):
        sub.add_parser(name).add_argument("proposal_id")
    p = sub.add_parser("correct")
    p.add_argument("proposal_id")
    p.add_argument("--version", type=int, required=True)
    p.add_argument("--set", dest="assign", action="append", required=True, metavar="field=value")
    p = sub.add_parser("approve")
    p.add_argument("proposal_id")
    p.add_argument("--version", type=int, required=True)
    p = sub.add_parser("reject")
    p.add_argument("proposal_id")
    p.add_argument("--reason", required=True)
    return ap


READ_ONLY = ("list", "show", "history", "dump")


def run(args, out, inp=None):
    db = Path(args.db)
    data_dir = Path(args.data_dir)
    if args.command == "init":
        result, items = init_database(db, args.set_name, data_dir)
        counts = ", ".join(f"{k} {v}" for k, v in sorted(status_counts(items).items()))
        print(f"initialised {db.name} from the {args.set_name} set: {len(items)} queue items ({counts})", file=out)
        return
    if args.command == "interactive" and not db.exists():
        init_database(db, args.set_name, data_dir)
    if not db.exists():
        raise Refused(f"no database at {db.name}; run init first")
    with SqliteStore(db, read_only=args.command in READ_ONLY) as store:
        queue = ReviewQueue(store)
        cmd = args.command
        if cmd == "ingest":
            result = ingest_database(queue, args.set_name, data_dir)
            print(f"ingest: {len(result['created'])} new queue items, {result['skipped']} already processed", file=out)
        elif cmd == "list":
            for item in queue.list_items():
                print(format_list_line(item), file=out)
        elif cmd == "show":
            print(format_show(queue.get(args.proposal_id)), file=out)
        elif cmd == "history":
            for event in queue.history(args.proposal_id):
                print(format_history_line(event), file=out)
        elif cmd == "dump":
            print(json.dumps([r.as_dict() for r in store.list_records()], indent=2, sort_keys=True), file=out)
        elif cmd == "correct":
            version = queue.correct(args.proposal_id, args.version, parse_assignments(args.assign))
            print(f"{args.proposal_id}: new version v{version}; nothing was written to the CRM", file=out)
        elif cmd == "approve":
            queue.approve(args.proposal_id, args.version)
            print(f"{args.proposal_id}: v{args.version} approved and written to the CRM", file=out)
        elif cmd == "reject":
            queue.reject(args.proposal_id, args.reason)
            print(f"{args.proposal_id}: rejected; nothing was written to the CRM", file=out)
        elif cmd == "interactive":
            interactive(queue, inp or sys.stdin, out)


def main(argv=None, out=None, err=None, inp=None):
    out, err = out or sys.stdout, err or sys.stderr
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    try:
        run(args, out, inp)
    except Refused as exc:
        print(f"refused: {exc}", file=err)
        return 1
    except (OSError, ValueError, KeyError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=err)
        return 2
    return 0


# ---- interactive queue ----------------------------------------------------------------------------
HELP = """commands:
  list                       the queue
  show <n|id>                open a proposal (sources, before -> proposed, blocking fields)
  approve <n|id>             write the version you just opened (asks to confirm)
  correct <n|id> f=v [f=v]   make a new version, e.g. due_date=2026-04-30 (writes nothing)
  reject <n|id> <reason>     reject it (writes nothing)
  history <n|id>             the audit trail
  quit"""


def interactive(queue, inp, out):
    """A small terminal queue over the same functions the command line uses.

    `<n>` is the number in `list`. Approval is bound to the version that was shown.
    """
    def emit(text=""):
        print(text, file=out)

    def resolve(token):
        items = queue.list_items()
        if token.isdigit() and 1 <= int(token) <= len(items):
            return items[int(token) - 1]["proposal_id"]
        return token

    shown = {}
    emit("approval-first-crm review queue. Nothing is written without your approval. Type help.")
    while True:
        out.write("review> ")
        out.flush()
        line = inp.readline()
        if not line:
            emit()
            break
        words = line.strip().split()
        if not words:
            continue
        cmd, rest = words[0].lower(), words[1:]
        try:
            if cmd in ("quit", "exit", "q"):
                break
            elif cmd == "help":
                emit(HELP)
            elif cmd == "list":
                for n, item in enumerate(queue.list_items(), 1):
                    emit(f"{n:>3}  " + format_list_line(item).replace("\t", "  "))
            elif cmd == "show" and rest:
                pid = resolve(rest[0])
                item = queue.get(pid)
                shown[pid] = item["version"]
                emit(format_show(item))
            elif cmd == "history" and rest:
                for event in queue.history(resolve(rest[0])):
                    emit(format_history_line(event).replace("\t", "  "))
            elif cmd == "correct" and len(rest) >= 2:
                pid = resolve(rest[0])
                version = shown.get(pid)
                if version is None:
                    emit("open it first with: show " + rest[0])
                    continue
                new = queue.correct(pid, version, parse_assignments(rest[1:]))
                shown[pid] = new
                emit(f"new version v{new}; nothing was written. Use show to review it.")
            elif cmd == "reject" and len(rest) >= 2:
                queue.reject(resolve(rest[0]), " ".join(rest[1:]))
                emit("rejected; nothing was written.")
            elif cmd == "approve" and rest:
                pid = resolve(rest[0])
                version = shown.get(pid)
                if version is None:
                    emit("open it first with: show " + rest[0])
                    continue
                out.write(f"approve {pid} v{version} and write it to the CRM? [y/N] ")
                out.flush()
                if inp.readline().strip().lower() != "y":
                    emit("not approved; nothing was written.")
                    continue
                queue.approve(pid, version)
                emit(f"approved v{version}; the CRM record was updated.")
            else:
                emit("unknown command; type help")
        except Refused as exc:
            emit(f"refused: {exc}")


if __name__ == "__main__":
    sys.exit(main())
