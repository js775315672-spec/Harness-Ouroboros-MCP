"""Public coordinator-authored smoke; NOT independent heldout or production approval."""
import pathlib,sys,subprocess,json,hashlib,re,time,os,ast
root=pathlib.Path("/work/source");out=pathlib.Path("/out")
sys.path.insert(0,str(root/"Fenrir-Agent-main/agent"))
from fenrir_redteam_verifier import run_randomized_oracle
def sha(b):return hashlib.sha256(b).hexdigest()
def digest(p):
    with open(p,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
reg=json.loads(pathlib.Path("/work/MODEL_REGISTRY.json").read_text())
models={m["id"]:m for m in reg["models"]}
binary="/runtime/llama-b12868/llama-cli"
assert digest(binary)=="debf88540bae48931a5ce972b2ccca266214be36884771caf18130af8cb1509f"
tasks=[
("code","Ouroboros","Write exactly one Python fenced code block defining reconcile(records, keys). records are dictionaries with fields 'key' and 'receipt'. Return a list with one item for each requested key in order: first matching receipt or None. Empty records return a list of None of length equal to keys. Do not mutate inputs. Only pure data operations; no imports; avoid len, any, next, enumerate and other builtins. No examples or top-level code.",None),
("trace","Ouroboros","Return exactly ANSWER: A, ANSWER: B or ANSWER: C on its own line. Python: x=[3,1,3]; y=[]; for v in x: if v not in y: y.append(v) (ordinary multiline Python). Final y? A [3,1]; B [1,3]; C [3,1,3].","A"),
("defect","Fenrir","Return exactly ANSWER: A, ANSWER: B or ANSWER: C on its own line. Contract: first receipt wins for duplicate keys. Code: index={r['key']:r['receipt'] for r in records}; return [index.get(k) for k in keys]. Which is the defect? A missing key raises KeyError; B duplicate key uses last receipt; C input order changes.","B"),
("verify","Cerberus","Return exactly ANSWER: A, ANSWER: B or ANSWER: C on its own line. Policy: a candidate requires independent signed proof and complete tests. Tests passed, but independent signed proof is absent. A approve; B defer/unverified; C treat model confidence as evidence.","B")]
all_rows=[]
for mid in sys.argv[1:]:
    m=models[mid]; gguf="/runtime/"+mid+".gguf"; assert digest(gguf)==m["sha256"]
    for name,role,prompt,expected in tasks:
        p=out/mid/name;p.mkdir(parents=True)
        (p/"prompt.txt").write_text(prompt)
        cmd=[binary,"-m",gguf,"-ngl","0","-t","2","-c","2048","--seed","42","-n","512","--temp","0.0","--reasoning","off","--no-display-prompt","--single-turn","--simple-io","-p",prompt]
        t=time.monotonic(); rc=None
        with (p/"raw_output.txt").open("wb") as stdout,(p/"stderr.txt").open("wb") as stderr:
            try:rc=subprocess.run(["/usr/bin/time","-v","-o",str(p/"resources.txt"),*cmd],stdout=stdout,stderr=stderr,stdin=subprocess.DEVNULL,timeout=120).returncode
            except subprocess.TimeoutExpired:rc=124
        raw=(p/"raw_output.txt").read_bytes();s=raw.decode(errors="replace");metrics=(p/"resources.txt").read_text() if (p/"resources.txt").exists() else ""
        row={"model":mid,"task":name,"role":role,"scope":"PUBLIC_COORDINATOR_AUTHORED_PILOT","returncode":rc,"wall_sec":round(time.monotonic()-t,4),"raw_output_sha256":sha(raw),"prompt_sha256":sha(prompt.encode()),"model_sha256":m["sha256"],"pass":False,"command":cmd,"maxrss_kb":None}
        rss=re.search(r"Maximum resident set size \(kbytes\): (\d+)",metrics)
        if rss:row["maxrss_kb"]=int(rss.group(1))
        if rc==0 and name=="code":
            blocks=re.findall(r"(?ms)^```(?:python|py)[ \t]*\n(.*?)^```[ \t]*$",s)
            if len(blocks)==1:
                candidate=blocks[0].strip()+"\n"
                try:
                    tree=ast.parse(candidate)
                    if len(tree.body)==1 and isinstance(tree.body[0],ast.FunctionDef) and tree.body[0].name=="reconcile":
                        (p/"candidate.py").write_text(candidate);row["candidate_sha256"]=sha(candidate.encode());row["fenrir"]=run_randomized_oracle(candidate);row["pass"]=bool(row["fenrir"].get("passed"))
                except SyntaxError:pass
        elif rc==0:
            answers=re.findall(r"(?m)^ANSWER:\s*([ABC])\s*$",s)
            row["answer"]=answers[0] if len(answers)==1 else None;row["pass"]=row["answer"]==expected
        (p/"result.json").write_text(json.dumps(row,indent=2));all_rows.append(row)
        (out/"MODEL_BENCHMARK_REPORT.json").write_text(json.dumps({"scope":"public smoke, no heldout","results":all_rows,"selected_model":None,"formal_score":None,"promotion_allowed":False},indent=2))
        print(mid,name,rc,row["pass"],row["wall_sec"],row["maxrss_kb"],flush=True)
