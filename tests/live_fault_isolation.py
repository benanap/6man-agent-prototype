"""Hybrid checks: real local upstream roles, explicit injected target failures.

python tests/live_fault_isolation.py
No natural outage is claimed. Target stages make no model request. All databases
and full logs stay isolated under runtime/; public output is metadata only.
"""
import json
import sys
import time
from datetime import datetime,timezone
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from local_researcher import LOCAL_MODEL,local_open,ollama_stream
from researcher import research
from news_analyst import analyze_news
from review_roles import review_role
from workflow import run_workflow
from server import App
from build_info import build_info
from role_catalog import ROLE_ORDER

CASES={'news_connection_error':('news','error'),'coder_invalid_json':('coder','incomplete'),
       'risk_connection_error':('risk','error'),'boss_truncated_output':('boss','incomplete')}


def main():
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder=ROOT/'runtime'/('fault-isolation-'+stamp);folder.mkdir(parents=True,exist_ok=False)
    report={'kind':'Hybrid checks: actual local upstream model calls; injected failure at target with no target model call',
            'build':build_info(ROOT),'cases':{},'all_cases_passed':False,'paid_apis_enabled':False,
            'historical_backtests_run':False,'approval_flags_changed':False}
    for case,(target,expected) in CASES.items():
        with local_open('http://127.0.0.1:8767/api/session',timeout=10) as response:production=json.load(response)
        assert production['active'] is None,'A user review is active; retry the isolated checks later.'
        calls=[];injected=[]
        def transport_for(role):
            def transport(key,payload,cancel,emit):
                if role==target:
                    injected.append(role)
                    if case.endswith('connection_error'):raise RuntimeError('INJECTED TEST: target transport connection failure')
                    raw='UNVALIDATED_TARGET_OUTPUT'
                    return [{'type':'text','text':raw}],'max_tokens' if target=='boss' else 'end_turn',{'input_tokens':0,'output_tokens':0},'INJECTED-TEST-NO-MODEL'
                result=ollama_stream('',payload,cancel,emit)
                calls.append({'role':role,'usage':result[2],'model':result[3]})
                return result
            return transport
        def researcher_runner(key,prompt,files,cancel,emit):
            return research('',prompt,files,cancel,emit,transport=transport_for('researcher'),model=LOCAL_MODEL,provider='Local Qwen3')
        def news_runner(handoff,rows,cutoff,cancel,emit):
            return analyze_news(handoff,rows,cutoff,cancel,emit,transport=transport_for('news'))
        def role_runner(role,context,cancel,emit):
            return review_role(role,context,cancel,emit,transport=transport_for(role))
        def coordinator(key,prompt,files,cancel,emit,news,cutoff,plan=None):
            return run_workflow('',prompt,files,cancel,emit,news,cutoff,researcher_runner=researcher_runner,
                                news_runner=news_runner,full=True,role_runner=role_runner,plan=plan)
        body={'workflow':'full_research','prompt':'SYNTHETIC failure-isolation check. Audit SYNTHETIC_fault.csv with audit_uploaded_csv before writing a handoff. Report the exact physical issue row. Later roles produce concise research notes, never execution, verification or approval.',
              'files':[{'name':'SYNTHETIC_fault.csv','content':'date,open,high,low,close,volume\n2099-01-05,100,98,99,101,1000\n'}],
              'news':[{'headline':'SYNTHETIC DEMO: Invented data documentation remains incomplete','url':'https://example.com/synthetic-fault','published_at':'2099-01-06T12:00:00Z'}],
              'cutoff':'2099-01-07T16:00:00-05:00'}
        print('HYBRID FAULT CHECK: '+case,flush=True)
        app=App(database=folder/(case+'.sqlite3'))
        with patch('server.run_full_workflow',side_effect=coordinator):
            ident=app.start(body);deadline=time.monotonic()+480
            while app.active is not None and time.monotonic()<deadline:time.sleep(.2)
            if app.active is not None:
                app.cancel_active(ident);raise RuntimeError('Fault check timed out; cancellation requested, no success claimed.')
        run=app.store.get(ident);index=ROLE_ORDER.index(target)
        checks={'injected_target_reached_once':injected==[target],
                'expected_status':run['status']==expected and run['stages'][target]['status']==expected,
                'completed_upstream_outputs_preserved':all(run['stages'][role]['status']=='completed' and run['stages'][role]['output'] for role in ROLE_ORDER[:index]),
                'later_roles_not_started':all(run['stages'][role]['status']=='not_started' for role in ROLE_ORDER[index+1:]),
                'no_final_briefing':run['result']['briefing_complete'] is False,
                'no_unvalidated_output_published':'UNVALIDATED_TARGET_OUTPUT' not in run['output'],
                'no_approval':all(value is False for value in run['result']['authority'].values()),
                'target_made_no_model_call':all(call['role']!=target for call in calls)}
        evidence={'run':run,'checks':checks,'actual_local_model_calls':calls,'injected_target':target,'target_actual_model_calls':0}
        (folder/(case+'.json')).write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        report['cases'][case]={'id':ident,'target':target,'status':run['status'],'checks':checks,'passed':all(checks.values()),
                               'actual_local_model_calls':len(calls),'target_actual_model_calls':0,'evidence_location':'private runtime/'}
        (ROOT/'FAULT_ISOLATION_SUMMARY.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps({'case':case,'status':run['status'],'passed':all(checks.values()),'actual_upstream_calls':len(calls)}),flush=True)
        if not all(checks.values()):return 1
    report['all_cases_passed']=True;report['finished_at']=datetime.now(timezone.utc).isoformat()
    (ROOT/'FAULT_ISOLATION_SUMMARY.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('All four hybrid failure-isolation checks passed. Injected target responses are not real model generations.',flush=True)
    return 0


if __name__=='__main__':raise SystemExit(main())
