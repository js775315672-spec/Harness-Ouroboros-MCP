"""No-inference combined runtime qualification; never activate or invoke model workflow."""
import hashlib, json, os, sys, subprocess, tempfile, unittest, base64, urllib.request
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
root=Path(os.environ['QUAL_ROOT']); over=root/'deployment_overlay'; sys.path.insert(0,str(over))
from harness2.real_qwen_worker import RealQwenWorker
from harness2.single_invocation_runner import run_single_cpu_inference
from harness2.single_invocation_guard import (SingleInvocationGuard, SingleInvocationError, GitHubRemoteLedgerClient, compute_contract_sha256, compute_execution_target_sha256, issue_pre_run_authorization)
from harness2.os_isolation import OSIsolationProbe

def check(ok, message):
    if not ok: raise RuntimeError(message)
def digest(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def show(event, **kw):print(json.dumps({'event':event,**kw},sort_keys=True),flush=True)
spec=json.loads((over/'EXECUTION_AUTHORIZATION_SPEC.json').read_text()); binary=Path(os.environ['QUAL_BINARY']); model=Path(os.environ['QUAL_MODEL']); actual=digest(binary); expected=spec['expected_binary_sha256']; gguf=digest(model)
check(gguf==spec['gguf_sha256'],'GGUF_PIN_MISMATCH'); check(spec['registration_state']=='UNREGISTERED' and spec['approver_public_key_spki_sha256'] is None,'PRODUCTION_REGISTRATION_FORBIDDEN')
check(compute_contract_sha256(over)==(root/'qualification_contract.sha256').read_text().strip(),'QUALIFICATION_CONTRACT_HASH_MISMATCH')
check(expected=='4e8ee2aeef6d586e2307ab046ee382f81f4f8808328dc0d687ca12ca3283d4e0' and actual==expected,'R2_BINARY_PIN_MISMATCH')
check(digest(over/'OFC_INTEGRATION_LOCK.json')==spec['integration_lock_sha256'],'LOCK_HASH_MISMATCH')
show('COMBINED_HASHES',binary_sha256=actual,expected_binary_sha256=expected,binary_pin_match=actual==expected,gguf_sha256=gguf,gguf_bytes=model.stat().st_size,binary_bytes=binary.stat().st_size)
worker=RealQwenWorker(binary_path=str(binary),expected_binary_sha256=expected,gguf_path=model,expected_gguf_sha256=gguf,real_model_approved=True,threads=2,ctx_size=1024,max_tokens=128,timeout_sec=180)
probe=OSIsolationProbe.inspect(); check(probe['bwrap']['supported'],'R1_PROBE_UNAVAILABLE');show('R1_OS_PROBE',bwrap=probe['bwrap'])
pf=worker.preflight();check(pf.get('ready') is (actual==expected),'PIN_POLICY_NOT_ENFORCED');show('R1_STRICT_PREFLIGHT',ready=pf.get('ready'),reason=pf.get('reason_code'))
# Real binary and GGUF mounts; substitute only the entrypoint, never launch llama-cli.
with tempfile.TemporaryDirectory() as tmp:
    ws=Path(tmp)/'ws';ws.mkdir();sent=Path(tmp)/'host-only';sent.write_text('inert host-only sentinel')
    cmd,mode=worker._build_isolated_command(binary,model,ws,'TEST ONLY - DO NOT EXECUTE MODEL')
    ix=cmd.index('/opt/ofc/llama-cli',cmd.index('--tmpfs')+2)
    check(cmd[ix]=='/opt/ofc/llama-cli' and '--clearenv' in cmd and '--die-with-parent' in cmd,'R1_COMMAND_POLICY')
    code='''import os, sys, hashlib, errno, json
from pathlib import Path
def ck(ok, msg):
    if not ok: raise RuntimeError(msg)
def sha(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
ck(os.readlink('/proc/self/ns/pid')!=sys.argv[1],'PID')
ck(os.readlink('/proc/self/ns/net')!=sys.argv[2],'NET')
ck(set(x.split(':',1)[0].strip() for x in Path('/proc/net/dev').read_text().splitlines()[2:] if ':' in x)<={'lo'},'EXTERNAL_NET')
ck(not Path(sys.argv[3]).exists(),'HOST_PATH_VISIBLE')
ck('OFC_TEST_CANARY' not in os.environ,'PARENT_ENV_LEAK')
for p,h in zip(('/opt/ofc/llama-cli','/opt/ofc/model.gguf'),sys.argv[4:6]):
    ck(sha(p)==h,'MOUNT_HASH')
    try: fd=os.open(p,os.O_WRONLY)
    except OSError as e: ck(e.errno in (errno.EROFS,errno.EACCES,errno.EPERM),'WRONG_WRITE_ERROR')
    else: os.close(fd); raise RuntimeError('MOUNT_WRITABLE')
for lib,h in json.loads(sys.argv[6]).items():
    ck(sha(lib)==h,'RUNTIME_DEP_HASH:'+lib)
Path('/ws/probe').write_text('ok');print('ACTUAL_BINARY_GGUF_MOUNTS_PASS')'''
    env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','OFC_TEST_CANARY':'inert-test-only'}
    p=subprocess.run(cmd[:ix]+['/usr/bin/python3','-I','-B','-c',code,os.readlink('/proc/self/ns/pid'),os.readlink('/proc/self/ns/net'),str(sent),actual,gguf,json.dumps(json.loads(Path('/tmp/ofc-r2-deterministic-v1/r21_dependencies.json').read_text())['runtime_files'])],env=env,capture_output=True,text=True,timeout=60)
    check(p.returncode==0 and 'ACTUAL_BINARY_GGUF_MOUNTS_PASS' in p.stdout and (ws/'probe').read_text()=='ok','MOUNT_PROBE_FAILED:'+p.stderr[-500:]); check(digest(binary)==actual and digest(model)==gguf,'MOUNT_CHANGED')
    show('R21_REAL_FILE_AND_RUNTIME_DEP_ISOLATION_PASS',mode=mode,model_not_loaded=True,binary_not_executed=True,parent_env_hidden=True)
# Production runner unregistered rejection, actual paths; no network client/operational approval.
class NoWrites:
    def acquire_atomic_cas(self,**kwargs):raise AssertionError('CAS_FORBIDDEN')
    def finalize(self,**kwargs):raise AssertionError('CAS_FORBIDDEN')
with tempfile.TemporaryDirectory() as tmp, patch.object(RealQwenWorker,'infer',side_effect=AssertionError('MODEL_FORBIDDEN')):
    try:run_single_cpu_inference(spec_path=over/'EXECUTION_AUTHORIZATION_SPEC.json',registry_path=over/'MODEL_REGISTRY.json',binary_path=binary,binary_sha256=actual,gguf_path=model,llama_cpp_commit=spec['llama_cpp_commit'],branch_name=spec['target_branch'],approval_token=None,approver_public_key_pem=None,contract_sha256=compute_contract_sha256(over),runtime_run_id='TEST_ONLY_UNREGISTERED',lock_db_path=Path(tmp)/'lock.db',remote_ledger=NoWrites(),out_dir=Path(tmp)/'out')
    except SingleInvocationError as e:check(e.code=='APPROVER_NOT_REGISTERED','WRONG_REJECTION:'+e.code)
    else:raise RuntimeError('UNREGISTERED_RUNNER_ACCEPTED')
show('UNREGISTERED_RUNNER_BLOCKED_BEFORE_CAS')
# Re-run frozen tests: published RFC test vector, no operational key.
p=subprocess.run([sys.executable,'-B',str(root/'test_preparation.py')],cwd=root,capture_output=True,text=True,timeout=120);print(p.stdout,p.stderr,flush=True);check(p.returncode==0 and 'Ran 15 tests' in p.stderr,'R1_OFFLINE_TESTS_FAILED')
show('R1_OFFLINE_TESTS_PASS',tests=15)
# Remote guard is separate script/step so no credential used by build or isolation.
show('R21_COMBINED_COMPONENT_TESTS_COMPLETE',binary_pin_match=actual==expected,real_model_calls=0,operational_approval_consumed=False,promotion_status='BLOCKED')
(root/'binary_pin_match.txt').write_text('true' if actual==expected else 'false')
