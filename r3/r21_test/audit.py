"""Record observed Ninja inputs, toolchain and ELF dependency closure; never run llama-cli."""
import os,sys,subprocess,hashlib,json,base64,zlib,re,shlex
from pathlib import Path
root=Path(sys.argv[1]); ninja=sys.argv[2]; replica=sys.argv[3]; build=root/'build'; binary=build/'bin/llama-cli'
def sha(p):
    with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def out(*args):return subprocess.check_output(args,text=True,env=dict(os.environ,LC_ALL='C'))
def canonical(obj):return json.dumps(obj,sort_keys=True,separators=(',',':')).encode()
def digest(obj):return hashlib.sha256(canonical(obj)).hexdigest()
def emit(label,obj):
    data=base64.b64encode(zlib.compress(canonical(obj),9)).decode(); chunks=[data[i:i+3000] for i in range(0,len(data),3000)]
    for i,c in enumerate(chunks): print(f'R21_EVIDENCE {replica} {label} {i+1}/{len(chunks)} {c}',flush=True)
expected='4e8ee2aeef6d586e2307ab046ee382f81f4f8808328dc0d687ca12ca3283d4e0'
assert sha(binary)==expected,'R2_PIN_MISMATCH'
assert binary.stat().st_size==23524608,'R2_SIZE_MISMATCH'
# All observed Ninja dependency files + compile translation units + command-line file inputs.
files=set(); unresolved=[]
def add(p,base=build):
    p=Path(p); p=p if p.is_absolute() else base/p
    if p.is_file():files.add(str(p.resolve()))
    else:unresolved.append(str(p))
for l in out(ninja,'-C',str(build),'-t','deps').splitlines():
    if l.startswith('    ') and l.strip(): add(l.strip())
for x in json.loads((build/'compile_commands.json').read_text()):add(x['file'],Path(x['directory']))
# Inspect link/archive commands without executing. Track paths that resolve to real input files.
for l in out(ninja,'-C',str(build),'-t','commands','llama-cli').splitlines():
    for token in shlex.split(l):
        if token.startswith('-') or token in {'&&',';','||'}:continue
        p=Path(token);p=p if p.is_absolute() else build/p
        if p.is_file():files.add(str(p.resolve()))
# Include build tool binaries and GCC implicit startup/runtime libraries.
for line in (root/'tools.txt').read_text().splitlines():add(line.split(maxsplit=1)[1])
for name in ['crt1.o','Scrt1.o','crti.o','crtn.o','crtbeginS.o','crtendS.o','libgcc.a','libgcc_s.so','libstdc++.so','libgomp.so','libc.so','libm.so','libpthread.a']:
    p=out('/usr/bin/gcc-15','-print-file-name='+name).strip()
    if Path(p).is_file():add(p)
# Recursively resolve DT_NEEDED and the ELF interpreter using static ELF metadata, not ldd.
cache={}
for l in out('/sbin/ldconfig','-p').splitlines():
    m=re.match(r'\s*(\S+)\s+\([^)]*x86-64[^)]*\)\s+=>\s+(\S+)',l)
    if m:cache.setdefault(m[1],m[2])
runtime={}; queue=[str(binary)]; seen=set()
while queue:
    f=queue.pop(); real=str(Path(f).resolve())
    if real in seen:continue
    seen.add(real)
    for lib in re.findall(r'\(NEEDED\).*?\[(.*?)\]',out('/usr/bin/readelf','-d',f)):
        if lib not in cache:raise RuntimeError('UNRESOLVED_ELF:'+lib)
        p=cache[lib];runtime[p]=sha(p);queue.append(p);add(p)
    m=re.search(r'Requesting program interpreter: (.*?)\]',out('/usr/bin/readelf','-l',f))
    if m:
        p=m[1];runtime[p]=sha(p);queue.append(p);add(p)
assert runtime
# Package ownership for observed paths (dpkg list including canonical usrmerge aliases).
sysfiles={f for f in files if not f.startswith(str(root)+'/')}; owners={}; relevant=set()
for listing in sorted(Path('/var/lib/dpkg/info').glob('*.list')):
    pkg=listing.name[:-5]
    for l in listing.read_text(errors='replace').splitlines():
        if l in sysfiles:owners.setdefault(l,set()).add(pkg);relevant.add(pkg)
        if l.startswith(('/lib/','/lib64/','/bin/','/sbin/')) and '/usr'+l in sysfiles:owners.setdefault('/usr'+l,set()).add(pkg);relevant.add(pkg)
# Package inventory is same observation as R2 (full text retained as compressed log evidence).
packages=(root/'packages.txt').read_text().splitlines()
package_rows={ (x.split('\t')[0]+':'+x.split('\t')[2]):x for x in packages if len(x.split('\t'))==3}
relevant_rows=sorted({x for k,x in package_rows.items() if k in relevant or k.split(':')[0] in relevant})
# File hashes separate system inputs, project source, and build generated outputs (may include ELF objects).
manifest={f:sha(f) for f in sorted(files)}
summary={'replica':replica,'binary_sha256':sha(binary),'binary_bytes':binary.stat().st_size,'package_count':len(packages),'inventory_sha256':sha(root/'packages.txt'),'observed_files':len(files),'unresolved_ninja_paths':sorted(set(unresolved))[:100],'unresolved_count':len(set(unresolved)),'system_files':len(sysfiles),'system_inputs_sha256':digest({f:manifest[f] for f in sorted(sysfiles)}),'source_inputs_sha256':digest({f:manifest[f] for f in manifest if f.startswith(str(root/'src')+'/')}),'generated_inputs_sha256':digest({f:manifest[f] for f in manifest if f.startswith(str(build)+'/')}),'runtime_closure_sha256':digest(runtime),'runtime_files':runtime,'relevant_package_count':len(relevant_rows),'relevant_packages_sha256':digest(relevant_rows),'unowned_system_files':sorted(sysfiles-set(owners)),'real_model_calls':0,'binary_executed':False}
(root/'r21_dependencies.json').write_bytes(canonical(summary))
emit('packages',packages);emit('observed_files',manifest);emit('owners',{k:sorted(v) for k,v in owners.items()});emit('relevant_packages',relevant_rows)
print('R21_DEPENDENCIES '+json.dumps(summary,sort_keys=True),flush=True)
