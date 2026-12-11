"""Offline verification of R3 review candidate. No network, model or ledger access."""
import hashlib,json,re,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parent
CONTRACT='FINAL_EXECUTION_CONTRACT_R3.json'
PIN='4e8ee2aeef6d586e2307ab046ee382f81f4f8808328dc0d687ca12ca3283d4e0'
SOURCES={'R1':'16257938905b4240c5a1ab039378f6f7072d8b606b87baca48dcc7a362cd4671','R21_SOURCE':'fa6539b1bda4ebb4f11967f2962b031c0ff142e223521a07a67fe16b05c1034d','R2':'772d1e4c29eea574ad697e4651ba8a9e7010944ac356d6bde2eeaa7b9c6824ef','R21':'8ba17e85e6d13dddc9575d5b397ff460924d41c1b5fdf0adde37c0adc441ac3b','R22':'908b99524f21b332d8d1a08b1b47e596bfbb697f0faca95eb529e36c9d9e2560'}
def require(v,code):
    if not v:raise ValueError(code)
def sha(p):
    with Path(p).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()
def digest(v):return hashlib.sha256(canonical(v)).hexdigest()
def path(root,name):
    p=Path(name);require(not p.is_absolute() and '..' not in p.parts,'INVALID_PATH');q=root/p
    require(q.is_file() and not q.is_symlink() and q.resolve().is_relative_to(root.resolve()),'MISSING_OR_UNSAFE_FILE');return q
def verify(root=ROOT):
    root=Path(root);c=json.loads(path(root,CONTRACT).read_text());r=c['runtime'];t=c['target'];reg=c['registration'];require(c['schema']=='ofc.r3.final_execution_contract.review.v1' and c['status']=='FROZEN_REVIEW_ONLY_UNREGISTERED','STATE');require(c['signable_for_inference'] is False and c['deployment_authorized'] is False and c['promotion_status']=='BLOCKED' and c['real_model_calls']==0 and c['operational_approval_consumed'] is False,'EXECUTION_FORBIDDEN');require(reg['state']=='UNREGISTERED' and reg['approver_public_key_spki_sha256'] is None and reg['approval_token_issued'] is False,'REGISTRATION_STATE');require(t['future_execution_commit'] is None,'COMMIT_NOT_FROZEN');require(set(c['sources'])==set(SOURCES),'SOURCE_SET')
    ps={k:path(root,v['path']) for k,v in c['sources'].items()}
    for k,p in ps.items():require(sha(p)==c['sources'][k]['sha256']==SOURCES[k],'SOURCE_DIGEST_'+k)
    a,b,g=(json.loads(ps[k].read_text()) for k in ('R2','R21','R22'))
    require(a['run_id']==48742684252 and a['run_conclusion']=='success' and b['run_id']==48744800480 and b['github_conclusion']=='failure' and g['run_id']==48746510178 and g['github_conclusion']=='success','RUN_BINDING')
    require(c['evidence_runs']['R2']['commit']==a['commit'] and c['evidence_runs']['R21']['commit']==b['head_sha'] and c['evidence_runs']['R22']['commit']==g['commit'] and g['parent_commit']==b['head_sha'],'COMMIT_CHAIN')
    for e in [x['log_result'] for x in a['jobs']]+list(b['build_results'].values()):
        require(e['binary_sha256']==r['binary_sha256']==PIN and e['binary_bytes']==r['binary_bytes']==23524608 and e['binary_executed'] is False and e['real_model_calls']==0 and e['operational_approval_consumed'] is False,'BUILD_RESULT');
        for x,y in [('image','runner_image'),('source_commit','llama_cpp_commit'),('source_tree','source_tree'),('source_epoch','source_epoch'),('args_sha256','build_args_sha256'),('tools_sha256','toolchain_sha256'),('commands_sha256','compile_commands_sha256'),('deps_sha256','direct_deps_sha256')]:require(e[x]==r[y],'BUILD_PIN_'+x)
    d=b['dependency_comparison'];q=b['combined_A'];z=g['results'];require(d['all_observed_dependency_maps_equal'] is True and d['observed_files']==r['observed_files']==1579 and d['relevant_package_count']==r['related_packages']==17 and not d['unresolved_ninja_paths'] and not d['observed_file_differences'] and not d['owner_differences'] and not d['relevant_package_differences'],'DEPENDENCIES')
    for k in ('system_inputs_sha256','source_inputs_sha256','generated_inputs_sha256','relevant_packages_sha256','runtime_closure_sha256','runtime_files'):require(r[k]==d[k],'DEP_PIN_'+k)
    require(digest(r['runtime_files'])==r['runtime_closure_sha256'] and len(r['runtime_files'])==11,'ELF_CLOSURE')
    require(sorted(r['allowed_observed_inventory_sha256'])==sorted([b['package_inventory']['A_sha256'],b['package_inventory']['B_sha256']]),'INVENTORY')
    require(q['binary_pin_match'] and q['preflight_ready'] and q['real_file_and_runtime_dep_isolation']=='PASS' and q['model_not_loaded'] and q['binary_not_executed'] and q['unregistered_runner_blocked_before_cas'] and q['guard_error']=='BRANCH_NOT_ALLOWED' and q['offline_tests_passed']==15 and r['gguf_sha256']==q['gguf_sha256'] and r['gguf_bytes']==q['gguf_bytes'],'COMBINED_EVIDENCE')
    require(g['prior_evidence']['run_id']==b['run_id'] and g['prior_evidence']['qualification_contract_reproduced'] and g['prior_evidence']['qualification_contract_sha256']==c['qualification_contract_sha256'] and g['prior_evidence']['binary_candidate_sha256']==PIN,'REUSED_CONTRACT')
    require(set(z['negative_cases'])=={'MISSING_APPROVAL','APPROVAL_FORGED','APPROVAL_BINDING_MISMATCH','APPROVAL_EXPIRED','RETRY_ATTEMPT_BLOCKED','APPROVAL_LIMIT_INVALID'} and set(z['negative_cases'].values())=={'PASS'} and z['negative_tests_remote_unchanged'] and z['valid_test_approval']=='ACQUIRED' and z['replay']=='APPROVAL_REUSE_BLOCKED' and z['distinct']=='SINGLE_INVOCATION_EXHAUSTED' and z['public_RFC8032_test_vector_only'] and z['final_marker']=='R22_GUARD_ONLY_PASS','GUARD_EVIDENCE')
    require(g['constraints']['real_model_calls']==0 and g['constraints']['operational_approval_consumed'] is False and g['constraints']['promotion_status']=='BLOCKED','GUARD_LIMITS')
    with zipfile.ZipFile(ps['R1']) as f:
        s=json.loads(f.read('deployment_overlay/EXECUTION_AUTHORIZATION_SPEC.json'))
        require(c['integration_lock_sha256']==s['integration_lock_sha256'] and c['harness2_archive_sha256']==s['harness2_archive_sha256'],'BASELINE')
        for k in ('model_id','gguf_sha256','gguf_file','llama_cpp_commit','llama_cpp_tag','prompt_sha256','prompt_text','threads','ctx_size','max_tokens','timeout_sec','max_real_model_calls','max_process_starts','max_cost_minor'):require(s[k]==r[k],'LIMIT_'+k)
        for k in ('remote_ledger_repo','remote_ledger_branch','expected_ledger_initial_head','required_run_attempt'):require(s[k]==t[k],'LEDGER_'+k)
        require(t['repository']==s['execution_repository'],'REPOSITORY')
    require(r['max_cost_minor']==0 and r['max_real_model_calls']==r['max_process_starts']==1 and r['require_bwrap'] is True and r['network_for_model'] is False and r['require_same_runner_final_validation'] is True,'RUNTIME_POLICY')
    require(t['review_build_branch']=='exp/ofc-g285-single-cpu-r3-review-r1' and t['proposed_future_execution_branch']=='exp/ofc-g285-single-cpu-r3-real-r1','BRANCH_POLICY')
    require(set(c['review_code'])=={'r21_test/build.sh','r21_test/audit.py','r21_test/build_review.sh'},'CODE_SET')
    for k,h in c['review_code'].items():require(sha(path(root,k))==h,'CODE_HASH_'+k)
    with zipfile.ZipFile(ps['R21_SOURCE']) as f:
        for k in ('r21_test/build.sh','r21_test/audit.py'):require(path(root,k).read_bytes()==f.read(k),'ORIGINAL_SCRIPT_'+k)
    require(path(root,'r21_test/build_review.sh').read_text()==path(root,'r21_test/build.sh').read_text().replace('exp/ofc-g044-r21-dependency-combined-r1',t['review_build_branch']),'BUILD_RECIPE_CHANGE')
    return c
if __name__=='__main__':
    c=verify();print(json.dumps({'status':'R3_REVIEW_CONTRACT_VERIFIED','contract_sha256':sha(ROOT/CONTRACT),'source_count':len(c['sources']),'signable_for_inference':False,'promotion_status':'BLOCKED'},indent=2))
