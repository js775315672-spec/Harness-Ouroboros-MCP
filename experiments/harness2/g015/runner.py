"""G010 trusted single-host runner. No execution without externally pinned trust,
final manifest and one-shot signed grant. Do not share the operator ledger with workers.
Docker socket, operator directory, and external trust/manifest pins are trust roots.
"""
from __future__ import annotations
import argparse, contextlib, hashlib, json, os, re, selectors, shutil, sqlite3, stat, subprocess, tempfile, time, uuid, tarfile
from pathlib import Path
import contract as c

PARENT='9c221f4acd6727f57627504b5e0a981273ba715e6f253c9a5b725485722dca6f'
SCHEMA='g010-final-execution-v1'
SCOPE='one-public-closed-policy-proposal'
COMMITMENT_FIELDS={'schema','parent_sha256','evaluator_key_sha256','hidden_suite_sha256','grader_sha256','evaluation_image_digest','workload_commitment_sha256'}
TRUST_FIELDS={'schema','approval_key_sha256','evaluator_key_sha256','ledger_id','operator_id'}
GRANT_FIELDS={'schema','manifest_sha256','nonce','ledger_id','expires_utc','max_calls','cpu_seconds','wall_seconds','production_approval'}

def need(ok,msg):
    if not ok: raise ValueError(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def filehash(p):
    with open(p,'rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def pins(x): return type(x) is str and re.fullmatch('[0-9a-f]{64}',x) is not None
def strict(b,fields):
    obj=c.load(b); need(type(obj) is dict and set(obj)==fields,'schema keys mismatch');return obj
def private_dir(p):
    p=Path(p); need(p.is_absolute() and p.is_dir(),'absolute existing operator directory required')
    for a in (p,*p.parents): need(not a.is_symlink(),'symlink ancestor')
    s=p.stat();need(s.st_uid==os.geteuid() and s.st_mode&0o077==0,'operator directory must be owner-only');return p

def verify_sig(raw,sig,key,expected):
    need(pins(expected) and sha(key)==expected,'untrusted signer key')
    need(len(raw)<=65536 and len(sig)==64 and len(key)<=4096,'signature input limits')
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)
        for n,b in [('body',raw),('sig',sig),('key',key)]: (p/n).write_bytes(b)
        # Ed25519 SPKI fixed DER prefix, reject other key types.
        out=subprocess.run(['/usr/bin/openssl','pkey','-pubin','-in',str(p/'key'),'-outform','DER'],capture_output=True,check=True,timeout=5).stdout
        need(len(out)==44 and out[:12]==bytes.fromhex('302a300506032b6570032100'),'not Ed25519')
        subprocess.run(['/usr/bin/openssl','pkeyutl','-verify','-rawin','-pubin','-inkey',str(p/'key'),'-in',str(p/'body'),'-sigfile',str(p/'sig')],capture_output=True,check=True,timeout=5)

def finalize(parent,trust,trust_pin,commitment,signature,evaluator_key):
    need(sha(parent)==PARENT,'G009 parent mismatch'); need(pins(trust_pin) and sha(trust)==trust_pin,'trust not externally pinned')
    t=strict(trust,TRUST_FIELDS); need(t['schema']=='g010-operator-trust-v1','trust schema')
    need(all(pins(t[k]) for k in ('approval_key_sha256','evaluator_key_sha256')) and t['approval_key_sha256']!=t['evaluator_key_sha256'],'distinct trusted key hashes required')
    need(type(t['ledger_id']) is str and re.fullmatch('[0-9a-f]{32}',t['ledger_id']) and type(t['operator_id']) is str and 0<len(t['operator_id'])<=128,'operator identity')
    q=strict(commitment,COMMITMENT_FIELDS)
    need(q['schema']=='g010-protected-commitment-v1' and q['parent_sha256']==PARENT and q['evaluator_key_sha256']==t['evaluator_key_sha256'],'commitment binding')
    need(all(pins(q[k]) for k in ('hidden_suite_sha256','grader_sha256','workload_commitment_sha256')),'missing evaluator commitments')
    need(type(q['evaluation_image_digest']) is str and re.fullmatch('sha256:[0-9a-f]{64}',q['evaluation_image_digest']),'evaluation image not pinned')
    verify_sig(commitment,signature,evaluator_key,t['evaluator_key_sha256'])
    return c.canonical(dict(schema=SCHEMA,parent_sha256=PARENT,trust_sha256=trust_pin,protected_commitment_sha256=sha(commitment),protected_commitments=q,runner_sha256=filehash(Path(__file__)),contract_sha256=filehash(Path(c.__file__)),ledger_id=t['ledger_id'],scope=SCOPE,max_calls=1,production_approval=False,status='FROZEN_NOT_APPROVED'))

def grant_check(final,final_pin,grant,sig,key,trust,now=None):
    import datetime as dt
    need(pins(final_pin) and sha(final)==final_pin,'final manifest not externally pinned')
    f=c.load(final);t=strict(trust,TRUST_FIELDS);need(f['trust_sha256']==sha(trust) and f['ledger_id']==t['ledger_id'],'trust binding')
    g=strict(grant,GRANT_FIELDS); need(g['schema']=='g010-one-shot-grant-v1' and g['manifest_sha256']==final_pin and g['ledger_id']==t['ledger_id'],'grant binding')
    need(type(g['nonce']) is str and re.fullmatch('[0-9a-f]{32}',g['nonce']),'nonce invalid')
    need(type(g['max_calls']) is int and g['max_calls']==1 and type(g['cpu_seconds']) is int and g['cpu_seconds']==60 and type(g['wall_seconds']) is int and g['wall_seconds']==55 and g['production_approval'] is False,'grant scope')
    now=now or dt.datetime.now(dt.timezone.utc)
    exp=dt.datetime.strptime(g['expires_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
    need(now<exp<=now+dt.timedelta(hours=24),'grant expiry')
    verify_sig(grant,sig,key,t['approval_key_sha256']);return g

class Ledger:
    """Single trusted persistent host only. A copied/rolled-back ledger is not a distributed lock."""
    def __init__(self,directory,ledger_id):
        self.dir=private_dir(directory); self.path=self.dir/'calls.sqlite3';self.id=ledger_id
        need(type(ledger_id) is str and re.fullmatch('[0-9a-f]{32}',ledger_id),'ledger identity')
    def provision(self):
        # explicit enrollment only; never invoked by run()
        fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE identity(id TEXT PRIMARY KEY)');db.execute('INSERT INTO identity VALUES (?)',(self.id,))
            db.execute('CREATE TABLE calls(manifest TEXT PRIMARY KEY,scope TEXT UNIQUE NOT NULL,nonce TEXT UNIQUE NOT NULL,grant_sha TEXT NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL,receipt_sha TEXT)')
        fd=os.open(self.dir,os.O_DIRECTORY);os.fsync(fd);os.close(fd)
    def connect(self):
        for p in [self.path,*[Path(str(self.path)+s) for s in ('-wal','-shm','-journal')]]:
            if p.exists() or p.is_symlink():
                st=p.lstat();need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and st.st_uid==os.geteuid() and st.st_mode&0o077==0,'unsafe ledger path')
        need(self.path.is_file(),'ledger missing; no automatic recreation')
        db=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=15,isolation_level=None)
        db.execute('PRAGMA synchronous=FULL'); need(db.execute('SELECT id FROM identity').fetchall()==[(self.id,)],'ledger identity mismatch');return db
    def reserve(self,manifest,nonce,grant_sha):
        with contextlib.closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try: db.execute('INSERT INTO calls VALUES (?,?,?,?,?,?,NULL)',(manifest,PARENT,nonce,grant_sha,'CONSUMED_BEFORE_LAUNCH',int(time.time())))
            except sqlite3.IntegrityError: raise ValueError('call already consumed') from None
            db.execute('COMMIT')
    def finish(self,manifest,state,receipt_sha):
        need(state in ('OUTPUT_RECORDED','FAILED_NO_RETRY'),'invalid terminal state')
        with contextlib.closing(self.connect()) as db:
            cur=db.execute('UPDATE calls SET state=?,receipt_sha=? WHERE manifest=? AND state=?',(state,receipt_sha,manifest,'CONSUMED_BEFORE_LAUNCH'));need(cur.rowcount==1,'not a fresh reservation')

def stage_assets(parent,archive,model,hostlibs,root):
    """Private staging from fixed bytes; never execute archive files before verification."""
    m=c.load(parent);a=root/'assets';a.mkdir();rt=a/'runtime';rt.mkdir()
    archive=Path(archive);model=Path(model);need(filehash(archive)==m['runtime_archive_sha256'],'runtime archive mismatch')
    # Copy then verify private copies, avoiding mutable input paths during execution.
    tarcopy=root/'runtime.tar.gz';shutil.copyfile(archive,tarcopy);need(filehash(tarcopy)==m['runtime_archive_sha256'],'runtime changed during copy')
    shutil.copyfile(model,a/'model.gguf');need((a/'model.gguf').stat().st_size==m['model_bytes'] and filehash(a/'model.gguf')==m['model_sha256'],'model mismatch')
    with tarfile.open(tarcopy,'r:gz') as tf:
        members=tf.getmembers();seen=set()
        for item in members:
            p=Path(item.name);need(not p.is_absolute() and '..' not in p.parts and item.name not in seen,'archive path');seen.add(item.name)
            need(item.isfile() or item.isdir() or item.issym(),'archive type forbidden')
            if item.issym(): need(not Path(item.linkname).is_absolute() and '..' not in Path(item.linkname).parts,'symlink target forbidden')
        tf.extractall(rt,filter='data')
    host=rt/'hostlibs';host.mkdir()
    for rel,digest in m['runtime_files'].items():
        if rel.startswith('runtime/hostlibs/'):
            src=Path(hostlibs)/Path(rel).name;shutil.copyfile(src,a/rel)
    files={str(p.relative_to(a)):filehash(p) for p in rt.rglob('*') if p.is_file() and not p.is_symlink()}
    need(files==m['runtime_files'],'runtime file set or hash mismatch')
    for p in rt.rglob('*'):
        if p.is_symlink(): need(p.resolve(strict=True).is_relative_to(rt) and p.resolve().is_file(),'unsafe runtime symlink')
        else: p.chmod(0o755 if p.is_dir() or p.stat().st_mode&0o111 else 0o644)
    a.chmod(0o755);rt.chmod(0o755);(a/'model.gguf').chmod(0o644);return a

def docker_argv(m,assets):
    a=str(assets);need(',' not in a and '\n' not in a,'unsafe mount path')
    return ['create','--pull=never','--network','none','--ipc','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','32','--memory','2g','--memory-swap','2g','--cpus','1','--cpuset-cpus','0','--ulimit','cpu=60:60','--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=16m','--mount',f'type=bind,src={a},dst=/assets,readonly','--env','HOME=/tmp','--env','LD_LIBRARY_PATH='+m['environment']['LD_LIBRARY_PATH'],'--entrypoint',m['argv'][0],m['image'],*m['argv'][1:]]

def check_inspect(x,m,assets):
    h=x['HostConfig'];cfg=x['Config'];need(x['Image']==m['image_id'] and cfg['Image']==m['image'],'image mismatch')
    need(cfg['User']=='65534:65534' and cfg['Entrypoint']==m['argv'][:1] and cfg['Cmd']==m['argv'][1:],'command/user mismatch')
    need(h['NetworkMode']=='none' and h['IpcMode']=='none' and h['ReadonlyRootfs'] is True and h['CapDrop']==['ALL'] and h['PidsLimit']==32 and h['NanoCpus']==1000000000 and h['CpusetCpus']=='0' and h['Memory']==h['MemorySwap']==2147483648,'sandbox mismatch')
    need(not h['Privileged'] and not h.get('CapAdd') and not h.get('Devices') and not h.get('DeviceRequests') and not h.get('SecurityOpt',[]).count('seccomp=unconfined'),'privileges mismatch')
    need(any('no-new-privileges' in v for v in h['SecurityOpt']) and any(v['Name']=='cpu' and v['Hard']==v['Soft']==60 for v in h['Ulimits']),'security limit mismatch')
    mounts=x['Mounts'];need(len(mounts)==1 and mounts[0]['Source']==str(assets) and mounts[0]['Destination']=='/assets' and mounts[0]['RW'] is False and mounts[0]['Type']=='bind','mount mismatch')
    need(h['Tmpfs']=={'/tmp':'rw,noexec,nosuid,nodev,size=16m'},'tmpfs mismatch')

def bounded(argv,env,timeout=55,limit=65536):
    """Capture bounded output; killing the client is followed by container removal."""
    p=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,start_new_session=True)
    chunks={p.stdout:bytearray(),p.stderr:bytearray()};deadline=time.monotonic()+timeout
    try:
        with selectors.DefaultSelector() as sel:
            for f in chunks: sel.register(f,selectors.EVENT_READ)
            while sel.get_map():
                remain=deadline-time.monotonic();need(remain>0,'wall timeout')
                for key,_ in sel.select(remain):
                    data=os.read(key.fileobj.fileno(),4096)
                    if not data: sel.unregister(key.fileobj);continue
                    chunks[key.fileobj].extend(data);need(len(chunks[key.fileobj])<=limit,'output cap exceeded')
        need(p.wait(timeout=max(0.01,deadline-time.monotonic()))==0,'process failed')
        return bytes(chunks[p.stdout]),bytes(chunks[p.stderr])
    finally:
        if p.poll() is None: p.kill();p.wait()
        p.stdout.close();p.stderr.close()

def run(*,parent,trust,trust_pin,commitment,commitment_sig,evaluator_key,final_pin,grant,grant_sig,approval_key,ledger_dir,archive,model,hostlibs,before_launch):
    need(callable(before_launch),'G013 remote launch guard required')
    # All pins are operator supplied from independent trusted channel, not self-enrolled by this code.
    final=finalize(parent,trust,trust_pin,commitment,commitment_sig,evaluator_key)
    g=grant_check(final,final_pin,grant,grant_sig,approval_key,trust)
    ledger=Ledger(ledger_dir,g['ledger_id']);m=c.load(parent)
    with tempfile.TemporaryDirectory(prefix='g010-',dir=ledger.dir) as td:
        root=Path(td);assets=stage_assets(parent,archive,model,hostlibs,root)
        docker=Path('/usr/bin/docker');need(docker.is_file(),'Docker unavailable')
        config=root/'docker-config';config.mkdir()
        env={'PATH':'/usr/bin:/bin','HOME':str(root),'DOCKER_CONFIG':str(config),'LANG':'C.UTF-8'}
        prefix=[str(docker),'--host','unix:///var/run/docker.sock','--config',str(config)]
        def cmd(args,timeout=15):return bounded(prefix+args,env,timeout=timeout)
        # No network pulls; image must be preprovisioned by the operator.
        image= c.load(cmd(['image','inspect',m['image']])[0]);need(image[0]['Id']==m['image_id'],'local image mismatch')
        # Consume before creating container; failure or crash never refunds this call.
        grant_check(final,final_pin,grant,grant_sig,approval_key,trust)
        before_launch()
        ledger.reserve(final_pin,g['nonce'],sha(grant))
        name='g010-'+g['nonce']; receipt=dict(schema='g010-run-receipt-v1',manifest_sha256=final_pin,nonce=g['nonce'],model_calls_reserved=1,model_calls_observed=None,promotion_authorized=False,ledger_credit=False)
        error=None; cleanup=False; cid=None
        try:
            created=cmd(['create','--name',name,'--label','org.ofc.harness2.manifest='+final_pin,*docker_argv(m,assets)[1:]])[0].decode().strip();need(re.fullmatch('[0-9a-f]{64}',created),'invalid container ID');cid=created
            x=c.load(cmd(['inspect',cid])[0])[0];check_inspect(x,m,assets);need(x['Config']['Labels'].get('org.ofc.harness2.manifest')==final_pin,'label mismatch')
            stdout,stderr=cmd(['start','-a',cid],timeout=55);receipt['model_calls_observed']=1
            end=c.load(cmd(['inspect',cid])[0])[0]['State'];need(end['ExitCode']==0 and not end['Running'] and not end['OOMKilled'],'container did not exit cleanly')
            policy=c.closed_policy(stdout);receipt.update(policy=policy['policy'],raw_output=stdout.decode('utf-8'),raw_output_sha256=sha(stdout),stderr_sha256=sha(stderr),model_calls_observed=1)
        except Exception as exc: error=type(exc).__name__
        finally:
            if cid is not None:
                try: cmd(['rm','-f',cid]);cleanup=True
                except Exception: cleanup=False
        receipt['cleanup_confirmed']=cleanup;receipt['error']=error
        status='OUTPUT_RECORDED' if error is None and cleanup else 'FAILED_NO_RETRY';receipt['status']=status
        if status!='OUTPUT_RECORDED': receipt.pop('policy',None)
        raw=c.canonical(receipt); path=ledger.dir/('receipt-'+g['nonce']+'.json')
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
        fd=os.open(ledger.dir,os.O_DIRECTORY);os.fsync(fd);os.close(fd)
        ledger.finish(final_pin,status,sha(raw));return receipt

def main():
    ap=argparse.ArgumentParser(description=__doc__); sp=ap.add_subparsers(dest='action',required=True)
    def common(p):
        for name in ('parent','trust','commitment','commitment-sig','evaluator-key'):p.add_argument('--'+name,type=Path,required=True)
        p.add_argument('--trust-pin',required=True)
    f=sp.add_parser('freeze');common(f);f.add_argument('--out',type=Path,required=True)
    l=sp.add_parser('provision');l.add_argument('--ledger-dir',type=Path,required=True);l.add_argument('--ledger-id',required=True)
    r=sp.add_parser('run');common(r)
    for name in ('grant','grant-sig','approval-key','ledger-dir','archive','model','hostlibs'):r.add_argument('--'+name,type=Path,required=True)
    r.add_argument('--final-pin',required=True)
    a=ap.parse_args();args=vars(a);action=args.pop('action')
    if action=='provision':Ledger(a.ledger_dir,a.ledger_id).provision();return
    for k in ('parent','trust','commitment','commitment_sig','evaluator_key','grant','grant_sig','approval_key'):
        if k in args:args[k]=args[k].read_bytes()
    if action=='freeze':
        out=args.pop('out');raw=finalize(args['parent'],args['trust'],args['trust_pin'],args['commitment'],args['commitment_sig'],args['evaluator_key']);
        with out.open('xb') as f:f.write(raw)
        print(sha(raw));return
    raise SystemExit('G013: direct model invocation disabled; use reviewed broker/worker integration')
if __name__=='__main__':main()
