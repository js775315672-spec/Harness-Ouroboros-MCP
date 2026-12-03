"""ME12 stage 1: real public reconcile control pilot, no independent heldout or promotion."""
import os,sys,pathlib,json,hashlib,time,base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
root=pathlib.Path("/work/source");out=pathlib.Path("/out")
for rel in ("src","Harness-Ouroboros-MCP-main","Cerberus-main/agent","Fenrir-Agent-main/agent"):sys.path.insert(0,str(root/rel))
from task_spec import reconcile_public_pilot_spec
from model_router import load_registry,plan_adaptive
from persistent_router_state import PersistentBudgetStore
from evolution.integrated_runner import IntegratedOFCRunner
from evolution.model_adapter import LlamaCppCPUProvider
from evolution.scheduler import EvolutionScheduler
from evolution.memory_store import MemoryStore
from release_receipt import canonical_json_bytes,canonical_sha256
from replay_store import DurableReplayStore
from trust_policy import TrustPolicy,TrustedKeyRecord
sha=lambda b:hashlib.sha256(b).hexdigest()
def save(p,x):p.write_text(json.dumps(x,indent=2,sort_keys=True,default=str))
models={k:v for k,v in load_registry(root/"MODEL_REGISTRY.json").items() if k in ("q35-2","q35-4")}
assert len(models)==2
priv=Ed25519PrivateKey.generate();pub=priv.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
policy=TrustPolicy("me12-public-test",{"test":TrustedKeyRecord("test",pub,sha(pub),"ephemeral_test",{"me12-local-test"},{"cerberus"})},minimum_speedup_ratio=1.15)
(out/"test_public_key.hex").write_text(pub.hex())
scheduler=EvolutionScheduler(out/"scheduler");mem=MemoryStore(out/"memory.db",out/"memory.jsonl");rep=DurableReplayStore(out/"replay.db")
runner=IntegratedOFCRunner(root,scheduler,mem,policy,rep,require_production_trust_root=False)
grader=sha((root/"Fenrir-Agent-main/agent/fenrir_redteam_verifier.py").read_bytes())
dataset=sha((grader+":seed=20261128:trials=8").encode())
spec=reconcile_public_pilot_spec()
# Fully specified common public contract. No heldout claim. Guided condition
# is intentionally separate and identical across all policies.
direct="Return one Python fenced code block containing only def reconcile(records, keys): . records contains dictionaries with literal fields key and receipt. Return a list with one item for each requested key in its original order: the first matching receipt or None if absent. Empty records yield one None per requested key. Duplicate records use the first match even if its receipt is None. Do not mutate either input. No imports or builtins such as len, any, next, enumerate. Pure dictionary and list operations only. No examples or top-level statements."
guided=direct+" Build a first-seen dictionary by scanning records; only insert if key absent. Then look up each requested key in order."
cycles=[];stop=False
def checkpoint():
    save(out/"STAGE1_REPORT.json",{"scope":"DEV_PUBLIC reconcile only, not independent role evaluation","planned":12,"terminal_public_cycles":sum(x["completed"] for x in cycles),"cycles":cycles,"actual_successful_process_outputs":sum(a.get("process_evidence_ok",False) for c in cycles for a in c["attempts"]),"verified_outcomes":len(mem.query(category="verified_outcome",fact_type="verified_fact")),"replay_count":rep.count(),"outcome_credit_count":rep.outcome_credit_count(),"promotion_allowed":False,"merge_allowed":False})
for i in range(12):
    pol=("R1","R2","R3")[i%3]; prompt=direct if (i//3)%2==0 else guided
    cid="ME12-public-"+str(i+1);d=out/cid;d.mkdir()
    budget=PersistentBudgetStore(d/"budget.db",ram_mib=8192,calls=2,tokens=1024,wall_sec=240)
    attempted=[];failure=None;records=[];completed=False
    for j in range(2):
        mid=plan_adaptive(models,budget,spec,policy=pol,attempted=tuple(attempted),failure_kind=failure)
        if mid is None:break
        attempted.append(mid); gen=cid+"-"+str(j+1);eid=gen+"-model";p=d/str(j+1);p.mkdir()
        ctx={"repository_id":os.environ["RUN_REPO"],"run_id":os.environ["RUN_ID"],"run_attempt":int(os.environ["RUN_ATTEMPT"]),"job_id":os.environ["RUN_JOB"],"cycle_id":cid,"generation_id":gen,"head_sha":os.environ["RUN_SHA"],"base_sha":"83733773283b3081e3cabb2e939ca65e6765fb40","task_id":spec.task_id,"grader_sha":grader,"execution_step_id":gen}
        transfer={"strategy_before":"not_measured","strategy_after":"model_generated","evaluation_dataset_sha256":dataset,"independent_eval_executed":False,"train_eval_separated":False,"equal_budget_control":False,"cross_task_transfer_passed":False}
        save(p/"context.json",ctx)
        def builder(g,a,f):
            now=int(time.time());body={"schema_version":"1.0","receipt_id":gen+"-receipt","operation_id":gen+"-op",**{k:v for k,v in ctx.items() if k!="execution_step_id"},"artifact_sha256":a,"developer_agent_id":"ouroboros","verifier_agent_id":"cerberus","issuer_id":"me12-local-test","key_id":"test","policy_version":policy.policy_version,"policy_sha256":policy.policy_sha256,"evaluation_dataset_sha256":dataset,"transfer_evaluation_sha256":canonical_sha256(transfer),"strategy_before":transfer["strategy_before"],"strategy_after":transfer["strategy_after"],"benchmark_metrics":{"observed_speedup_ratio":None,"min_speedup_ratio":policy.minimum_speedup_ratio},"test_results":{"passed":f["trials"] if f["passed"] else 0,"failed":0 if f["passed"] else 1},"resource_budget":{"max_oracle_ram_mb":256},"issued_at":now,"expires_at":now+900,"nonce":gen+"-nonce"}
            raw=json.dumps({"body":body,"signature":base64.b64encode(priv.sign(canonical_json_bytes(body))).decode()});(p/"receipt.json").write_text(raw);return raw
        def hook(stage,info):
            if stage=="after_reserve_effect":
                active=scheduler._active_run_context
                scheduler.assert_active_ownership("me12",active["fencing_token"])
                if not budget.reserve(models[mid].ram_mib,mid,eid,tokens=512,wall=120):raise RuntimeError("persistent budget reservation denied")
        provider=LlamaCppCPUProvider("/runtime/llama-b12868/llama-cli","/runtime/"+mid+".gguf",expected_binary_sha256="debf88540bae48931a5ce972b2ccca266214be36884771caf18130af8cb1509f",expected_gguf_sha256=models[mid].sha256,threads=2,timeout_sec=120,evidence_dir=str(p/"model"),reasoning_off=True)
        try:res=runner.run_generation_cycle("me12",gen,artifact_path=p/"artifact.py",receipt_builder=builder,transfer_evaluation=transfer,expected_context=ctx,idempotency_key=eid,lease_ttl=180,model_provider=provider,prompt=prompt,source_provenance="MODEL_GENERATED",fault_hook=hook)
        except Exception as e:res={"error":repr(e)}
        eff=scheduler.get_effect_status(eid);status=eff.get("status") if eff else None
        process=p/"model/process.json";raw=p/"model/raw_output.txt"
        meta=json.loads(process.read_text()) if process.exists() else {}; raw_sha=sha(raw.read_bytes()) if raw.exists() else None
        ok=meta.get("returncode")==0 and bool(raw_sha) and meta.get("gguf_sha256")==models[mid].sha256
        terminal=ok and status in ("EFFECT_COMPLETED_EXTRACTION_FAILED","EFFECT_COMPLETED_QUALITY_FAILED","EFFECT_COMPLETED_VERIFICATION_PENDING","CONFIRMED") and eff.get("receipt_digest")==raw_sha
        if terminal:budget.finish(eid,status)
        # Reopen durable state without resetting the original limits.
        budget=PersistentBudgetStore(d/"budget.db")
        row={"model":mid,"effect":eff,"result":res,"process_evidence_ok":ok,"raw_sha256":raw_sha,"process":meta,"terminal":terminal,"budget_after":budget.snapshot()}
        save(p/"result.json",row);records.append(row)
        if not terminal:stop=True;break
        completed=True
        verdict=res.get("final_verdict")
        if verdict=="BLOCKED_EXTRACTION":failure="OUTPUT_CONTRACT_FAILURE"
        elif verdict=="BLOCKED_FENRIR":failure="ALGORITHM_FAILURE"
        else:break
        if pol!="R3":break
    cycles.append({"id":cid,"policy":pol,"prompt_kind":"direct" if prompt==direct else "guided","attempts":records,"completed":completed and not stop and bool(records),"quality_pass":any(a["result"].get("fenrir",{}).get("passed") for a in records)})
    checkpoint();print(cid,pol,cycles[-1]["completed"],[(a["model"],a["result"].get("final_verdict"),a["terminal"]) for a in records],flush=True)
    if stop:break
checkpoint()
