"""`make cost-estimate`: what a full model run on the test set would cost, without any call.

Reads the inputs and starting state of the set (never the expected answers), builds the same
prompts the model provider would send, and estimates the tokens locally. No network, no key,
no SDK. It is an estimate with a safety margin, not a measured cost.
"""
import sys

from crm.dataset import DATA_DIR, load_set
from crm.llm_provider import estimate_run, load_llm_config


def main(argv=None, out=None, set_name="test"):
    out = out or sys.stdout
    cfg = load_llm_config()
    inputs, state = load_set(DATA_DIR, set_name)
    by_contact = {s["record"]["contact_id"]: s for s in state}
    items = [(c, by_contact[c["contact_id"]]["record"], tuple(by_contact[c["contact_id"]]["applied_sources"]))
             for c in inputs]
    est = estimate_run(items, cfg)
    price, est_cfg = cfg["price_usd_per_million_tokens"], cfg["estimate"]
    print(f"model: {cfg['model']}", file=out)
    print(f"price per 1M tokens: input ${price['input']:.2f}, output ${price['output']:.2f} "
          f"(applies up to {cfg['price_applies_up_to_prompt_tokens']} prompt tokens)", file=out)
    print(f"price source: {cfg['price_source']}", file=out)
    print(f"method: prompt characters / {est_cfg['chars_per_token']} per token (pessimistic) for input; "
          f"{est_cfg['expected_output_tokens']} output tokens per case; total x{est_cfg['safety_factor']} "
          f"for retries and misjudged length. No API call.", file=out)
    print(f"tokens before margin: input {est['input_tokens']}, output {est['output_tokens']}; "
          f"largest prompt {est['largest_prompt_tokens']}", file=out)
    print(f"estimated cost for {set_name} set ({len(inputs)} cases): ${est['estimated_cost_usd']:.4f}", file=out)
    verdict = "within" if est["estimated_cost_usd"] <= cfg["max_run_cost_usd"] else "OVER"
    print(f"run limit: ${cfg['max_run_cost_usd']:.2f} ({verdict} the limit); a paid run needs your explicit go-ahead",
          file=out)
    return 0 if verdict == "within" else 1


if __name__ == "__main__":
    sys.exit(main())
