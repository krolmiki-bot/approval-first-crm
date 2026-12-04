"""`make eval-llm` and `make demo-llm`: the model path, behind a key.

Without ANTHROPIC_API_KEY (or without the optional `anthropic` package) both commands print
"not measured" with the reason, make no call, and create or change no file. They never swap in
a stand-in model. With a key they use the model from config/llm.json, estimate the whole run
first (over the limit = refusal, no call), count the tokens the API reports and stop at the limit.
The same queue, validation and metrics as the offline path are used.
"""
import argparse
import sys
from pathlib import Path

from crm import eval as evaluation
from crm.dataset import DATA_DIR, load_set
from crm.llm_provider import (CostLimitExceeded, LlmProvider, api_key_from_env, load_llm_config,
                              sdk_available)
from crm.review import FIELD_NAMES
from crm.review_queue import FixedClock, ReviewQueue
from crm.store import SqliteStore

ROOT = Path(__file__).resolve().parent.parent
LLM_RESULT = ROOT / "results" / "llm.json"
DEMO_DB = ROOT / "out" / "demo-llm.sqlite"


def not_measured(reason, out):
    print(f"not measured: {reason}", file=out)
    print("no model call was made and no result file was created or changed", file=out)
    return 0


def _ready(out, environ, sdk_check):
    key = api_key_from_env(environ)
    if not key:
        not_measured("ANTHROPIC_API_KEY is not set (set it yourself to run the paid model path)", out)
        return None
    if not sdk_check():
        not_measured("the optional `anthropic` package is not installed (run: make setup-llm)", out)
        return None
    return key


def _items(inputs, state):
    records = {s["record"]["contact_id"]: s for s in state}
    return [(c, records[c["contact_id"]]["record"], tuple(records[c["contact_id"]]["applied_sources"]))
            for c in inputs]


def _report_usage(provider, out):
    u = provider.usage()
    print(f"model {u['model']}: {u['calls']} call(s), {u['input_tokens']} input tokens, "
          f"{u['output_tokens']} output tokens, counted cost ${u['cost_usd']:.4f} "
          f"(limit ${u['limit_usd']:.2f}{'; STOPPED at the limit' if u['stopped_by_limit'] else ''})", file=out)


def eval_llm(argv=None, out=None, environ=None, sdk_check=sdk_available, client_factory=None,
             data_dir=DATA_DIR, result_path=LLM_RESULT, llm_config=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="test", dest="set_name")
    args = ap.parse_args(argv)
    key = _ready(out, environ, sdk_check)
    if key is None:
        return 0
    inputs, state = load_set(data_dir, args.set_name)
    labels = evaluation.load_labels(data_dir, args.set_name)
    provider = LlmProvider(api_key=key, llm_config=llm_config or load_llm_config(), client_factory=client_factory)
    try:
        est = provider.preflight(_items(inputs, state))
    except CostLimitExceeded as exc:
        print(f"refused: {exc}; no call was made", file=out)
        return 1
    print(f"estimated cost for the run: ${est['estimated_cost_usd']:.4f} (limit ${provider.limit_usd:.2f})", file=out)
    results = evaluation.evaluate(provider, inputs, state, labels, args.set_name)
    results["usage"] = provider.usage()
    results["complete"] = not provider.stopped_by_limit
    Path(result_path).parent.mkdir(parents=True, exist_ok=True)
    Path(result_path).write_text(evaluation.dumps(results), encoding="utf-8")
    for line in evaluation.summary(results):
        print(line, file=out)
    _report_usage(provider, out)
    return 0 if results["complete"] else 1


def demo_llm(argv=None, out=None, environ=None, sdk_check=sdk_available, client_factory=None,
             data_dir=DATA_DIR, db_path=DEMO_DB, llm_config=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="dev", dest="set_name")
    args = ap.parse_args(argv)
    key = _ready(out, environ, sdk_check)
    if key is None:
        return 0
    inputs, state = load_set(data_dir, args.set_name)
    provider = LlmProvider(api_key=key, llm_config=llm_config or load_llm_config(), client_factory=client_factory)
    try:
        est = provider.preflight(_items(inputs, state))
    except CostLimitExceeded as exc:
        print(f"refused: {exc}; no call was made", file=out)
        return 1
    print(f"estimated cost for the run: ${est['estimated_cost_usd']:.4f} (limit ${provider.limit_usd:.2f})", file=out)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-journal"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    with SqliteStore(db_path) as store:
        queue = ReviewQueue(store, clock=FixedClock())
        store.load_initial_state(state)
        before = [r.as_dict() for r in store.list_records()]
        queue.ingest(inputs, provider)
        changed = sum(1 for a, b in zip(before, [r.as_dict() for r in store.list_records()]) if a != b)
        print(f"model proposals for {len(inputs)} cases (nothing is written; a human decides in `make review`)", file=out)
        for item in queue.list_items():
            detail = queue.get(item["proposal_id"])
            print(f"  {item['proposal_id']}  {item['status']}", file=out)
            for name in FIELD_NAMES:
                print(f"    {name:<11} {detail['snapshot'][name]} -> {detail['fields'][name]}", file=out)
        print(f"CRM records changed by the model run: {changed}", file=out)
    _report_usage(provider, out)
    return 0 if changed == 0 else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("eval", "demo"):
        print("usage: python3 -m crm.llm_cli eval|demo [--set NAME]", file=sys.stderr)
        return 2
    return (eval_llm if argv[0] == "eval" else demo_llm)(argv[1:])


if __name__ == "__main__":
    sys.exit(main())
