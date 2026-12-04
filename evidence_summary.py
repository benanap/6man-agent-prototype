"""Deterministic UI facts from recorded tool events, separate from model prose."""
import hashlib


def summarize_evidence(run):
    audits={};screen=None
    for event in run.get('events',[]):
        value=event.get('value')
        if not isinstance(value,dict):continue
        detail=value.get('detail',value)
        if event['type']=='tool' and isinstance(detail,dict) and detail.get('name')=='audit_uploaded_csv':
            audits[detail.get('file')]=detail.get('summary',{})
        elif event['type']=='screen' and isinstance(detail,dict):screen=detail
    files=[]
    for name in run.get('files',{}):
        if not name.lower().endswith('.csv'):continue
        audit=audits.get(name)
        files.append({'name':name,'status':audit.get('status','NOT_AUDITED') if audit else 'NOT_AUDITED',
                      'rows_checked':audit.get('rows_checked') if audit else None,
                      'all_rows_checked':bool(audit and audit.get('all_rows_checked')),
                      'issue_count':audit.get('total_issue_count') if audit else None,
                      'issues':audit.get('issues_first_25',[]) if audit else [],
                      'source_verified':False})
    issues=sum(row['issue_count'] or 0 for row in files)
    if any(row['status']=='NOT_AUDITED' for row in files):state='not_audited'
    elif any(row['status']=='UNSUPPORTED_SCHEMA' for row in files):state='unsupported_schema'
    elif any(row['status']=='STRUCTURAL_ISSUES' for row in files):state='structural_issues'
    elif files:state='structure_passed'
    else:state='no_csv'
    fingerprints=[{'name':name,'utf8_bytes':len(text.encode('utf-8')),'sha256':hashlib.sha256(text.encode('utf-8')).hexdigest()}
                  for name,text in run.get('files',{}).items()]
    return {'csv_state':state,'csv_files':files,'submitted_text_fingerprints':fingerprints,'total_reported_issue_count':issues,
            'news_screened':screen is not None,'eligible_headlines':screen.get('eligible_count') if screen else None,
            'excluded_headlines':screen.get('excluded',[]) if screen else [],
            'source_verified':False,'risk_approval':False,'historical_authorization':False,'execution_authorized':False}
