"""Parameterized history paging; searches saved instructions, never external data."""
import base64
import json

STATUSES={'completed','needs_input','incomplete','cancelled','error','interrupted','running','cancel_requested'}
WORKFLOWS={'researcher','researcher_news','full_research'}


def history_page(db,query='',status='',workflow='',cursor='',limit=20):
    if not isinstance(query,str) or len(query)>200:raise ValueError('Search up to 200 characters.')
    if status and status not in STATUSES:raise ValueError('Unknown review status filter.')
    if workflow and workflow not in WORKFLOWS:raise ValueError('Unknown workflow filter.')
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('Choose a history page size from 1 to 50.')
    filters=[];values=[];context=[query,status,workflow]
    if query:
        filters.append("prompt LIKE ? ESCAPE '\\'")
        values.append('%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
    if status:filters.append('status=?');values.append(status)
    if workflow:filters.append('workflow=?');values.append(workflow)
    total=db.execute('SELECT COUNT(*) FROM runs'+(' WHERE '+' AND '.join(filters) if filters else ''),values).fetchone()[0]
    if cursor:
        try:
            if not isinstance(cursor,str) or len(cursor)>2000:raise ValueError()
            page=json.loads(base64.urlsafe_b64decode(cursor.encode()+b'='*((-len(cursor))%4)))
            if not isinstance(page,dict) or page.get('filters')!=context:raise ValueError()
            created,ident=page['created'],page['id']
            if not isinstance(created,str) or len(created)>100 or not isinstance(ident,str) or len(ident)>100:raise ValueError()
        except (ValueError,KeyError,TypeError,UnicodeError,RecursionError):raise ValueError('History cursor is invalid or belongs to another search.') from None
        filters.append('(created < ? OR (created = ? AND id < ?))');values.extend((created,created,ident))
    sql='SELECT id,created,status,substr(prompt,1,90),workflow FROM runs'
    if filters:sql+=' WHERE '+' AND '.join(filters)
    rows=db.execute(sql+' ORDER BY created DESC,id DESC LIMIT ?',values+[limit+1]).fetchall()
    more=len(rows)>limit;rows=rows[:limit]
    items=[dict(zip(('id','created','status','prompt','workflow'),row)) for row in rows]
    next_cursor=None
    if more:
        last=items[-1]
        next_cursor=base64.urlsafe_b64encode(json.dumps({'created':last['created'],'id':last['id'],'filters':context},separators=(',',':')).encode()).decode().rstrip('=')
    return {'items':items,'next_cursor':next_cursor,'total':total,'has_more':more}
