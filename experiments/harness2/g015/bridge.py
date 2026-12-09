"""G013 candidate: signed run binding + create-only remote reservation + G010 runner.
Not deployed for inference. Requires trusted GitHub workflow/admin and external enrollment.
No retry on an ambiguous reservation. Broker credentials never enter the model container.
"""
import datetime as dt, hashlib, json, os, re, urllib.request, urllib.error
from pathlib import Path
import runner as r
import contract as c

REPO='js775315672-spec/Harness-Ouroboros-MCP'
REF='refs/heads/experiment/harness2-cycle01-consumed'
FIELDS={'schema','manifest_sha256','grant_sha256','repository','workflow_sha','workflow_ref','run_id','run_attempt','lease_ref','bridge_sha256','runner_sha256','evaluation_execution_sha256','expires_utc','production_approval'}

def context(env):
    keys=('GITHUB_REPOSITORY','GITHUB_SHA','GITHUB_WORKFLOW_REF','GITHUB_RUN_ID','GITHUB_RUN_ATTEMPT')
    x={k:env.get(k) for k in keys}
    r.need(x['GITHUB_REPOSITORY']==REPO and x['GITHUB_RUN_ATTEMPT']=='1','wrong repository or retry')
    r.need(isinstance(x['GITHUB_SHA'],str) and re.fullmatch('[0-9a-f]{40}',x['GITHUB_SHA']),'workflow SHA')
    r.need(isinstance(x['GITHUB_RUN_ID'],str) and re.fullmatch('[1-9][0-9]*',x['GITHUB_RUN_ID']),'run ID')
    r.need(x['GITHUB_WORKFLOW_REF']==REPO+'/.github/workflows/harness2-cycle01.yml@refs/heads/experiment/harness2-cycle01','workflow ref')
    return x

def bind(*,final,final_pin,grant,grant_sig,approval_key,trust,binding,binding_sig,evaluation_execution,evaluation_sig,evaluator_key,env,now=None):
    # G010 verifies the signed grant and external trust binding first.
    g=r.grant_check(final,final_pin,grant,grant_sig,approval_key,trust,now=now)
    x=context(env); t=r.strict(trust,r.TRUST_FIELDS)
    b=r.strict(binding,FIELDS)
    # The separate evaluator commits to execution conditions without revealing hidden inputs.
    e=r.strict(evaluation_execution,{'schema','manifest_sha256','protected_commitment_sha256','runner_image_digest','cpu_affinity','cpu_seconds','cache_protocol_sha256','production_approval'})
    f=c.load(final)
    r.need(e['schema']=='g013-evaluation-execution-v1' and e['manifest_sha256']==final_pin and e['protected_commitment_sha256']==f['protected_commitment_sha256'] and e['runner_image_digest']==f['protected_commitments']['evaluation_image_digest'] and e['cpu_affinity']==[0] and type(e['cpu_affinity'][0]) is int and type(e['cpu_seconds']) is int and e['cpu_seconds']==60 and r.pins(e['cache_protocol_sha256']) and e['production_approval'] is False,'evaluation execution commitment mismatch')
    r.verify_sig(evaluation_execution,evaluation_sig,evaluator_key,t['evaluator_key_sha256'])
    want=dict(schema='g013-signed-run-binding-v1',manifest_sha256=final_pin,grant_sha256=r.sha(grant),repository=REPO,workflow_sha=x['GITHUB_SHA'],workflow_ref=x['GITHUB_WORKFLOW_REF'],run_id=x['GITHUB_RUN_ID'],run_attempt='1',lease_ref=REF,bridge_sha256=r.filehash(Path(__file__)),runner_sha256=r.filehash(Path(r.__file__)),evaluation_execution_sha256=r.sha(evaluation_execution),expires_utc=b['expires_utc'],production_approval=False)
    r.need(b==want and b['production_approval'] is False and r.pins(b['evaluation_execution_sha256']),'binding mismatch')
    now=now or dt.datetime.now(dt.timezone.utc)
    exp=dt.datetime.strptime(b['expires_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
    gexp=dt.datetime.strptime(g['expires_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
    r.need(now<exp<=gexp,'binding expiry')
    r.verify_sig(binding,binding_sig,approval_key,t['approval_key_sha256'])
    return b

class GitHub:
    def __init__(self,token):
        r.need(isinstance(token,str) and bool(token),'GitHub token required');self.token=token
    def request(self,method,path,body=None):
        q=urllib.request.Request('https://api.github.com/repos/'+REPO+path,method=method,data=c.canonical(body) if body is not None else None,headers={'Authorization':'Bearer '+self.token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(q,timeout=15) as f:return f.status,c.load(f.read())
        except urllib.error.HTTPError as e:return e.code,c.load(e.read())
    def head(self):
        code,x=self.request('GET','/git/ref/'+REF.removeprefix('refs/'))
        r.need(code==200 and x.get('ref')==REF and x.get('object',{}).get('type')=='commit','remote reference unavailable')
        return x['object']['sha']

def reserve(api,binding,raw_binding):
    # Internal helper: caller must have verified the external binding and grant.
    # Never retry on timeout, existing ref, or uncertainty; a failed call may have created it.
    status,x=api.request('POST','/git/refs',{'ref':REF,'sha':binding['workflow_sha']})
    r.need(status==201 and x.get('ref')==REF and x.get('object',{}).get('sha')==binding['workflow_sha'] and x.get('object',{}).get('type')=='commit','reservation rejected or uncertain; no retry')
    r.need(api.head()==binding['workflow_sha'],'reservation changed')
    return c.canonical(dict(schema='g013-broker-receipt-v1',binding_sha256=r.sha(raw_binding),run_id=binding['run_id'],workflow_sha=binding['workflow_sha'],lease_ref=REF,created=True,production_approval=False))

def verify_receipt(api,b,raw_binding,receipt):
    q=c.load(receipt)
    want=dict(schema='g013-broker-receipt-v1',binding_sha256=r.sha(raw_binding),run_id=b['run_id'],workflow_sha=b['workflow_sha'],lease_ref=REF,created=True,production_approval=False)
    r.need(q==want and q['created'] is True and q['production_approval'] is False,'broker receipt mismatch')
    r.need(api.head()==b['workflow_sha'],'remote lease missing or changed')

# This binds both roles to the exact externally approved G010-derived runner bytes.
def authorize(inputs,bind_inputs):
    final=r.finalize(inputs['parent'],inputs['trust'],inputs['trust_pin'],inputs['commitment'],inputs['commitment_sig'],inputs['evaluator_key'])
    return bind(final=final,final_pin=inputs['final_pin'],grant=inputs['grant'],grant_sig=inputs['grant_sig'],approval_key=inputs['approval_key'],trust=inputs['trust'],**bind_inputs)

def broker(api,inputs,bind_inputs):
    b=authorize(inputs,bind_inputs)
    return reserve(api,b,bind_inputs['binding'])

def worker(api,inputs,bind_inputs,receipt):
    b=authorize(inputs,bind_inputs)
    verify_receipt(api,b,bind_inputs['binding'],receipt)
    def before_launch():
        current=authorize(inputs,bind_inputs)
        verify_receipt(api,current,bind_inputs['binding'],receipt)
    # Native launch is still gated by the local, pre-provisioned ledger. The GitHub
    # job must be single-use and consume the receipt from its trusted broker output.
    return r.run(**inputs,before_launch=before_launch)
