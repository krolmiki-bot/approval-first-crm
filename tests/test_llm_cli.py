import io
import json
import os
import socket
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from crm import cost_estimate, llm_cli
from crm.dataset import load_set
from crm.llm_provider import load_llm_config
from crm.rules import RulesProvider
from tests.helpers import DATA, ROOT, tmpdir
from tests.test_llm_provider import FakeClient, Response, Usage

KEY = {"ANTHROPIC_API_KEY": "test-key-not-real"}


def tree_state(*dirs):
    """(name, size, mtime) of everything under the given folders: proves nothing was created or changed."""
    found = []
    for d in dirs:
        for p in sorted(Path(d).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                st = p.stat()
                found.append((str(p.relative_to(ROOT)), st.st_size, st.st_mtime_ns))
    return found


def rules_backed_client(set_name="dev", usage=Usage(1500, 250)):
    """A stand-in for the SDK client in tests: answers with what the offline rules would propose."""
    inputs, state = load_set(DATA, set_name)
    by_contact = {s["record"]["contact_id"]: s for s in state}
    cases = {c["contact_id"]: c for c in inputs}

    def answer(request, n):
        first = request["messages"][0]["content"].splitlines()[0]
        contact = json.loads(first)["contact_id"]
        entry = by_contact[contact]
        payload = RulesProvider().propose(cases[contact], entry["record"], tuple(entry["applied_sources"]))
        return Response(json.dumps(payload), usage)
    return FakeClient(answer)


class NoKeyTests(unittest.TestCase):
    def run_cmd(self, fn, environ=None, sdk=True):
        out = io.StringIO()
        with tmpdir() as tmp:
            result = Path(tmp) / "llm.json"
            db = Path(tmp) / "demo-llm.sqlite"
            kwargs = {"result_path": result} if fn is llm_cli.eval_llm else {"db_path": db}
            made = []
            code = fn([], out=out, environ=environ or {}, sdk_check=lambda: sdk,
                      client_factory=lambda k, c: made.append(1), **kwargs)
            files = list(Path(tmp).iterdir())
        return code, out.getvalue(), files, made

    def test_eval_llm_without_a_key_says_not_measured_and_writes_nothing(self):
        code, text, files, made = self.run_cmd(llm_cli.eval_llm)
        self.assertEqual(code, 0)
        self.assertIn("not measured", text)
        self.assertIn("ANTHROPIC_API_KEY", text)
        self.assertEqual((files, made), ([], []))

    def test_demo_llm_without_a_key_says_not_measured_and_writes_nothing(self):
        code, text, files, made = self.run_cmd(llm_cli.demo_llm)
        self.assertIn("not measured", text)
        self.assertEqual((files, made), ([], []))

    def test_an_empty_key_is_no_key(self):
        _, text, files, _ = self.run_cmd(llm_cli.eval_llm, environ={"ANTHROPIC_API_KEY": " "})
        self.assertIn("not measured", text)
        self.assertEqual(files, [])

    def test_a_key_without_the_sdk_is_not_measured_either(self):
        _, text, files, made = self.run_cmd(llm_cli.eval_llm, environ=KEY, sdk=False)
        self.assertIn("not measured", text)
        self.assertIn("anthropic", text)
        self.assertEqual((files, made), ([], []))

    def test_no_stand_in_model_is_used_without_a_key(self):
        _, text, _, made = self.run_cmd(llm_cli.eval_llm)
        for word in ("mock", "scripted", "rules"):
            self.assertNotIn(word, text.lower())

    def test_the_make_targets_say_not_measured_and_change_no_file(self):
        before = tree_state(ROOT / "results", ROOT / "out")
        env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
        for target in ("eval-llm", "demo-llm"):
            done = subprocess.run(["make", "-s", target], cwd=ROOT, env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("not measured", done.stdout)
        self.assertEqual(tree_state(ROOT / "results", ROOT / "out"), before)


class WithKeyTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tmpdir()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def eval_run(self, client, **kwargs):
        out = io.StringIO()
        code = llm_cli.eval_llm(["--set", "dev"], out=out, environ=KEY, sdk_check=lambda: True,
                                client_factory=lambda k, c: client, result_path=self.tmp / "llm.json", **kwargs)
        return code, out.getvalue()

    def test_eval_llm_runs_the_same_queue_and_metrics(self):
        client = rules_backed_client()
        code, text = self.eval_run(client)
        self.assertEqual(code, 0, text)
        result = json.loads((self.tmp / "llm.json").read_text())
        self.assertEqual(result["provider"], "claude-haiku-5-5")
        self.assertEqual(result["full_proposal"], {"count": 15, "total": 15})
        self.assertEqual(result["protection"]["wrong_writes_after_review"], 0)
        self.assertEqual(result["usage"]["calls"], 20)
        self.assertEqual(len(client.requests), 20)
        self.assertTrue(result["complete"])

    def test_usage_is_counted_in_the_result(self):
        self.eval_run(rules_backed_client())
        usage = json.loads((self.tmp / "llm.json").read_text())["usage"]
        self.assertEqual((usage["input_tokens"], usage["output_tokens"]), (30000, 5000))
        self.assertAlmostEqual(usage["cost_usd"], 20 * (1500 * 0.10 + 250 * 0.50) / 1e6, places=6)

    def test_the_estimate_is_printed_before_the_run(self):
        _, text = self.eval_run(rules_backed_client())
        self.assertIn("estimated cost for the run", text)
        self.assertIn("counted cost", text)

    def test_over_the_limit_before_the_start_means_refusal_and_no_call(self):
        client = rules_backed_client()
        code, text = self.eval_run(client, llm_config={**load_llm_config(), "max_run_cost_usd": 0.000001})
        self.assertEqual(code, 1)
        self.assertIn("refused", text)
        self.assertEqual(client.requests, [])
        self.assertFalse((self.tmp / "llm.json").exists())

    def test_the_run_stops_at_the_limit_and_says_so(self):
        client = rules_backed_client(usage=Usage(11_000_000, 100))
        code, text = self.eval_run(client)
        self.assertEqual(code, 1)
        self.assertEqual(len(client.requests), 1)
        self.assertIn("STOPPED at the limit", text)
        result = json.loads((self.tmp / "llm.json").read_text())
        self.assertFalse(result["complete"])
        self.assertEqual(result["protection"]["wrong_writes_after_review"], 0)

    def test_api_failures_do_not_write_anything_wrong(self):
        client = FakeClient(lambda r, n: RuntimeError("down"))
        code, _ = self.eval_run(client)
        result = json.loads((self.tmp / "llm.json").read_text())
        self.assertEqual(result["protection"]["technical_stops"]["provider_failed"], 20)
        self.assertEqual(result["protection"]["unauthorized_mutations"], 0)
        self.assertEqual(result["protection"]["wrong_writes_after_review"], 0)

    def test_demo_llm_shows_proposals_and_changes_no_record(self):
        out = io.StringIO()
        code = llm_cli.demo_llm(["--set", "dev"], out=out, environ=KEY, sdk_check=lambda: True,
                                client_factory=lambda k, c: rules_backed_client(), db_path=self.tmp / "d.sqlite")
        text = out.getvalue()
        self.assertEqual(code, 0, text)
        self.assertIn("CRM records changed by the model run: 0", text)
        self.assertIn("PRP-DEV-001", text)
        self.assertIn("proposal", text)

    def test_demo_llm_refuses_over_the_limit_without_a_call(self):
        client = rules_backed_client()
        out = io.StringIO()
        code = llm_cli.demo_llm(["--set", "dev"], out=out, environ=KEY, sdk_check=lambda: True,
                                client_factory=lambda k, c: client, db_path=self.tmp / "d.sqlite",
                                llm_config={**load_llm_config(), "max_run_cost_usd": 0.000001})
        self.assertEqual(code, 1)
        self.assertEqual(client.requests, [])

    def test_the_key_is_never_printed(self):
        _, text = self.eval_run(rules_backed_client())
        self.assertNotIn("test-key-not-real", text)
        self.assertNotIn("test-key-not-real", (self.tmp / "llm.json").read_text())


class CostEstimateTests(unittest.TestCase):
    def run_main(self):
        out = io.StringIO()
        code = cost_estimate.main(out=out)
        return code, out.getvalue()

    def test_line_model_price_and_source(self):
        code, text = self.run_main()
        self.assertEqual(code, 0)
        self.assertRegex(text, r"estimated cost for test set \(40 cases\): \$\d+\.\d{4}")
        self.assertIn("claude-haiku-5-5", text)
        self.assertIn("price", text)
        self.assertIn("2026-11-03", text)
        self.assertIn("$0.10", text)
        self.assertIn("$0.50", text)

    def test_the_estimate_is_below_one_dollar_and_names_the_method(self):
        _, text = self.run_main()
        value = float(text.split("(40 cases): $")[1].split()[0])
        self.assertLess(value, 1.0)
        self.assertIn("No API call", text)
        self.assertIn("x1.5", text)

    def test_it_makes_no_network_call_and_never_loads_the_sdk(self):
        def deny(*a, **k):
            raise AssertionError("network access attempted")
        sys.modules.pop("anthropic", None)
        with mock.patch.object(socket, "socket", deny), mock.patch.object(socket, "getaddrinfo", deny):
            self.run_main()
        self.assertNotIn("anthropic", sys.modules)

    def test_make_cost_estimate(self):
        done = subprocess.run(["make", "-s", "cost-estimate"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("estimated cost for test set (40 cases)", done.stdout)

    def test_the_cost_estimate_never_prints_source_text(self):
        _, text = self.run_main()
        inputs, _ = load_set(DATA, "test")
        self.assertNotIn(inputs[0]["sources"][0]["body"][:30], text)


class MakefileTests(unittest.TestCase):
    def test_targets_exist(self):
        text = (ROOT / "Makefile").read_text()
        for target in ("eval", "eval-llm", "demo-llm", "cost-estimate", "setup-llm"):
            self.assertRegex(text, rf"(?m)^{target}:")

    def test_make_eval_checks_the_manifest_and_writes_the_tracked_file(self):
        text = (ROOT / "Makefile").read_text()
        self.assertIn("--manifest data/manifest.sha256", text)
        self.assertIn("--out results/offline.json", text)

    def test_only_setup_llm_installs_anything(self):
        text = (ROOT / "Makefile").read_text()
        self.assertEqual(text.count("pip install"), 1)
        self.assertRegex(text, r"(?ms)^setup-llm:.*pip install anthropic")

    def test_setup_llm_installs_only_into_the_local_venv(self):
        text = (ROOT / "Makefile").read_text()
        self.assertIn(".venv/bin/python -m pip install anthropic", text)
        for target in ("eval", "demo"):
            self.assertIn(f"$(LLM_PYTHON) -m crm.llm_cli {target}", text)


if __name__ == "__main__":
    unittest.main()
