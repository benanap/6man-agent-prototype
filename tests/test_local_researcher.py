import io
import json
import threading
import unittest
from unittest.mock import patch
from local_researcher import ollama_stream,local_status,convert_messages,local_research,LOCAL_MODEL,NoRedirect
from researcher import TOOLS,SYSTEM,Cancelled

def payload():return {'model':'cloud-should-never-be-used','system':SYSTEM,'messages':[{'role':'user','content':'Review'}],'tools':TOOLS}

class LocalTests(unittest.TestCase):
    def test_local_endpoint_thinking_off_and_no_credentials(self):
        stream=io.BytesIO(b'{"message":{"content":"Hello","thinking":"hidden"},"done":false}\n{"done":true,"done_reason":"stop","eval_count":1}\n')
        with patch('local_researcher.local_open',return_value=stream) as mock:
            events=[];blocks,stop,usage,model=ollama_stream('never-send-this-key',payload(),threading.Event(),lambda k,v:events.append((k,v)))
        request=mock.call_args.args[0];body=json.loads(request.data)
        self.assertEqual(request.full_url,'http://127.0.0.1:11434/api/chat')
        self.assertEqual(body['model'],LOCAL_MODEL);self.assertIs(body['think'],False)
        self.assertNotIn('never-send-this-key',str(request.headers));self.assertNotIn('hidden',str(events))
        self.assertEqual(stop,'end_turn');self.assertEqual(blocks[0]['text'],'Hello')
    def test_streamed_tools_map_back_to_existing_restricted_loop(self):
        raw={'message':{'tool_calls':[{'function':{'name':'audit_uploaded_csv','arguments':{'name':'a.csv'}}}]},'done':True,'done_reason':'stop'}
        with patch('local_researcher.local_open',return_value=io.BytesIO((json.dumps(raw)+'\n').encode())):
            blocks,stop,_,_=ollama_stream('',payload(),threading.Event(),lambda *a:None)
        self.assertEqual(stop,'tool_use');self.assertEqual(blocks[0]['input'],{'name':'a.csv'})
    def test_tool_result_conversion_preserves_tool_name(self):
        p=payload();p['messages']=[{'role':'assistant','content':[{'type':'tool_use','id':'t1','name':'read_uploaded_file','input':{'name':'a.txt'}}]},
                                 {'role':'user','content':[{'type':'tool_result','tool_use_id':'t1','content':'test text'}]}]
        messages=convert_messages(p)
        self.assertEqual(messages[-1],{'role':'tool','tool_name':'read_uploaded_file','content':'test text'})
    def test_length_finish_is_incomplete(self):
        with patch('local_researcher.local_open',return_value=io.BytesIO(b'{"done":true,"done_reason":"length"}\n')):
            self.assertEqual(ollama_stream('',payload(),threading.Event(),lambda *a:None)[1],'max_tokens')
    def test_early_stream_end_is_error(self):
        with patch('local_researcher.local_open',return_value=io.BytesIO(b'{"message":{"content":"partial"}}\n')):
            with self.assertRaises(RuntimeError):ollama_stream('',payload(),threading.Event(),lambda *a:None)
    def test_cancel_stops_local_stream(self):
        cancel=threading.Event();cancel.set()
        with patch('local_researcher.local_open',return_value=io.BytesIO(b'{}\n')):
            with self.assertRaises(Cancelled):ollama_stream('',payload(),cancel,lambda *a:None)
    def test_large_input_never_contacts_cloud_or_local_server(self):
        with patch('local_researcher.local_open') as mock:
            with self.assertRaises(RuntimeError):local_research('','x'*8001,{},threading.Event(),lambda *a:None)
        mock.assert_not_called()
    def test_serialized_context_limit_still_rejects_without_transport(self):
        request=payload();request['messages']=[{'role':'user','content':'x'*12001}]
        with patch('local_researcher.local_open') as mock:
            with self.assertRaisesRegex(RuntimeError,'Local context budget reached'):
                ollama_stream('',request,threading.Event(),lambda *a:None)
        mock.assert_not_called()
    def test_status_rejects_missing_and_cloud_backed_models(self):
        with patch('local_researcher.local_open',return_value=io.BytesIO(b'{"models":[]}')):
            self.assertFalse(local_status()[0])
        tags=json.dumps({'models':[{'name':LOCAL_MODEL,'size':5000000000}]}).encode()
        with patch('local_researcher.local_open',side_effect=[io.BytesIO(tags),io.BytesIO(b'{"remote_host":"example.com"}')]):
            self.assertFalse(local_status()[0])
    def test_redirects_are_not_followed(self):
        self.assertIsNone(NoRedirect().redirect_request(None,None,None,None,None,None))

if __name__=='__main__':unittest.main()
