import os, sys, pathlib, json, hashlib, time, base64, sqlite3
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
root=pathlib.Path("/work/source")
out=pathlib.Path("/out")
for p in ("Harness-Ouroboros-MCP-main","Cerberus-main/agent","Fenrir-Agent-main/agent"):
    sys.path.insert(0,str(root/p))
from evolution.integrated_runner import IntegratedOFCRunner
from evolution.model_adapter import LlamaCppCPUProvider
from evolution.scheduler import EvolutionScheduler
from evolution.memory_store import MemoryStore
from release_receipt import canonical_json_bytes,canonical_sha256,evaluate_release_receipt
from replay_store import DurableReplayStore
from trust_policy import TrustPolicy,TrustedKeyRecord
sha=lambda b:hashlib.sha256(b).hexdigest()
def save(p,x): p.write_text(json.dumps(x,indent=2,sort_keys=True,default=str))
priv=Ed25519PrivateKey.generate()
pub=priv.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
policy=TrustPolicy("g016-test-only",{"test":TrustedKeyRecord("test",pub,sha(pub),"ephemeral_test",{"g016-local-test"},{"cerberus"})},minimum_speedup_ratio=1.15)
(out/"test_public_key.hex").write_text(pub.hex())
sched=EvolutionScheduler(out/"scheduler")
mem=MemoryStore(out/"memory.db",out/"memory.jsonl")
rep=DurableReplayStore(out/"replay.db")
runner=IntegratedOFCRunner(root,sched,mem,policy,rep,require_production_trust_root=False)
grader=sha((root/"Fenrir-Agent-main/agent/fenrir_redteam_verifier.py").read_bytes())
# This identifies the public oracle specification, not a hidden evaluation dataset.
dataset=sha((grader+":seed=20261128:trials=8").encode())
transfer={"strategy_before":"not_measured","strategy_after":"model_generated","evaluation_dataset_sha256":dataset,"independent_eval_executed":True,"train_eval_separated":False,"equal_budget_control":False,"cross_task_transfer_passed":False}
results=[]
prompts=[
"Write a single Python function reconcile(records, keys) in one python Markdown code block. records is a list of dictionaries, each containing exactly the fields 'key' and 'receipt'. keys is a list of requested key values. Return a LIST, exactly one item for each requested key in its original order. Each item is the receipt of the first record whose 'key' equals that requested value, or None if there is no matching record. Duplicate records must use the first matching record, even if its receipt is None. For example records=[] and keys=[\"a\",\"b\"] must return [None,None]; a record {\"key\":\"x\",\"receipt\":\"R\"} and keys=[\"x\",\"y\"] must return [\"R\",None]. Do not mutate either input. No imports, no external calls. No explanation.",
"Write one python fenced block containing only def reconcile(records, keys). Input records are dictionaries with literal fields 'key' and 'receipt'; requested keys are values, NOT field names. Output is a list with one receipt (or None when missing) per requested key, preserving order. Use first matching record, never overwrite the first match. Handle empty records and repeated requested values: the output length always equals len(keys). Each output position corresponds to one requested value. Use literal fields only. Do not mutate inputs. No imports, no external calls or explanation."
]
for i,prompt in enumerate(prompts,1):
    # Stop after the first Fenrir pass. Second attempt is a public-spec retry, not a heldout gain.
    p=out/("attempt-"+str(i));p.mkdir()
    gen="G016-public-pilot-"+str(i)
    ctx={"repository_id":os.environ["RUN_REPO"],"run_id":os.environ["RUN_ID"],"run_attempt":int(os.environ["RUN_ATTEMPT"]),"job_id":os.environ["RUN_JOB"],"cycle_id":gen,"generation_id":gen,"head_sha":os.environ["RUN_SHA"],"base_sha":"359511facb24effc3f3b5a97033fa1fdf472501c49db1d2278f402a18efc4b5a","task_id":"public-reconcile-smoke","grader_sha":grader,"execution_step_id":str(i)}
    save(p/"local_context.json",ctx)
    def receipt_builder(g,artifact_sha,fenrir):
        now=int(time.time())
        # No benchmark or transfer gain is invented; explicit absence must fail closed.
        body={"schema_version":"1.0","receipt_id":gen+"-receipt","operation_id":gen+"-op",**{k:v for k,v in ctx.items() if k!="execution_step_id"},"artifact_sha256":artifact_sha,"developer_agent_id":"ouroboros","verifier_agent_id":"cerberus","issuer_id":"g016-local-test","key_id":"test","policy_version":policy.policy_version,"policy_sha256":policy.policy_sha256,"evaluation_dataset_sha256":dataset,"transfer_evaluation_sha256":canonical_sha256(transfer),"strategy_before":transfer["strategy_before"],"strategy_after":transfer["strategy_after"],"benchmark_metrics":{"observed_speedup_ratio":None,"min_speedup_ratio":policy.minimum_speedup_ratio},"test_results":{"passed":fenrir["trials"] if fenrir["passed"] else 0,"failed":0 if fenrir["passed"] else 1},"resource_budget":{"max_oracle_ram_mb":256},"issued_at":now,"expires_at":now+900,"nonce":gen+"-nonce"}
        raw=json.dumps({"body":body,"signature":base64.b64encode(priv.sign(canonical_json_bytes(body))).decode()})
        (p/"receipt.json").write_text(raw)
        return raw
    provider=LlamaCppCPUProvider("/runtime/llama-b12868/llama-cli","/runtime/qwen.gguf",expected_binary_sha256="debf88540bae48931a5ce972b2ccca266214be36884771caf18130af8cb1509f",expected_gguf_sha256="74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db",threads=2,timeout_sec=120,evidence_dir=str(p/"model"))
    try:
        result=runner.run_generation_cycle("g016-worker",gen,artifact_path=p/"artifact.py",receipt_builder=receipt_builder,transfer_evaluation=transfer,expected_context=ctx,idempotency_key=gen+"-model",lease_ttl=30,model_provider=provider,prompt=prompt,source_provenance="MODEL_GENERATED")
    except Exception as e:
        result={"final_verdict":"ERROR","error":repr(e)}
    # Test-only and production denial are distinct; this is not an independent production signature.
    if (p/"receipt.json").exists():
        result["production_gate"]=evaluate_release_receipt((p/"receipt.json").read_text(),policy,rep,str(p/"artifact.py"),transfer,ctx,require_production_trust_root=True,require_authoritative_context=True)
    result["replay_count"]=rep.count()
    result["outcome_credit_count"]=rep.outcome_credit_count()
    result["verified_memory_count"]=len(mem.query(category="verified_outcome",fact_type="verified_fact"))
    result["failure_memory_count"]=len(mem.query(category="failure",fact_type="verified_fact"))
    result["effect_state"]=sched.get_effect_status(gen+"-model")
    result["promotion_allowed"]=False
    save(p/"cycle.json",result)
    results.append(result)
    if result.get("fenrir",{}).get("passed"): break
save(out/"INTEGRATION_REPORT.json",{"scope":"public smoke; real model through IntegratedOFCRunner; local ephemeral test trust only; no transfer claim","attempts":results,"actual_process_reports":len(list(out.glob("attempt-*/model/process.json"))),"promotion_allowed":False,"merge_allowed":False})
print(json.dumps({"attempts":[{"verdict":r.get("final_verdict"),"stages":r.get("stages"),"fenrir":r.get("fenrir"),"cerberus":r.get("cerberus"),"verified_memory_count":r.get("verified_memory_count"),"failure_memory_count":r.get("failure_memory_count"),"scheduler_result":r.get("scheduler_result")} for r in results]},default=str))
