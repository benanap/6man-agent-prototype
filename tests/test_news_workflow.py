import json
import threading
import unittest
from news_analyst import analyze_news,screen_news,validate_news
from workflow import run_workflow
from researcher import Cancelled,research

CUTOFF='2099-01-07T16:00:00-05:00'
NEWS=[{'headline':'SYNTHETIC test report','published_at':'2099-01-06T12:00:00Z','url':'https://example.com/test'},
      {'headline':'SYNTHETIC future report','published_at':'2099-01-08T12:00:00Z','url':'https://example.com/future'}]

def fake_research(key,prompt,files,cancel,emit):
    emit('text','FULL RESEARCHER HANDOFF: file row 4 is invalid; source unverified.')
    return {'status':'completed','usage':{'input_tokens':10,'output_tokens':20},'model':'test'}

class NewsTests(unittest.TestCase):
    def test_future_item_excluded_and_equal_cutoff_included(self):
        equal={'headline':'boundary','url':'https://example.com/b','published_at':'2099-01-07T21:00:00Z'}
        eligible,excluded=screen_news(NEWS+[equal],CUTOFF)
        self.assertEqual([r['id'] for r in eligible],[1,3]);self.assertEqual(excluded[0]['reason'],'AFTER_CUTOFF')
    def test_missing_cutoff_never_sends_news_to_model(self):
        def fail(*args):self.fail('Model called without cutoff')
        events=[];result=analyze_news('handoff',NEWS,'',threading.Event(),lambda k,v:events.append((k,v)),transport=fail)
        self.assertEqual(result['status'],'needs_input');self.assertFalse(result['model_called'])
    def test_no_news_is_missing_not_a_fake_briefing(self):
        result=analyze_news('handoff',[],CUTOFF,threading.Event(),lambda *a:None,transport=lambda *a:self.fail('Model called'))
        self.assertEqual(result['status'],'needs_input')
    def test_missing_timestamp_and_bad_source_are_excluded(self):
        for row in ({'headline':'test','url':'https://example.com','published_at':''},
                    {'headline':'test','url':'javascript:evil','published_at':'2099-01-01T00:00:00Z'},
                    {'headline':'test','url':'https://user:password@example.com','published_at':'2099-01-01T00:00:00Z'}):
            self.assertFalse(screen_news([row],CUTOFF)[0])
    def test_naive_cutoff_is_rejected(self):
        with self.assertRaises(ValueError):validate_news(NEWS,'2099-01-07T16:00:00')
    def test_full_handoff_delivered_without_future_headline(self):
        def fake(key,payload,cancel,emit):
            material=json.loads(payload['messages'][0]['content'])
            self.assertEqual(material['researcher_handoff'],'exact full handoff')
            self.assertEqual(len(material['eligible_headlines']),1)
            self.assertNotIn('future report',payload['messages'][0]['content'])
            self.assertEqual(set(material),{'researcher_handoff','decision_cutoff','eligible_headlines'})
            self.assertEqual(payload['tools'],[])
            self.assertEqual(payload['format']['properties']['items']['items']['properties']['id']['enum'],[1])
            text=json.dumps({'briefing':'Only supplied text reviewed.','items':[{'id':1,'note':'Unverified source.'}]})
            return [{'type':'text','text':text}],'end_turn',{'input_tokens':2,'output_tokens':3},'test'
        events=[];result=analyze_news('exact full handoff',NEWS,CUTOFF,threading.Event(),lambda k,v:events.append((k,v)),transport=fake)
        self.assertEqual(result['status'],'completed')
        output=next(v for k,v in events if k=='text')
        self.assertIn('AFTER_CUTOFF',output);self.assertIn('No links were opened',output)
    def test_invalid_json_and_extra_headline_ids_are_incomplete(self):
        for raw in ('bad JSON',json.dumps({'briefing':'test','items':[{'id':999,'note':'invented'}]})):
            def fake(*args):return [{'type':'text','text':raw}],'end_turn',{},'test'
            result=analyze_news('handoff',NEWS,CUTOFF,threading.Event(),lambda *a:None,transport=fake)
            self.assertEqual(result['status'],'incomplete')
    def test_news_truncation_cannot_be_complete(self):
        def fake(*args):return [{'type':'text','text':'{}'}],'max_tokens',{},'test'
        self.assertEqual(analyze_news('handoff',NEWS,CUTOFF,threading.Event(),lambda *a:None,transport=fake)['status'],'incomplete')
    def test_news_cannot_claim_source_verified(self):
        def fake(*args):return [{'type':'text','text':json.dumps({'briefing':'Data is verified.','items':[{'id':1,'note':'Source checked'}]})}],'end_turn',{},'test'
        self.assertEqual(analyze_news('handoff',NEWS,CUTOFF,threading.Event(),lambda *a:None,transport=fake)['status'],'incomplete')
    def test_cancel_prevents_news_call(self):
        cancel=threading.Event();cancel.set()
        with self.assertRaises(Cancelled):analyze_news('handoff',NEWS,CUTOFF,cancel,lambda *a:None,transport=lambda *a:self.fail('Called model'))
    def test_cancel_after_transport_does_not_publish_a_completed_briefing(self):
        cancel=threading.Event();events=[]
        def transport(*args):
            cancel.set()
            return [{'type':'text','text':json.dumps({'briefing':'News summary','items':[{'id':1,'note':'Unverified'}]})}],'end_turn',{},'test'
        with self.assertRaises(Cancelled):analyze_news('handoff',NEWS,CUTOFF,cancel,lambda k,v:events.append((k,v)),transport=transport)
        self.assertFalse(any(k=='text' for k,v in events))
    def test_coordinator_hands_off_exact_text_and_sums_usage(self):
        def news(handoff,rows,cutoff,cancel,emit):
            self.assertEqual(handoff,'FULL RESEARCHER HANDOFF: file row 4 is invalid; source unverified.')
            emit('text','news handoff')
            return {'status':'completed','usage':{'input_tokens':4,'output_tokens':6}}
        events=[];result=run_workflow('','prompt',{},threading.Event(),lambda k,v:events.append((k,v)),NEWS,CUTOFF,researcher_runner=fake_research,news_runner=news)
        self.assertEqual(result['usage'],{'input_tokens':14,'output_tokens':26})
        self.assertTrue(any(k=='handoff' for k,v in events));self.assertEqual(result['status'],'completed')
    def test_incomplete_researcher_does_not_start_news(self):
        def research(*args):return {'status':'incomplete','usage':{}}
        result=run_workflow('','prompt',{},threading.Event(),lambda *a:None,NEWS,CUTOFF,researcher_runner=research,news_runner=lambda *a:self.fail('News started'))
        self.assertEqual(result['status'],'incomplete');self.assertNotIn('news',result['stages'])
    def test_unaudited_csv_claim_cannot_reach_news(self):
        def transport(key,payload,cancel,emit):
            emit('text','CSV audit complete; no issues.')
            return [{'type':'text','text':'CSV audit complete; no issues.'}],'end_turn',{},'test'
        def researcher_runner(key,prompt,files,cancel,emit):
            return research(key,prompt,files,cancel,emit,transport=transport)
        events=[]
        result=run_workflow('','Audit CSV',{'sample.csv':'date,open,high,low,close,volume\n2099-01-05,100,98,99,101,1000\n'},threading.Event(),lambda k,v:events.append((k,v)),NEWS,CUTOFF,
                            researcher_runner=researcher_runner,news_runner=lambda *a:self.fail('Unaudited claims reached News'))
        self.assertEqual(result['status'],'incomplete')
        self.assertNotIn('news',result['stages'])
        self.assertFalse(any(k=='handoff' for k,v in events))
    def test_cancellation_between_roles_prevents_news(self):
        cancel=threading.Event()
        def research(*args):
            result=fake_research(*args);cancel.set();return result
        with self.assertRaises(Cancelled):run_workflow('','prompt',{},cancel,lambda *a:None,NEWS,CUTOFF,researcher_runner=research,news_runner=lambda *a:self.fail('News started'))

if __name__=='__main__':unittest.main()
