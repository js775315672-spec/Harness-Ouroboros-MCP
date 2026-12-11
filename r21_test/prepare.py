import base64,hashlib,json,zipfile,sys,stat
from pathlib import Path
work=Path(sys.argv[1]);work.mkdir(); archive=work/'r1.zip';archive.write_bytes(base64.b64decode(Path('r21_test/r1.zip.b64').read_bytes()))
assert hashlib.sha256(archive.read_bytes()).hexdigest()=='16257938905b4240c5a1ab039378f6f7072d8b606b87baca48dcc7a362cd4671'
r=work/'r1'
with zipfile.ZipFile(archive) as z:
    assert len(z.namelist())==len(set(z.namelist()))==20 and z.testzip() is None
    assert all(not Path(i.filename).is_absolute() and '..' not in Path(i.filename).parts and not stat.S_ISLNK(i.external_attr>>16) for i in z.infolist());z.extractall(r)
for line in (r/'MANIFEST.sha256').read_text().splitlines():
    h,f=line.split(maxsplit=1);assert hashlib.sha256((r/f).read_bytes()).hexdigest()==h
# Derive qualification-only copy, not a registered or deployable production contract.
over=r/'deployment_overlay';sys.path.insert(0,str(over))
from harness2.single_invocation_guard import compute_contract_sha256
assert compute_contract_sha256(over)=='57e15b49339cdba2ffbc06b848d00e944c5ef17e310c7a24998b5e7d2aba2479'
p=over/'EXECUTION_AUTHORIZATION_SPEC.json';spec=json.loads(p.read_text());assert spec['registration_state']=='UNREGISTERED' and spec['approver_public_key_spki_sha256'] is None
spec['expected_binary_sha256']='4e8ee2aeef6d586e2307ab046ee382f81f4f8808328dc0d687ca12ca3283d4e0'
p.write_text(json.dumps(spec,sort_keys=True,indent=2)+'\n');h=compute_contract_sha256(over);(r/'qualification_contract.sha256').write_text(h+'\n');print('R21_TEST_ONLY_CONTRACT '+h,flush=True)
