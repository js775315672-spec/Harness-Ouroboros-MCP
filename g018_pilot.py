import os,sys,pathlib,json,hashlib,time,base64,subprocess
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
root=pathlib.Path("/work/source"); out=pathlib.Path("/out")
sha=lambda b:hashlib.sha256(b).hexdigest()
def save(p,x): p.write_text(json.dumps(x,indent=2,sort_keys=True,default=str))
binary="/runtime/llama-b12868/llama-cli"
binhash="debf88540bae48931a5ce972b2ccca266214be36884771caf18130af8cb1509f"
# Original Gemini harness, exactly five public prompt variants; no hidden evaluation.
cmd=[sys.executable,"-B",str(root/"runner/run_model_comparison.py"),"--workspace",str(root),"--binary",binary,"--binary-sha256",binhash,"--models-json","/runtime/models.json","--prompts-dir",str(root/"runner/prompts"),"--out",str(out/"comparison"),"--threads","2","--timeout","120"]
proc=subprocess.run(cmd,timeout=750)
if proc.returncode: raise SystemExit(proc.returncode)
report=json.loads((out/"comparison/MODEL_COMPARISON.json").read_text())
m=report["models"][0];passed=[x for x in m["runs"] if x["fenrir_passed"]]
if not passed:
    save(out/"INTEGRATION_REPORT.json",{"status":"NO_FENRIR_PASS","promotion_allowed":False,"merge_allowed":False})
    raise SystemExit(0)
for path in ("Harness-Ouroboros-MCP-main","Cerberus-main/agent","Fenrir-Agent-main/agent"):
    sys.path.insert(0,str(root/path))
from evolution.integrated_runner import IntegratedOFCRunner
from evolution.model_adapter import LlamaCppCPUProvider
from evolution.scheduler import EvolutionScheduler
from evolution.memory_store import MemoryStore
from release_receipt import canonical_json_bytes,canonical_sha256,evaluate_release_receipt
from replay_store import DurableReplayStore
from trust_policy import TrustPolicy,TrustedKeyRecord
p=out/"cycle";p.mkdir()
first=passed[0]; group=first["group"]
prompt=(root/"runner/prompts"/(group+".txt")).read_text()
original=(out/"comparison"/m["model"]/group/"candidate.txt").read_bytes()
assert sha(original)==first["candidate_sha256"]
# One new real inference, not a fabricated replay. Compare exact output hash.
priv=Ed25519PrivateKey.generate()
pub=priv.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
pol=TrustPolicy("g018-test-only",{"test":TrustedKeyRecord("test",pub,sha(pub),"ephemeral_test",{"g018-local-test"},{"cerberus"})},minimum_speedup_ratio=1.15)
(p/"test_public_key.hex").write_text(pub.hex())
sched=EvolutionScheduler(p/"scheduler")
mem=MemoryStore(p/"memory.db",p/"memory.jsonl")
rep=DurableReplayStore(p/"replay.db")
runner=IntegratedOFCRunner(root,sched,mem,pol,rep,require_production_trust_root=False)
grader=sha((root/"Fenrir-Agent-main/agent/fenrir_redteam_verifier.py").read_bytes())
dataset=sha((grader+":seed=20261128:trials=8").encode())
gen="G018-"+m["model"]+"-public"
ctx={"repository_id":os.environ["RUN_REPO"],"run_id":os.environ["RUN_ID"],"run_attempt":int(os.environ["RUN_ATTEMPT"]),"job_id":os.environ["RUN_JOB"],"cycle_id":gen,"generation_id":gen,"head_sha":os.environ["RUN_SHA"],"base_sha":"8fa42f37ae4813932ff211e9a8d023f05841e909","task_id":"public-reconcile-smoke","grader_sha":grader,"execution_step_id":"integrated-1"}
save(p/"local_context.json",ctx)
transfer={"strategy_before":"not_measured","strategy_after":"model_generated","evaluation_dataset_sha256":dataset,"independent_eval_executed":True,"train_eval_separated":False,"equal_budget_control":False,"cross_task_transfer_passed":False}
def builder(g,a,f):
    now=int(time.time())
    body={"schema_version":"1.0","receipt_id":gen+"-receipt","operation_id":gen+"-op",**{k:v for k,v in ctx.items() if k!="execution_step_id"},"artifact_sha256":a,"developer_agent_id":"ouroboros","verifier_agent_id":"cerberus","issuer_id":"g018-local-test","key_id":"test","policy_version":pol.policy_version,"policy_sha256":pol.policy_sha256,"evaluation_dataset_sha256":dataset,"transfer_evaluation_sha256":canonical_sha256(transfer),"strategy_before":transfer["strategy_before"],"strategy_after":transfer["strategy_after"],"benchmark_metrics":{"observed_speedup_ratio":None,"min_speedup_ratio":pol.minimum_speedup_ratio},"test_results":{"passed":f["trials"] if f["passed"] else 0,"failed":0 if f["passed"] else 1},"resource_budget":{"max_oracle_ram_mb":256},"issued_at":now,"expires_at":now+900,"nonce":gen+"-nonce"}
    raw=json.dumps({"body":body,"signature":base64.b64encode(priv.sign(canonical_json_bytes(body))).decode()})
    (p/"receipt.json").write_text(raw)
    return raw
provider=LlamaCppCPUProvider(binary,"/runtime/qwen.gguf",expected_binary_sha256=binhash,expected_gguf_sha256=os.environ["MODEL_SHA"],threads=2,timeout_sec=120,evidence_dir=str(p/"model"))
res=runner.run_generation_cycle("g018-worker",gen,artifact_path=p/"artifact.py",receipt_builder=builder,transfer_evaluation=transfer,expected_context=ctx,idempotency_key=gen+"-model",lease_ttl=180,model_provider=provider,prompt=prompt,source_provenance="MODEL_GENERATED")
if (p/"receipt.json").exists():
    res["production_gate"]=evaluate_release_receipt((p/"receipt.json").read_text(),pol,rep,str(p/"artifact.py"),transfer,ctx,require_production_trust_root=True,require_authoritative_context=True)
res.update({"comparison_group":group,"comparison_candidate_sha256":sha(original),"candidate_exact_match":(p/"artifact.py").is_file() and (p/"artifact.py").read_bytes()==original,"replay_count":rep.count(),"outcome_credit_count":rep.outcome_credit_count(),"verified_outcomes":len(mem.query(category="verified_outcome",fact_type="verified_fact")),"failure_memory_count":len(mem.query(category="failure",fact_type="verified_fact")),"effect_state":sched.get_effect_status(gen+"-model"),"promotion_allowed":False,"merge_allowed":False,"scope":"public pilot; ephemeral local test trust; no measured transfer or production approval"})
save(out/"INTEGRATION_REPORT.json",res)
print(json.dumps(res,default=str))
