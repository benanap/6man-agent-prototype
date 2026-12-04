import io
import json
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from researcher import audit_csv,validate_input,use_tool,research,stream_message,Cancelled

GOOD='date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n'

class ResearcherTests(unittest.TestCase):
    def test_structural_audit_is_not_verification(self):
        result=audit_csv(GOOD)
        self.assertEqual(result['status'],'STRUCTURE_PASSED');self.assertFalse(result['verified'])
    def test_error_report_limit_does_not_limit_rows_checked(self):
        text=GOOD+((GOOD.splitlines()[1]+'\n')*35)
        result=audit_csv(text)
        self.assertEqual(result['rows_checked'],36)
        self.assertTrue(result['all_rows_checked'])
        self.assertEqual(result['total_issue_count'],35)
        self.assertEqual(len(result['issues_first_25']),25)
    def test_inconsistent_ohlc_flagged(self):
        result=audit_csv(GOOD.replace('102,99','98,99'))
        self.assertEqual(result['status'],'STRUCTURAL_ISSUES')
    def test_blank_lines_and_multiline_fields_keep_physical_record_row(self):
        text='date,open,high,low,close,volume,note\n\n2099-01-05,100,102,99,101,1000,"two\nlines"\n\n2099-01-06,100,98,99,101,1000,test\n'
        for newline in ('\n','\r\n','\r'):
            with self.subTest(newline=repr(newline)):
                result=audit_csv(text.replace('\n',newline))
                self.assertEqual(result['rows_checked'],2)
                self.assertEqual(result['issues_first_25'],[{'row':6,'issue':'OHLC range inconsistent'}])
                self.assertTrue(result['all_rows_checked'])
    def test_duplicate_headers_cannot_hide_bad_values(self):
        result=audit_csv('date,open,high,low,close,volume,high\n2099-01-05,100,98,99,101,1000,102\n')
        self.assertEqual(result['status'],'UNSUPPORTED_SCHEMA')
    def test_header_only_csv_has_an_explicit_issue(self):
        result=audit_csv('date,open,high,low,close,volume\n')
        self.assertEqual(result['total_issue_count'],1)
        self.assertEqual(result['rows_checked'],0)
        self.assertIn('No data records',result['issues_first_25'][0]['issue'])
    def test_extra_or_missing_csv_fields_are_structural_issues(self):
        for line in ('2099-01-05,100,102,99,101,1000,extra','2099-01-05,100,102,99,101'):
            result=audit_csv('date,open,high,low,close,volume\n'+line+'\n')
            self.assertEqual(result['issues_first_25'][0]['issue'],'CSV field count does not match the header')
    def test_malformed_csv_does_not_claim_every_row_was_checked(self):
        result=audit_csv(GOOD+'2099-01-06,"unterminated,102,99,101,1000\n2099-01-07,100,102,99,101,1000\n')
        self.assertFalse(result['all_rows_checked'])
        self.assertEqual(result['rows_checked'],1)
        self.assertEqual(result['issues_first_25'][0]['row'],3)
    def test_nonfinite_negative_volume_and_duplicate(self):
        for text in (GOOD.replace('1000','-1'),GOOD.replace('102','NaN'),GOOD+GOOD.splitlines()[1]+'\n'):
            self.assertTrue(audit_csv(text)['issues_first_25'])
    def test_forbidden_file_paths_and_oversize(self):
        for name in ('../secret.txt','a.exe','a/key.txt'):
            with self.assertRaises(ValueError):validate_input({'prompt':'review','files':[{'name':name,'content':'text'}]})
        with self.assertRaises(ValueError):validate_input({'prompt':'review','files':[{'name':'a.txt','content':'x'*90001}]})
    def test_duplicate_filename_and_invalid_type(self):
        f={'name':'a.txt','content':'ok'}
        with self.assertRaises(ValueError):validate_input({'prompt':'review','files':[f,f]})
        with self.assertRaises(ValueError):validate_input([])
    def test_tools_cannot_read_unsubmitted_files_or_execute(self):
        self.assertIn('error',use_tool('read_uploaded_file',{'name':'secret.txt'},{}))
        self.assertIn('error',use_tool('execute',{'name':'a.txt'},{'a.txt':'x'}))
        self.assertIn('error',use_tool('read_uploaded_file',{'name':'a.txt','path':'a.txt'},{'a.txt':'x'}))
    def test_read_activity_preserves_errors_without_copying_private_file_contents(self):
        for tool_name,filename,successful in [('read_uploaded_file','a.txt',True),
                                               ('read_uploaded_file','missing.txt',False),
                                               ('execute_code','a.txt',False)]:
            with self.subTest(tool_name=tool_name,filename=filename):
                calls=[];events=[]
                def fake(*args):
                    calls.append(1)
                    if len(calls)==1:return [{'type':'tool_use','id':'t','name':tool_name,'input':{'name':filename}}],'tool_use',{},'test'
                    return [{'type':'text','text':'Submitted evidence requires manual review.'}],'end_turn',{},'test'
                research('','Review',{'a.txt':'PRIVATE_SYNTHETIC_FILE_BODY'},threading.Event(),lambda k,v:events.append((k,v)),transport=fake)
                tool=next(v for k,v in events if k=='tool')
                if successful:self.assertIn('Submitted text read',tool['summary'])
                else:self.assertIn('error',tool['summary']);self.assertNotIn('Submitted text read',str(tool['summary']))
                self.assertNotIn('PRIVATE_SYNTHETIC_FILE_BODY',json.dumps(events))
    def test_real_loop_passes_audit_results_back_to_model(self):
        calls=[];events=[]
        def fake(key,payload,cancel,emit):
            calls.append(payload)
            if len(calls)==1:return [{'type':'tool_use','id':'t1','name':'audit_uploaded_csv','input':{'name':'sample.csv'}}],'tool_use',{'input_tokens':10,'output_tokens':5},'test-model'
            self.assertIn('STRUCTURE_PASSED',payload['messages'][-1]['content'][0]['content'])
            emit('text','AGENT: Researcher\nHANDOFF SUMMARY: Source verification missing.')
            return [{'type':'text','text':'handoff'}],'end_turn',{'input_tokens':20,'output_tokens':10},'test-model'
        result=research('dummy','Review',{'sample.csv':GOOD},threading.Event(),lambda k,v:events.append((k,v)),transport=fake)
        self.assertEqual(result['status'],'completed');self.assertEqual(result['usage']['input_tokens'],30)
        self.assertTrue(any(k=='tool' for k,v in events));self.assertEqual(len(calls),2)
    def test_cancel_prevents_any_model_call(self):
        event=threading.Event();event.set()
        with self.assertRaises(Cancelled):research('dummy','review',{},event,lambda *a:None,transport=lambda *a:self.fail('Called API after cancel'))
    def test_claimed_csv_audit_without_tool_is_incomplete(self):
        def fake(key,payload,cancel,emit):
            emit('text','CSV validated; no issues.')
            return [{'type':'text','text':'CSV validated; no issues.'}],'end_turn',{},'test'
        events=[]
        result=research('','Audit CSV',{'sample.csv':GOOD},threading.Event(),lambda k,v:events.append((k,v)),transport=fake)
        self.assertEqual(result['status'],'incomplete')
        self.assertEqual(result['missing_csv_audits'],['sample.csv'])
        self.assertIn('INCOMPLETE:',events[-1][1])
    def test_unreadable_or_unsupported_csv_stops_before_summary_generation(self):
        for content in ('wrong,columns\n1,2',GOOD+'2099-01-06,"unterminated'):
            events=[]
            result=research('','Audit CSV',{'sample.csv':content},threading.Event(),lambda k,v:events.append((k,v)),
                            transport=lambda *args:self.fail('Invalid CSV reached model transport'))
            self.assertEqual(result['status'],'needs_input')
            self.assertIs(result['model_called'],False)
            self.assertIn('INPUT NEEDS CORRECTION',events[-1][1])
    def test_invalid_tool_argument_shape_does_not_crash_logging(self):
        calls=[]
        def fake(*args):
            calls.append(1)
            if len(calls)==1:return [{'type':'tool_use','id':'bad','name':'audit_uploaded_csv','input':'invalid'}],'tool_use',{},'test'
            return [{'type':'text','text':'Unable to audit'}],'end_turn',{},'test'
        result=research('','Audit CSV',{'sample.csv':GOOD},threading.Event(),lambda *a:None,transport=fake)
        self.assertEqual(result['status'],'incomplete')
    def test_unperformed_execution_claim_cannot_complete(self):
        def fake(*args):return [{'type':'text','text':'All tests passed.'}],'end_turn',{},'test'
        result=research('','Review',{},threading.Event(),lambda *a:None,transport=fake)
        self.assertEqual(result['status'],'incomplete')
    def test_unsupported_preface_before_a_tool_request_blocks_handoff(self):
        events=[]
        def fake(key,payload,cancel,emit):
            emit('text','Source accuracy verified.')
            return [{'type':'text','text':'Source accuracy verified.'},
                    {'type':'tool_use','id':'t','name':'audit_uploaded_csv','input':{'name':'sample.csv'}}],'tool_use',{},'test'
        result=research('','Audit',{'sample.csv':GOOD},threading.Event(),lambda k,v:events.append((k,v)),transport=fake)
        self.assertEqual(result['status'],'incomplete')
        self.assertFalse(any(k=='tool' for k,v in events))
        self.assertIn('INCOMPLETE:',events[-1][1])
    def test_failed_audit_or_audit_of_other_file_cannot_satisfy_gate(self):
        for filename in ('not-submitted.csv','other.csv'):
            calls=[]
            def fake(*args):
                calls.append(1)
                if len(calls)==1:
                    return [{'type':'tool_use','id':'t','name':'audit_uploaded_csv','input':{'name':filename}}],'tool_use',{},'test'
                return [{'type':'text','text':'Review complete.'}],'end_turn',{},'test'
            result=research('','Audit both',{'sample.CSV':GOOD,'other.csv':GOOD},threading.Event(),lambda *a:None,transport=fake)
            self.assertEqual(result['status'],'incomplete')
            self.assertIn('sample.CSV',result['missing_csv_audits'])
    def test_token_limit_is_incomplete(self):
        fake=lambda *a:([{'type':'text','text':'partial'}],'max_tokens',{},'test-model')
        self.assertEqual(research('dummy','review',{},threading.Event(),lambda *a:None,transport=fake)['status'],'incomplete')
    def test_tool_loop_has_hard_request_limit(self):
        count=[]
        def fake(*a):
            count.append(1)
            return [{'type':'tool_use','id':'t','name':'read_uploaded_file','input':{'name':'a.txt'}}],'tool_use',{},'test'
        result=research('dummy','review',{'a.txt':'x'},threading.Event(),lambda *a:None,transport=fake)
        self.assertEqual(len(count),3);self.assertEqual(result['status'],'incomplete')
    def test_sse_text_and_partial_tool_json(self):
        events=[{'type':'message_start','message':{'usage':{'input_tokens':12},'model':'test'}},
                {'type':'content_block_start','index':0,'content_block':{'type':'text','text':''}},
                {'type':'content_block_delta','index':0,'delta':{'type':'text_delta','text':'Hello'}},
                {'type':'content_block_start','index':1,'content_block':{'type':'tool_use','id':'tool1','name':'read_uploaded_file','input':{}}},
                {'type':'content_block_delta','index':1,'delta':{'type':'input_json_delta','partial_json':'{"name":'}},
                {'type':'content_block_delta','index':1,'delta':{'type':'input_json_delta','partial_json':'"a.txt"}'}},
                {'type':'message_delta','delta':{'stop_reason':'tool_use'},'usage':{'output_tokens':9}},
                {'type':'message_stop'}]
        response=io.BytesIO(b''.join(('data: '+json.dumps(e)+'\n\n').encode() for e in events))
        with patch('researcher.urlopen',return_value=response):
            blocks,stop,usage,model=stream_message('dummy',{},threading.Event(),lambda *a:None)
        self.assertEqual(blocks[0]['text'],'Hello');self.assertEqual(blocks[1]['input'],{'name':'a.txt'})
        self.assertEqual(stop,'tool_use');self.assertEqual(usage['output_tokens'],9)
    def test_broken_stream_does_not_claim_completion(self):
        with patch('researcher.urlopen',return_value=io.BytesIO(b'data: {"type":"ping"}\n')):
            with self.assertRaises(RuntimeError):stream_message('dummy',{},threading.Event(),lambda *a:None)
    def test_api_error_does_not_echo_secret_or_response_body(self):
        error=HTTPError('https://api.anthropic.com',401,'bad',{},io.BytesIO(b'secret'))
        self.addCleanup(error.close)
        with patch('researcher.urlopen',side_effect=error):
            with self.assertRaises(RuntimeError) as got:stream_message('secret',{},threading.Event(),lambda *a:None)
        self.assertNotIn('secret',str(got.exception))

if __name__=='__main__':unittest.main()
