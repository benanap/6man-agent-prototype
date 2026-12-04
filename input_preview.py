"""Bounded, read-only preview of explicitly submitted input. No model or network."""
import json
from researcher import audit_csv, validate_input
from news_analyst import validate_news, screen_news
from local_researcher import LOCAL_INPUT_BYTES
from role_catalog import WORKFLOW_ROLES
import decision_rules


def preview_input(body,limit=LOCAL_INPUT_BYTES):
    prompt,files=validate_input(body,allow_empty_prompt=True)
    workflow=body.get('workflow','researcher')
    if workflow not in WORKFLOW_ROLES:raise ValueError('Invalid workflow.')
    news,cutoff=validate_news(body.get('news',[]),body.get('cutoff',''))
    plan=decision_rules.validate_plan(body.get('plan'))
    size=len(prompt.encode())+sum(len(text.encode()) for text in files.values())+len(json.dumps(news,ensure_ascii=False).encode())+sum(len(v.encode()) for v in plan.values())
    if size>limit:raise ValueError('Use a small sample: prompt, files and headlines exceed the input limit.')
    audits={name:audit_csv(text) for name,text in files.items() if name.lower().endswith('.csv')}
    eligible,excluded=screen_news(news,cutoff) if workflow!='researcher' else ([],[])
    full=workflow=='full_research'
    checks=decision_rules.risk_checks(files,plan,cutoff) if full else None
    return {'model_called':False,
            'missing_inputs':decision_rules.missing_inputs(plan,cutoff) if full else [],
            'code_risk_limit':checks['limit'] if full else None,'code_risk_reasons':checks['reasons'] if full else [],'saved_as_review':False,'input_bytes':size,'csv_audits':audits,
            'news_requested':workflow!='researcher','eligible_headlines':eligible,'excluded_headlines':excluded,
            'decision_cutoff':cutoff,'source_verified':False,'risk_approval':False,
            'historical_authorization':False,'execution_authorized':False,
            'limitations':'Preview checks structure, supplied timestamps and which inputs are empty only. No source, calendar, session or adjustment verification. The Risk Manager model may still choose a stricter decision.'}
