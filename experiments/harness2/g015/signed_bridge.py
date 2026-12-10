"""G016 B-mode integration: authenticate broker receipt before calling original G013 worker.
Pins must come from the trusted reservation job outputs, not the artifact. No CLI
launch or auto-enrollment. Same-repository administrator is a trust root.
"""
import subprocess, tempfile, os
from pathlib import Path
import bridge as b
import runner as r
import contract as c
import intake

SCHEMA='g016-integration-authorization-v1'

def authorization_payload(inputs, binding_inputs):
    x=b.authorize(inputs,binding_inputs)
    return c.canonical(dict(schema=SCHEMA,manifest_sha256=inputs['final_pin'],binding_sha256=r.sha(binding_inputs['binding']),integration_sha256=r.filehash(Path(__file__)),intake_sha256=r.filehash(Path(intake.__file__)),run_id=x['run_id'],workflow_sha=x['workflow_sha'],mode='B',receipt_key_source='trusted_reservation_job_outputs',production_approval=False))

def authorize(inputs,binding_inputs,integration,integration_sig):
    expected=authorization_payload(inputs,binding_inputs)
    r.need(integration==expected,'integration authorization mismatch')
    t=r.strict(inputs['trust'],r.TRUST_FIELDS)
    r.need(intake.der(inputs['approval_key'])!=intake.der(inputs['evaluator_key']),'same underlying authority key')
    r.verify_sig(integration,integration_sig,inputs['approval_key'],t['approval_key_sha256'])

def broker(api,inputs,binding_inputs,integration,integration_sig):
    authorize(inputs,binding_inputs,integration,integration_sig)
    # The original broker checks the signed grant and creates the actual fixed ref.
    # If signing fails after creation, the call remains consumed; never retry.
    receipt=b.broker(api,inputs,binding_inputs)
    with tempfile.TemporaryDirectory() as d:
        p=Path(d); key=p/'private.pem'; body=p/'receipt'; body.write_bytes(receipt)
        def openssl(*args):return subprocess.run(['/usr/bin/openssl',*args],check=True,capture_output=True,timeout=10).stdout
        openssl('genpkey','-algorithm','ED25519','-out',str(key))
        public=openssl('pkey','-in',str(key),'-pubout')
        signature=openssl('pkeyutl','-sign','-rawin','-inkey',str(key),'-in',str(body))
    return dict(receipt=receipt,public=public,signature=signature),dict(key_pin=r.sha(public),receipt_pin=r.sha(receipt))

def verify_bundle(api,inputs,binding_inputs,integration,integration_sig,bundle,*,key_pin,receipt_pin):
    authorize(inputs,binding_inputs,integration,integration_sig)
    r.need(set(bundle)=={'receipt','public','signature'},'bundle fields')
    r.need(r.pins(receipt_pin) and r.sha(bundle['receipt'])==receipt_pin,'receipt pin mismatch')
    r.verify_sig(bundle['receipt'],bundle['signature'],bundle['public'],key_pin)
    x=b.authorize(inputs,binding_inputs)
    b.verify_receipt(api,x,binding_inputs['binding'],bundle['receipt'])

def worker(api,inputs,binding_inputs,integration,integration_sig,bundle,*,key_pin,receipt_pin):
    # Worker trust pins are provided through an independently trusted job channel.
    # No new local ledger is provisioned here; original runner requires an existing one.
    verify_bundle(api,inputs,binding_inputs,integration,integration_sig,bundle,key_pin=key_pin,receipt_pin=receipt_pin)
    # Original G013 worker rechecks the signed external grant and live ref at launch.
    return b.worker(api,inputs,binding_inputs,bundle['receipt'])
