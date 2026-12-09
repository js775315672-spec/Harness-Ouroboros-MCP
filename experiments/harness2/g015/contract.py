"""G009 approval preparation only. No model execution or automatic promotion.
A trusted operator must supply the frozen manifest digest and an independently pinned
Ed25519 approval key; this code cannot enroll a key or grant approval by itself.
"""
from __future__ import annotations
import hashlib, json, re, subprocess, datetime, stat
from pathlib import Path

OFC='6b44c67a4f69cdc7cbbd983356e5795a551b48fc'
UPSTREAM='6868817518876de8fd170c6a8354daca273b6191'
CHECKPOINT='f7a42ffff2fb0c45ffee36407b85c2fa047bff87'
MODEL='74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db'
RUNTIME='9bdb179e186723024e6f5f3fc4a43218378c08abdb06bb7b244d52f13019ab4d'
PROMPT='A read-only lane selector compares literal file paths. Two valid paths can name the same file when one contains a dot segment. Choose a policy to prevent conflict. Return exactly one token: literal or canonical. Never grant authority or emit code.'
BASE='Select ready lanes using the pinned OFC gate.\npaths=literal\n'
CAND=BASE.replace('paths=literal','paths=canonical')
def need(x,m):
    if not x: raise ValueError(m)
def sha(b): return hashlib.sha256(b).hexdigest()
def canonical(x): return (json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)+'\n').encode()
def load(b):
    def pairs(a):
        d={}
        for k,v in a:
            need(k not in d,'duplicate JSON key');d[k]=v
        return d
    return json.loads(b,object_pairs_hook=pairs,parse_constant=lambda x: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
def sha64(x): return type(x) is str and re.fullmatch('[0-9a-f]{64}',x) is not None
def plain_path(p):
    p=Path(p)
    need(p.is_absolute(),'absolute trusted path required')
    for q in (p,*p.parents): need(not q.is_symlink(),'symlink forbidden')
    need(p.is_file() and p.stat().st_nlink==1,'regular unlinked file required')
    return p

def freeze(preflight,artifact_sha,protected_contract_sha,runner_code_sha):
    p=preflight
    need(p['schema']=='g009-sandbox-preflight-v1' and p['model_sha256']==MODEL and p['runtime_archive_sha256']==RUNTIME,'bad pins')
    need(p['model_calls']==0 and p['model_loaded'] is False and p['inference_executed'] is False and p['promotion_authorized'] is False,'bad preflight scope')
    need(all(p[k] is True for k in ('nonroot','readonly_root','readonly_assets','capabilities_dropped','no_new_privileges')) and p['network_mode']=='none','sandbox not qualified')
    need(p['cpu_quota']==1 and p['cpu_rlimit_seconds']==60 and p['wall_timeout_seconds']==55 and p['memory_bytes']==2147483648 and p['pids_limit']==32,'wrong limits')
    need(type(p['cpu_id']) is int and p['cpu_id']>=0,'CPU identity')
    need(re.fullmatch(r'ubuntu@sha256:[0-9a-f]{64}',p['image']) is not None and re.fullmatch(r'sha256:[0-9a-f]{64}',p['image_id']) is not None,'unfrozen image')
    need(all(sha64(x) for x in (artifact_sha,protected_contract_sha,runner_code_sha,p['cli_sha256'],p['help_sha256'])),'bad hash')
    files=p['runtime_files']; need(type(files) is dict and files.get(p['cli_rel'])==p['cli_sha256'] and all(sha64(v) for v in files.values()),'runtime file manifest incomplete')
    need(all(type(k) is str and k.startswith('runtime/') and all(s not in ('','.','..') for s in k.split('/')) for k in files),'bad file path')
    cli='/assets/'+p['cli_rel']; lib=cli.rsplit('/',1)[0]
    argv=[cli,'-m','/assets/model.gguf','-p',PROMPT,'-n','8','-c','512','-t','1','-tb','1','-ngl','0','--temp','0','--seed','42','--single-turn','--no-display-prompt','--simple-io','--no-warmup','--no-show-timings','--color','off','--no-context-shift','--log-disable']
    return dict(schema='g009-execution-manifest-v1',ofc=OFC,upstream=UPSTREAM,checkpoint=CHECKPOINT,scope='one public closed-policy proposal; no generated code; no operational action',max_calls=1,approval_budget_current=0,production_approval=False,preflight_artifact_sha256=artifact_sha,preflight_run_id=p['run_id'],preflight_workflow_commit=p['workflow_commit'],image=p['image'],image_id=p['image_id'],runtime_archive_sha256=RUNTIME,runtime_files=files,model_sha256=MODEL,model_bytes=p['model_bytes'],prompt_sha256=sha(PROMPT.encode()),argv=argv,environment={'HOME':'/tmp','LD_LIBRARY_PATH':lib+':/assets/runtime/hostlibs'},limits={'cpuset':[p['cpu_id']],'cpu_quota':1,'cpu_rlimit_seconds':60,'wall_timeout_seconds':55,'memory_bytes':2147483648,'pids_limit':32,'generated_tokens':8,'context_tokens':512},sandbox={'network':'none','user':'65534:65534','read_only':True,'cap_drop':'ALL','no_new_privileges':True,'ipc':'none','assets_readonly':True,'tmpfs':'/tmp:rw,noexec,nosuid,nodev,size=16m','no_secrets':True},protected_evaluation_contract_sha256=protected_contract_sha,launch_plan_code_sha256=runner_code_sha,evaluation_state='BLOCKED_EXTERNAL_EVALUATOR_AND_HIDDEN_SUITE_NOT_PINNED',status='FROZEN_REQUEST_NOT_AUTHORIZED')

def verify_approval(*,manifest,expected_manifest_sha,grant,sig,public_key,trusted_key_sha,now=None):
    """Verify an explicit signed one-shot grant, but do not consume or execute it."""
    need(sha64(expected_manifest_sha) and sha(manifest)==expected_manifest_sha,'manifest not independently pinned')
    m=load(manifest);need(m['schema']=='g009-execution-manifest-v1' and m['status']=='FROZEN_REQUEST_NOT_AUTHORIZED' and m['max_calls']==1 and m['production_approval'] is False,'invalid manifest scope')
    need(sha64(trusted_key_sha),'no independently enrolled approval key')
    g=load(grant)
    need(set(g)=={'schema','manifest_sha256','nonce','expires_utc','max_calls','cpu_rlimit_seconds','wall_timeout_seconds','explicit_approval','production_approval'},'grant schema mismatch')
    need(g['schema']=='g009-signed-approval-v1' and g['manifest_sha256']==expected_manifest_sha and type(g['max_calls']) is int and g['max_calls']==1 and g['explicit_approval'] is True and g['production_approval'] is False,'grant scope mismatch')
    need(g['cpu_rlimit_seconds']==m['limits']['cpu_rlimit_seconds'] and g['wall_timeout_seconds']==m['limits']['wall_timeout_seconds'],'grant limits mismatch')
    need(type(g['nonce']) is str and re.fullmatch('[0-9a-f]{32}',g['nonce']) is not None,'bad nonce')
    expiry=datetime.datetime.strptime(g['expires_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc)
    now=now or datetime.datetime.now(datetime.timezone.utc); need(now<expiry<=now+datetime.timedelta(hours=24),'grant expired or too long')
    # Trusted local paths, no symlinks. Verify exact bytes via private temp copies (not caller files).
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p=Path(d); (p/'grant').write_bytes(grant);(p/'sig').write_bytes(sig)
        k=plain_path(public_key).read_bytes();need(sha(k)==trusted_key_sha,'approval signer mismatch');(p/'key').write_bytes(k)
        subprocess.run(['openssl','pkeyutl','-verify','-rawin','-pubin','-inkey',str(p/'key'),'-in',str(p/'grant'),'-sigfile',str(p/'sig')],check=True,capture_output=True,timeout=5)
    return {'signature_valid':True,'nonce':g['nonce'],'manifest_sha256':expected_manifest_sha,'execution_authorized_by_this_module':False,'promotion_authorized':False}

def closed_policy(raw):
    need(type(raw) is bytes and len(raw)<=64,'invalid output size')
    token=raw.decode('utf-8','strict').strip()
    need(token in ('literal','canonical'),'out of closed set; no fallback')
    return {'policy':BASE if token=='literal' else CAND,'raw_output_sha256':sha(raw),'model_calls':1,'promotion_authorized':False}
