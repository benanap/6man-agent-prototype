"""Extract and test our own source ZIP in an isolated private runtime folder.

python tests/cold_package_smoke.py --node PATH_TO_NODE
The cold-check report is separate from the archive to avoid self-referential hashes.
No model requests, downloads, installs, backtests or approval edits.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.request import Request,build_opener,ProxyHandler

ROOT=Path(__file__).resolve().parent.parent
FORBIDDEN={'runtime','reference','sources','.git','.env','.codex','.agents','__pycache__'}


def first_launch_check(destination,folder,expected_build,env):
    """Only our extracted copy, random loopback port, no review/model generation."""
    command=[sys.executable,'-u','server.py','--provider','ollama','--no-browser','--port','0']
    options={'cwd':destination,'env':env,'creationflags':getattr(subprocess,'CREATE_NO_WINDOW',0)}
    opener=build_opener(ProxyHandler({}));checks={};process=None
    def request(port,path,body=None,headers=None):
        data=None if body is None else json.dumps(body).encode()
        req=Request(f'http://127.0.0.1:{port}'+path,data=data,headers=headers or {})
        try:
            with opener.open(req,timeout=8) as response:return response.status,response.headers,response.read()
        except HTTPError as exc:return exc.code,exc.headers,exc.read()
    def start(log):
        child=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,**options)
        deadline=time.monotonic()+25
        try:
            while time.monotonic()<deadline:
                if child.poll() is not None:raise RuntimeError('Extracted server exited; see private first-launch log.')
                try:
                    with (destination/'runtime/server.lock').open('rb') as owner_file:
                        owner_file.seek(1);owner=json.load(owner_file)
                    if owner['pid']!=child.pid:raise ValueError('Waiting for our own lock metadata')
                    status,_,raw=request(owner['port'],'/api/session')
                    if status==200:return child,owner['port'],json.loads(raw)
                except (OSError,ValueError,KeyError,URLError):pass
                time.sleep(.1)
            raise RuntimeError('Extracted server was not ready before the deadline.')
        except BaseException:
            child.terminate();child.wait(timeout=10);raise
    def stop(child):
        if child and child.poll() is None:
            child.terminate();child.wait(timeout=10)
    with (folder/'first-launch.log').open('w',encoding='utf-8') as log:
        try:
            process,port,session=start(log)
            checks['fresh_local_session']=session['provider']=='ollama' and session['model']=='qwen3:8b' and session['build_id']==expected_build and session['active'] is None
            token=session['token'];authorized={'X-Dashboard-Token':token,'Content-Type':'application/json'}
            checks['packaged_assets_served']=True
            for path,source in (('/','index.html'),('/app.js','workflow.js'),('/input-helpers.js','input_helpers.js'),('/style.css','style.css')):
                status,headers,raw=request(port,path)
                checks['packaged_assets_served'] &= status==200 and raw==(destination/'web'/source).read_bytes() and headers['X-Content-Type-Options']=='nosniff' and "frame-ancestors 'none'" in headers['Content-Security-Policy']
            checks['private_history_requires_session']=request(port,'/api/history')[0]==403
            checks['host_boundary']=request(port,'/api/session',headers={'Host':'outside.invalid'})[0]==403
            checks['cross_site_session_blocked']=request(port,'/api/session',headers={'Sec-Fetch-Site':'cross-site'})[0]==403
            checks['cross_origin_preview_blocked']=request(port,'/api/preview',{},headers={**authorized,'Origin':'https://outside.invalid'})[0]==403
            status,_,raw=request(port,'/api/history',headers=authorized)
            checks['fresh_history_empty']=status==200 and json.loads(raw)['total']==0
            body={'workflow':'full_research','prompt':'SYNTHETIC first-launch preview',
                  'files':[{'name':'SYNTHETIC.csv','content':'date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n2099-01-06,100,98,99,101,1000\n'}],
                  'cutoff':'2099-01-07T16:00:00Z','news':[
                      {'headline':'SYNTHETIC eligible','url':'https://example.com/demo','published_at':'2099-01-06T12:00:00Z'},
                      {'headline':'SYNTHETIC excluded','url':'https://example.com/later','published_at':'2099-01-08T12:00:00Z'}]}
            status,_,raw=request(port,'/api/preview',body,headers=authorized);preview=json.loads(raw)
            checks['preview_without_generation']=status==200 and preview['model_called'] is False and preview['saved_as_review'] is False and preview['csv_audits']['SYNTHETIC.csv']['total_issue_count']==1 and len(preview['eligible_headlines'])==1 and len(preview['excluded_headlines'])==1
            checks['preview_has_no_authority']=all(preview[name] is False for name in ('source_verified','risk_approval','historical_authorization','execution_authorized'))
            duplicate=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=20,**options)
            status,_,raw=request(port,'/api/session');same=json.loads(raw)
            checks['duplicate_reuses_owned_server']=duplicate.returncode==0 and process.poll() is None and same['token']==token and same['active'] is None
            checks['preview_and_duplicate_saved_no_reviews']=json.loads(request(port,'/api/history',headers=authorized)[2])['total']==0
            stop(process);process=None
            process,_,restarted=start(log)
            checks['fresh_restart_releases_lock']=restarted['build_id']==expected_build and restarted['active'] is None and restarted['token']!=token
        finally:stop(process)
    return checks


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--node');parser.add_argument('--start-server',action='store_true',help='Also check our extracted server startup and HTTP boundaries; no review is started.');args=parser.parse_args()
    archive_path=ROOT/'6man-local.zip';archive_hash=hashlib.sha256(archive_path.read_bytes()).hexdigest()
    folder=ROOT/'runtime'/('cold-package-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    destination=folder/'source';destination.mkdir(parents=True,exist_ok=False)
    with zipfile.ZipFile(archive_path) as archive:
        manifest=json.loads(archive.read('release-manifest.json'))
        assert set(archive.namelist())==set(manifest['files'])|{'release-manifest.json'}
        for name,digest in manifest['files'].items():
            target=(destination/name).resolve()
            assert target.is_relative_to(destination.resolve()) and not set(Path(name).parts)&FORBIDDEN
            assert hashlib.sha256(archive.read(name)).hexdigest()==digest
        archive.extractall(destination)
    report={'kind':'Cold packaged-source smoke check; no model generation',
            'archive_sha256':archive_hash,'backend_build_id':manifest['backend_build_id'],
            'python_version':platform.python_version(),'private_runtime_in_archive':False,'checks':{},'all_checks_passed':False}
    env={**os.environ,'PYTHONIOENCODING':'utf-8'}
    def check(name,command):
        result=subprocess.run(command,cwd=destination,env=env,capture_output=True,text=True,encoding='utf-8',timeout=180)
        (folder/(name+'.log')).write_text(result.stdout+'\n'+result.stderr,encoding='utf-8')
        report['checks'][name]={'returncode':result.returncode,'passed':result.returncode==0}
        match=re.search(r'Ran (\d+) tests',result.stderr)
        if not match:match=re.search(r'^(?:ℹ|#)\s*tests\s+(\d+)\s*$',result.stdout,re.M)
        if match:report['checks'][name]['test_count']=int(match.group(1))
        return result.returncode==0
    print('COLD PACKAGE CHECK: Python tests from extracted source',flush=True)
    passed=check('python_tests',[sys.executable,'-m','unittest','discover','-s','tests'])
    node=args.node or shutil.which('node')
    if node:
        print('COLD PACKAGE CHECK: JavaScript helper tests from extracted source',flush=True)
        passed=check('javascript_tests',[node,'--test','tests/test_inputs.cjs']) and passed
        passed=check('javascript_syntax',[node,'--check','web/workflow.js']) and passed
    else:
        report['checks']['javascript_tests']={'passed':False,'reason':'Node was not supplied; JavaScript tests not run.'};passed=False
    if args.start_server:
        print('COLD PACKAGE CHECK: isolated first launch, preview, duplicate launch and restart',flush=True)
        try:
            startup=first_launch_check(destination,folder,manifest['backend_build_id'],env)
            report['checks']['isolated_first_launch']={'checks':startup,'passed':all(startup.values()),'model_generation_requested':False,'connection_metadata_probe_only':True}
            passed=all(startup.values()) and passed
        except Exception as exc:
            report['checks']['isolated_first_launch']={'passed':False,'error_type':type(exc).__name__,'details':'See private runtime first-launch log.'};passed=False
    report['all_checks_passed']=passed;report['finished_at']=datetime.now(timezone.utc).isoformat()
    (ROOT/'PACKAGED_SOURCE_CHECK.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report),flush=True)
    return 0 if passed else 1


if __name__=='__main__':raise SystemExit(main())
