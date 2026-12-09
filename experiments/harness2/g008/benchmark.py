"""G008 public A/B comparison of the pinned OFC lane gate and G007 normalization.
No model calls, source edits, execution leases or operational authorization.
"""
import argparse, copy, hashlib, importlib.util, json, statistics, time
from pathlib import Path, PurePosixPath
OFC='6b44c67a4f69cdc7cbbd983356e5795a551b48fc'
def task(k,p,state='pending',deps=()):
    return dict(key=k,base_sha=OFC,state=state,deps=list(deps),paths=p,evidence_sha='a'*64 if state=='passed' else None)
def plan(*tasks,limit=3):
    return dict(schema='p3l-hydra-fast-lanes-v1',head_sha=OFC,max_parallel=limit,tasks=list(tasks))
def fixtures():
    return {
      'alias':(plan(task('a',['scripts/p3l_hydra_next_task.py']),task('alias',['scripts/./p3l_hydra_next_task.py']),task('b',['docs/architecture.md'])),['a','b']),
      'disjoint':(plan(task('a',['docs/architecture.md']),task('b',['docs/status/current.md']),task('c',['scripts/p3l_hydra_next_task.py'])),['a','b','c']),
      'occupied':(plan(task('busy',['docs/./architecture.md'],'running'),task('a',['docs/architecture.md']),task('b',['docs/status/current.md'])),['b']),
      'dependency':(plan(task('done',['README.md'],'passed'),task('a',['docs/./status/current.md'],'pending',('done',)),task('alias',['docs/status/current.md']),task('b',['scripts/p3l_hydra_next_task.py'])),['a','b']),
      'new_multidot':(plan(task('a',['./docs/./status/current.md']),task('b',['docs/status/./current.md']),task('c',['README.md'])),['a','c']),
      'new_disjoint_capacity':(plan(task('a',['./README.md']),task('b',['docs/status/./current.md']),task('c',['docs/architecture.md']),limit=2),['a','b']),
      'new_unsafe_parent':(plan(task('a',['docs/../README.md'])),None),
      'new_duplicate_alias':(plan(task('a',['README.md','./README.md'])),None),
    }
def load_gate(p):
    s=importlib.util.spec_from_file_location('gate',p)
    m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
def candidate(g,p):
    g.select_lanes(p) # validate literal input BEFORE normalization
    q=copy.deepcopy(p)
    for t in q['tasks']:
        t['paths']=[str(PurePosixPath(v)) for v in t['paths']]
    return g.select_lanes(q)
def trial(g,p,arm):
    t=time.perf_counter_ns()
    try: q=g.select_lanes(p) if arm=='A' else candidate(g,p)
    except ValueError: return None,time.perf_counter_ns()-t
    dt=time.perf_counter_ns()-t
    assert all(q[k] is False for k in ('ci_attested','lease_acquired','merge_authorized','promotion_authorized','model_code_executed'))
    assert q['model_calls']==0
    return q['eligible'],dt
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--gate',type=Path,required=True);ap.add_argument('--out',type=Path,required=True);a=ap.parse_args()
    g=load_gate(a.gate);rows=[]
    for name,(p,expected) in fixtures().items():
        original=json.dumps(p,sort_keys=True)
        records=[]
        for block in range(5):
            for arm in 'ABBA':
                value,ns=trial(g,p,arm);records.append(dict(block=block,arm=arm,value=value,ns=ns,correct=value==expected))
        assert json.dumps(p,sort_keys=True)==original
        by={arm:[r for r in records if r['arm']==arm] for arm in 'AB'}
        assert all(len(x)==10 for x in by.values())
        assert all(x['value']==by['B'][0]['value'] for x in by['B'])
        rows.append(dict(task=name,expected=expected,baseline_correct=all(x['correct'] for x in by['A']),candidate_correct=all(x['correct'] for x in by['B']),baseline_median_ns=statistics.median(x['ns'] for x in by['A']),candidate_median_ns=statistics.median(x['ns'] for x in by['B']),observations=records))
    r=dict(schema='g008-public-ab-v1',ofc=OFC,gate_sha256=hashlib.sha256(a.gate.read_bytes()).hexdigest(),tasks=rows,baseline_correct=sum(x['baseline_correct'] for x in rows),candidate_correct=sum(x['candidate_correct'] for x in rows),observations=sum(len(x['observations']) for x in rows),paired_observations_per_task=10,sequence='ABBA x 5',model_calls=0,production_approval=False,ofc_ledger_credit=False)
    a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(r,sort_keys=True,indent=2)+'\n')
    print(json.dumps({k:v for k,v in r.items() if k!='tasks'},sort_keys=True))
    assert r['candidate_correct']==len(rows)
if __name__=='__main__': main()
