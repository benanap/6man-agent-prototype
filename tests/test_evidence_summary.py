import unittest
from evidence_summary import summarize_evidence


class EvidenceSummaryTests(unittest.TestCase):
    def test_model_claim_cannot_turn_a_missing_audit_into_a_pass(self):
        run={'files':{'a.csv':'private CSV'},'events':[],'output':'Everything verified and passed'}
        result=summarize_evidence(run)
        self.assertEqual(result['csv_state'],'not_audited')
        self.assertFalse(result['source_verified']);self.assertFalse(result['execution_authorized'])
    def test_both_legacy_and_staged_audits_preserve_physical_rows(self):
        audit={'name':'audit_uploaded_csv','file':'a.csv','summary':{'status':'STRUCTURAL_ISSUES','rows_checked':3,'all_rows_checked':True,'total_issue_count':1,'issues_first_25':[{'row':4,'issue':'OHLC range inconsistent'}],'verified':True}}
        for value in (audit,{'agent':'researcher','detail':audit}):
            result=summarize_evidence({'files':{'a.csv':'text'},'events':[{'type':'tool','value':value}]})
            self.assertEqual(result['csv_state'],'structural_issues')
            self.assertEqual(result['csv_files'][0]['issues'][0]['row'],4)
            self.assertFalse(result['csv_files'][0]['source_verified'])
    def test_unsupported_schema_and_screening_are_not_fabricated(self):
        result=summarize_evidence({'files':{'a.csv':'wrong columns'},'events':[
            {'type':'tool','value':{'name':'audit_uploaded_csv','file':'a.csv','summary':{'status':'UNSUPPORTED_SCHEMA'}}},
            {'type':'screen','value':{'agent':'news','detail':{'eligible_count':0,'excluded':[{'id':1,'reason':'AFTER_CUTOFF'}]}}}]})
        self.assertEqual(result['csv_state'],'unsupported_schema')
        self.assertEqual(result['eligible_headlines'],0)
        self.assertEqual(result['excluded_headlines'][0]['reason'],'AFTER_CUTOFF')
    def test_no_csv_no_news_is_not_a_pass(self):
        result=summarize_evidence({'files':{},'events':[]})
        self.assertEqual(result['csv_state'],'no_csv');self.assertFalse(result['news_screened'])
        self.assertIsNone(result['eligible_headlines'])
    def test_fingerprints_identify_submitted_utf8_text_without_verifying_source(self):
        first=summarize_evidence({'files':{'notes.txt':'café'},'events':[]})
        same=summarize_evidence({'files':{'notes.txt':'café'},'events':[]})
        different=summarize_evidence({'files':{'notes.txt':'cafe'},'events':[]})
        self.assertEqual(first['submitted_text_fingerprints'],same['submitted_text_fingerprints'])
        self.assertEqual(first['submitted_text_fingerprints'][0]['utf8_bytes'],5)
        self.assertNotEqual(first['submitted_text_fingerprints'][0]['sha256'],different['submitted_text_fingerprints'][0]['sha256'])
        self.assertFalse(first['source_verified'])


if __name__=='__main__':unittest.main()
