"""Explicit local-model release checks; never runs during unittest discovery.

python tests/live_release_suite.py
Runs synthetic scenarios sequentially on the idle local dashboard, saves private
logs, and emits only a metadata summary suitable for the local source ZIP.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from build_info import build_info
from local_researcher import local_open

CASES=('complete','no-news','cancel-review','csv-physical-rows','csv-malformed','untrusted-text','idempotent-retry','complete-inputs','missing-limits')


def main():
    with local_open('http://127.0.0.1:8767/api/session',timeout=10) as response:session=json.load(response)
    assert session['active'] is None,'Wait for the active user review; do not interrupt it.'
    assert session['provider']=='ollama' and session['model']=='qwen3:8b'
    source=build_info(ROOT)
    assert session.get('build_id')==source['id'],'Restart the owned idle dashboard before testing changed backend source.'
    folder=ROOT/'runtime'/('release-checks-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    folder.mkdir(parents=True,exist_ok=False)
    report={'kind':'Real local qwen3:8b synthetic release checks; metadata only',
            'started_at':datetime.now(timezone.utc).isoformat(),'build':source,'scenarios':{},
            'paid_apis_enabled':False,'historical_backtests_run':False,'approval_flags_changed':False,
            'manual_prose_review_required':True,'all_scenarios_passed':False}
    target=ROOT/'VERIFICATION_SUMMARY.json'
    env={**os.environ,'PYTHONIOENCODING':'utf-8'}
    for case in CASES:
        print('LOCAL RELEASE CHECK: '+case,flush=True)
        try:
            result=subprocess.run([sys.executable,str(ROOT/'tests/live_full_workflow.py'),case],cwd=ROOT,
                                  env=env,capture_output=True,text=True,encoding='utf-8',timeout=720)
        except subprocess.TimeoutExpired:
            report['scenarios'][case]={'checks':'timed out; no success claimed'}
            target.write_text(json.dumps(report,indent=2),encoding='utf-8')
            raise RuntimeError('Release check timed out. Inspect the local dashboard before starting more work.') from None
        (folder/(case+'.log')).write_text(result.stdout+'\n'+result.stderr,encoding='utf-8')
        final=None
        for line in reversed(result.stdout.splitlines()):
            try:value=json.loads(line)
            except ValueError:continue
            if isinstance(value,dict) and value.get('case')==case:
                final=value;break
        if result.returncode!=0 or final is None:
            report['scenarios'][case]={'checks':'failed; inspect private local log','returncode':result.returncode}
            target.write_text(json.dumps(report,indent=2),encoding='utf-8')
            print('FAILED '+case+'; preserved log: '+str(folder/(case+'.log')),flush=True)
            return 1
        evidence_path=Path(final['evidence']).resolve()
        assert evidence_path.is_relative_to((ROOT/'runtime').resolve())
        evidence=json.loads(evidence_path.read_text(encoding='utf-8'))
        assert evidence['run']['result'].get('build',{}).get('id')==source['id']
        report['scenarios'][case]={'id':evidence['run']['id'],'status':final['status'],'checks':final['checks'],
                                   'usage':final.get('usage'),'evidence_location':'private runtime/',
                                   'fault_injection':'Cancellation deliberately requested during Strategist' if case=='cancel-review' else None}
        target.write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps({'case':case,'status':final['status'],'checks':final['checks']}),flush=True)
    report['all_scenarios_passed']=True;report['finished_at']=datetime.now(timezone.utc).isoformat()
    target.write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('All '+str(len(CASES))+' local-model release scenarios passed. Prose remains subject to manual review.',flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
