import unittest
from unittest.mock import patch
from input_preview import preview_input
from researcher import validate_input


class InputPreviewTests(unittest.TestCase):
    def test_preview_checks_all_rows_and_cutoff_without_model_or_network(self):
        body={'prompt':'Review','files':[{'name':'sample.csv','content':'date,open,high,low,close,volume\n2099-01-05,100,98,99,101,1000\n'}],
              'workflow':'full_research','cutoff':'2099-01-07T16:00:00-05:00',
              'news':[{'headline':'SYNTHETIC future','url':'https://example.com/test','published_at':'2099-01-08T12:00:00Z'}]}
        with patch('local_researcher.local_open',side_effect=AssertionError('Network forbidden')):
            result=preview_input(body)
        self.assertFalse(result['model_called']);self.assertFalse(result['saved_as_review'])
        self.assertFalse(result['source_verified']);self.assertFalse(result['historical_authorization'])
        self.assertEqual(result['csv_audits']['sample.csv']['issues_first_25'][0]['row'],2)
        self.assertEqual(result['excluded_headlines'][0]['reason'],'AFTER_CUTOFF')
    def test_preview_never_bypasses_size_or_timestamp_limits(self):
        for body in ({'prompt':'x'*8001,'files':[]},
                     {'prompt':'test','files':[],'cutoff':'2099-01-01T12:00:00'}):
            with self.assertRaises(ValueError):preview_input(body)
    def test_unknown_schema_remains_unsupported(self):
        result=preview_input({'prompt':'test','files':[{'name':'x.csv','content':'wrong,headers\n1,2'}]})
        self.assertEqual(result['csv_audits']['x.csv']['status'],'UNSUPPORTED_SCHEMA')
        self.assertFalse(result['news_requested'])
    def test_no_ai_preview_allows_blank_instruction_but_real_run_does_not(self):
        body={'prompt':'','files':[]}
        self.assertFalse(preview_input(body)['model_called'])
        with self.assertRaises(ValueError):validate_input(body)

    def test_six_role_preview_lists_empty_inputs_and_code_risk_limit(self):
        body={'prompt':'','files':[{'name':'a.csv','content':'date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n'}],
              'workflow':'full_research','cutoff':'2099-01-07T16:00:00-05:00','plan':{'market':'SPY'}}
        result=preview_input(body)
        self.assertNotIn('Market',result['missing_inputs']);self.assertIn('Entry rule',result['missing_inputs'])
        self.assertEqual(result['code_risk_limit'],'REVISE');self.assertTrue(result['code_risk_reasons'])
        self.assertFalse(result['model_called'])
        two=preview_input({**body,'workflow':'researcher_news','plan':{}})
        self.assertEqual(two['missing_inputs'],[]);self.assertIsNone(two['code_risk_limit'])
        with self.assertRaises(ValueError):preview_input({**body,'plan':{'market':'x'*501}})


if __name__=='__main__':unittest.main()
