"""Explicit sequential coordinator. Failed/cancelled Researcher never triggers News.
Risk/Boss statuses come from decision_rules, never from model prose."""
from local_researcher import local_research
from news_analyst import analyze_news
from researcher import Cancelled, audit_csv
from role_catalog import ROLE_ORDER, ROLE_TITLES
from review_roles import review_role, AUTHORITY
import csv
import io
import json
import decision_rules


def csv_facts(files):
    """Code-recorded CSV columns, row count and date range for Risk. Structure only, never source verification."""
    facts={}
    for name,content in files.items():
        if not name.lower().endswith('.csv'):continue
        audit=audit_csv(content)
        try:header=next(csv.reader(io.StringIO(content.lstrip('﻿'),newline='')),[])
        except csv.Error:header=[]
        facts[name]={'columns':[column[:40] for column in header[:20]],'structure':audit.get('status'),
                     'rows_checked':audit.get('rows_checked',0),'first_date':audit.get('first_date'),'last_date':audit.get('last_date')}
    return facts

def run_workflow(key,prompt,files,cancel,emit,news,cutoff,researcher_runner=local_research,news_runner=analyze_news,full=False,role_runner=review_role,plan=None):
    stages={};text={};audits={};plan=decision_rules.validate_plan(plan)
    def stage_emit(agent):
        def publish(kind,value):
            if kind=='text':
                text[agent]=text.get(agent,'')+value
                emit('stage_text',{'agent':agent,'text':value})
            else:
                if agent=='researcher' and kind=='tool' and value.get('name')=='audit_uploaded_csv':
                    audits[value['file']]=value['summary']
                emit(kind,{'agent':agent,'detail':value})
        return publish
    emit('stage',{'agent':'researcher','status':'running'})
    result=researcher_runner(key,prompt,files,cancel,stage_emit('researcher'))
    stages['researcher']=result
    emit('stage',{'agent':'researcher','status':result['status'],'result':result})
    if result['status']!='completed':
        return {'status':result['status'],'reason':result.get('reason','Researcher did not complete; News Analyst was not started.'),'stages':stages,'usage':result.get('usage',{}),
                **({'workflow':'full_research','briefing_complete':False,'authority':dict(AUTHORITY),'decision':decision_rules.final_record(plan,cutoff,stages)} if full else {})}
    if not text.get('researcher','').strip():raise RuntimeError('Researcher handoff is empty; News Analyst was not started.')
    if cancel.is_set():raise Cancelled()
    emit('handoff',{'from':'researcher','to':'news','message':'Full Researcher handoff delivered automatically. News Analyst receives this text and eligible supplied headlines; it cannot access files or CSV audit tools.'})
    emit('stage',{'agent':'news','status':'running'})
    news_result=news_runner(text['researcher'],news,cutoff,cancel,stage_emit('news'))
    stages['news']=news_result
    emit('stage',{'agent':'news','status':news_result['status'],'result':news_result})
    if full and news_result['status']=='completed':
        previous='news'
        for role in ROLE_ORDER[2:]:
            if cancel.is_set():raise Cancelled()
            # Full source handoffs and the immediate predecessor are retained.
            # Older review summaries are explicit selected fields, not truncated text.
            selected=dict.fromkeys(('researcher','news',previous))
            context={'task':prompt,'decision_cutoff':cutoff,'handoffs':{r:text[r] for r in selected},
                     'audit_records':audits,
                     'review_summaries':{r:s['review']['summary'] for r,s in stages.items() if 'review' in s and r not in selected},
                     'authority':dict(AUTHORITY)}
            if role in ('strategist','risk','boss'):context['supplied_plan']={decision_rules.PLAN_FIELDS[k]:v or 'MISSING' for k,v in plan.items()}
            if role=='risk':
                context['code_risk_checks']=decision_rules.risk_checks(files,plan,cutoff)
                context['code_decision_limit']=context['code_risk_checks']['limit'] or 'none'
                context['code_csv_facts']=csv_facts(files)
                emit('activity',{'agent':'risk','detail':'Code risk checks: '+str(len(context['code_risk_checks']['checks']))+' guide checks recorded; code decision limit '+(context['code_risk_checks']['limit'] or 'none')+'.'})
            if role=='boss':context['final_preview']=decision_rules.final_record(plan,cutoff,{**stages,'boss':{'status':'completed'}})
            # Keep validated model fields, not a second copy of rendered headings,
            # audit ledgers and disclaimers. Nothing inside a field is truncated.
            structured=[]
            if role in ('risk','boss'):
                for source in selected:
                    if source=='news' and 'validated_briefing' in stages[source]:
                        handoff={'validated_briefing':stages[source]['validated_briefing'],
                                 'eligible':stages[source]['eligible'],
                                 'excluded':[{'id':r['id'],'reason':r['reason']} for r in stages[source]['excluded']],
                                 'limitations':'Supplied links and times unverified; no links opened or full articles supplied. No causal market conclusion or consensus established.'}
                        context['handoffs'][source]=json.dumps(handoff,ensure_ascii=False,separators=(',',':'))
                        structured.append(source)
                    if 'review' in stages[source]:
                        handoff={'review':stages[source]['review']}
                        if 'risk_decision' in stages[source]:handoff['risk_decision']=stages[source]['risk_decision']
                        context['handoffs'][source]=json.dumps(handoff,ensure_ascii=False,separators=(',',':'))
                        structured.append(source)
            emit('handoff',{'from':previous,'to':role,'message':'Recorded handoffs and structural audit evidence delivered. Text-only research; no file or execution access.'})
            emit('stage',{'agent':role,'status':'running'})
            emit('context',{'agent':role,'detail':{'full_handoffs':[r for r in context['handoffs'] if r not in structured],'structured_handoffs':structured,'summary_fields':list(context['review_summaries']),'audit_files':list(audits)}})
            result=role_runner(role,context,cancel,stage_emit(role))
            stages[role]=result
            emit('stage',{'agent':role,'status':result['status'],'result':result})
            if result['status']!='completed':break
            if not text.get(role,'').strip():raise RuntimeError(ROLE_TITLES[role]+' handoff is empty; later roles were not started.')
            previous=role
    total={name:sum(s.get('usage',{}).get(name,0) for s in stages.values()) for name in ('input_tokens','output_tokens')}
    if full:
        last=next(reversed(stages.values()))
        complete=all(stages.get(role,{}).get('status')=='completed' for role in ROLE_ORDER)
        return {'status':'completed' if complete else last['status'],
                'reason':'Six-role review complete. Final simulation status '+decision_rules.final_record(plan,cutoff,stages)['final_status']+' (set by code). Manual review required; not a trade instruction.' if complete else last['reason'],
                'stages':stages,'usage':total,'model':last.get('model'),'workflow':'full_research',
                'briefing_complete':complete,'authority':dict(AUTHORITY),'decision':decision_rules.final_record(plan,cutoff,stages)}
    return {'status':news_result['status'],'reason':'Two-role review complete. Manual review next; no final Boss decision.' if news_result['status']=='completed' else news_result['reason'],
            'stages':stages,'usage':total,'model':news_result.get('model',result.get('model')),'workflow':'researcher_news'}


def run_full_workflow(key,prompt,files,cancel,emit,news,cutoff,plan=None):
    return run_workflow(key,prompt,files,cancel,emit,news,cutoff,full=True,plan=plan)
