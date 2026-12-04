import pathlib, sys, subprocess, os, re, json, time, hashlib
root=pathlib.Path(sys.argv[1]).resolve(); out=pathlib.Path(sys.argv[2]).resolve();out.mkdir(exist_ok=True)
o=root/"Harness-Ouroboros-MCP-main";c=root/"Cerberus-main";f=root/"Fenrir-Agent-main"
suites=[]
def add(name,cwd,args,py_path=""):suites.append((name,cwd,args,py_path))
for name,r in (("cerberus",c),("fenrir",f),("ouroboros",o)):
    add("registry_"+name,r/"agent",["test_cycle_registry.py","-v"])
add("fenrir_redteam_verifier",f/"agent",["fenrir_redteam_verifier.py","-v"])
for name in ("g002","g005","n002","oril_docs","stress_p9_p11","evolution_v2"):
    add("ouroboros_"+name,o,["-m","unittest","discover","-s","tests","-p","test_"+name+".py","-v"])
add("legacy_n002_cerberus_gate",root,["tests/test_n002_cerberus_gate.py","-v"],str(c/"agent"))
add("legacy_n002_scheduler",root,["tests/test_n002_scheduler.py","-v"],str(o))
add("n003_independent",root,["tests/test_n003_independent.py",str(root),"-v"])
for name in ("n004_independent","n006_independent","n008_independent","n010_context_binding","n013_effect_reconciliation"):
    add(name,root,["tests/test_"+name+".py","-v"],str(root/"tests"))
add("router",root,["test_router.py","-v"],str(root/"src"))
for n in ("me11_integration","me12_guards","me13_safety_and_routing","me14_guards","me15_durable_safety","me16_guards"):
    add(n,root,["tests/test_"+n+".py","-v"],str(root/"src"))
add("me16a_supervisor",root,["tests/test_me16a_supervisor.py","-v"],str(root/"src"))
for n in ("me17_crash_recovery","me17_cas_aba","me18_guards"):
    add(n,root,["tests/test_"+n+".py","-v"],str(root/"src"))
results={}
for name,cwd,args,pp in suites:
    t=time.monotonic()
    env={**os.environ,"PYTHONPATH":pp,"PYTHONDONTWRITEBYTECODE":"1"}
    # No token or production credentials in subprocess.
    for key in ("GH_TOKEN","GITHUB_TOKEN","ACTIONS_RUNTIME_TOKEN"):env.pop(key,None)
    try:
        proc=subprocess.run([sys.executable,"-B","-W","error::ResourceWarning",*args],cwd=cwd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120,text=True)
        log=proc.stdout;rc=proc.returncode
    except subprocess.TimeoutExpired as e:
        log=(e.stdout or b"").decode(errors="replace") if isinstance(e.stdout,bytes) else e.stdout or "";rc=124
    (out/(name+".log")).write_text(log)
    ran=re.findall(r"Ran (\d+) tests? in",log)
    fail=re.findall(r"failures=(\d+)",log);err=re.findall(r"errors=(\d+)",log);skip=re.findall(r"skipped=(\d+)",log)
    n=int(ran[-1]) if ran else 0; failures=int(fail[-1]) if fail else 0;errors=int(err[-1]) if err else 0;skipped=int(skip[-1]) if skip else 0
    passed=n-failures-errors-skipped if ran and (rc==0 or failures or errors) else 0
    results[name]={"rc":rc,"ran":n,"passed":passed,"failures":failures,"errors":errors,"skipped":skipped,"wall_sec":round(time.monotonic()-t,3)}
    print(name,results[name],flush=True)
report={"suites":results,"expected_tests":199,"totals":{k:sum(x[k] for x in results.values()) for k in ("ran","passed","failures","errors","skipped")},"known_contract_failures_are_not_waived":True}
(out/"TEST_REPORT.json").write_text(json.dumps(report,indent=2))
print(json.dumps(report))
sys.exit(0 if report["totals"]["ran"]==199 and all(r["rc"]==0 for r in results.values()) else 1)
