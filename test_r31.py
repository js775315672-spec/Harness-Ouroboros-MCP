import os,sys,tempfile,unittest,json,shutil,subprocess,hashlib,re
from pathlib import Path
from unittest.mock import patch,Mock,MagicMock
import r31 as m

class TestR31(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.base=Path(cls.tmp.name)
        cls.root_before_hashes={p.relative_to(m.ROOT).as_posix():m.sha(p) for p in sorted(m.ROOT.rglob('*')) if p.is_file() and p.relative_to(m.ROOT).parts[0]!='.git'}
        # Isolated non-workflow copy (ZIP mode fixture)
        cls.orig_fixture=cls.base/'orig_fixture'
        shutil.copytree(m.ROOT,cls.orig_fixture,ignore=shutil.ignore_patterns('.git','__pycache__','.github'))
        orig_manifest_lines=[line for line in (cls.orig_fixture/m.MANIFEST).read_text().splitlines() if not line.endswith('  .github/workflows/ofc_r31_qualification.yml')]
        (cls.orig_fixture/m.MANIFEST).write_text('\n'.join(orig_manifest_lines)+'\n')
        cls.orig_pin=m.sha(cls.orig_fixture/m.MANIFEST)

        # Isolated review checkout copy (Git checkout fixture)
        cls.root=cls.base/'checkout'
        shutil.copytree(m.ROOT,cls.root,ignore=shutil.ignore_patterns('.git','__pycache__'))
        active=cls.root/'.github/workflows/ofc_r31_qualification.yml'
        active.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(cls.root/'workflow_templates/ofc_r31_qualification.yml.disabled',active)
        wf_rel=active.relative_to(cls.root).as_posix()
        wf_entry=m.sha(active)+'  '+wf_rel
        manifest_lines=[line for line in (cls.root/m.MANIFEST).read_text().splitlines() if not line.endswith('  '+wf_rel)]
        manifest_lines.append(wf_entry)
        manifest_lines.sort(key=lambda s:s.split('  ',1)[1])
        (cls.root/m.MANIFEST).write_text('\n'.join(manifest_lines)+'\n')
        cls.pin=m.sha(cls.root/m.MANIFEST)
        def g(*args):subprocess.run(['git','-C',str(cls.root),*args],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        g('init','-b','review-fixture');g('config','user.name','Offline fixture');g('config','user.email','fixture@example.invalid');g('add','.');g('commit','-m','offline review fixture')
        cls.binding=cls.base/'binding.json';cls.b=m.make_binding(cls.root,cls.pin,cls.binding);cls.bpin=m.sha(cls.binding)
        cls.c,cls.r,cls.n=m.verify_package(cls.root,cls.pin,review_checkout=True)
        cls.env={'GITHUB_REPOSITORY':m.SOURCE,'GITHUB_REF':'refs/heads/'+m.REVIEW,'GITHUB_REF_NAME':m.REVIEW,'GITHUB_SHA':cls.b['commit'],'GITHUB_RUN_ATTEMPT':'1','GITHUB_RUN_ID':'12345','GITHUB_EVENT_NAME':'push','GITHUB_ACTIONS':'true','RUNNER_ENVIRONMENT':'github-hosted'}
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def v(self,**changes):
        env=dict(self.env,**changes);return m.verify_binding(self.root,self.binding,self.bpin,self.pin,env)
    def test_01_package(self):
        self.assertGreater(self.n,20)
        m.verify_package(self.orig_fixture,self.orig_pin,review_checkout=False)
        m.verify_package(m.ROOT,m.sha(m.ROOT/m.MANIFEST),review_checkout=(m.ROOT/'.github/workflows').exists())
        with self.assertRaisesRegex(ValueError,'ACTIVE_WORKFLOW_FORBIDDEN'):m.verify_package(self.root,self.pin)
    def test_02_exact_git_binding(self):self.assertEqual(self.v()[2],self.b)
    def test_03_manifest_pin(self):
        with self.assertRaisesRegex(ValueError,'MANIFEST_EXTERNAL_PIN'):m.verify_package(self.root,'0'*64)
    def test_04_binding_pin(self):
        with self.assertRaisesRegex(ValueError,'EXTERNAL_BINDING_PIN'):m.verify_binding(self.root,self.binding,'0'*64,self.pin,self.env)
    def test_05_wrong_branch(self):
        with self.assertRaisesRegex(ValueError,'RUN_CONTEXT_MISMATCH'):self.v(GITHUB_REF_NAME='main')
    def test_06_wrong_commit(self):
        with self.assertRaisesRegex(ValueError,'RUN_CONTEXT_MISMATCH'):self.v(GITHUB_SHA='0'*40)
    def test_07_retry_block(self):
        with self.assertRaisesRegex(ValueError,'RUN_CONTEXT_MISMATCH'):self.v(GITHUB_RUN_ATTEMPT='2')
    def test_08_wrong_event(self):
        with self.assertRaisesRegex(ValueError,'RUN_CONTEXT_MISMATCH'):self.v(GITHUB_EVENT_NAME='workflow_dispatch')
    def test_09_hosted_only(self):
        with self.assertRaisesRegex(ValueError,'HOSTED_RUNNER_REQUIRED'):self.v(RUNNER_ENVIRONMENT='self-hosted')
    def test_10_operational_secrets_block(self):
        for k in m.APPROVAL_NAMES:
            with self.subTest(k=k),self.assertRaisesRegex(ValueError,'OPERATIONAL_SECRET_FORBIDDEN'):self.v(**{k:'inert-fixture'})
    def test_11_extra_file(self):
        p=self.root/'unexpected';p.write_text('x')
        try:
            with self.assertRaisesRegex(ValueError,'MANIFEST_CONTENT_OR_FILE_SET_MISMATCH'):self.v()
        finally:p.unlink()
    def test_12_mutated_file(self):
        p=self.root/'r21_test/build.sh';before=p.read_bytes();p.write_bytes(before+b'# changed\n')
        try:
            with self.assertRaisesRegex(ValueError,'MANIFEST_CONTENT_OR_FILE_SET_MISMATCH'):self.v()
        finally:p.write_bytes(before)
    def test_13_symlink_block(self):
        p=self.root/'link';p.symlink_to('/etc/passwd')
        try:
            with self.assertRaisesRegex(ValueError,'SYMLINK_FORBIDDEN'):self.v()
        finally:p.unlink()
    def test_14_external_binding_only(self):
        with self.assertRaisesRegex(ValueError,'BINDING_MUST_BE_EXTERNAL'):m.make_binding(self.root,self.pin,self.root/'bad.json')
    def api(self,ledger_head=m.HEAD,main_head=m.HEAD,tree=m.TREE,entries=None,truncated=False,private=True):
        l=self.c['ledger']; api=Mock()
        def get(repo,suffix=''):
            if repo==m.SOURCE:
                if not suffix:return {'id':1458516063,'full_name':repo,'private':False}
                if suffix.startswith('/git/ref/heads/'):return {'ref':'refs/heads/'+m.REVIEW,'object':{'type':'commit','sha':self.b['commit']}}
                return {'sha':self.b['commit'],'tree':{'sha':self.b['tree']}}
            if not suffix:return {'id':1492203269,'full_name':repo,'private':private}
            if suffix.startswith('/git/ref/heads/'):
                branch=suffix.removeprefix('/git/ref/heads/');return {'ref':'refs/heads/'+branch,'object':{'type':'commit','sha':main_head if branch=='main' else ledger_head}}
            if suffix.startswith('/git/commits/'):return {'sha':m.HEAD,'tree':{'sha':tree}}
            return {'sha':m.TREE,'truncated':truncated,'tree':l['entries'] if entries is None else entries}
        api.get.side_effect=get;return api
    def test_15_initial_ledger(self):self.assertEqual(m.verify_ledger(self.api(),self.c['ledger'])['records'],0)
    def test_16_ledger_head_drift(self):
        with self.assertRaisesRegex(ValueError,'LEDGER_INITIAL_HEAD_DRIFT'):m.verify_ledger(self.api(ledger_head='0'*40),self.c['ledger'])
    def test_17_ledger_main_drift(self):
        with self.assertRaisesRegex(ValueError,'LEDGER_MAIN_DRIFT'):m.verify_ledger(self.api(main_head='0'*40),self.c['ledger'])
    def test_18_ledger_tree_drift(self):
        with self.assertRaisesRegex(ValueError,'LEDGER_TREE_DRIFT'):m.verify_ledger(self.api(tree='0'*40),self.c['ledger'])
    def test_19_ledger_record_blocks(self):
        with self.assertRaisesRegex(ValueError,'LEDGER_NOT_PRISTINE'):m.verify_ledger(self.api(entries=self.c['ledger']['entries']+[{'path':'ledger/x','mode':'100644','type':'blob','sha':'0'*40}]),self.c['ledger'])
    def test_20_incomplete_tree_blocks(self):
        with self.assertRaisesRegex(ValueError,'LEDGER_TREE_INCOMPLETE'):m.verify_ledger(self.api(truncated=True),self.c['ledger'])
    def test_21_private_ledger_required(self):
        with self.assertRaisesRegex(ValueError,'PRIVATE_LEDGER_ID'):m.verify_ledger(self.api(private=False),self.c['ledger'])
    def test_22_remote_source_binding(self):m.verify_remote_source(self.api(),self.b)
    def test_23_secret_free_child_env(self):
        env=dict(self.env,PATH='/usr/bin',OFC_R31_LEDGER_READ_TOKEN='inert',OFC_APPROVAL_TOKEN_JSON='inert',OTHER_SECRET='inert');child=m.clean_env(env,self.root,self.base)
        self.assertTrue(all('TOKEN' not in k and 'SECRET' not in k for k in child));self.assertEqual(child['REPLICA'],'A')
    def test_24_get_only_and_redirect(self):
        api=m.ReadOnlyGitHub('inert');op=MagicMock();res=op.open.return_value.__enter__.return_value;res.status=200;res.read.return_value=b'{}'
        with patch.object(api,'_ReadOnlyGitHub__opener',op):
            api.get(m.LEDGER,'/git/ref/heads/main');req=op.open.call_args.args[0];self.assertEqual(req.get_method(),'GET');self.assertEqual(req.full_url,'https://api.github.com/repos/'+m.LEDGER+'/git/ref/heads/main')
        with self.assertRaisesRegex(ValueError,'API_REDIRECT_FORBIDDEN'):m.NoRedirect().redirect_request(None,None,None,None,None,'https://example.invalid')
    def test_25_block_before_build(self):
        with patch.object(m,'run_logged') as run,patch.object(m,'ReadOnlyGitHub') as api:
            with self.assertRaisesRegex(ValueError,'RUN_CONTEXT_MISMATCH'):m.qualify(self.root,self.binding,self.bpin,self.pin,self.base/'blocked',dict(self.env,GITHUB_RUN_ATTEMPT='2'))
            run.assert_not_called();api.assert_not_called()
    def test_26_marker_strict(self):
        self.assertEqual(m.marker_json('R2_REPLICA_RESULT {"a":1}\n','R2_REPLICA_RESULT '),{'a':1})
        with self.assertRaisesRegex(ValueError,'MISSING_OR_DUPLICATE_MARKER'):m.marker_json('x','R2_REPLICA_RESULT ')
        with self.assertRaisesRegex(ValueError,'MISSING_OR_DUPLICATE_MARKER'):m.marker_json('X {}\nX {}','X ')
    def test_27_dependency_lock_and_root_immutability(self):
        lock=(m.ROOT/'requirements_r32_lock.txt').read_text(encoding='utf-8')
        for pkg in ('cryptography==44.0.0','cffi==2.1.1','pycparser==3.12'):
            self.assertIn(pkg,lock)
        self.assertGreaterEqual(len(re.findall(r'--hash=sha256:[0-9a-f]{64}',lock)),8)
        wf=(m.ROOT/'workflow_templates/ofc_r31_qualification.yml.disabled').read_text(encoding='utf-8')
        self.assertIn('--only-binary=:all: --require-hashes -r requirements_r32_lock.txt',wf)
        after={p.relative_to(m.ROOT).as_posix():m.sha(p) for p in sorted(m.ROOT.rglob('*')) if p.is_file() and p.relative_to(m.ROOT).parts[0]!='.git'}
        self.assertEqual(self.root_before_hashes,after)
if __name__=='__main__':unittest.main(verbosity=2)
