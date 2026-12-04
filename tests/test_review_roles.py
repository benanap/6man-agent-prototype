import copy
import json
import threading
import unittest

from review_roles import review_role, validate_review, AUTHORITY, ROLE_FIELDS, counts
from workflow import run_workflow
from researcher import Cancelled
import decision_rules

CLEAN_CSV='date,open,high,low,close,volume\n2099-01-05,100,102,99,101,1000\n2099-01-06,101,103,100,102,1200\n'
FULL_PLAN={key:'Supplied '+key for key in decision_rules.PLAN_FIELDS}
CUTOFF='2099-01-07T16:00:00-05:00'


def value(ref='researcher',role='strategist',decision=None):
    item={'summary':'Structural evidence needs manual review.',
          'missing_information':['Source verification is missing.'],
          **{field:['Ask the user for provenance.']*counts(field)[0] for field in ROLE_FIELDS[role]}, 'evidence_ids':[ref]}
    if role=='risk':item['decision']=decision or decision_rules.APPROVE
    return item


def role_context(role,files=None,plan=None):
    context={'handoffs':{'researcher':'Audit handoff'}}
    if role=='risk':context['code_risk_checks']=decision_rules.risk_checks({'a.csv':CLEAN_CSV} if files is None else files,FULL_PLAN if plan is None else plan,CUTOFF)
    if role=='boss':context['final_preview']=decision_rules.final_record(FULL_PLAN,CUTOFF,{})
    return context


class ReviewRoleTests(unittest.TestCase):
    def test_boss_flags_first_rows_overstatement_against_recorded_audit(self):
        from review_roles import render_boss
        context = role_context('boss')
        context['audit_records'] = {'a.csv': {'rows_checked': 2, 'total_issue_count': 0}}
        item = value(role='boss')
        item['summary'] = 'Free of issues in the first 25 rows.'
        rendered = render_boss(item, context)
        self.assertIn('Audit scope warning added by code', rendered)
        self.assertIn('2 rows were recorded as checked', rendered)
        item['summary'] = 'Free of issues in the first 2 rows.'
        self.assertNotIn('Audit scope warning', render_boss(item, context))
        context['audit_records'] = {}
        self.assertNotIn('Audit scope warning', render_boss(item, context))

    def test_matching_quotes_do_not_claim_confirmed_conflict(self):
        from review_roles import recorded_disagreements
        item = value(role='boss')
        item['evidence_ids'] = ['researcher', 'risk']
        item['disagreements'] = [
            'researcher: Session close is unknown. || risk: Session close needs verification.']
        context = {'handoffs': {'researcher': 'Session close is unknown.',
                                'risk': 'Session close needs verification.'}}
        output = recorded_disagreements(item, context)
        self.assertIn('Review whether they conflict.', output)
        self.assertIn('Session close is unknown.', output)
        self.assertIn('Session close needs verification.', output)
        item['disagreements'] = ['None identified.']
        self.assertEqual(recorded_disagreements(item, context), 'None identified.')

    def test_local_model_quote_separators_keep_exact_source_matching(self):
        from review_roles import recorded_disagreements
        item = value(role='boss')
        item['evidence_ids'] = ['researcher', 'risk']
        context = {'handoffs': {'researcher': 'Session close is 16:00 UTC.',
                                'risk': 'Session close is 21:00 UTC.'}}
        for separator in (' || ', ' | ', ' vs. '):
            item['disagreements'] = ['researcher: "Session close is 16:00 UTC."'
                                     + separator + 'risk: "Session close is 21:00 UTC."']
            self.assertIn('Review whether they conflict.',
                          recorded_disagreements(item, context))
            item['disagreements'] = ['researcher: invented'
                                     + separator + 'risk: "Session close is 21:00 UTC."']
            self.assertIn('lacked two traceable role statements',
                          recorded_disagreements(item, context))

    def test_local_text_only_payload_and_validated_publication(self):
        for role in ('strategist','coder','risk','boss'):
            with self.subTest(role=role):
                events=[]
                def transport(key,payload,cancel,emit):
                    self.assertEqual(key,'');self.assertEqual(payload['tools'],[])
                    self.assertEqual(payload['model'],'qwen3:8b')
                    self.assertEqual(payload['format']['properties']['evidence_ids']['items']['enum'],['researcher'])
                    self.assertIn('no tools',payload['system'])
                    self.assertEqual(events[-1][0],'activity')
                    return [{'type':'text','text':json.dumps(value(role=role))}],'end_turn',{'input_tokens':3,'output_tokens':5},'qwen3:8b'
                result=review_role(role,role_context(role),threading.Event(),lambda k,v:events.append((k,v)),transport=transport)
                self.assertEqual(result['status'],'completed')
                self.assertEqual(result['authority'],AUTHORITY)
                self.assertIn('No risk approval' if role in ('strategist','coder') else 'No trade, live-execution or historical-testing authorization',events[-1][1])
    def test_invalid_schema_references_links_code_and_authority_are_rejected(self):
        variants=[[],{},value('made-up-source')]
        for field,change in [('summary','https://invented.example/report'),('summary','```execute()```'),
                             ('summary','Risk approval granted.'),('summary','Data is verified.'),
                             ('summary','x'*501),('research_questions',[]),('evidence_ids',['researcher','researcher'])]:
            changed=value();changed[field]=change;variants.append(changed)
        for item in variants:
            with self.subTest(value=item):
                with self.assertRaises(ValueError):validate_review(item,{'researcher'})
    def test_negated_limitations_are_allowed(self):
        item=value();item['summary']='Data is not verified. No risk approval granted.'
        self.assertEqual(validate_review(item,{'researcher'}),item)
    def test_truncation_or_tool_call_never_publishes_a_completed_review(self):
        for blocks,stop in [([{'type':'text','text':json.dumps(value())}],'max_tokens'),
                            ([{'type':'tool_use','name':'execute'}],'end_turn')]:
            events=[]
            result=review_role('coder',{'handoffs':{'researcher':'handoff'}},threading.Event(),lambda k,v:events.append((k,v)),
                               transport=lambda *args:(blocks,stop,{},'test'))
            self.assertEqual(result['status'],'incomplete')
            self.assertNotIn('Structural evidence',events[-1][1])
    def test_cancellation_after_transport_does_not_publish(self):
        cancel=threading.Event();events=[]
        def transport(*args):
            cancel.set()
            return [{'type':'text','text':json.dumps(value())}],'end_turn',{},'test'
        with self.assertRaises(Cancelled):
            review_role('risk',role_context('risk'),cancel,lambda k,v:events.append((k,v)),transport=transport)
        self.assertFalse(any(k=='text' for k,v in events))
    def test_complete_six_stage_sequence_and_context_selection(self):
        seen=[];events=[]
        def researcher(key,prompt,files,cancel,emit):
            emit('tool',{'name':'audit_uploaded_csv','file':'a.csv','summary':{'verified':False,'rows_checked':1}})
            emit('text','Full original research handoff')
            return {'status':'completed','usage':{'input_tokens':1,'output_tokens':2}}
        def news(handoff,rows,cutoff,cancel,emit):
            self.assertEqual(handoff,'Full original research handoff');emit('text','Full original news handoff')
            return {'status':'completed','usage':{'input_tokens':1,'output_tokens':2}}
        def reviewer(role,context,cancel,emit):
            seen.append(role)
            self.assertEqual(context['handoffs']['researcher'],'Full original research handoff')
            self.assertEqual(context['handoffs']['news'],'Full original news handoff')
            self.assertEqual(context['audit_records']['a.csv']['verified'],False)
            self.assertNotIn('files',context)
            if role=='boss':self.assertEqual(set(context['review_summaries']),{'strategist','coder'})
            emit('text',role+' full output')
            return {'status':'completed','review':value(),'usage':{'input_tokens':1,'output_tokens':2}}
        result=run_workflow('','task',{},threading.Event(),lambda k,v:events.append((k,v)),[],'',
                            researcher_runner=researcher,news_runner=news,full=True,role_runner=reviewer)
        self.assertEqual(seen,['strategist','coder','risk','boss'])
        self.assertTrue(result['briefing_complete'])
        self.assertEqual(result['authority'],AUTHORITY)
        self.assertEqual(result['usage'],{'input_tokens':6,'output_tokens':12})
    def test_missing_news_and_failed_review_block_remaining_roles(self):
        def researcher(*args):
            args[4]('text','research handoff');return {'status':'completed'}
        for news_status in ('needs_input','completed'):
            seen=[]
            def news(*args):
                args[4]('text','news handoff');return {'status':news_status,'reason':'news result'}
            def reviewer(role,context,cancel,emit):
                seen.append(role);emit('text','incomplete')
                return {'status':'incomplete','reason':'invalid review'}
            result=run_workflow('','task',{},threading.Event(),lambda *args:None,[],'',
                                researcher_runner=researcher,news_runner=news,full=True,role_runner=reviewer)
            self.assertFalse(result['briefing_complete'])
            self.assertEqual(seen,[] if news_status=='needs_input' else ['strategist'])
            self.assertNotIn('boss',result['stages'])

    def test_risk_schema_requires_five_points_and_a_known_decision(self):
        allowed={'researcher'}
        self.assertEqual(validate_review(value(role='risk'),allowed,'risk')['decision'],decision_rules.APPROVE)
        for change in ({'five_points':['one']*4},{'five_points':['one']*6},{'decision':'APPROVE'},{'decision':'BUY'},
                       {'required_changes':[]},{'summary':'Place the trade at the open.'},{'summary':'This offers guaranteed returns.'}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):validate_review({**value(role='risk'),**change},allowed,'risk')
        schema=review_roles_schema('risk')
        self.assertEqual(schema['properties']['decision']['enum'],list(decision_rules.RISK_DECISIONS))
        self.assertEqual((schema['properties']['five_points']['minItems'],schema['properties']['five_points']['maxItems']),(5,5))
    def test_negated_trade_wording_is_allowed_for_risk(self):
        item={**value(role='risk'),'summary':'Do not place a real trade. There are no guaranteed returns.'}
        self.assertEqual(validate_review(item,{'researcher'},'risk'),item)
    def test_code_limit_tightens_model_approval_and_is_shown(self):
        events=[]
        transport=lambda *args:([{'type':'text','text':json.dumps(value(role='risk',decision=decision_rules.APPROVE))}],'end_turn',{},'qwen3:8b')
        context=role_context('risk',files={'a.csv':'date,open,high,low,close,volume\n2099-01-05,100,99,101,100,10\n'})
        result=review_role('risk',context,threading.Event(),lambda k,v:events.append((k,v)),transport=transport)
        self.assertEqual(result['risk_decision']['model_proposal'],decision_rules.APPROVE)
        self.assertEqual(result['risk_decision']['final'],decision_rules.REJECT)
        self.assertTrue(result['risk_decision']['overridden'])
        self.assertEqual(len(result['code_risk_checks']),15)
        self.assertEqual(result['authority'],AUTHORITY)
        output=events[-1][1]
        self.assertIn('### RISK DECISION — SET BY CODE\nREJECT',output)
        for heading in ('AGENT','TASK COMPLETED','SOURCE FACTS USED','ANALYSIS','MISSING INFORMATION','RISKS OR LIMITATIONS','NEXT AGENT','HANDOFF SUMMARY'):
            self.assertIn('### '+heading+'\n',output)
        self.assertLess(output.index('### MISSING INFORMATION'),output.index('### HANDOFF SUMMARY'))
    def test_risk_and_boss_refuse_to_run_without_code_records(self):
        for role in ('risk','boss'):
            with self.subTest(role=role):
                with self.assertRaises(RuntimeError):
                    review_role(role,{'handoffs':{'researcher':'x'}},threading.Event(),lambda *a:None,transport=lambda *a:self.fail('no model call'))
    def test_compact_risk_context_preserves_every_check_and_full_saved_ledger(self):
        context=role_context('risk',files={'a.csv':'date,open,high,low,close,volume\n2099-01-05,100,99,101,100,10\n'})
        original=json.loads(json.dumps(context));seen=[]
        def transport(key,payload,*args):
            seen.append(json.loads(payload['messages'][0]['content']))
            return ([{'type':'text','text':json.dumps(value(role='risk'))}],'end_turn',{},'qwen3:8b')
        result=review_role('risk',context,threading.Event(),lambda *a:None,transport=transport)
        checks=seen[0]['code_risk_checks']
        self.assertEqual(checks['limit'],context['code_risk_checks']['limit'])
        self.assertEqual(len(checks['checks']),15)
        for compact,full in zip(checks['checks'],context['code_risk_checks']['checks']):
            for key in ('check','status','limit'):self.assertEqual(compact[key],full[key])
            if full['status']=='ISSUE':self.assertEqual(compact['note'],full['note'])
        self.assertEqual(context,original)
        self.assertEqual(result['code_risk_checks'],original['code_risk_checks']['checks'])
    def test_risk_model_input_includes_small_code_csv_facts(self):
        from unittest.mock import patch
        import local_researcher
        from workflow import csv_facts
        rows=''.join('2099-%02d-%02d,100,102,99,101,1000\n'%(1+i//28,1+i%28) for i in range(30))
        files={'a.csv':'date,open,high,low,close,volume\n'+rows}
        context=role_context('risk',files=files);context['code_csv_facts']=csv_facts(files)
        self.assertEqual(context['code_csv_facts']['a.csv']['rows_checked'],30)
        self.assertLess(len(json.dumps(context['code_csv_facts'],separators=(',',':'))),400)
        sent=[]
        class Sent(Exception):pass
        def fake_open(request,timeout=None):
            sent.append(request.data);raise Sent()
        # Real Ollama body encoding and 12,000-byte check; no network request is made.
        with patch.object(local_researcher,'local_open',fake_open),self.assertRaises(Sent):
            review_role('risk',context,threading.Event(),lambda *a:None,transport=local_researcher.ollama_stream)
        self.assertLessEqual(len(sent[0]),12000)
        message=json.loads(json.loads(sent[0])['messages'][1]['content'])
        self.assertEqual(message['code_csv_facts']['a.csv']['columns'],['date','open','high','low','close','volume'])
    def test_boss_report_has_nine_parts_and_code_status(self):
        events=[]
        transport=lambda *args:([{'type':'text','text':json.dumps(value(role='boss'))}],'end_turn',{},'qwen3:8b')
        context=role_context('boss');context['final_preview']=decision_rules.final_record(FULL_PLAN,CUTOFF,{})
        review_role('boss',context,threading.Event(),lambda k,v:events.append((k,v)),transport=transport)
        output=events[-1][1]
        positions=[output.index('### '+str(n)+'. ') for n in range(1,10)]
        self.assertEqual(positions,sorted(positions))
        self.assertIn('### 1. FINAL STATUS — SET BY CODE\nINCOMPLETE\n'+decision_rules.LABEL,output)
        for column in decision_rules.TRADE_LOG_COLUMNS:self.assertIn(column+': ',output)
        self.assertIn(decision_rules.DISCLAIMER,output)
    def test_full_workflow_passes_code_records_and_saves_decision(self):
        seen={};events=[]
        def researcher(key,prompt,files,cancel,emit):
            emit('text','research');return {'status':'completed'}
        def news(*args):
            args[4]('text','news');return {'status':'completed','eligible':[{'id':1,'headline':'Synthetic eligible headline'}],
                'excluded':[{'id':2,'reason':'AFTER_CUTOFF','headline':'FUTURE_SECRET'}],
                'validated_briefing':{'briefing':'Synthetic briefing','items':[{'id':1,'note':'Unverified'}]}}
        def reviewer(role,context,cancel,emit):
            seen[role]=context;emit('text',role)
            result={'status':'completed','review':value(role=role)}
            if role=='risk':result['risk_decision']=decision_rules.merge_risk(decision_rules.APPROVE,context['code_risk_checks'])
            return result
        result=run_workflow('','task',{'a.csv':CLEAN_CSV},threading.Event(),lambda k,v:events.append((k,v)),[],CUTOFF,
                            researcher_runner=researcher,news_runner=news,full=True,role_runner=reviewer,plan=FULL_PLAN)
        self.assertEqual(seen['risk']['code_risk_checks']['limit'],None)
        self.assertEqual(seen['risk']['code_csv_facts'],{'a.csv':{'columns':['date','open','high','low','close','volume'],
            'structure':'STRUCTURE_PASSED','rows_checked':2,'first_date':'2099-01-05','last_date':'2099-01-06'}})
        self.assertNotIn('code_csv_facts',seen['boss'])
        self.assertEqual(seen['risk']['supplied_plan']['Entry rule'],'Supplied entry_rule')
        self.assertNotIn('supplied_plan',seen['coder'])
        self.assertEqual(seen['boss']['final_preview']['final_status'],decision_rules.APPROVE)
        self.assertEqual(json.loads(seen['risk']['handoffs']['coder'])['review'],value(role='coder'))
        news_handoff=json.loads(seen['risk']['handoffs']['news'])
        self.assertEqual(news_handoff['validated_briefing']['items'],[{'id':1,'note':'Unverified'}])
        self.assertEqual(news_handoff['eligible'],[{'id':1,'headline':'Synthetic eligible headline'}])
        self.assertEqual(news_handoff['excluded'],[{'id':2,'reason':'AFTER_CUTOFF'}])
        self.assertNotIn('FUTURE_SECRET',seen['risk']['handoffs']['news'])
        self.assertEqual(json.loads(seen['boss']['handoffs']['risk'])['review'],value(role='risk'))
        self.assertEqual(json.loads(seen['boss']['handoffs']['risk'])['risk_decision']['final'],decision_rules.APPROVE)
        self.assertEqual(result['decision']['final_status'],decision_rules.APPROVE)
        self.assertEqual(result['authority'],AUTHORITY)
        self.assertTrue(any(k=='activity' and 'Code risk checks' in v['detail'] for k,v in events))
    def test_early_stop_records_incomplete_decision(self):
        result=run_workflow('','task',{},threading.Event(),lambda *a:None,[],'',
                            researcher_runner=lambda *a:{'status':'incomplete','reason':'no audit'},full=True)
        self.assertEqual(result['decision']['final_status'],decision_rules.INCOMPLETE)
        self.assertEqual(len(result['decision']['trade_log']),17)


def review_roles_schema(role):
    from review_roles import schema_for
    return schema_for(role,{'researcher'})


if __name__=='__main__':unittest.main()
