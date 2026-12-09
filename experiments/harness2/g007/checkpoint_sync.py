"""Read-only checkpoint synchronization. Trusted head is supplied independently.
Never writes remote refs or grants authorization. Requires a trusted local directory.
"""
import argparse, hashlib, json, os, re, subprocess, tempfile, fcntl
from pathlib import Path
BASE='6b44c67a4f69cdc7cbbd983356e5795a551b48fc'
PREFIX='experiments/harness2/checkpoints/'
SHA=re.compile(r'[0-9a-f]{40}')
def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],timeout=30).decode()
def require(x,msg):
    if not x: raise ValueError(msg)
def snapshot(repo,head):
    require(SHA.fullmatch(head),'invalid trusted head')
    require(git(repo,'rev-parse','--verify',head+'^{commit}').strip()==head,'head mismatch')
    commits=git(repo,'rev-list','--reverse',BASE+'..'+head).splitlines()
    require(0<len(commits)<=1000,'invalid chain length')
    prev=BASE; records=[]; seen=set()
    for n,c in enumerate(commits,1):
        p=PREFIX+f'{n:06d}.json'
        require(git(repo,'show','-s','--format=%P',c).strip()==prev,'nonlinear chain')
        require(git(repo,'diff-tree','--no-commit-id','--name-status','-r',c).strip()=='A\t'+p,'nonappend change')
        raw=git(repo,'show',c+':'+p); r=json.loads(raw)
        require(r['sequence']==n and r['previous_commit']==prev and r['ofc']==BASE,'identity mismatch')
        require(r['ledger_credit'] is False and r['promotion_authorized'] is False and r['model_calls']==0,'unauthorized record')
        require(r['run_id'] not in seen,'duplicate run');seen.add(r['run_id'])
        records.append(dict(commit=c,record=r,sha256=hashlib.sha256(raw.encode()).hexdigest()));prev=c
    require(prev==head,'chain head mismatch')
    return dict(schema='harness2-local-mirror-v1',head=head,records=records,promotion_authorized=False)
def sync(repo,head,directory):
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    dst=directory/'checkpoint.json'
    with open(directory/'.lock','a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        new=snapshot(repo,head)
        if dst.exists():
            old=json.loads(dst.read_text())
            require(old==snapshot(repo,old['head']),'local mirror integrity mismatch')
            require(old['records']==new['records'][:len(old['records'])],'stale or divergent anchor')
        fd,tmp=tempfile.mkstemp(prefix='.pending-',dir=directory)
        try:
            with os.fdopen(fd,'w') as f:
                json.dump(new,f,sort_keys=True);f.write('\n');f.flush();os.fsync(f.fileno())
            os.replace(tmp,dst)
            dfd=os.open(directory,os.O_DIRECTORY)
            try: os.fsync(dfd)
            finally: os.close(dfd)
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
        return new
def main():
    p=argparse.ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--trusted-head',required=True);p.add_argument('--directory',type=Path,required=True);a=p.parse_args()
    print(json.dumps(sync(a.repo,a.trusted_head,a.directory),sort_keys=True))
if __name__=='__main__': main()
