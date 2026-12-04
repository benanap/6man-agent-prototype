"""Manual evidence capture for a completed synthetic browser run (not a unit test).

Usage: python tests/capture_live_test.py post_fix_mixed
       python tests/capture_live_test.py post_fix_no_news
Reads only loopback port 8767; never submits work or calls a model.
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parent.parent
BASE = 'http://127.0.0.1:8767'
PROMPTS = ('Review this synthetic OHLCV sample with the CSV audit tool.', 'Audit SYNTHETIC_sample.csv with audit_uploaded_csv')
CSV = ('date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n'
       '2099-01-06,101,103,100,102,1200\n2099-01-07,102,101,99,102,900\n')


def main():
    label = sys.argv[1]
    assert label in ('post_fix_mixed', 'post_fix_no_news')
    opener = build_opener(ProxyHandler({}))
    def get(path, token=''):
        with opener.open(Request(BASE+path, headers={'X-Dashboard-Token': token}), timeout=10) as response:
            return json.load(response)
    session = get('/api/session')
    assert session['provider'] == 'ollama' and session['model'] == 'qwen3:8b'
    assert session['active'] is None, 'Run still active; capture after browser completion.'
    rows = get('/api/runs', session['token'])
    assert rows[0]['prompt'].startswith(PROMPTS), 'Latest run must be the synthetic browser sample.'
    run = get('/api/runs/'+rows[0]['id'], session['token'])
    assert run['files'] == {'SYNTHETIC_sample.csv': CSV}, 'Do not export private inputs.'
    assert run['workflow'] == 'researcher_news'
    audit = [e['value']['detail']['summary'] for e in run['events']
             if e['type'] == 'tool' and e['value']['agent'] == 'researcher'
             and e['value']['detail']['name'] == 'audit_uploaded_csv']
    assert audit and audit[0]['issues_first_25'] == [{'row': 4, 'issue': 'OHLC range inconsistent'}]
    assert run['stages']['researcher']['status'] == 'completed'
    assert 'row 4' in run['stages']['researcher']['output'].lower()
    assert any(e['type'] == 'handoff' for e in run['events'])
    news = run['result']['stages']['news']
    if label == 'post_fix_mixed':
        assert run['status'] == 'completed' and news['model_called']
        assert [r['id'] for r in news['eligible']] == [1]
        assert [(r['id'], r['reason']) for r in news['excluded']] == [(2, 'AFTER_CUTOFF')]
        assert 'Future headline' not in run['stages']['news']['output']
        assert news['usage']['output_tokens'] > 0
    else:
        assert run['news'] == [] and run['status'] == 'needs_input'
        assert news['model_called'] is False and news['usage'] == {'input_tokens': 0, 'output_tokens': 0}
        assert 'No eligible headlines supplied.' in run['stages']['news']['output']
    assert 'No strategy outcome, risk approval or historical authorization was produced.' in run['stages']['news']['output']
    path = ROOT/'LOCAL_TWO_ROLE_LIVE_TEST.json'
    evidence = json.loads(path.read_text()) if path.exists() else {}
    evidence[label] = run
    evidence['captured_at'] = datetime.now(timezone.utc).isoformat()
    evidence['source_sha256'] = {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                               for name in ('researcher.py', 'news_analyst.py', 'workflow.py', 'local_researcher.py', 'server.py', 'web/workflow.js')}
    path.write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    print(json.dumps({'case': label, 'run_id': run['id'], 'status': run['status'], 'usage': run['result']['usage'], 'assertions': 'passed'}))


if __name__ == '__main__':
    main()
