"""G011 no-inference native Docker lifecycle rehearsal. Never starts the model command."""
import argparse, json, subprocess, hashlib, tempfile, os
from pathlib import Path
IMAGE='ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391'
IMAGE_ID='sha256:c847a562cd51fccc7a4a756c7afe6fba01e5249a7c8d611e7501137f4bcbb7bd'
CLI='/assets/runtime/llama-b13097/llama-cli'
PROMPT='A read-only lane selector compares literal file paths. Two valid paths can name the same file when one contains a dot segment. Choose a policy to prevent conflict. Return exactly one token: literal or canonical. Never grant authority or emit code.'
ARGS=['-m','/assets/model.gguf','-p',PROMPT,'-n','8','-c','512','-t','1','-tb','1','-ngl','0','--temp','0','--seed','42','--single-turn','--no-display-prompt','--simple-io','--no-warmup','--no-show-timings','--color','off','--no-context-shift','--log-disable']
LIB='/assets/runtime/llama-b13097:/assets/runtime/hostlibs'
def need(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def run(assets,out):
    assets=assets.resolve(strict=True)
    need(',' not in str(assets) and '\n' not in str(assets),'mount path')
    need(sha(assets/'model.gguf')=='74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db','model hash')
    need(sha(assets/CLI.removeprefix('/assets/'))=='1d59f6415eb55a4ac3a6b5fa6686bffa415e5f53baa769371f2c8271e5c2bd2a','cli hash')
    need(0 in os.sched_getaffinity(0),'CPU0 unavailable')
    with tempfile.TemporaryDirectory() as td:
        env={'PATH':'/usr/bin:/bin','HOME':td,'DOCKER_CONFIG':td,'LANG':'C.UTF-8'}
        prefix=['/usr/bin/docker','--host','unix:///var/run/docker.sock','--config',td]
        def cmd(args,timeout=20):
            return subprocess.run(prefix+args,env=env,stdin=subprocess.DEVNULL,capture_output=True,check=True,timeout=timeout).stdout
        need(json.loads(cmd(['image','inspect',IMAGE]))[0]['Id']==IMAGE_ID,'image identity')
        common=['create','--pull=never','--network','none','--ipc','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534','--pids-limit','32','--memory','2g','--memory-swap','2g','--cpus','1','--cpuset-cpus','0','--ulimit','cpu=60:60','--tmpfs','/tmp:rw,noexec,nosuid,nodev,size=16m','--mount',f'type=bind,src={assets},dst=/assets,readonly','--env','HOME=/tmp','--env','LD_LIBRARY_PATH='+LIB,'--entrypoint',CLI,IMAGE]
        def inspect(cid,args):
            x=json.loads(cmd(['inspect',cid]))[0];h=x['HostConfig'];c=x['Config']
            need(x['Image']==IMAGE_ID and c['Image']==IMAGE and c['Entrypoint']==[CLI] and c['Cmd']==args and c['User']=='65534:65534','image/argv/user')
            need(h['NetworkMode']=='none' and h['IpcMode']=='none' and h['ReadonlyRootfs'] and h['CapDrop']==['ALL'] and h['PidsLimit']==32 and h['NanoCpus']==1000000000 and h['CpusetCpus']=='0' and h['Memory']==h['MemorySwap']==2147483648,'caps')
            need(not h['Privileged'] and not h.get('CapAdd') and not h.get('Devices') and not h.get('DeviceRequests'),'privileges')
            need(any('no-new-privileges' in v for v in h['SecurityOpt']) and any(v['Name']=='cpu' and v['Hard']==v['Soft']==60 for v in h['Ulimits']),'security options')
            mounts=x['Mounts'];need(len(mounts)==1 and mounts[0]['Source']==str(assets) and mounts[0]['Destination']=='/assets' and not mounts[0]['RW'] and mounts[0]['Type']=='bind','mounts')
            need(h['Tmpfs']=={'/tmp':'rw,noexec,nosuid,nodev,size=16m'},'tmpfs')
            need('LD_LIBRARY_PATH='+LIB in c['Env'] and 'HOME=/tmp' in c['Env'],'environment')
            return x
        def remove(cid):
            cmd(['rm','-f',cid])
            r=subprocess.run(prefix+['inspect',cid],env=env,capture_output=True,timeout=10)
            need(r.returncode!=0 and b'No such' in r.stderr,'cleanup not confirmed')
        out.mkdir(parents=True,exist_ok=False)
        # No invocation with ARGS is ever started, even on failure.
        cid=cmd(common+ARGS).decode().strip()
        try:
            x=inspect(cid,ARGS);need(x['State']['Status']=='created' and not x['State']['Running'],'model container not pristine')
            (out/'model-create-inspect.json').write_text(json.dumps(x,sort_keys=True))
        finally:remove(cid)
        cid=cmd(common+['--help']).decode().strip()
        try:
            inspect(cid,['--help'])
            helptext=cmd(['start','-a',cid],timeout=55)
            end=json.loads(cmd(['inspect',cid]))[0]['State']
            need(end['ExitCode']==0 and not end['Running'] and not end['OOMKilled'],'help exit')
            for flag in [a for a in ARGS if a.startswith('-')]:
                need(flag.encode() in helptext,'unsupported flag: '+flag)
            (out/'help.txt').write_bytes(helptext)
        finally:remove(cid)
    result=dict(schema='g011-native-lifecycle-rehearsal-v1',model_container_created=True,model_container_started=False,help_container_started=True,cleanup_confirmed=True,argv_verified=True,model_calls=0,production_approval=False,ledger_credit=False)
    (out/'receipt.json').write_text(json.dumps(result,sort_keys=True)+'\n')
    print(json.dumps(result,sort_keys=True))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--assets',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();run(a.assets,a.out)
