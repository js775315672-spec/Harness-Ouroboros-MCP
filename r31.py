"""Dormant R3.1 qualification path. GET-only remote observations; no inference or CAS."""
from __future__ import annotations
import argparse, hashlib, json, os, re, subprocess, sys, tempfile, urllib.request, urllib.error, zipfile
from pathlib import Path
from urllib.parse import quote
ROOT=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
sys.path.insert(0,str(ROOT/'r3'))
from verify_contract import verify as verify_r3, sha, require
from verify_runtime import verify_local

MANIFEST='MANIFEST.sha256'
BINDING_SCHEMA='ofc.r31.external.review_binding.v1'
R3_ARCHIVE='be813e595a113f9a023d912622d232371f6f028ab83494daea5117e3bf9e3680'
R3_CONTRACT='9c45ff404bb446a9b88f74065636abd4d6412d1df0c2ca50830ca703663f1cb2'
QUAL='aef95ce8d22b0766a88457a4f9b45d24331ac4e6da2f66b54e07c7b5556626c7'
SOURCE='js775315672-spec/Harness-Ouroboros-MCP'
LEDGER='js775315672-spec/OFC-Remote-Ledger'
HEAD='6410f11e0d659f396d418c5ed9702f5fd26ab39f'
TREE='ca8d3b1a50d19807600a82f93b048ecb1e99cdca'
REVIEW='exp/ofc-g285-single-cpu-r3-review-r1'
BUILD_ROOT=Path('/tmp/ofc-r2-deterministic-v1')
APPROVAL_NAMES=('OFC_APPROVAL_TOKEN_JSON','OFC_APPROVER_PUBKEY_PEM','OFC_REMOTE_LEDGER_TOKEN')

def parse_json(path):
    def unique(pairs):
        d={}
        for k,v in pairs:
            require(k not in d,'DUPLICATE_JSON_KEY');d[k]=v
        return d
    return json.loads(Path(path).read_text(),object_pairs_hook=unique)

def valid_hex(v,n):return isinstance(v,str) and re.fullmatch('[0-9a-f]{%s}'%n,v) is not None

def verify_manifest(root,expected):
    root=Path(root).resolve(); m=root/MANIFEST
    require(valid_hex(expected,64) and m.is_file() and not m.is_symlink() and sha(m)==expected,'MANIFEST_EXTERNAL_PIN')
    recorded={}
    for line in m.read_text().splitlines():
        h,sep,name=line.partition('  '); p=Path(name)
        require(sep and valid_hex(h,64) and name==p.as_posix() and not p.is_absolute() and '..' not in p.parts and name not in recorded and name!=MANIFEST and '.git' not in p.parts,'MANIFEST_ENTRY')
        recorded[name]=h
    actual={}
    for p in root.rglob('*'):
        rel=p.relative_to(root)
        if rel.parts[0]=='.git':continue
        require(not p.is_symlink(),'SYMLINK_FORBIDDEN:'+str(rel))
        if p.is_dir():continue
        require(p.is_file(),'SPECIAL_FILE:'+str(rel))
        if rel.as_posix()!=MANIFEST:actual[rel.as_posix()]=sha(p)
    require(recorded==actual,'MANIFEST_CONTENT_OR_FILE_SET_MISMATCH')
    return len(recorded)

def verify_package(root,expected_manifest,review_checkout=False):
    n=verify_manifest(root,expected_manifest); root=Path(root)
    c=parse_json(root/'r31_contract.json'); r=verify_r3(root/'r3');t=r['target'];
    require(c['schema']=='ofc.r31.deployment.review.v1' and c['status']=='DORMANT_REVIEW_ONLY_UNREGISTERED','STATE')
    require(c['r3_archive_sha256']==R3_ARCHIVE==sha(root/'source/OFC_R3_FINAL_EXECUTION_CONTRACT_REVIEW.zip') and c['r3_contract_sha256']==R3_CONTRACT==sha(root/'r3/FINAL_EXECUTION_CONTRACT_R3.json') and c['qualification_contract_sha256']==QUAL==r['qualification_contract_sha256'],'R3_PINS')
    require(c['deployment_authorized'] is False and c['signable_for_inference'] is False and c['future_operational_commit'] is None and c['registration_state']=='UNREGISTERED' and c['external_review_binding_required'] is True and c['real_model_calls']==0 and c['operational_approval_consumed'] is False and c['promotion_status']=='BLOCKED' and c['max_cost_minor']==0,'REVIEW_ONLY')
    require(c['repository']==SOURCE==t['repository'] and c['repository_id']==1458516063 and c['review_branch']==REVIEW==t['review_build_branch'] and c['future_operational_branch']==t['proposed_future_execution_branch'],'SOURCE_TARGET')
    l=c['ledger'];require(l['repo']==LEDGER==t['remote_ledger_repo'] and l['repo_id']==1492203269 and l['branch']==t['remote_ledger_branch']=='ledger/h2-g044-runtime-v1' and l['head']==HEAD==t['expected_ledger_initial_head'] and l['tree']==TREE and l['entries']==[{'path':'README.md','mode':'100644','type':'blob','sha':'9332e1e66191571c958fc6801cab1a4d5f3c66fb'}],'LEDGER_TARGET')
    # R3 snapshot is an exact expansion of the frozen ZIP, not edited source.
    with zipfile.ZipFile(root/'source/OFC_R3_FINAL_EXECUTION_CONTRACT_REVIEW.zip') as z:
        require(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),'R3_ZIP')
        require(set(z.namelist())=={p.relative_to(root/'r3').as_posix() for p in (root/'r3').rglob('*') if p.is_file()},'R3_SNAPSHOT_SET')
        for k in z.namelist():require(z.read(k)==(root/'r3'/k).read_bytes(),'R3_SNAPSHOT_DRIFT:'+k)
    for a,b in [('build.sh','build_review.sh'),('audit.py','audit.py')]:require((root/'r21_test'/a).read_bytes()==(root/'r3/r21_test'/b).read_bytes(),'BUILD_RECIPE_DRIFT')
    with zipfile.ZipFile(root/'r3/source_archives/OFC_R21_DEPENDENCY_COMBINED_CANDIDATE.zip') as z:
        for k in ('prepare.py','check.py','r1.zip.b64'):require(z.read('r21_test/'+k)==(root/'r21_test'/k).read_bytes(),'PROBE_SOURCE_DRIFT')
    workflows=root/'.github/workflows'
    if review_checkout:
        active=workflows/'ofc_r31_qualification.yml'
        require(workflows.is_dir() and list(workflows.iterdir())==[active] and active.is_file() and active.read_bytes()==(root/'workflow_templates/ofc_r31_qualification.yml.disabled').read_bytes(),'REVIEW_WORKFLOW_EXACT_COPY_REQUIRED')
    else:require(not workflows.exists(),'ACTIVE_WORKFLOW_FORBIDDEN')
    return c,r,n

def git(root,*args):
    env={'PATH':'/usr/bin:/bin','LC_ALL':'C','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_OPTIONAL_LOCKS':'0'}
    return subprocess.check_output(['/usr/bin/git','-C',str(root),*args],text=True,env=env,stderr=subprocess.DEVNULL,timeout=15).strip()

def checkout(root):
    require(Path(git(root,'rev-parse','--show-toplevel')).resolve()==Path(root).resolve(),'CHECKOUT_ROOT')
    require(not git(root,'status','--porcelain=v1','--untracked-files=all'),'DIRTY_CHECKOUT')
    # Reject ignored, untracked or non-regular content through exact manifest + tracked file list.
    listed=set(git(root,'ls-files').splitlines()); files={p.relative_to(root).as_posix() for p in Path(root).rglob('*') if p.is_file() and p.relative_to(root).parts[0]!='.git'}
    require(listed==files,'TRACKED_FILE_SET_MISMATCH')
    return git(root,'rev-parse','HEAD'),git(root,'rev-parse','HEAD^{tree}')

def make_binding(root,expected_manifest,output):
    c,_,_=verify_package(root,expected_manifest,review_checkout=True); commit,tree=checkout(root)
    b={'schema':BINDING_SCHEMA,'repository':c['repository'],'repository_id':c['repository_id'],'branch':c['review_branch'],'commit':commit,'tree':tree,'manifest_sha256':expected_manifest,'r31_contract_sha256':sha(Path(root)/'r31_contract.json'),'mode':'REVIEW_ONLY','signable_for_inference':False,'deployment_authorized':False}
    output=Path(output).resolve();require(not output.is_relative_to(Path(root).resolve()),'BINDING_MUST_BE_EXTERNAL')
    with output.open('x') as f:json.dump(b,f,sort_keys=True,indent=2);f.write('\n')
    return b

def verify_binding(root,binding_file,expected_binding,expected_manifest,env):
    c,r,n=verify_package(root,expected_manifest,review_checkout=True); p=Path(binding_file).resolve()
    require(not p.is_relative_to(Path(root).resolve()) and valid_hex(expected_binding,64) and sha(p)==expected_binding,'EXTERNAL_BINDING_PIN')
    b=parse_json(p);commit,tree=checkout(root)
    want={'schema':BINDING_SCHEMA,'repository':c['repository'],'repository_id':c['repository_id'],'branch':c['review_branch'],'commit':commit,'tree':tree,'manifest_sha256':expected_manifest,'r31_contract_sha256':sha(Path(root)/'r31_contract.json'),'mode':'REVIEW_ONLY','signable_for_inference':False,'deployment_authorized':False}
    require(b==want and valid_hex(commit,40) and valid_hex(tree,40),'DEPLOYMENT_BINDING_MISMATCH')
    require(env.get('GITHUB_REPOSITORY')==SOURCE and env.get('GITHUB_REF')=='refs/heads/'+REVIEW and env.get('GITHUB_REF_NAME')==REVIEW and env.get('GITHUB_SHA')==commit and env.get('GITHUB_RUN_ATTEMPT')=='1' and env.get('GITHUB_EVENT_NAME')=='push' and re.fullmatch('[1-9][0-9]*',env.get('GITHUB_RUN_ID','')) is not None,'RUN_CONTEXT_MISMATCH')
    require(env.get('GITHUB_ACTIONS')=='true' and env.get('RUNNER_ENVIRONMENT')=='github-hosted','HOSTED_RUNNER_REQUIRED')
    require(not any(env.get(k) for k in APPROVAL_NAMES),'OPERATIONAL_SECRET_FORBIDDEN')
    return c,r,b,n

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError('API_REDIRECT_FORBIDDEN')

class ReadOnlyGitHub:
    def __init__(self,token=None):self.__token=token;self.__opener=urllib.request.build_opener(NoRedirect())
    def get(self,repo,suffix=''):
        require(repo in (SOURCE,LEDGER) and (suffix.startswith('/') or suffix==''),'API_TARGET')
        require(not any(x in suffix for x in ('..','://','#','\\')),'API_PATH')
        headers={'Accept':'application/vnd.github+json','User-Agent':'ofc-r31-review','X-GitHub-Api-Version':'2022-11-28'}
        if repo==LEDGER:
            require(bool(self.__token),'READ_TOKEN_REQUIRED');headers['Authorization']='Bearer '+self.__token
        req=urllib.request.Request('https://api.github.com/repos/'+repo+suffix,headers=headers,method='GET')
        with self.__opener.open(req,timeout=15) as res:
            require(res.status==200,'API_STATUS');data=res.read(4_000_001);require(len(data)<=4_000_000,'API_RESPONSE_LIMIT');return json.loads(data)

def ref(api,repo,branch):
    v=api.get(repo,'/git/ref/heads/'+quote(branch,safe='/'));require(v['ref']=='refs/heads/'+branch and v['object']['type']=='commit','REF_TYPE');return v['object']['sha']

def verify_remote_source(api,b):
    repo=api.get(SOURCE);require(repo['id']==b['repository_id'] and repo['full_name']==SOURCE and repo['private'] is False,'PUBLIC_SOURCE_ID')
    require(ref(api,SOURCE,b['branch'])==b['commit'],'REMOTE_SOURCE_HEAD_DRIFT')
    c=api.get(SOURCE,'/git/commits/'+b['commit']);require(c['sha']==b['commit'] and c['tree']['sha']==b['tree'],'REMOTE_SOURCE_TREE_DRIFT')

def verify_ledger(api,l):
    repo=api.get(LEDGER);require(repo['id']==l['repo_id'] and repo['full_name']==LEDGER and repo['private'] is True,'PRIVATE_LEDGER_ID')
    require(ref(api,LEDGER,l['branch'])==l['head'],'LEDGER_INITIAL_HEAD_DRIFT')
    require(ref(api,LEDGER,'main')==l['head'],'LEDGER_MAIN_DRIFT')
    c=api.get(LEDGER,'/git/commits/'+l['head']);require(c['sha']==l['head'] and c['tree']['sha']==l['tree'],'LEDGER_TREE_DRIFT')
    t=api.get(LEDGER,'/git/trees/'+l['tree']+'?recursive=1');require(t['sha']==l['tree'] and t['truncated'] is False,'LEDGER_TREE_INCOMPLETE')
    entries=[{k:e[k] for k in ('path','mode','type','sha')} for e in t['tree']];require(entries==l['entries'],'LEDGER_NOT_PRISTINE')
    return {'head':l['head'],'tree':l['tree'],'read_only':True,'records':0}

def clean_env(env,root,work):
    keys=('PATH','ImageVersion','GITHUB_REPOSITORY','GITHUB_REF','GITHUB_REF_NAME','GITHUB_SHA','GITHUB_RUN_ATTEMPT','GITHUB_RUN_ID','GITHUB_EVENT_NAME','GITHUB_ACTIONS','RUNNER_ENVIRONMENT','RUNNER_TEMP')
    out={k:env[k] for k in keys if k in env};out.update({'GITHUB_WORKSPACE':str(root),'REPLICA':'A','HOME':str(work),'TMPDIR':str(work),'PYTHONDONTWRITEBYTECODE':'1','LC_ALL':'C','LANG':'C','TZ':'UTC'})
    return out

def run_logged(args,root,env,log,timeout):
    with Path(log).open('xb') as f:subprocess.run(args,cwd=root,env=env,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=timeout)
    return Path(log).read_text(errors='strict')

def marker_json(log,marker):
    lines=[x[len(marker):] for x in log.splitlines() if x.startswith(marker)];require(len(lines)==1,'MISSING_OR_DUPLICATE_MARKER:'+marker);return json.loads(lines[0])

def qualify(root,binding,expected_binding,expected_manifest,work,env):
    root=Path(root).resolve();work=Path(work).resolve();require(not work.is_relative_to(root),'WORKDIR_EXTERNAL');work.mkdir(mode=0o700,parents=False,exist_ok=False)
    c,r,b,n=verify_binding(root,binding,expected_binding,expected_manifest,env)
    token=env.get('OFC_R31_LEDGER_READ_TOKEN');require(token and not any(env.get(k) for k in APPROVAL_NAMES),'READ_ONLY_TOKEN_REQUIRED')
    api=ReadOnlyGitHub(token);verify_remote_source(api,b);before=verify_ledger(api,c['ledger']);env2=clean_env(env,root,work)
    # Original deterministic build + inventory, with the frozen R3 review-branch recipe.
    require(not BUILD_ROOT.exists(),'FIXED_BUILD_ROOT_OCCUPIED')
    build=run_logged(['/bin/bash','r21_test/build.sh'],root,env2,work/'build.log',1200)
    br=marker_json(build,'R2_REPLICA_RESULT ');dep=marker_json(build,'R21_DEPENDENCIES ')
    require(dep==parse_json(BUILD_ROOT/'r21_dependencies.json'),'DEPENDENCY_SUMMARY_DISAGREES')
    qual=work/'qualification';prep=run_logged([sys.executable,'-B','r21_test/prepare.py',str(qual)],root,env2,work/'prepare.log',120)
    require((qual/'r1/qualification_contract.sha256').read_text().strip()==QUAL and ('R21_TEST_ONLY_CONTRACT '+QUAL) in prep.splitlines(),'QUALIFICATION_CONTRACT_DRIFT')
    model=qual/'model.gguf';url='https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/802854bfd388ed92748de119df31327962811548/Qwen3.5-2B-Q4_K_M.gguf'
    run_logged(['/usr/bin/curl','--fail','--silent','--show-error','--location','--proto','=https','--proto-redir','=https','--connect-timeout','30','--max-time','600','--output',str(model),url],root,env2,work/'download.log',630)
    binary=BUILD_ROOT/'build/bin/llama-cli';verify_local(binary,model,br,dep,root/'r3')
    env2.update({'QUAL_ROOT':str(qual/'r1'),'QUAL_BINARY':str(binary),'QUAL_MODEL':str(model)})
    # Frozen probe executes only Python inside bwrap and checks the unregistered runner path with infer disabled.
    probe=run_logged([sys.executable,'-B','r21_test/check.py'],root,env2,work/'probe.log',180)
    events={}
    for line in probe.splitlines():
        if line.startswith('{'):
            x=json.loads(line);e=x.get('event');require(e not in events,'DUPLICATE_PROBE_EVENT');events[e]=x
    for e in ('R21_REAL_FILE_AND_RUNTIME_DEP_ISOLATION_PASS','UNREGISTERED_RUNNER_BLOCKED_BEFORE_CAS','R1_OFFLINE_TESTS_PASS','R21_COMBINED_COMPONENT_TESTS_COMPLETE'):require(e in events,'PROBE_INCOMPLETE:'+e)
    require(events['R21_REAL_FILE_AND_RUNTIME_DEP_ISOLATION_PASS']['binary_not_executed'] is True and events['R21_REAL_FILE_AND_RUNTIME_DEP_ISOLATION_PASS']['model_not_loaded'] is True and events['R1_OFFLINE_TESTS_PASS']['tests']==15,'PROBE_SCOPE')
    require(events['R21_COMBINED_COMPONENT_TESTS_COMPLETE']['real_model_calls']==0 and events['R21_COMBINED_COMPONENT_TESTS_COMPLETE']['operational_approval_consumed'] is False,'PROBE_EXECUTION_LIMIT')
    verify_local(binary,model,br,dep,root/'r3');verify_binding(root,binding,expected_binding,expected_manifest,env);verify_remote_source(api,b);after=verify_ledger(api,c['ledger']);require(before==after,'LEDGER_CHANGED')
    result={'schema':'ofc.r31.qualification.receipt.v1','status':'REVIEW_PATH_QUALIFIED_NOT_AUTHORIZED','binding_sha256':expected_binding,'manifest_sha256':expected_manifest,'commit':b['commit'],'tree':b['tree'],'run_id':env['GITHUB_RUN_ID'],'manifest_files':n,'ledger_before':before,'ledger_after':after,'build':br,'dependencies':dep,'probe_events':events,'real_model_calls':0,'operational_approval_consumed':False,'deployment_authorized':False,'promotion_status':'BLOCKED'}
    with (work/'receipt.json').open('x') as f:json.dump(result,f,indent=2,sort_keys=True);f.write('\n')
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=('verify','prepare-binding','qualify-review'));p.add_argument('--manifest-sha256',required=True);p.add_argument('--binding');p.add_argument('--binding-sha256');p.add_argument('--output');a=p.parse_args()
    if a.command=='verify':c,r,n=verify_package(ROOT,a.manifest_sha256);result={'status':c['status'],'manifest_files':n,'signable_for_inference':False,'promotion_status':'BLOCKED'}
    elif a.command=='prepare-binding':require(a.output,'OUTPUT_REQUIRED');result=make_binding(ROOT,a.manifest_sha256,a.output)
    else:
        require(a.binding and a.binding_sha256 and a.output,'QUALIFICATION_ARGS');result=qualify(ROOT,a.binding,a.binding_sha256,a.manifest_sha256,a.output,dict(os.environ))
    print(json.dumps(result,indent=2,sort_keys=True))
if __name__=='__main__':main()
