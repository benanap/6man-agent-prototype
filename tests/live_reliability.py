"""Explicit manual reliability checks. Uses real local Ollama, never paid models.

Run: python tests/live_reliability.py
Synthetic-only isolated database; the normal dashboard/history are untouched.
Cancellation and News failure are deliberately injected and clearly recorded.
"""
import hashlib
import json
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from local_researcher import LOCAL_MODEL, local_status, ollama_stream
from researcher import research
from news_analyst import analyze_news
from workflow import run_workflow
from server import App

CUTOFF = '2099-01-07T16:00:00-05:00'
HEADER = 'date,open,high,low,close,volume\n'
GOOD = HEADER+'2099-01-05,100,102,99,101,1000\n'
BAD = HEADER+'2099-01-05,100,98,99,101,1000\n'
ROWS = [
    {'headline': 'SYNTHETIC eligible data-quality bulletin', 'published_at': '2099-01-07T20:00:00Z', 'url': 'https://example.com/synthetic-eligible'},
    {'headline': 'SYNTHETIC FUTURE_SECRET must never reach News', 'published_at': '2099-01-07T21:00:01Z', 'url': 'https://example.com/synthetic-future'},
    {'headline': 'SYNTHETIC exact-cutoff bulletin', 'published_at': '2099-01-07T21:00:00Z', 'url': 'https://example.com/synthetic-boundary'},
    {'headline': 'SYNTHETIC UNDATED_SECRET', 'published_at': '', 'url': 'https://example.com/synthetic-undated'},
    {'headline': 'SYNTHETIC BAD_SOURCE_SECRET', 'published_at': '2099-01-07T20:00:00Z', 'url': 'javascript:invalid'},
]
CASES = ['multiple_csv_and_screening', 'no_eligible_news', 'cancel_researcher', 'news_failure']


def main():
    ready, note = local_status()
    if not ready:
        raise RuntimeError(note)
    # Avoid competing for Ollama with a user review on either known dashboard.
    from urllib.request import build_opener, ProxyHandler
    from urllib.error import URLError
    opener = build_opener(ProxyHandler({}))
    for port in (8766, 8767):
        try:
            with opener.open(f'http://127.0.0.1:{port}/api/session', timeout=5) as response:
                assert json.load(response)['active'] is None, 'A user run is active; retry later.'
        except URLError:
            pass
    target = ROOT/'RELIABILITY_LIVE_TEST.json'
    previous = json.loads(target.read_text(encoding='utf-8')) if target.exists() else None
    report = {'started_at': datetime.now(timezone.utc).isoformat(), 'model': LOCAL_MODEL,
              'kind': 'Real local-model backend integration; explicitly labelled injected faults', 'cases': {}}
    if previous:
        report['previous_attempt'] = previous
    report['source_sha256'] = {n: hashlib.sha256((ROOT/n).read_bytes()).hexdigest()
                               for n in ('researcher.py', 'news_analyst.py', 'workflow.py', 'local_researcher.py', 'server.py', 'web/workflow.js')}
    folder = ROOT/'runtime'/('reliability-'+datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S'))
    folder.mkdir(parents=True, exist_ok=False)
    selected = sys.argv[1:] or CASES
    assert all(name in CASES for name in selected)
    for name in selected:
        print('START '+name, flush=True)
        calls = []; handed = []; researcher_text = []; cancellation = []
        def traced_transport(key, payload, cancel, emit):
            entry = {'role': 'news' if 'format' in payload else 'researcher', 'completed': False}
            calls.append(entry)
            if entry['role'] == 'news':
                material = json.loads(payload['messages'][0]['content'])
                entry['input'] = material
                assert payload['tools'] == []
                assert material['researcher_handoff'] == handed[-1]
                assert not any(word in json.dumps(material) for word in ('FUTURE_SECRET', 'UNDATED_SECRET', 'BAD_SOURCE_SECRET'))
                if name == 'news_failure':
                    entry['injected_fault'] = 'Deliberate transport failure before News network request'
                    raise RuntimeError('INJECTED TEST: News transport failed; Researcher must be preserved.')
            result = ollama_stream('', payload, cancel, emit)
            entry.update(completed=True, stop=result[1], usage=result[2], model=result[3])
            return result
        def researcher_runner(key, prompt, files, cancel, emit):
            def publish(kind, value):
                if kind == 'text':
                    researcher_text.append(value)
                emit(kind, value)
                if name == 'cancel_researcher' and kind in ('text', 'tool'):
                    cancellation.append('Cancel requested after real model text/tool activity')
                    cancel.set()
            return research('', prompt, files, cancel, publish, transport=traced_transport,
                            model=LOCAL_MODEL, provider='Local Qwen3')
        def news_runner(handoff, rows, cutoff, cancel, emit):
            handed.append(handoff)
            assert handoff == ''.join(researcher_text)
            return analyze_news(handoff, rows, cutoff, cancel, emit, transport=traced_transport)
        def coordinator(key, prompt, files, cancel, emit, news, cutoff):
            return run_workflow('', prompt, files, cancel, emit, news, cutoff,
                                researcher_runner=researcher_runner, news_runner=news_runner)
        files = {'SYNTHETIC_bad.csv': BAD}
        if name == 'multiple_csv_and_screening':
            files['SYNTHETIC_good.csv'] = GOOD
        body = {'prompt': 'SYNTHETIC RELIABILITY CHECK. Call audit_uploaded_csv for EACH submitted CSV before writing a handoff. '
                'Report each filename, exact physical issue row, total rows checked and issue count from the tool results. '
                'Keep files separate. Do not infer verification, news, strategy performance or approval.',
                'files': [{'name': n, 'content': t} for n,t in files.items()],
                'workflow': 'researcher_news', 'news': ROWS[1:2]+ROWS[3:] if name == 'no_eligible_news' else ROWS,
                'cutoff': CUTOFF}
        app = App(database=folder/(name+'.sqlite3'))
        with patch('server.run_workflow', side_effect=coordinator):
            ident = app.start(body)
            deadline = time.monotonic()+300
            while app.active is not None and time.monotonic() < deadline:
                time.sleep(.2)
            if app.active is not None:
                app.cancel.set()
                raise RuntimeError('Live case timed out; cancellation requested. No result claimed.')
        run = app.store.get(ident)
        checks = {}
        def check(label, condition): checks[label] = bool(condition)
        news_calls = [c for c in calls if c['role'] == 'news']
        audit = {e['value']['detail']['file']: e['value']['detail']['summary'] for e in run['events']
                 if e['type'] == 'tool' and e['value']['detail']['name'] == 'audit_uploaded_csv'}
        if name == 'cancel_researcher':
            check('cancelled_after_real_activity', run['status'] == 'cancelled' and cancellation)
            check('news_never_started', not handed and not news_calls)
            check('no_completed_handoff', not any(e['type'] == 'handoff' for e in run['events']))
            check('news_marked_not_started', run['stages']['news']['status'] == 'not_started')
        else:
            check('researcher_completed', run['stages']['researcher']['status'] == 'completed')
            check('all_csv_audited', set(files) <= set(audit))
            check('bad_file_row_2_found', audit.get('SYNTHETIC_bad.csv',{}).get('issues_first_25') == [{'row':2,'issue':'OHLC range inconsistent'}])
            check('exact_full_handoff', bool(handed) and handed[0] == run['stages']['researcher']['output'])
            if name == 'news_failure':
                check('news_error_saved', run['status'] == 'error' and run['stages']['news']['status'] == 'error')
                check('researcher_preserved', bool(run['stages']['researcher']['output']) and '## Researcher' in run['output'])
                check('fault_reached_news_transport', len(news_calls) == 1 and 'injected_fault' in news_calls[0])
            elif name == 'no_eligible_news':
                check('needs_input_without_news_call', run['status'] == 'needs_input' and not news_calls and run['result']['stages']['news']['model_called'] is False)
                check('three_exclusion_reasons', {r['reason'] for r in run['result'].get('stages',{}).get('news',{}).get('excluded',[])} == {'AFTER_CUTOFF','MISSING_OR_INVALID_PUBLICATION_TIME','MISSING_OR_INVALID_SOURCE_LINK'})
            else:
                check('both_roles_completed', run['status'] == 'completed')
                check('good_file_clean', audit.get('SYNTHETIC_good.csv',{}).get('total_issue_count') == 0)
                check('boundary_included_exclusions_absent_from_model', len(news_calls) == 1 and [r['id'] for r in news_calls[0]['input']['eligible_headlines']] == [1,3])
        report['cases'][name] = {'checks': checks, 'passed': all(checks.values()), 'transport_calls': calls,
                                'fault_injection': cancellation or ('News transport failure' if name == 'news_failure' else None), 'run': run,
                                'semantic_review': 'Pending human/agent comparison of prose with recorded audit results; checks alone do not establish prose accuracy.'}
        target.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps({'case':name, 'status':run['status'], 'passed':all(checks.values()), 'checks':checks}), flush=True)
    return 0 if all(c['passed'] for c in report['cases'].values()) else 1


if __name__ == '__main__':
    raise SystemExit(main())
