"""Code-enforced Risk/Boss status rules and trade-log rows. Pure functions; no I/O.

The model may propose a Risk decision, but code can only make it stricter.
The Boss final status is computed here, never taken from model prose.
APPROVE FOR SIMULATION ONLY is a manual-review simulation label, not trade,
live-execution or historical-testing permission.
"""
import csv
import io
from datetime import date, datetime, timezone, timedelta

from researcher import audit_csv

REJECT='REJECT';REVISE='REVISE';APPROVE='APPROVE FOR SIMULATION ONLY';INCOMPLETE='INCOMPLETE'
RISK_DECISIONS=(REJECT,REVISE,APPROVE)
STRICTNESS={APPROVE:0,REVISE:1,REJECT:2}
LABEL='MANUAL REVIEW ONLY — NOT BACKTESTED'
RULES_VERSION=2
DISCLAIMER=('Simulation and education only. '+LABEL+'. No code was executed, no backtest was run and no source was '
            'independently verified. This is not financial advice, a trade instruction or a promise of profit. '
            'A human must review every output before any further simulation step.')

# Optional user-supplied text. Nothing in 6man fills these in automatically.
PLAN_FIELDS={
    'market':'Market','timeframe':'Timeframe','data_source':'Data source','setup_name':'Setup name',
    'entry_rule':'Entry rule','stop_rule':'Stop or invalidation rule','exit_rule':'Target or exit rule',
    'position_size':'Simulated position size','fees_slippage':'Fees and slippage',
    'max_loss_per_trade':'Maximum simulated loss per trade','max_daily_loss':'Maximum daily simulated loss',
    'liquidity_assumption':'Liquidity assumption',
}
PLAN_FIELD_LIMIT=500
# Guide Risk checks that are user-supplied fields; empty caps Risk at REVISE.
RISK_FIELD_CHECKS=(('Entry rule','entry_rule'),('Stop or invalidation','stop_rule'),('Target or exit rule','exit_rule'),
                   ('Position sizing','position_size'),('Maximum simulated loss','max_loss_per_trade'),
                   ('Maximum daily simulated loss','max_daily_loss'),('Fees and slippage','fees_slippage'),
                   ('Liquidity assumptions','liquidity_assumption'))
TRADE_LOG_COLUMNS=('DATE AND TIME','MARKET','TIMEFRAME','DATA SOURCE','SETUP','RESEARCH CONFIDENCE','NEWS SUMMARY',
                   'ENTRY RULE','STOP RULE','EXIT RULE','SIMULATED SIZE','FEES AND SLIPPAGE','RISK DECISION',
                   'BOSS DECISION','OUTCOME','RULES FOLLOWED','NOTES')
STANDING_HUMAN_CHECKS=('Verify the data vendor, session calendar and price adjustments; 6man cannot verify sources.',
                       'Open each supplied headline link and confirm its publication time against the decision cutoff.',
                       'Confirm no price bar or headline used here became available after the decision cutoff.')


def validate_plan(raw):
    if raw is None:raw={}
    if not isinstance(raw,dict) or set(raw)-set(PLAN_FIELDS):raise ValueError('Invalid strategy rule or risk limit fields.')
    plan={}
    for key in PLAN_FIELDS:
        value=raw.get(key,'')
        if not isinstance(value,str) or len(value)>PLAN_FIELD_LIMIT:raise ValueError(PLAN_FIELDS[key]+' must be text up to '+str(PLAN_FIELD_LIMIT)+' characters.')
        plan[key]=value.strip()
    return plan


def missing_inputs(plan,cutoff):
    missing=[label for key,label in PLAN_FIELDS.items() if not plan.get(key)]
    if not cutoff:missing.insert(0,'Decision cutoff')
    return missing


def _cutoff_dates(cutoff):
    try:
        parsed=datetime.fromisoformat(cutoff.replace('Z','+00:00'))
        if parsed.utcoffset() is None:return None,None
        # Preserve the existing UTC future-date rejection. A timezone-free daily
        # bar is only definitely on an earlier day across all civil timezones
        # when it predates even the UTC-12 calendar date at the cutoff.
        return parsed.astimezone(timezone.utc).date(),parsed.astimezone(timezone(timedelta(hours=-12))).date()
    except (ValueError,AttributeError):return None,None


def risk_checks(files,plan,cutoff):
    """The guide's 15 Risk checks. Returns code results and the code decision limit."""
    checks=[];limit=None;reasons=[]
    def add(check,source,status,note,cap=None):
        nonlocal limit
        checks.append({'check':check,'decided_by':source,'status':status,'note':note,'limit':cap})
        if cap:
            reasons.append(check+': '+note)
            if limit is None or STRICTNESS[cap]>STRICTNESS[limit]:limit=cap
    audits={name:audit_csv(text) for name,text in files.items() if name.lower().endswith('.csv')}
    rows=sum(a.get('rows_checked') or 0 for a in audits.values())
    if not audits:add('Data quality','code','MISSING','No CSV price data was supplied.',REVISE)
    else:
        bad=[name for name,a in audits.items() if a.get('status')!='STRUCTURE_PASSED' or not a.get('all_rows_checked')]
        if bad:add('Data quality','code','ISSUE','Structural CSV issues or an incomplete scan in: '+', '.join(sorted(bad))+'.',REJECT)
        else:add('Data quality','code','OK','Structure checks passed for '+str(len(audits))+' CSV file(s); source accuracy unverified.')
    add('Sample size','model','MODEL REVIEW',str(rows)+' CSV data rows checked by code. Adequacy is a model and human judgement.')
    last_dates=[a['last_date'] for a in audits.values() if a.get('last_date')]
    cut,earliest_day=_cutoff_dates(cutoff) if cutoff else (None,None)
    if cut is None:add('Look-ahead bias','code','MISSING','No valid timezone-aware decision cutoff.',REVISE)
    elif not last_dates:add('Look-ahead bias','code','MISSING','No dated price rows to compare with the cutoff.',REVISE)
    else:
        latest=max(date.fromisoformat(d) for d in last_dates)
        if latest>cut:add('Look-ahead bias','code','ISSUE','A price bar dated '+latest.isoformat()+' is after the cutoff date '+cut.isoformat()+' (UTC).',REJECT)
        elif latest>=earliest_day:add('Look-ahead bias','code','ISSUE','A daily bar may fall on the cutoff day in its market timezone. Bar timezone and session close are unknown; confirm it closed before the cutoff.',REVISE)
        else:add('Look-ahead bias','code','OK','Latest price bar '+latest.isoformat()+' is before the cutoff date '+cut.isoformat()+' (UTC). Headlines are screened by code.')
    for check,key in RISK_FIELD_CHECKS:
        if plan.get(key):add(check,'code','SUPPLIED','Supplied by the user; soundness is not judged by code.')
        else:add(check,'code','MISSING','Not supplied. Add it under strategy rules and risk limits.',REVISE)
    add('Overfitting','model','MODEL REVIEW','No historical test was run; model and human judgement only.')
    add('Conflicting news','model','MODEL REVIEW','Judged from the News Analyst handoff; headlines are unverified.')
    add('Missing source verification','code','UNVERIFIED','6man cannot open links or verify vendors. Listed as a required human check.')
    add('Code test results','code','NOT RUN','6man\'s Coder proposes checks only and never runs code. Does not block a simulation-only decision.')
    return {'checks':checks,'limit':limit,'reasons':reasons,'rows_checked':rows}


def stricter(first,second):
    choices=[d for d in (first,second) if d]
    return max(choices,key=STRICTNESS.get) if choices else None


def merge_risk(model_decision,code):
    if model_decision not in RISK_DECISIONS:raise ValueError('Unknown Risk Manager decision')
    if not isinstance(code,dict) or 'limit' not in code:raise ValueError('Code risk checks are required')
    final=stricter(model_decision,code['limit'])
    return {'model_proposal':model_decision,'code_limit':code['limit'],'final':final,'overridden':final!=model_decision,
            'code_reasons':list(code.get('reasons',[]))}


def final_status(risk_final,boss_completed,missing):
    """Project rules, in order. The Boss cannot override REJECT."""
    if risk_final==REJECT:return REJECT,'The Risk Manager returned REJECT; the Boss cannot override it.'
    if risk_final is None:return INCOMPLETE,'No completed Risk Manager decision was recorded.'
    if risk_final==REVISE:return INCOMPLETE,'The Risk Manager returned REVISE; required changes are listed in its handoff.'
    if missing:return INCOMPLETE,'Required inputs are missing: '+', '.join(missing)+'.'
    if not boss_completed:return INCOMPLETE,'The Boss report was not completed.'
    return APPROVE,'The Risk Manager returned APPROVE FOR SIMULATION ONLY and all required inputs are present. '+LABEL+'.'


def _result(stage):
    # Saved server stages nest the role result; in-flight workflow stages are the result.
    return stage['result'] if isinstance(stage.get('result'),dict) else stage


def _news_summary(stages):
    news=stages.get('news',{})
    result=_result(news)
    if 'eligible' not in result and 'excluded' not in result:return 'MISSING (News Analyst did not run)'
    return (str(len(result.get('eligible',[])))+' eligible / '+str(len(result.get('excluded',[])))+
            ' excluded supplied headlines (unverified). News Analyst status: '+str(news.get('status','unknown'))+'.')


def risk_decision_of(stages):
    risk=stages.get('risk',{})
    result=_result(risk)
    if risk.get('status')!='completed' or result.get('status')!='completed':return None
    decision=result.get('risk_decision')
    return decision if isinstance(decision,dict) and decision.get('final') in RISK_DECISIONS else None


def final_record(plan,cutoff,stages):
    """Saved on every six-role run, including early stops, cancellations and errors."""
    plan=validate_plan(plan)
    risk=risk_decision_of(stages)
    risk_final=risk['final'] if risk else None
    boss=stages.get('boss',{})
    missing=missing_inputs(plan,cutoff)
    status,reason=final_status(risk_final,boss.get('status')=='completed',missing)
    notes=[LABEL]
    if risk and risk.get('overridden'):notes.append('Code tightened the model proposal '+risk['model_proposal']+' to '+risk_final+'.')
    if missing:notes.append('Missing: '+', '.join(missing)+'.')
    row=dict(zip(TRADE_LOG_COLUMNS,(
        cutoff or 'MISSING',plan['market'] or 'MISSING',plan['timeframe'] or 'MISSING',
        (plan['data_source']+' (unverified)') if plan['data_source'] else 'MISSING',plan['setup_name'] or 'MISSING',
        'MISSING (Researcher does not yet produce a confidence score)',_news_summary(stages),
        plan['entry_rule'] or 'MISSING',plan['stop_rule'] or 'MISSING',plan['exit_rule'] or 'MISSING',
        plan['position_size'] or 'MISSING',plan['fees_slippage'] or 'MISSING',
        risk_final or 'NOT RECORDED',status,'NOT EVALUATED — no simulation was run','NOT EVALUATED',' '.join(notes))))
    return {'rules_version':RULES_VERSION,'final_status':status,'reason':reason,'label':LABEL,
            'risk_decision':risk_final,'risk_model_proposal':risk['model_proposal'] if risk else None,
            'missing_inputs':missing,'trade_log':row,'disclaimer':DISCLAIMER}


def _cell(value):
    text=str(value)
    # Prevent spreadsheet formula execution from user-supplied text.
    return "'"+text if text[:1] in ('=','+','-','@','\t','\r') else text


def trade_log_csv(rows):
    out=io.StringIO()
    writer=csv.writer(out,lineterminator='\r\n')
    writer.writerow(TRADE_LOG_COLUMNS)
    for row in rows:writer.writerow([_cell(row.get(column,'')) for column in TRADE_LOG_COLUMNS])
    return out.getvalue()
