import unittest,tempfile,json,shutil,hashlib,copy
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives import serialization
from verify_contract import *
from prepare_registration import prepare
from verify_runtime import compare_observations
class R3Tests(unittest.TestCase):
    def setUp(self):self.c=verify();self.r=self.c['runtime'];self.t=tempfile.TemporaryDirectory();self.addCleanup(self.t.cleanup);self.tmp=Path(self.t.name)
    def mutate(self,fn):
        r=self.tmp/'copy';shutil.copytree(ROOT,r);p=r/CONTRACT;c=json.loads(p.read_text());fn(c);p.write_text(json.dumps(c));return r
    def test_verified_evidence(self):self.assertEqual(self.r['binary_sha256'],PIN)
    def test_tampered_receipt(self):
        r=self.mutate(lambda c:None);p=r/self.c['sources']['R22']['path'];p.write_bytes(p.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'SOURCE_DIGEST_R22'):verify(r)
    def test_binary_tamper(self):
        with self.assertRaises(ValueError):verify(self.mutate(lambda c:c['runtime'].update(binary_sha256='0'*64)))
    def test_limit_tamper(self):
        with self.assertRaises(ValueError):verify(self.mutate(lambda c:c['runtime'].update(max_cost_minor=1)))
    def test_signable_forbidden(self):
        with self.assertRaises(ValueError):verify(self.mutate(lambda c:c.update(signable_for_inference=True)))
    def test_ledger_tamper(self):
        with self.assertRaises(ValueError):verify(self.mutate(lambda c:c['target'].update(remote_ledger_branch='main')))
    def test_workflow_commit_not_bound(self):
        with self.assertRaises(ValueError):verify(self.mutate(lambda c:c['target'].update(future_execution_commit='0'*40)))
    def test_registration_reject_test_key(self):
        k=Ed25519PublicKey.from_public_bytes(bytes.fromhex('d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a'));p=self.tmp/'pub.pem';p.write_bytes(k.public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo));f=hashlib.sha256(k.public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)).hexdigest();out=self.tmp/'out.json'
        with self.assertRaisesRegex(ValueError,'KNOWN_TEST_KEY_FORBIDDEN'):prepare(p,f,sha(ROOT/CONTRACT),'TEST_ONLY',out)
        self.assertFalse(out.exists())
    def test_registration_reject_private_material(self):
        p=self.tmp/'bad';p.write_text('-----BEGIN PRIVATE KEY-----\nTEST ONLY INVALID\n-----END PRIVATE KEY-----\n')
        with self.assertRaisesRegex(ValueError,'PUBLIC_KEY_ONLY'):prepare(p,'0'*64,sha(ROOT/CONTRACT),'TEST_ONLY',self.tmp/'out')
    def test_registration_wrong_contract_digest(self):
        with self.assertRaisesRegex(ValueError,'INDEPENDENT_CONTRACT_DIGEST_MISMATCH'):prepare(self.tmp/'absent','0'*64,'0'*64,'TEST_ONLY',self.tmp/'out')
    def observations(self):
        b=json.loads((ROOT/self.c['sources']['R21']['path']).read_text())['build_results']['A'];d={k:self.r[k] for k in ['system_inputs_sha256','source_inputs_sha256','generated_inputs_sha256','relevant_packages_sha256','runtime_closure_sha256','runtime_files','binary_sha256','binary_bytes','observed_files','unresolved_count']};d.update(inventory_sha256=b['packages_sha256'],relevant_package_count=17,binary_executed=False,real_model_calls=0);return b,d
    def test_observation_pin_check(self):b,d=self.observations();compare_observations(self.r,b,d)
    def test_observation_unknown_inventory(self):
        b,d=self.observations();b['packages_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'UNKNOWN_PACKAGE_INVENTORY'):compare_observations(self.r,b,d)
    def test_observation_runtime_drift(self):
        b,d=self.observations();d['runtime_closure_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'DEPENDENCY_DRIFT'):compare_observations(self.r,b,d)
    def test_review_script_exact_change(self):
        self.assertEqual((ROOT/'r21_test/build_review.sh').read_text(),(ROOT/'r21_test/build.sh').read_text().replace('exp/ofc-g044-r21-dependency-combined-r1',self.c['target']['review_build_branch']))
if __name__=='__main__':unittest.main(verbosity=2)
