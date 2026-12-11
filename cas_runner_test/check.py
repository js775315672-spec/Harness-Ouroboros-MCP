"""Remote CAS rehearsal only. No model imports, signed approvals or production writes."""
import base64, hashlib, json, os, urllib.error, urllib.request, zlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict
REPO = "js775315672-spec/OFC-Remote-Ledger"
RUNTIME = "ledger/h2-g044-runtime-v1"
TEST = "test/h2-g044-runner-cas-20261211-r1"
BASE = "6410f11e0d659f396d418c5ed9702f5fd26ab39f"
SRC_SHA = "f7b13becf3938b6ddd0495e92c0c7d5724d407ae1fe6ac6ce666c55ffbfad998"
def check(ok, code):
    if not ok:
        raise SystemExit(code)
def main():
    token = os.environ.get("OFC_REMOTE_LEDGER_TOKEN", "")
    check(bool(token), "TOKEN_MISSING")
    check(os.environ.get("OFC_REMOTE_LEDGER_REPO") == REPO, "REPO_VAR_MISMATCH")
    check(os.environ.get("OFC_REMOTE_LEDGER_BRANCH") == RUNTIME, "BRANCH_VAR_MISMATCH")
    check(os.environ.get("GITHUB_REF_NAME") == "exp/ofc-g285-cas-runner-r1" and os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "RUN_CONTEXT_MISMATCH")
    def get(path):
        req = urllib.request.Request("https://api.github.com/repos/" + REPO + path, headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "ofc-cas-test"})
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as exc:
            raise SystemExit("READ_HTTP_" + str(exc.code)) from None
        except Exception:
            raise SystemExit("READ_FAILED") from None
    def head(branch):
        return get("/git/ref/heads/" + branch)["object"]["sha"]
    check(get("")["private"] is True, "LEDGER_NOT_PRIVATE")
    check(head(RUNTIME) == BASE and head("main") == BASE and head(TEST) == BASE, "LEDGER_BASELINE_MISMATCH")
    src = zlib.decompress(base64.b64decode(Path(__file__).with_name("g044_client_excerpt.b64").read_bytes()))
    check(hashlib.sha256(src).hexdigest() == SRC_SHA, "G044_SOURCE_HASH_MISMATCH")
    ns = dict(globals())
    exec(compile(src, "verified_g044_excerpt.py", "exec"), ns)
    Client, Error = ns["GitHubRemoteLedgerClient"], ns["SingleInvocationError"]
    print("CONFIG_AND_PRIVATE_READ_PASS; G044_EXCERPT_SHA256=" + SRC_SHA, flush=True)
    run = os.environ["GITHUB_RUN_ID"]
    aid = "TEST_ONLY_RUNNER_" + run
    target = hashlib.sha256(("TEST_ONLY_NO_MODEL:" + run).encode()).hexdigest()
    nonce = "test-shared-" + run
    barrier = Barrier(2)
    def attempt(label, auth, n, sync=False):
        client = Client(repo=REPO, branch=TEST, token=token)
        if sync:
            barrier.wait(timeout=10)
        try:
            client.acquire_atomic_cas(authorization_id=auth, nonce=n, execution_target_sha256=target, runtime_run_id=run + "-" + label, runtime_attempt_id="1", branch_name=os.environ["GITHUB_REF_NAME"])
            return "ACQUIRED"
        except Error as exc:
            return exc.code
    def read_record(path):
        body = get("/contents/" + path + "?ref=" + TEST)
        return body["sha"], json.loads(base64.b64decode(body["content"]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(attempt, "A", aid, nonce, True)
        b = pool.submit(attempt, "B", aid, nonce, True)
        results = [a.result(), b.result()]
    check(sorted(results) == ["ACQUIRED", "APPROVAL_REUSE_BLOCKED"], "SAME_NONCE_RACE_FAILED:" + ",".join(results))
    path = "ledger/nonces/" + hashlib.sha256((aid + ":" + nonce).encode()).hexdigest() + ".json"
    global_path = "ledger/global_single_invocation.json"
    first = read_record(path)
    glob = read_record(global_path)
    check(first == glob and first[1]["runtime_run_id"] == run + ("-A" if results[0] == "ACQUIRED" else "-B"), "WINNER_RECORD_MISMATCH")
    check(attempt("replay", aid, nonce) == "APPROVAL_REUSE_BLOCKED", "REPLAY_NOT_BLOCKED")
    other_nonce = "test-distinct-" + run
    other_auth = aid + "_DISTINCT"
    check(attempt("distinct", other_auth, other_nonce) == "SINGLE_INVOCATION_EXHAUSTED", "GLOBAL_LOCK_NOT_BLOCKED")
    other_path = "ledger/nonces/" + hashlib.sha256((other_auth + ":" + other_nonce).encode()).hexdigest() + ".json"
    check(read_record(other_path)[1]["runtime_run_id"] == run + "-distinct", "DISTINCT_NONCE_MISSING")
    check(read_record(path) == first and read_record(global_path) == glob, "RECORD_CHANGED")
    check(head(RUNTIME) == BASE and head("main") == BASE, "PRODUCTION_REF_CHANGED")
    print(json.dumps({"result":"G044_RUNNER_CAS_TEST_PASS","same_nonce":results,"replay":"APPROVAL_REUSE_BLOCKED","distinct_nonce":"SINGLE_INVOCATION_EXHAUSTED","winner_blob":glob[0],"test_head":head(TEST),"production_head":head(RUNTIME),"real_model_calls":0,"operational_approval_consumed":False,"scope":"test-only extracted G044 CAS client; not full guard or inference"}), flush=True)
if __name__ == "__main__":
    main()
