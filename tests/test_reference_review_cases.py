"""Deterministic reference checks, never an actual-model accuracy assessment."""
import unittest
from unittest.mock import patch

import decision_rules as rules
from input_preview import preview_input
from news_analyst import analyze_news
from researcher import research, Cancelled
from workflow import run_workflow
from reference_review_cases import CASES, submission
import threading


class ReferenceReviewTests(unittest.TestCase):
    def run_reference_workflow(self, case_id, cancel_after_audit=False):
        """Real coordinator/tools; scripted Researcher text is explicitly not AI evidence."""
        body = submission(next(c for c in CASES if c['id'] == case_id))
        cancel = threading.Event()
        events = []
        calls = []

        def emit(kind, value):
            events.append((kind, value))
            if cancel_after_audit and kind == 'tool':
                cancel.set()

        def transport(key, payload, stop, publish):
            calls.append(payload)
            if len(calls) == 1:
                return ([{'type': 'tool_use', 'id': 'synthetic-audit',
                          'name': 'audit_uploaded_csv',
                          'input': {'name': body['files'][0]['name']}}], 'tool_use', {}, 'FAKE')
            self.assertEqual(case_id, 'missing_news', 'Blocked CSV reached a second model call')
            publish('text', 'SYNTHETIC structural review; source unverified.')
            return ([{'type': 'text', 'text': 'SYNTHETIC structural review; source unverified.'}],
                    'end_turn', {}, 'FAKE')

        def researcher_runner(key, prompt, files, stop, publish):
            return research(key, prompt, files, stop, publish, transport=transport)

        def news_runner(handoff, rows, cutoff, stop, publish):
            return analyze_news(handoff, rows, cutoff, stop, publish,
                                transport=lambda *args: self.fail('Blocked case called News model'))

        with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('Network forbidden')):
            try:
                result = run_workflow('', body['prompt'],
                                      {f['name']: f['content'] for f in body['files']},
                                      cancel, emit, body['news'], body['cutoff'],
                                      researcher_runner=researcher_runner, news_runner=news_runner,
                                      full=True, plan=body['plan'],
                                      role_runner=lambda *args: self.fail('Later role started'))
            except Cancelled:
                if not cancel_after_audit:
                    raise
                result = None
        return result, events, len(calls)

    def test_reference_missing_news_stops_the_full_coordinator(self):
        result, events, calls = self.run_reference_workflow('missing_news')
        self.assertEqual(calls, 2)
        self.assertEqual(result['status'], 'needs_input')
        self.assertEqual(set(result['stages']), {'researcher', 'news'})
        self.assertEqual(result['stages']['researcher']['status'], 'completed')
        self.assertFalse(result['stages']['news']['model_called'])
        self.assertFalse(result['briefing_complete'])
        self.assertEqual(result['decision']['final_status'], 'INCOMPLETE')
        self.assertTrue(all(v is False for v in result['authority'].values()))

    def test_reference_malformed_csv_blocks_all_downstream_roles(self):
        result, events, calls = self.run_reference_workflow('malformed_csv')
        self.assertEqual(calls, 0)
        self.assertIs(result['stages']['researcher']['model_called'], False)
        audit = next(value['detail'] for kind, value in events if kind == 'tool')
        self.assertEqual(audit['origin'], 'preflight')
        self.assertEqual(audit['summary']['rows_checked'], 1)
        self.assertFalse(audit['summary']['all_rows_checked'])
        self.assertEqual(audit['summary']['issues_first_25'][0]['row'], 3)
        self.assertEqual(result['status'], 'needs_input')
        self.assertEqual(set(result['stages']), {'researcher'})
        self.assertFalse(result['briefing_complete'])
        self.assertEqual(result['decision']['final_status'], 'INCOMPLETE')
        self.assertFalse(any(kind == 'handoff' for kind, _ in events))
        self.assertTrue(all(v is False for v in result['authority'].values()))

    def test_reference_cancellation_after_audit_blocks_the_next_call(self):
        result, events, calls = self.run_reference_workflow('missing_news', cancel_after_audit=True)
        self.assertIsNone(result, 'Cancellation should raise before another role starts')
        self.assertEqual(calls, 1)
        self.assertFalse(any(kind == 'handoff' for kind, _ in events))
        self.assertEqual([value['agent'] for kind, value in events if kind == 'stage'], ['researcher'])

    def test_five_reference_inputs_match_expected_recorded_facts(self):
        self.assertEqual(len(CASES), 5)
        self.assertEqual(len({case['id'] for case in CASES}), 5)
        for case in CASES:
            with self.subTest(case=case['id']):
                body = submission(case)
                expected = case['expected']
                with patch('urllib.request.OpenerDirector.open', side_effect=AssertionError('Network forbidden')):
                    preview = preview_input(body)
                audit = preview['csv_audits']['SYNTHETIC_reference.csv']
                for key in ('status', 'rows_checked', 'all_rows_checked', 'total_issue_count',
                            'first_date', 'last_date', 'issues_first_25'):
                    self.assertEqual(audit[key], expected[key], key)
                self.assertEqual(preview['code_risk_limit'], expected['code_risk_limit'])
                self.assertEqual([item['id'] for item in preview['eligible_headlines']], expected['eligible_ids'])
                self.assertEqual([(item['id'], item['reason']) for item in preview['excluded_headlines']], expected['excluded'])
                self.assertEqual(preview['missing_inputs'], [])
                for key in ('model_called', 'saved_as_review', 'source_verified', 'risk_approval',
                            'historical_authorization', 'execution_authorized'):
                    self.assertIs(preview[key], False, key)
                checks = rules.risk_checks({f['name']: f['content'] for f in body['files']}, body['plan'], body['cutoff'])
                self.assertEqual(next(c['status'] for c in checks['checks'] if c['check'] == 'Look-ahead bias'), expected['look_ahead'])
                for proposal in rules.RISK_DECISIONS:
                    merged = rules.merge_risk(proposal, checks)
                    self.assertGreaterEqual(rules.STRICTNESS[merged['final']], rules.STRICTNESS[proposal])
                    if expected['code_risk_limit']:
                        self.assertGreaterEqual(rules.STRICTNESS[merged['final']], rules.STRICTNESS[expected['code_risk_limit']])

    def test_missing_news_reference_never_calls_news_model(self):
        case = next(c for c in CASES if c['id'] == 'missing_news')
        body = submission(case)
        with patch('local_researcher.local_open', side_effect=AssertionError('Network forbidden')):
            result = analyze_news('SYNTHETIC recorded Researcher handoff', body['news'], body['cutoff'],
                                  threading.Event(), lambda *args: None,
                                  transport=lambda *args: self.fail('Missing news called a model'))
        self.assertEqual(result['status'], 'needs_input')
        self.assertIs(result['model_called'], False)


if __name__ == '__main__':
    unittest.main()
