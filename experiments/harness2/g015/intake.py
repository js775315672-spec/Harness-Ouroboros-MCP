"""G014 external enrollment intake, offline only; cannot reserve or execute a model.
All three fingerprint pins must be obtained from an authenticated external channel.
"""
import argparse, subprocess, tempfile, re
from pathlib import Path
import runner as r
import contract as c

def der(raw):
    r.need(type(raw) is bytes and len(raw)<=4096,'key size')
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/'key';p.write_bytes(raw)
        v=subprocess.run(['/usr/bin/openssl','pkey','-pubin','-in',str(p),'-outform','DER'],check=True,capture_output=True,timeout=5).stdout
    r.need(len(v)==44 and v[:12]==bytes.fromhex('302a300506032b6570032100'),'Ed25519 required')
    return v

def prepare(*,parent,approval_key,evaluator_key,approval_pin,evaluator_pin,trust,trust_pin,commitment,commitment_sig):
    r.need(r.pins(approval_pin) and r.pins(evaluator_pin) and r.pins(trust_pin),'external fingerprints required')
    r.need(r.sha(approval_key)==approval_pin and r.sha(evaluator_key)==evaluator_pin and r.sha(trust)==trust_pin,'external pin mismatch')
    r.need(der(approval_key)!=der(evaluator_key),'same underlying key forbidden')
    t=r.strict(trust,r.TRUST_FIELDS)
    r.need(t['approval_key_sha256']==approval_pin and t['evaluator_key_sha256']==evaluator_pin,'trust fingerprints mismatch')
    raw=r.finalize(parent,trust,trust_pin,commitment,commitment_sig,evaluator_key)
    status=dict(schema='g014-intake-v1',final_manifest_sha256=r.sha(raw),approval_key_sha256=approval_pin,evaluator_key_sha256=evaluator_pin,trust_sha256=trust_pin,protected_commitment_sha256=r.sha(commitment),bridge_sha256=r.filehash(Path(__file__).with_name('bridge.py')),runner_sha256=r.filehash(Path(r.__file__)),external_identity_verified_by_tool=False,protected_bytes_verified_by_tool=False,model_calls_authorized=0,production_approval=False,status='PIN_AND_SIGNATURE_CHECKED_AWAITING_SIGNED_GRANT_AND_FUTURE_RUN_BINDING')
    return raw,c.canonical(status)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ('parent','approval-key','evaluator-key','trust','commitment','commitment-sig','out'):p.add_argument('--'+n,type=Path,required=True)
    for n in ('approval-pin','evaluator-pin','trust-pin'):p.add_argument('--'+n,required=True)
    a=vars(p.parse_args());out=a.pop('out')
    for k in ('parent','approval_key','evaluator_key','trust','commitment','commitment_sig'):a[k]=a[k].read_bytes()
    f,s=prepare(**a);out.mkdir(parents=True,exist_ok=False)
    (out/'final-manifest.json').write_bytes(f);(out/'intake-status.json').write_bytes(s)
    print(s.decode().strip())
if __name__=='__main__':main()
