"""Unit, integration, regression, and multi-generation tests for OFC v2.1 (G003)."""
import json
import pathlib
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evolution.contracts import CheckpointManager, ContractViolation
from evolution.engine import AutonomousEvolutionEngine
from evolution.memory_store import MemoryStore
from evolution.model_adapter import ModelAdapterError, PaidAPIBlocked, create_adapter


class EvolutionV2Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = pathlib.Path(self.tmp.name) / "state"
        self.fenrir = REPO_ROOT.parent / "Fenrir-Agent-main" / "agent" / "fenrir_redteam_verifier.py"
        self.cerberus = REPO_ROOT.parent / "Cerberus-main" / "agent" / "cerberus_gate.py"

    def test_paid_api_blocked_and_json_error_handled(self):
        with self.assertRaises(PaidAPIBlocked):
            create_adapter("openai_api", "gpt-4o", allow_paid_api=False)
        adapter = create_adapter("qwen_local_free", "Qwen/Qwen2.5-0.5B-Instruct")
        with self.assertRaises(ModelAdapterError):
            adapter.parse_json_response("{invalid json")
        out = adapter.generate_hypotheses({"bottleneck": "scan"})
        self.assertEqual(out["fact_type"], "ai_hypothesis")
        self.assertFalse(out["is_verification_proof"])

    def test_memory_separates_facts_and_blocks_blind_retry(self):
        mem = MemoryStore(self.state_dir / "m.db", self.state_dir / "m.jsonl")
        mem.record("e1", "failure", "verified_fact", "FAIL", "fenrir", "candidate c failed", {}, hypothesis_id="h-bad")
        self.assertFalse(mem.can_retry_hypothesis("h-bad"))
        self.assertTrue(mem.can_retry_hypothesis("h-bad", new_evidence="fixed off-by-one boundary"))

    def test_checkpoint_tamper_detection(self):
        ckpt = CheckpointManager(self.state_dir / "ckpt.json")
        ckpt.save("PLAN", "gen-1", {"k": 1})
        self.assertEqual(ckpt.load()["stage"], "PLAN")
        raw = json.loads((self.state_dir / "ckpt.json").read_text(encoding="utf-8"))
        raw["payload"]["stage"] = "TAMPERED"
        (self.state_dir / "ckpt.json").write_text(json.dumps(raw), encoding="utf-8")
        with self.assertRaises(ContractViolation):
            ckpt.load()

    def test_full_13_stage_cycle_fail_closed_offline_and_memory_suppression(self):
        eng = AutonomousEvolutionEngine(
            config_path=REPO_ROOT / "evolution" / "config.json",
            state_dir=self.state_dir / "offline",
            fenrir_script=self.fenrir,
            cerberus_script=self.cerberus,
            base_sha="base111",
            candidate_sha="cand222",
        )
        res1 = eng.run_generation("gen-001")
        entry1 = res1["ledger_entry"]
        self.assertEqual(entry1["fenrir_verdict"], "PASS")
        self.assertEqual(entry1["cerberus_verdict"], "BLOCKED")
        self.assertEqual(entry1["rollback_status"], "retained_baseline_fail_closed")
        self.assertGreater(entry1["candidate_metrics"]["speedup_ratio"], 1.15)
        cand_c = [e for e in res1["evaluations"] if e["slot"] == "candidate_c"][0]
        self.assertEqual(cand_c["fenrir"]["verdict"], "FAIL")

        # Generation 2: previously failed candidate_c must be suppressed by long-term memory!
        res2 = eng.run_generation("gen-002", parent_generation_id="gen-001")
        self.assertIn("hyp-linear_scan-structural-risky", res2["skipped_by_memory"])
        self.assertEqual(res2["ledger_entry"]["test_results"]["candidates_evaluated"], 2)

    def test_stop_after_three_consecutive_failures(self):
        eng = AutonomousEvolutionEngine(
            config_path=REPO_ROOT / "evolution" / "config.json",
            state_dir=self.state_dir / "stop_test",
            fenrir_script=self.fenrir,
            cerberus_script=self.cerberus,
            base_sha="b",
            candidate_sha="c",
        )
        eng.consecutive_failures = 3
        res = eng.run_generation("gen-stop")
        self.assertEqual(res["status"], "STOPPED")
        self.assertTrue(eng.stopped)


if __name__ == "__main__":
    unittest.main()
