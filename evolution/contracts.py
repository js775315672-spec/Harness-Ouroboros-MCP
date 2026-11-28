"""OFC v2.0 Evolution Ledger (19 fields), Atomic Checkpoint, and SHA-256 helpers."""
import hashlib
import json
import os
import pathlib
import tempfile
import time
from typing import Any, Dict, List, Optional

REQUIRED_LEDGER_FIELDS = (
    "generation_id",
    "parent_generation_id",
    "agent_id",
    "model_id",
    "hypothesis_id",
    "base_sha",
    "candidate_sha",
    "experiment_config",
    "baseline_metrics",
    "candidate_metrics",
    "test_results",
    "ci_run_id",
    "artifact_sha256",
    "fenrir_verdict",
    "cerberus_verdict",
    "selection_reason",
    "rollback_status",
    "memory_reference",
    "timestamp",
)


class ContractViolation(Exception):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: pathlib.Path) -> str:
    p = pathlib.Path(path)
    if not p.is_file():
        raise ContractViolation(f"file not found for sha256: {p}")
    return sha256_bytes(p.read_bytes())


class EvolutionLedger:
    """Append-only evolution ledger preserving all 19 required OFC v2.0 fields."""

    def __init__(self, ledger_path: pathlib.Path):
        self.path = pathlib.Path(ledger_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, record: Dict[str, Any]) -> Dict[str, Any]:
        missing = [f for f in REQUIRED_LEDGER_FIELDS if f not in record]
        if missing:
            raise ContractViolation(f"missing required ledger fields: {missing}")
        existing_ids = {r["generation_id"] for r in self.read_all()}
        if record["generation_id"] in existing_ids:
            raise ContractViolation(f"duplicate generation_id: {record['generation_id']}")
        line = json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        return record

    def read_all(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = []
        for idx, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ContractViolation(f"corrupted ledger line {idx}: {exc}") from exc
        return rows


class CheckpointManager:
    """Atomic checkpoint write/load with SHA-256 self-check for crash recovery."""

    def __init__(self, checkpoint_path: pathlib.Path):
        self.path = pathlib.Path(checkpoint_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def save(self, stage: str, generation_id: str, state: Dict[str, Any]) -> Dict[str, Any]:
        payload = {
            "schema": "ofc-checkpoint-v2",
            "stage": stage,
            "generation_id": generation_id,
            "state": state,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        body = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        envelope = {
            "payload": payload,
            "sha256": sha256_bytes(body),
        }
        fd, tmp_name = tempfile.mkstemp(dir=str(self.path.parent), prefix=".ckpt_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(envelope, fh, indent=2, sort_keys=True, ensure_ascii=False)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, self.path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        return envelope

    def load(self) -> Optional[Dict[str, Any]]:
        if not self.path.exists():
            return None
        envelope = json.loads(self.path.read_text(encoding="utf-8"))
        payload = envelope.get("payload")
        expected = envelope.get("sha256")
        if not isinstance(payload, dict) or not isinstance(expected, str):
            raise ContractViolation("malformed checkpoint envelope")
        actual = sha256_bytes(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        if actual != expected:
            raise ContractViolation("checkpoint sha256 mismatch (tampered or corrupted)")
        return payload
