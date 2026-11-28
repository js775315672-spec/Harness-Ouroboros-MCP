"""P6 Long-Term Memory Engine (SQLite + JSONL) separating verified facts from AI hypotheses."""
import json
import pathlib
import sqlite3
import time
from typing import Any, Dict, List, Optional


class MemoryViolation(Exception):
    pass


class MemoryStore:
    def __init__(self, db_path: pathlib.Path, jsonl_path: pathlib.Path):
        self.db_path = pathlib.Path(db_path)
        self.jsonl_path = pathlib.Path(jsonl_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entry_id TEXT UNIQUE NOT NULL,
                    category TEXT NOT NULL,
                    hypothesis_id TEXT,
                    fact_type TEXT NOT NULL CHECK(fact_type IN ('verified_fact', 'ai_hypothesis')),
                    verification_status TEXT NOT NULL,
                    source TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def record(
        self,
        entry_id: str,
        category: str,
        fact_type: str,
        verification_status: str,
        source: str,
        summary: str,
        payload: Dict[str, Any],
        hypothesis_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if fact_type not in ("verified_fact", "ai_hypothesis"):
            raise MemoryViolation(f"invalid fact_type: {fact_type}")
        if not source or not verification_status:
            raise MemoryViolation("source and verification_status are required")
        created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        row = {
            "entry_id": entry_id,
            "category": category,
            "hypothesis_id": hypothesis_id,
            "fact_type": fact_type,
            "verification_status": verification_status,
            "source": source,
            "summary": summary,
            "payload": payload,
            "created_at": created_at,
        }
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO memories
                (entry_id, category, hypothesis_id, fact_type, verification_status, source, summary, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    category,
                    hypothesis_id,
                    fact_type,
                    verification_status,
                    source,
                    summary,
                    json.dumps(payload, sort_keys=True, ensure_ascii=False),
                    created_at,
                ),
            )
            conn.commit()
        with self.jsonl_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
        return row

    def can_retry_hypothesis(self, hypothesis_id: str, new_evidence: Optional[str] = None) -> bool:
        """Fail-closed: previously failed hypothesis requires explicit new evidence to retry."""
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "SELECT COUNT(*) FROM memories WHERE hypothesis_id = ? AND category = 'failure' AND fact_type = 'verified_fact'",
                (hypothesis_id,),
            )
            failed_count = cur.fetchone()[0]
        if failed_count == 0:
            return True
        return bool(new_evidence and new_evidence.strip())

    def query(self, category: Optional[str] = None, fact_type: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT entry_id, category, hypothesis_id, fact_type, verification_status, source, summary, payload_json, created_at FROM memories WHERE 1=1"
        params: List[Any] = []
        if category:
            sql += " AND category = ?"
            params.append(category)
        if fact_type:
            sql += " AND fact_type = ?"
            params.append(fact_type)
        sql += " ORDER BY id ASC"
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "entry_id": r[0],
                "category": r[1],
                "hypothesis_id": r[2],
                "fact_type": r[3],
                "verification_status": r[4],
                "source": r[5],
                "summary": r[6],
                "payload": json.loads(r[7]),
                "created_at": r[8],
            }
            for r in rows
        ]


    def rank_strategies(self, hypotheses: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Sort hypotheses using verified historical outcomes: proven winners first, unknown next, failed last."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT hypothesis_id, category, payload_json FROM memories WHERE fact_type = 'verified_fact' AND hypothesis_id IS NOT NULL"
            ).fetchall()
        scores: Dict[str, float] = {}
        for hyp_id, cat, payload_s in rows:
            payload = json.loads(payload_s)
            if cat == "failure":
                scores[hyp_id] = scores.get(hyp_id, 0.0) - 100.0
            elif cat in ("success", "blocked"):
                sp = float(payload.get("speedup", 1.0)) if isinstance(payload, dict) else 1.0
                scores[hyp_id] = scores.get(hyp_id, 0.0) + min(sp, 50.0)
        return sorted(hypotheses, key=lambda h: scores.get(h.get("hypothesis_id", ""), 0.0), reverse=True)
