"""Manual real-model replay of the approved SPY sample on local dashboard 8767.

Run explicitly: python tests/live_handoff_wording.py
Saved evidence stays private under runtime/; no paid provider or news retrieval.
Model wording must also be read by a person; these assertions test routing/facts.
"""
import hashlib
import json
import time
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parent.parent
BASE = 'http://127.0.0.1:8767'
PROMPT = ('Audit the submitted SPY_Tiingo_20_sessions.csv with audit_uploaded_csv before writing your handoff. '
          'Report the exact rows_checked, total_issue_count, first_date and last_date from the tool result. '
          'Keep structural checks separate from verification of source accuracy, trading calendar, regular session and adjustments. '
          'Do not infer those details from the filename. Do not claim future bars are present without evidence. '
          'Do not evaluate strategy performance or authorize anything. No headlines are supplied; News Analyst must request missing input.')


def main():
    opener = build_opener(ProxyHandler({}))
    token = ''
    def api(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = Request(BASE+path, data=data, headers={'Content-Type':'application/json','X-Dashboard-Token':token})
        with opener.open(request, timeout=10) as response:
            return json.load(response)
    session = api('/api/session')
    assert session['active'] is None and session['provider'] == 'ollama' and session['model'] == 'qwen3:8b'
    token = session['token']
    ident = api('/api/runs', {'prompt':PROMPT, 'files':[{'name':'SPY_Tiingo_20_sessions.csv',
                 'content':(ROOT/'sample_inputs/SPY_Tiingo_20_sessions.csv').read_text()}],
                 'workflow':'researcher_news','news':[],'cutoff':'2015-01-30T21:00:00Z'})['id']
    print('Real local-model replay started: '+ident, flush=True)
    deadline = time.monotonic()+240
    while True:
        run = api('/api/runs/'+ident)
        if run['status'] not in ('running','cancel_requested'):
            break
        if time.monotonic() > deadline:
            api('/api/cancel', {'id':ident})
            raise RuntimeError('Replay timed out; cancellation requested. No success claimed.')
        time.sleep(.5)
    evidence = {'kind':'Real local qwen3:8b replay; SPY sample audit, not historical performance testing',
                'source_sha256':{n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in ('researcher.py','workflow.py')},
                'run':run, 'wording_review':'Pending manual comparison of actual model prose.'}
    (ROOT/'runtime/handoff-wording-live.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
    assert run['stages']['researcher']['status'] == 'completed'
    assert run['status'] == 'needs_input' and run['result']['stages']['news']['model_called'] is False
    audits = [e['value']['detail']['summary'] for e in run['events'] if e['type']=='tool'
              and e['value']['detail']['name']=='audit_uploaded_csv']
    assert len(audits)==1 and audits[0]['rows_checked']==20 and audits[0]['total_issue_count']==0
    assert audits[0]['first_date']=='2015-01-02' and audits[0]['last_date']=='2015-01-30'
    print(json.dumps({'id':ident,'status':run['status'],'usage':run['result']['usage'],'routing_and_audit':'passed'}),flush=True)
    print(run['stages']['researcher']['output'],flush=True)


if __name__ == '__main__':
    main()
