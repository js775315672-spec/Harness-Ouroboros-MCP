"""Bounded strategy transfer & independent held-out overfitting checker (G005); never grants release approval."""
import random
import statistics
import time
from typing import Any, Dict, List, Tuple


def scan(rows, keys):
    return [next((v for k, v in rows if k == key), None) for key in keys]


def index(rows, keys):
    lookup = {}
    for k, v in rows:
        if k not in lookup:
            lookup[k] = v
    return [lookup.get(k) for k in keys]


def build_cross_task_workloads(seed: int = 907, n_rows: int = 400, n_keys: int = 160) -> Dict[str, Dict[str, Any]]:
    """Build independent held-out workloads for receipts, ledger, and deduplication tasks."""
    rng = random.Random(seed)
    tasks = {}
    for task in ("receipts", "ledger", "deduplication"):
        records = [{"key": f"{task}-k-{rng.randrange(max(2, n_rows // 2))}", "receipt": f"{task}-v-{i}"} for i in range(n_rows)]
        # Inject None value edge case to catch setdefault/None bugs
        records.insert(0, {"key": f"{task}-none", "receipt": None})
        records.insert(1, {"key": f"{task}-none", "receipt": "shadowed"})
        if task == "deduplication":
            keys = list(dict.fromkeys(r["key"] for r in records))[:n_keys]
        else:
            keys = [f"{task}-none", records[-1]["key"], f"{task}-missing"] + [
                f"{task}-k-{rng.randrange(n_rows)}" for _ in range(max(1, n_keys - 3))
            ]
        tasks[task] = {"records": records, "keys": keys, "runs": 2}
    return tasks


def experiment(seed=41):
    rng = random.Random(seed)
    results = {}
    for task in ("receipts", "ledger", "deduplication"):
        rows = [(rng.randrange(800), f"{task}-{i}") for i in range(1600)]
        keys = list(dict.fromkeys(k for k, _ in rows)) if task == "deduplication" else [rng.randrange(1000) for _ in range(600)]
        expected = scan(rows, keys)
        assert index(rows, keys) == expected
        times = [[], []]
        for trial in range(7):
            for i in ([0, 1] if trial % 2 == 0 else [1, 0]):
                start = time.perf_counter_ns()
                out = (scan, index)[i](rows, keys)
                times[i].append(time.perf_counter_ns() - start)
                assert out == expected
        a, b = map(statistics.median, times)
        results[task] = {"baseline_ns": a, "candidate_ns": b, "speedup": a / b, "equal": True}
    return {"strategy": "first_seen_index", "tasks": results, "release": "BLOCKED", "scope": "synthetic lookup workloads"}
