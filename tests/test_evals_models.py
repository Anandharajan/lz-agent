"""W2: provider presets (Bedrock open-weight, reviewer from another family) and the golden-set gate."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lz_agent import evals
from lz_agent.agentic.agent import AgentRunner
from lz_agent.agentic.models import ModelTurn, ScriptedModel, ToolCall, make_client, make_reviewer_client


class Presets(unittest.TestCase):
    def test_bedrock_open_weight_preset(self) -> None:
        c = make_client({"LZ_MODEL_PROVIDER": "bedrock-mantle", "AWS_BEARER_TOKEN_BEDROCK": "k", "AWS_REGION": "ap-south-1",
                         "LZ_MODEL": "moonshotai.kimi-k2.5"})
        self.assertEqual(c.url, "https://bedrock-mantle.ap-south-1.api.aws/v1/chat/completions")
        self.assertEqual(c.model, "moonshotai.kimi-k2.5")
        req = c.build_request("s", [{"role": "user", "content": [{"type": "text", "text": "hi"}]}], [])
        self.assertEqual(req.get_header("Authorization"), "Bearer k")
        with self.assertRaises(ValueError):
            make_client({"LZ_MODEL_PROVIDER": "bedrock-mantle"})  # key required

    def test_reviewer_from_a_different_family(self) -> None:
        env = {"LZ_MODEL_PROVIDER": "ollama", "LZ_MODEL": "qwen3:4b", "LZ_REVIEWER_PROVIDER": "huggingface",
               "LZ_REVIEWER_MODEL": "zai-org/GLM-4.6", "HF_TOKEN": "t"}
        orchestrator, reviewer = make_client(env), make_reviewer_client(env)
        self.assertIn("qwen3:4b", orchestrator.label)
        self.assertIn("GLM-4.6", reviewer.label)
        self.assertIsNone(make_reviewer_client({"LZ_MODEL_PROVIDER": "ollama"}))


class GoldenSet(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="lz-eval-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def test_offline_baseline_passes_every_scenario(self) -> None:
        report = evals.run(lambda prof, org: AgentRunner(None, self.root, profile=prof),
                           evals.load_scenarios(ROOT / "evals" / "scenarios.json"), ROOT)
        failed = [(r["id"], r["problems"]) for r in report["results"] if not r["passed"]]
        self.assertEqual(failed, [])
        self.assertEqual(report["scenarios"], 20)
        md = evals.write_report(report, self.root / "evals").read_text()
        self.assertIn("20/20", md)

    def test_scorer_catches_a_bad_model(self) -> None:
        bad = [ModelTurn(text="done!")]  # stops without finishing
        report = evals.run(lambda prof, org: AgentRunner(ScriptedModel(list(bad)), self.root, profile=prof),
                           evals.load_scenarios(ROOT / "evals" / "scenarios.json")[:1], ROOT)
        self.assertEqual(report["passed"], 0)
        self.assertIn("ESCALATED", report["results"][0]["problems"][0])

    def test_token_budget(self) -> None:
        turns = [ModelTurn(tool_calls=[ToolCall(f"t{i}", "load_inventory", {})], usage={"prompt_tokens": 600,
                                                                                         "completion_tokens": 100})
                 for i in range(5)]
        s = AgentRunner(ScriptedModel(turns), self.root, max_total_tokens=1000, max_tool_errors=99).start("x", "")
        self.assertEqual(s.status, "ESCALATED")
        self.assertIn("Token budget", s.outcome["reason"])


if __name__ == "__main__":
    unittest.main()
