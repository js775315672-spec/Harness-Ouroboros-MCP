"""Read-only future runner preflight. Hash actual local files; never run llama-cli, load model or call CAS."""
import argparse,json
from pathlib import Path
from verify_contract import verify,require,sha,digest,ROOT

def compare_observations(r,b,d):
    for obs,pin in [('image','runner_image'),('source_commit','llama_cpp_commit'),('source_tree','source_tree'),('source_epoch','source_epoch'),('args_sha256','build_args_sha256'),('tools_sha256','toolchain_sha256'),('commands_sha256','compile_commands_sha256'),('deps_sha256','direct_deps_sha256'),('binary_sha256','binary_sha256'),('binary_bytes','binary_bytes')]:require(b[obs]==r[pin],'BUILD_DRIFT_'+obs)
    require(b['packages_sha256'] in r['allowed_observed_inventory_sha256'],'UNKNOWN_PACKAGE_INVENTORY')
    require(d['inventory_sha256']==b['packages_sha256'],'INVENTORY_BINDING')
    for k in ['system_inputs_sha256','source_inputs_sha256','generated_inputs_sha256','relevant_packages_sha256','runtime_closure_sha256','runtime_files','binary_sha256','binary_bytes','observed_files','unresolved_count']:require(d[k]==r[k],'DEPENDENCY_DRIFT_'+k)
    require(d['relevant_package_count']==r['related_packages'] and digest(d['runtime_files'])==r['runtime_closure_sha256'],'RUNTIME_CLOSURE')
    require(b['binary_executed'] is False and b['real_model_calls']==0 and b['operational_approval_consumed'] is False and d['binary_executed'] is False and d['real_model_calls']==0,'OBSERVATION_LIMIT')
def verify_local(binary,gguf,build_result,dep_summary,root=ROOT):
    c=verify(root);r=c['runtime'];compare_observations(r,build_result,dep_summary)
    for p,h,n in [(Path(binary),r['binary_sha256'],r['binary_bytes']),(Path(gguf),r['gguf_sha256'],r['gguf_bytes'])]:require(p.is_file() and p.stat().st_size==n and sha(p)==h,'FILE_PIN_MISMATCH')
    for name,h in r['runtime_files'].items():require(Path(name).is_file() and sha(name)==h,'RUNTIME_FILE_DRIFT:'+name)
    return {'status':'LOCAL_BYTE_PINS_PASS_REVIEW_ONLY','real_model_calls':0,'operational_approval_consumed':False,'signable_for_inference':False,'promotion_status':'BLOCKED'}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--binary',required=True);p.add_argument('--gguf',required=True);p.add_argument('--build-result-json',required=True);p.add_argument('--dependency-summary-json',required=True);a=p.parse_args();print(json.dumps(verify_local(a.binary,a.gguf,json.loads(Path(a.build_result_json).read_text()),json.loads(Path(a.dependency_summary_json).read_text())),indent=2))
