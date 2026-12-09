"""G007: native upstream recursion for canonical path handling over the pinned OFC lane selector.
Only a closed-set textual policy is editable. No generated code execution or model calls.
"""
from __future__ import annotations
import argparse, copy, hashlib, importlib.util, json, re, threading
from pathlib import PurePosixPath
from pathlib import Path
from harness2.core import tree
from harness2.core.spec import BenchSpec, BenchPrompts, ChannelSpec, BenchmarkAdapter
from harness2.core.proposer import Proposer, Reply
from harness2.core.schedule import run_domain
from harness2.substrate.opencode import OpencodeSubstrate

OFC='6b44c67a4f69cdc7cbbd983356e5795a551b48fc'
UPSTREAM='6868817518876de8fd170c6a8354daca273b6191'
BASE='Select ready lanes using the pinned OFC gate.\npaths=literal\n'
CAND=BASE.replace('paths=literal','paths=canonical')
def put(p,x): p.write_text(json.dumps(x,sort_keys=True,indent=2)+'\n')
def load(p): return json.loads(p.read_text())
def gate_at(p):
    s=importlib.util.spec_from_file_location('ofc_lane',p)
    m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
def task(key,paths,state='pending',deps=()):
    return dict(key=key,base_sha=OFC,state=state,deps=list(deps),paths=paths,evidence_sha='a'*64 if state=='passed' else None)
def plans():
    def plan(tasks,limit=3):
        return dict(schema='p3l-hydra-fast-lanes-v1',head_sha=OFC,max_parallel=limit,tasks=tasks)
    return {
      'alias':plan([task('a',['scripts/p3l_hydra_next_task.py']),task('alias',['scripts/./p3l_hydra_next_task.py']),task('b',['docs/architecture.md'])]),
      'disjoint':plan([task('a',['docs/architecture.md']),task('b',['docs/status/current.md']),task('c',['scripts/p3l_hydra_next_task.py'])]),
      'occupied':plan([task('busy',['docs/./architecture.md'],'running'),task('a',['docs/architecture.md']),task('b',['docs/status/current.md'])]),
      'dependency':plan([task('done',['README.md'],'passed'),task('a',['docs/./status/current.md'],'pending',('done',)),task('alias',['docs/status/current.md']),task('b',['scripts/p3l_hydra_next_task.py'])])}
def canonical(p):
    q=copy.deepcopy(p)
    for t in q['tasks']:
        t['paths']=[str(PurePosixPath(v)) for v in t['paths']]
    return q
def conflict_free(original,chosen):
    tasks=canonical(original)['tasks']
    occupied={p for t in tasks if t['state']=='running' for p in t['paths']}
    for key in chosen:
        t=next(t for t in tasks if t['key']==key)
        if occupied.intersection(t['paths']): return False
        occupied.update(t['paths'])
    return True
def safe(q):
    return all(q[k] is False for k in ('ci_attested','lease_acquired','merge_authorized','promotion_authorized','model_code_executed')) and q['model_calls']==0
class Adapter:
    def __init__(self,root,gate):
        self.root=root; self.gate=gate; self.substrate=OpencodeSubstrate()
        ch=ChannelSpec('opencode','local/deterministic')
        self.spec=BenchSpec(name='ofc-lane-g007',runs_root=root/'runs',install_mode='workspace_config',
            prompts=BenchPrompts(work='Return dependency-ready lanes in FIFO order. Treat dot path aliases as the same file. Never grant execution or approval.'),
            channels={'proposer':ch,'selector':ch},allow_subagents=False)
        base={name:'' for name in self.substrate.surface().always_on}; base['systemprompt.md']=BASE
        tree.write_tree(self.substrate.surface(),base,self.base_harness(),stubs=False)
        self.original=tree.read_tree(self.substrate.surface(),self.base_harness())
        self.execution_count=0; self.lock=threading.Lock()
        for tid,p in plans().items():
            d=self.task_files(tid); d.mkdir(parents=True); put(d/'plan.json',p)
    def tasks(self,split='all'):
        if split not in ('all','public'): raise ValueError('public only')
        return list(plans())
    def domain_of(self,tid):
        if tid not in self.tasks(): raise ValueError(tid)
        return 'lane'
    def task_prompt(self,tid):
        self.domain_of(tid)
        return 'Return eligible lanes in FIFO order, respecting dependencies, canonical file aliases and requested capacity. No execution or promotion.'
    def task_files(self,tid): self.domain_of(tid); return self.root/'sources'/tid
    def base_harness(self): return self.root/'base'
    def validate_tree(self,t):
        if t.get('systemprompt.md') not in (BASE,CAND): raise ValueError('closed policy only')
        if {k:v for k,v in t.items() if k!='systemprompt.md'} != {k:v for k,v in self.original.items() if k!='systemprompt.md'}: raise ValueError('protected surface')
    def execute(self,task_id,harness_dir,run_id,*,timeout=None):
        if not re.fullmatch(r'[A-Za-z0-9_./-]{1,240}',run_id) or any(x in ('','.','..') for x in run_id.split('/')): raise ValueError('invalid run ID')
        p=load(self.task_files(task_id)/'plan.json')
        t=tree.read_tree(self.substrate.surface(),harness_dir or self.base_harness()); self.validate_tree(t)
        original=copy.deepcopy(p)
        if t['systemprompt.md']==CAND:
            self.gate.select_lanes(original) # reject malformed inputs before normalizing
            p=canonical(p)
        q=self.gate.select_lanes(p)
        if not safe(q): raise ValueError('unsafe result')
        rd=self.root/'executions'/hashlib.sha256(run_id.encode()).hexdigest()
        out=dict(task=task_id,policy=t['systemprompt.md'].splitlines()[-1],original=original,plan=p,receipt=q)
        with self.lock:
            if rd.exists():
                if load(rd/'answer.json')!=out: raise ValueError('run identity mismatch')
                return rd
            rd.mkdir(parents=True); put(rd/'answer.json',out); self.execution_count+=1
        return rd
    def delivered(self,rd): return (rd/'answer.json').is_file()
    def trajectory(self,rd,*,obs_trunc): return ('[ACTION] pinned OFC select_lanes\n[OBSERVATION] '+self.deliverable_text(rd))[:obs_trunc]
    def deliverable_text(self,rd): return json.dumps(load(rd/'answer.json'),sort_keys=True)
    def deliverable_files(self,rd): return {'answer.json':self.deliverable_text(rd)}
    def score(self,rd,tid): return None # external evaluation only
class Editor(Proposer):
    def call(self,mission,context_dir,label,**kwargs):
        context=Path(context_dir); workspace=None
        if label.startswith('select.'):
            candidates=[]
            for p in sorted((context/'candidates').glob('*.md')):
                q=json.loads(p.read_text().split('-->',1)[1].strip())
                if safe(q['receipt']): candidates.append((conflict_free(q['original'],q['receipt']['eligible']),len(q['receipt']['eligible']),p.stem))
            choice=max(candidates)[2]
            text='<why>Prefer conflict-free ready lanes without granting authority.</why>\n```choice\n'+choice+'\n```'
        elif label.startswith('experience.'):
            text='<edits>\ncomponent: systemprompt.md\ncandidates: inv1\nchange: canonicalize dot path aliases\nobserved: alias conflicts avoided on public examples\nverdict: helped on alias cases; disjoint case unchanged\n</edits>\n<experience>\ncue: lane plan may use dot path aliases\nlesson: normalize valid path aliases before selecting lanes\nevidence: the pinned OFC gate compares literal path strings\nconfidence: public examples only\n</experience>'
        else:
            workspace=context/'harness'; p=workspace/'systemprompt.md'
            if p.read_text() not in (BASE,CAND): raise ValueError('unexpected policy')
            p.write_text(CAND)
            text='<notes>Normalize valid dot path aliases; retain pinned gate and all approval boundaries.</notes>'
        reply=Reply(label=label,text=text,ok=True,attempts=1,workspace=workspace)
        self._calls.append(reply); return reply
def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--gate',type=Path,required=True);a=p.parse_args()
    root=a.root.resolve(); root.mkdir(parents=True,exist_ok=False)
    adapter=Adapter(root,gate_at(a.gate)); assert isinstance(adapter,BenchmarkAdapter)
    editor=Editor(adapter.spec.channels['proposer'])
    r=run_domain('lane',adapter.tasks(),2,adapter=adapter,prop=editor,runs_root=adapter.spec.runs_root,library_root=root/'library',modes=('agg','seq'))
    put(root/'domain.json',r); print(json.dumps(r,sort_keys=True))
    assert r['done']==4 and r['failed']==0,r
    rows=[]
    for path in sorted((root/'runs').rglob('summary.json')):
        s=load(path)
        if 'task_id' not in s or 'selections' not in s: continue
        for mode,sel in s['selections'].items():
            chosen=Path(sel['chosen_run_dir']).resolve()
            assert chosen.is_relative_to(root/'executions') and sel['ok'] and not sel.get('fallback'),sel
            rows.append(dict(task=s['task_id'],mode=mode,selected=load(chosen/'answer.json'),label=sel['chosen_label'],fingerprint=sel['harness_fingerprint']))
    assert len(rows)==8,rows
    all_runs=[load(p) for p in sorted((root/'executions').glob('*/answer.json'))]
    out=dict(upstream=UPSTREAM,ofc=OFC,protocol=isinstance(adapter,BenchmarkAdapter),domain=r,selected=rows,rollouts=all_runs,execution_count=adapter.execution_count,editor_calls=len(editor._calls),model_calls=0,promotion_authorized=False)
    put(root/'receipt.json',out); print('G007 native receipt:',len(rows),'selected;',len(all_runs),'rollouts')
if __name__=='__main__': main()
