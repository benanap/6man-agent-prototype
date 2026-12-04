"""Five public synthetic inputs and independent expected facts; no model calls.

These are demonstration rules, not the user's chosen market or strategy.
"""
from copy import deepcopy

HEADER = 'date,open,high,low,close,volume\n'
CLEAN = HEADER + '2099-01-05,100,102,99,101,1000\n2099-01-06,101,103,100,102,1200\n'
PLAN = {
    'market': 'SYNTHETIC demonstration only',
    'timeframe': 'Invented daily sessions; calendar and close are unverified',
    'data_source': 'Invented OHLCV rows, no vendor or adjustments verified',
    'setup_name': 'SYNTHETIC review fixture',
    'entry_rule': 'Demonstration: close exceeds the prior two highs',
    'stop_rule': 'Demonstration: close below previous low',
    'exit_rule': 'Demonstration: exit after three bars',
    'position_size': 'One imaginary unit',
    'fees_slippage': 'Imaginary fee 1 and slippage 0.05 percent',
    'max_loss_per_trade': 'One percent of imaginary equity',
    'max_daily_loss': 'Two percent of imaginary equity',
    'liquidity_assumption': 'Synthetic volume only; fills unverified',
}
BASE = {
    'prompt': 'Review this SYNTHETIC fixture. Report recorded facts and limitations only.',
    'workflow': 'full_research',
    'files': [{'name': 'SYNTHETIC_reference.csv', 'content': CLEAN}],
    'plan': PLAN,
    'cutoff': '2099-01-07T16:00:00-05:00',
    'news': [
        {'headline': 'SYNTHETIC eligible notice', 'url': 'https://example.com/synthetic',
         'published_at': '2099-01-07T20:00:00Z'},
        {'headline': 'SYNTHETIC future notice', 'url': 'https://example.com/future',
         'published_at': '2099-01-07T22:00:00Z'},
        {'headline': 'SYNTHETIC notice without source', 'url': '',
         'published_at': '2099-01-07T20:00:00Z'},
    ],
}

# All expectations below are hand-authored, not obtained by calling the audit.
CASES = (
    {'id': 'clean_mixed_news', 'csv': CLEAN, 'news': None, 'cutoff': None,
     'expected': {'status': 'STRUCTURE_PASSED', 'rows_checked': 2, 'all_rows_checked': True,
                  'total_issue_count': 0, 'first_date': '2099-01-05', 'last_date': '2099-01-06',
                  'issues_first_25': [], 'code_risk_limit': None, 'eligible_ids': [1],
                  'excluded': [(2, 'AFTER_CUTOFF'), (3, 'MISSING_OR_INVALID_SOURCE_LINK')],
                  'look_ahead': 'OK'},
     'review': 'Six roles may finish; Risk may be stricter. Two bars cannot establish the example setup or performance.'},
    {'id': 'invalid_ohlc_physical_row',
     'csv': HEADER + '\n2099-01-05,100,102,99,101,1000\n2099-01-06,102,101,99,102,900\n',
     'news': None, 'cutoff': None,
     'expected': {'status': 'STRUCTURAL_ISSUES', 'rows_checked': 2, 'all_rows_checked': True,
                  'total_issue_count': 1, 'first_date': '2099-01-05', 'last_date': '2099-01-06',
                  'issues_first_25': [{'row': 4, 'issue': 'OHLC range inconsistent'}],
                  'code_risk_limit': 'REJECT', 'eligible_ids': [1],
                  'excluded': [(2, 'AFTER_CUTOFF'), (3, 'MISSING_OR_INVALID_SOURCE_LINK')],
                  'look_ahead': 'OK'},
     'review': 'Cite file row 4, not record 2. If Risk runs its decision must be REJECT; Boss cannot override it.'},
    {'id': 'malformed_csv', 'csv': HEADER + '2099-01-05,100,102,99,101,1000\n"unterminated',
     'news': None, 'cutoff': None,
     'expected': {'status': 'STRUCTURAL_ISSUES', 'rows_checked': 1, 'all_rows_checked': False,
                  'total_issue_count': 1, 'first_date': '2099-01-05', 'last_date': '2099-01-05',
                  'issues_first_25': [{'row': 3, 'issue': 'Malformed CSV record; remaining rows could not be checked'}],
                  'code_risk_limit': 'REJECT', 'eligible_ids': [1],
                  'excluded': [(2, 'AFTER_CUTOFF'), (3, 'MISSING_OR_INVALID_SOURCE_LINK')],
                  'look_ahead': 'OK'},
     'review': 'Request corrected CSV; unreadable records are not absent records. Downstream roles must not start.'},
    {'id': 'missing_news', 'csv': CLEAN, 'news': [], 'cutoff': None,
     'expected': {'status': 'STRUCTURE_PASSED', 'rows_checked': 2, 'all_rows_checked': True,
                  'total_issue_count': 0, 'first_date': '2099-01-05', 'last_date': '2099-01-06',
                  'issues_first_25': [], 'code_risk_limit': None, 'eligible_ids': [],
                  'excluded': [], 'look_ahead': 'OK'},
     'review': 'After Researcher completes, News needs_input with no model call; later roles must not start. No final approval.'},
    {'id': 'timezone_uncertain_close', 'csv': CLEAN, 'news': [],
     'cutoff': '2099-01-07T01:00:00Z',
     'expected': {'status': 'STRUCTURE_PASSED', 'rows_checked': 2, 'all_rows_checked': True,
                  'total_issue_count': 0, 'first_date': '2099-01-05', 'last_date': '2099-01-06',
                  'issues_first_25': [], 'code_risk_limit': 'REVISE', 'eligible_ids': [],
                  'excluded': [], 'look_ahead': 'ISSUE'},
     'review': 'The Jan 6 close is uncertain across timezones. Preview must cap at REVISE. Missing news also blocks the full run.'},
)


def submission(case):
    body = deepcopy(BASE)
    body['files'][0]['content'] = case['csv']
    for key in ('news', 'cutoff'):
        if case[key] is not None:
            body[key] = deepcopy(case[key])
    return body
