"""G005 Integration & Verification Tests: Cross-Task Transfer, Memory Ranking, Lease Renewal, Ed25519 Compat."""
import base64
import hashlib
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
CERB_AGENT = REPO_ROOT.parent / "Cerberus-main" / "agent"
for p in (str(REPO_ROOT), str(CERB_AGENT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from evolution.engine import AutonomousEvolutionEngine
from evolution.memory_store import MemoryStore
from evolution.scheduler import EvolutionScheduler, SchedulerBlocked
from evolution.transfer import experiment, index, scan
from ed25519_attestation import verify as verify_ed25519


class G005Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_dir = pathlib.Path(self.tmp.name) / "state"
        self.fenrir = REPO_ROOT.parent / "Fenrir-Agent-main" / "agent" / "fenrir_redteam_verifier.py"
        self.cerberus = REPO_ROOT.parent / "Cerberus-main" / "agent" / "cerberus_gate.py"

    def test_transfer_none_value_and_cross_task_experiment(self):
        self.assertEqual(scan([(1, None), (1, 2)], [1, 2]), index([(1, None), (1, 2)], [1, 2]))
        res = experiment(seed=41)
        self.assertTrue(all(x["equal"] for x in res["tasks"].values()))

    def test_ed25519_cross_version_compatibility(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

        key = Ed25519PrivateKey.generate()
        pub = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        pin = hashlib.sha256(pub).hexdigest()
        body = {"head_sha": "h1", "artifact_sha256": "a" * 64, "run_id": "r1", "issued_at": 100, "expires_at": 200, "status": "PASS"}
        att = {"body": body, "signature": base64.b64encode(key.sign(json.dumps(body, sort_keys=True, separators=(",", ":")).encode())).decode()}
        self.assertTrue(verify_ed25519(att, pub, pin, "h1", "a" * 64, "r1", 150))
        self.assertFalse(verify_ed25519(att, pub, pin, "h1", "a" * 64, "r1", 200))

    def test_scheduler_lease_renewal_and_orphan_running_recovery(self):
        sched = EvolutionScheduler(self.state_dir / "sched")
        sched.enqueue("orphan-gen-1")
        # Simulate crashed worker leaving job stuck in RUNNING with expired lease
        tok1 = sched.acquire_lock("dead-worker", ttl_seconds=1, now=100.0)
        with sqlite3.connect(sched.db_path) as conn:
            conn.execute("UPDATE job_queue SET status = 'RUNNING' WHERE generation_id = 'orphan-gen-1'")
            conn.commit()
        # Dead worker cannot renew expired lease
        with self.assertRaises(SchedulerBlocked):
            sched.renew_lock("dead-worker", tok1, ttl_seconds=60, now=105.0)
        # New worker acquires incremented fencing token, reclaims orphan, and finishes it
        res = sched.run_pending("healthy-worker", lambda g: {"status": "recovered"})
        self.assertEqual(res["reclaimed"], 1)
        self.assertEqual(res["fencing_token"], 2)
        self.assertEqual(len(res["executed"]), 1)
        self.assertEqual(res["executed"][0]["generation_id"], "orphan-gen-1")

    def test_memory_ranking_and_integrated_cross_task_transfer(self):
        eng = AutonomousEvolutionEngine(
            config_path=REPO_ROOT / "evolution" / "config.json",
            state_dir=self.state_dir / "evol",
            fenrir_script=self.fenrir,
            cerberus_script=self.cerberus,
            base_sha="g004-base",
            candidate_sha="g005-head",
        )
        r1 = eng.run_generation("g005-gen-1")
        self.assertTrue(all(m["equal"] for m in r1["ledger_entry"]["candidate_metrics"]["cross_task_metrics"].values()))
        r2 = eng.run_generation("g005-gen-2", parent_generation_id="g005-gen-1")
        # Memory ranking must place proven winner candidate_b (algorithmic) FIRST in gen-2
        self.assertEqual(r2["ranked_order"][0], "hyp-linear_scan-algorithmic")
        self.assertIn("hyp-linear_scan-structural-risky", r2["skipped_by_memory"])


if __name__ == "__main__":
    unittest.main()
