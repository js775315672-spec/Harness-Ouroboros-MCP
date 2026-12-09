"""G014 rehearsal-only bridge. Real GitHub API, signed receipts, fixed run scope.
Never creates a real cycle01 lease and never starts a model command.
"""
import argparse, hashlib, json, os, re, subprocess, tempfile, urllib.request, urllib.error
from pathlib import Path
REPO='js775315672-spec/Harness-Ouroboros-MCP'
REF='refs/heads/experiment/harness2-g014-rehearsal-lease'
WORKFLOW=REPO+'/.github/workflows/harness2-g014-rehearsal.yml@refs/heads/experiment/harness2-g014-rehearsal'
def need(x,msg):
    if not x: raise ValueError(msg)
def canon(x): return (json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n').encode()
def sha(x): return hashlib.sha256(x).hexdigest()
def load(x):
    def unique(pairs):
        d={}
        for k,v in pairs:
            need(k not in d,'duplicate key');d[k]=v
        return d
    return json.loads(x,object_pairs_hook=unique)
def context():
    e=os.environ
    need(e['GITHUB_REPOSITORY']==REPO and e['GITHUB_WORKFLOW_REF']==WORKFLOW and e['GITHUB_RUN_ATTEMPT']=='1','wrong workflow or rerun')
    need(re.fullmatch('[0-9a-f]{40}',e['GITHUB_SHA']) and re.fullmatch('[1-9][0-9]*',e['GITHUB_RUN_ID']),'invalid identity')
    return dict(repository=REPO,workflow_ref=WORKFLOW,workflow_sha=e['GITHUB_SHA'],run_id=e['GITHUB_RUN_ID'],run_attempt='1')
def api(method,path,body=None):
    # Only these fixed repository endpoints are used; no general write interface.
    need((method,path) in (('POST','/git/refs'),('GET','/git/ref/'+REF.removeprefix('refs/'))),'endpoint denied')
    if method=='POST':need(body==dict(ref=REF,sha=context()['workflow_sha']),'real lease forbidden')
    q=urllib.request.Request('https://api.github.com/repos/'+REPO+path,data=None if body is None else canon(body),method=method,headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28','Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(q,timeout=15) as f:return f.status,load(f.read())
    except urllib.error.HTTPError as e:return e.code,load(e.read())
def head():
    status,x=api('GET','/git/ref/'+REF.removeprefix('refs/'))
    need(status==200 and x['ref']==REF and x['object']['type']=='commit','lease unavailable')
    return x['object']['sha']
def openssl(*args):
    return subprocess.run(['/usr/bin/openssl',*args],check=True,capture_output=True,timeout=10).stdout
def expected():
    return dict(schema='g014-rehearsal-receipt-v1',**context(),lease_ref=REF,scope='NO_INFERENCE',created=True,model_calls_authorized=0,production_approval=False)
def reserve(out):
    e=context();status,x=api('POST','/git/refs',dict(ref=REF,sha=e['workflow_sha']))
    need(status==201 and x['ref']==REF and x['object']['sha']==e['workflow_sha'],'reservation rejected or ambiguous; never retry')
    need(head()==e['workflow_sha'],'lease changed')
    out.mkdir()
    raw=canon(expected());(out/'receipt.json').write_bytes(raw)
    with tempfile.TemporaryDirectory() as d:
        key=Path(d)/'key.pem';openssl('genpkey','-algorithm','ED25519','-out',str(key))
        (out/'broker.pub').write_bytes(openssl('pkey','-in',str(key),'-pubout'))
        (out/'receipt.sig').write_bytes(openssl('pkeyutl','-sign','-rawin','-inkey',str(key),'-in',str(out/'receipt.json')))
    print('G014 reservation HTTP 201; no inference grant')
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:f.write('public_key_sha256='+sha((out/'broker.pub').read_bytes())+'\nreceipt_sha256='+sha(raw)+'\n')
def verify(bundle,key_pin,receipt_pin):
    key=(bundle/'broker.pub').read_bytes();raw=(bundle/'receipt.json').read_bytes();sig=(bundle/'receipt.sig').read_bytes()
    need(len(raw)<=4096 and len(key)<=4096 and len(sig)==64,'receipt size')
    need(sha(key)==key_pin and sha(raw)==receipt_pin,'broker pins mismatch')
    need(raw==canon(expected()),'receipt run or scope mismatch')
    der=openssl('pkey','-pubin','-in',str(bundle/'broker.pub'),'-outform','DER')
    need(len(der)==44 and der[:12]==bytes.fromhex('302a300506032b6570032100'),'not Ed25519')
    openssl('pkeyutl','-verify','-rawin','-pubin','-inkey',str(bundle/'broker.pub'),'-in',str(bundle/'receipt.json'),'-sigfile',str(bundle/'receipt.sig'))
    need(head()==context()['workflow_sha'],'live ref mismatch')
def worker(bundle,key_pin,receipt_pin,assets,rehearsal,out):
    verify(bundle,key_pin,receipt_pin)
    # G011 pinned native lifecycle script, not an inference runner.
    need(subprocess.check_output(['/usr/bin/git','hash-object',str(rehearsal)],text=True).strip()=='83a46b543347721b9548736172708d3454d4bf8f','native rehearsal code changed')
    # Negative tests before any Docker command.
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        for name in ('broker.pub','receipt.json','receipt.sig'):(p/name).write_bytes((bundle/name).read_bytes())
        (p/'receipt.sig').write_bytes(b'X'*64)
        try:verify(p,key_pin,receipt_pin)
        except subprocess.CalledProcessError:pass
        else:raise ValueError('bad signature accepted')
    verify(bundle,key_pin,receipt_pin)
    clean=dict(os.environ);clean.pop('GH_TOKEN',None)
    subprocess.run(['/usr/bin/python3.12',str(rehearsal),'--assets',str(assets),'--out',str(out)],env=clean,check=True,timeout=150)
    x=load((out/'receipt.json').read_bytes())
    need(x['model_container_created'] is True and x['model_container_started'] is False and x['help_container_started'] is True and x['cleanup_confirmed'] is True and x['model_calls']==0,'unsafe lifecycle')
    verify(bundle,key_pin,receipt_pin)
    result=dict(schema='g014-integrated-rehearsal-v1',**context(),broker_receipt_sha256=receipt_pin,broker_signature_verified=True,tampered_signature_rejected=True,live_ref_verified=True,lifecycle_receipt_sha256=sha((out/'receipt.json').read_bytes()),model_calls=0,production_approval=False,external_trust_registered=False,protected_suite_registered=False)
    (out/'integrated.json').write_bytes(canon(result))
    request=dict(schema='g014-approval-intake-v1',**context(),status='REHEARSAL_COMPLETED_AWAITING_EXTERNAL_ENROLLMENT',this_run_inference_permitted=False,reuse_this_run_id_for_inference=False,future_workflow_sha=None,future_run_id=None,final_manifest_sha256=None,approval_key_sha256=None,evaluator_key_sha256=None,protected_commitment_sha256=None,cache_protocol_sha256=None,model_calls_authorized=0,production_approval=False)
    (out/'approval-request.json').write_bytes(canon(request))
    print(json.dumps(result,sort_keys=True))
def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='action',required=True);a=s.add_parser('reserve');a.add_argument('--out',type=Path,required=True)
    w=s.add_parser('worker')
    for k in ('bundle','assets','rehearsal','out'):w.add_argument('--'+k,type=Path,required=True)
    for k in ('key-pin','receipt-pin'):w.add_argument('--'+k,required=True)
    v=vars(p.parse_args());action=v.pop('action')
    (reserve if action=='reserve' else worker)(**v)
if __name__=='__main__':main()
