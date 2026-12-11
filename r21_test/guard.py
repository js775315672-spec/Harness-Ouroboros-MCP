"""Real R1 signature gate + remote TEST ledger only, public RFC vector never trusted in production."""
import os, json, hashlib, sys, tempfile, urllib.request
from pathlib import Path
from datetime import datetime, timezone, timedelta
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
root=Path(os.environ['QUAL_ROOT']);sys.path.insert(0,str(root/'deployment_overlay'))
from harness2.single_invocation_guard import SingleInvocationGuard,SingleInvocationError,GitHubRemoteLedgerClient,issue_pre_run_authorization
repo='js775315672-spec/OFC-Remote-Ledger'; test='test/h2-g044-r21-combined-20261211-r1'; runtime='ledger/h2-g044-runtime-v1'; base='6410f11e0d659f396d418c5ed9702f5fd26ab39f'; branch='exp/ofc-g044-r21-dependency-combined-r1'
def ck(ok,msg):
    if not ok:raise RuntimeError(msg)
token=os.environ.pop('OFC_REMOTE_LEDGER_TOKEN','');ck(bool(token),'TOKEN_MISSING');ck(os.environ.get('GITHUB_REF_NAME')==branch,'TEST_BRANCH_MISMATCH')
def get(path):
    req=urllib.request.Request('https://api.github.com/repos/'+repo+path,headers={'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'ofc-r1-combined-test'})
    with urllib.request.urlopen(req,timeout=15) as r:return json.load(r)
def head(b):return get('/git/ref/heads/'+b)['object']['sha']
ck(get('')['private'] is True and head(runtime)==head('main')==head(test)==base,'LEDGER_BASELINE_MISMATCH')
key=Ed25519PrivateKey.from_private_bytes(bytes.fromhex('9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60'))
pem=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).decode();now=datetime.now(timezone.utc);run=os.environ['GITHUB_RUN_ID'];target=hashlib.sha256(('TEST_ONLY_R21_COMBINED:'+run+':'+(root/'qualification_contract.sha256').read_text().strip()+':4e8ee2aeef6d586e2307ab046ee382f81f4f8808328dc0d687ca12ca3283d4e0').encode()).hexdigest();auth='TEST_ONLY_RFC8032_'+run
client=GitHubRemoteLedgerClient(repo=repo,branch=test,token=token)
with tempfile.TemporaryDirectory() as tmp:
    guard=SingleInvocationGuard(Path(tmp)/'guard.db',remote_ledger=client)
    def issue(**kw):
        args=dict(private_key=key,authorization_id=auth,nonce='TEST_ONLY_'+run,target_branch=branch,model_id='q35-2',execution_target_sha256=target,expires_at_utc=(now+timedelta(minutes=10)).strftime('%Y-%m-%dT%H:%M:%SZ'));args.update(kw);return issue_pre_run_authorization(**args)
    def call(t,**kw):
        args=dict(branch_name=branch,model_id='q35-2',approval_token=t,approver_public_key_pem=pem,execution_target_sha256=target,runtime_run_id='TEST_ONLY_'+run,now_utc=now);args.update(kw);return guard.acquire_single_shot(**args)
    def block(t,expected,**kw):
        try:call(t,**kw)
        except SingleInvocationError as e:ck(e.code==expected,'WRONG_BLOCK:'+e.code);return e.code
        raise RuntimeError('GUARD_ACCEPTED:'+expected)
    forged=issue();forged['signature_b64']='AAAA'
    checks=[block(None,'MISSING_APPROVAL'),block(forged,'APPROVAL_FORGED'),block(issue(execution_target_sha256='0'*64),'APPROVAL_BINDING_MISMATCH'),block(issue(expires_at_utc=(now-timedelta(minutes=1)).strftime('%Y-%m-%dT%H:%M:%SZ')),'APPROVAL_EXPIRED'),block(issue(),'RETRY_ATTEMPT_BLOCKED',run_attempt=2),block(issue(max_cost_minor=1),'APPROVAL_LIMIT_INVALID')]
    ck(head(test)==base,'NEGATIVE_TEST_WROTE_LEDGER');print(json.dumps({'event':'REMOTE_GUARD_NEGATIVE_PASS','codes':checks,'remote_unchanged':True}),flush=True)
    t=issue();ck(call(t)['acquired'] is True,'VALID_TEST_APPROVAL_FAILED');winner=head(test);ck(winner!=base,'NO_REMOTE_WRITE')
    replay=block(t,'APPROVAL_REUSE_BLOCKED');ck(head(test)==winner,'REPLAY_MUTATED_LEDGER')
    distinct=block(issue(authorization_id=auth+'_DISTINCT',nonce='TEST_ONLY_DISTINCT_'+run),'SINGLE_INVOCATION_EXHAUSTED');ck(head(runtime)==head('main')==base,'PRODUCTION_CHANGED')
    print(json.dumps({'event':'REMOTE_R21_GUARD_PASS','test_only_public_vector':True,'test_branch':test,'test_head':head(test),'production_head':head(runtime),'replay':replay,'distinct':distinct,'real_model_calls':0,'operational_approval_consumed':False,'promotion_status':'BLOCKED'}),flush=True)
