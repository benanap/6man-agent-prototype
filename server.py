"""Loopback-only dashboard; API key lives in server memory, never in browser/storage."""
import argparse
import getpass
import json
import os
import secrets
import re
import sqlite3
import threading
import time
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from researcher import MODEL, MAX_CALLS, MAX_OUTPUT_TOKENS, Cancelled, research, validate_input
from local_researcher import LOCAL_MODEL, LOCAL_INPUT_BYTES, local_status, local_research, local_open
from news_analyst import validate_news
from workflow import run_workflow, run_full_workflow
from role_catalog import ROLE_TITLES, WORKFLOW_ROLES, ROLE_SCOPES
from evidence_summary import summarize_evidence
from workspace_lease import WorkspaceLease,workspace_id,owner_port
from input_preview import preview_input
from build_info import build_info
from review_roles import AUTHORITY
from history_query import history_page
import decision_rules

ROOT=Path(__file__).resolve().parent
WORKSPACE_ID=workspace_id(ROOT)

def now():return datetime.now(timezone.utc).isoformat()
def plan_bytes(plan):return sum(len(value.encode()) for value in plan.values())

class Store:
    def __init__(self,path):
        self.path=str(path)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, created TEXT, status TEXT, prompt TEXT, files TEXT, output TEXT, events TEXT, result TEXT)')
            columns={row[1] for row in db.execute('PRAGMA table_info(runs)')}
            for name,default in [('stages','{}'),('news','[]'),('cutoff',''),('workflow','researcher'),('plan','{}')]:
                if name not in columns:db.execute(f"ALTER TABLE runs ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}'")
            db.execute('CREATE INDEX IF NOT EXISTS runs_created_id ON runs(created DESC,id DESC)')
            interrupted=db.execute("SELECT id FROM runs WHERE status IN ('running','cancel_requested')").fetchall()
        # Use the same terminal path as errors/cancellation, retaining completed
        # Risk decisions and creating an exportable final record after restart.
        for (ident,) in interrupted:
            self.finish(ident,'interrupted',{'status':'interrupted','reason':'The server stopped before this review finished.'})
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        try:
            with db:yield db
        finally:db.close()
    def create(self,ident,prompt,files,news=None,cutoff='',workflow='researcher',build=None,configuration=None,plan=None):
        with self.connect() as db:
            stages={agent:{'status':'waiting','output':''} for agent in WORKFLOW_ROLES[workflow]} if workflow!='researcher' else {}
            events=[]
            if build:events.append({'time':now(),'type':'build','value':build})
            if configuration:events.append({'time':now(),'type':'configuration','value':configuration})
            db.execute('INSERT INTO runs(id,created,status,prompt,files,output,events,result,stages,news,cutoff,workflow,plan) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (ident,now(),'running',prompt,json.dumps(files),'',json.dumps(events),'{}',json.dumps(stages),json.dumps(news or []),cutoff,workflow,json.dumps(decision_rules.validate_plan(plan))))
    def get(self,ident):
        with self.connect() as db:
            row=db.execute('SELECT * FROM runs WHERE id=?',(ident,)).fetchone()
        if not row:return None
        run=dict(zip(('id','created','status','prompt','files','output','events','result','stages','news','cutoff','workflow','plan'),
                     (row[0],row[1],row[2],row[3],json.loads(row[4]),row[5],json.loads(row[6]),json.loads(row[7]),json.loads(row[8]),json.loads(row[9]),row[10],row[11],decision_rules.validate_plan(json.loads(row[12])))))
        run['evidence']=summarize_evidence(run)
        return run
    def event(self,ident,kind,value):
        with self.connect() as db:
            output,events,stage_json=db.execute('SELECT output,events,stages FROM runs WHERE id=?',(ident,)).fetchone()
            entries=json.loads(events)
            stages=json.loads(stage_json)
            if kind=='text':output+=value
            elif kind in ('stage_text','stage'):
                agent=value['agent'];stage=stages.setdefault(agent,{'status':'waiting','output':''})
                if kind=='stage_text':stage['output']+=value['text']
                else:
                    stage.update({k:v for k,v in value.items() if k!='agent'})
                    if value.get('status')=='running':stage.setdefault('started_at',now())
                    elif value.get('status') not in ('waiting',None):stage['finished_at']=now()
                    entries.append({'time':now(),'type':kind,'value':value})
                output='\n\n'.join('## '+ROLE_TITLES.get(a,a)+'\n\n'+stages[a]['output'] for a in ROLE_TITLES if stages.get(a,{}).get('output'))
            else:entries.append({'time':now(),'type':kind,'value':value})
            db.execute('UPDATE runs SET output=?,events=?,stages=? WHERE id=?',(output,json.dumps(entries),json.dumps(stages),ident))
    def finish(self,ident,status,result):
        with self.connect() as db:
            raw_stages,raw_events,workflow,raw_plan,cutoff=db.execute('SELECT stages,events,workflow,plan,cutoff FROM runs WHERE id=?',(ident,)).fetchone()
            stages=json.loads(raw_stages)
            for stage in stages.values():
                if stage.get('status')=='running':stage['status']=status;stage['finished_at']=now()
                elif stage.get('status')=='waiting':
                    stage['status']='not_started'
                    stage['reason']='Run ended before this role started.'
            if 'usage' not in result:
                result['usage']={name:sum(stage.get('result',{}).get('usage',{}).get(name,0) for stage in stages.values()) for name in ('input_tokens','output_tokens')}
            result['authority']=dict(AUTHORITY)
            if workflow=='full_research':
                result['briefing_complete']=status=='completed' and all(stages.get(role,{}).get('status')=='completed' for role in ROLE_TITLES)
                # Recomputed from saved stages on every ending, so early stops,
                # cancellations and errors also get a status and trade-log row.
                result['decision']=decision_rules.final_record(json.loads(raw_plan),cutoff,stages)
            versions=[event['value'] for event in json.loads(raw_events) if event['type']=='build']
            if versions:result['build']=versions[0]
            db.execute('UPDATE runs SET status=?,result=?,stages=? WHERE id=?',(status,json.dumps(result),json.dumps(stages),ident))
    def recent(self):
        with self.connect() as db:
            rows=db.execute('SELECT id,created,status,substr(prompt,1,90),workflow FROM runs ORDER BY created DESC LIMIT 20').fetchall()
        return [dict(zip(('id','created','status','prompt','workflow'),r)) for r in rows]
    def history(self,**filters):
        with self.connect() as db:return history_page(db,**filters)
    def trade_log(self,query='',status='',limit=1000):
        rows=[];cursor=''
        with self.connect() as db:
            while len(rows)<limit:
                page=history_page(db,query=query,status=status,workflow='full_research',cursor=cursor,limit=50)
                for item in page['items']:
                    raw=db.execute('SELECT result FROM runs WHERE id=?',(item['id'],)).fetchone()[0]
                    decision=json.loads(raw).get('decision')
                    if isinstance(decision,dict) and isinstance(decision.get('trade_log'),dict):rows.append(decision['trade_log'])
                cursor=page['next_cursor']
                if not cursor:break
        return decision_rules.trade_log_csv(rows[:limit])
    def request_cancel(self,ident):
        with self.connect() as db:
            row=db.execute('SELECT status,events FROM runs WHERE id=?',(ident,)).fetchone()
            if not row or row[0] not in ('running','cancel_requested'):return False
            if row[0]=='cancel_requested':return True
            events=json.loads(row[1]);events.append({'time':now(),'type':'cancel','value':'Cancellation requested; waiting for the current read to stop.'})
            db.execute("UPDATE runs SET status='cancel_requested',events=? WHERE id=?",(json.dumps(events),ident))
            return True

class App:
    def __init__(self,key='',database=None,runner=None,provider='ollama'):
        if provider not in ('ollama','anthropic'):raise ValueError('Unknown provider')
        self.provider=provider;self.model=LOCAL_MODEL if provider=='ollama' else MODEL
        self.key=key;self.store=Store(database or ROOT/'runtime/runs.sqlite3')
        self.token=secrets.token_urlsafe(32);self.lock=threading.Lock();self.active=None;self.cancel=None
        self.runner=runner or (local_research if provider=='ollama' else research)
        self.connected=False;self.connection_note=''
        self.build=build_info(ROOT)
    def refresh_connection(self):
        if self.provider=='ollama':self.connected,self.connection_note=local_status()
        else:
            self.connected=bool(self.key)
            self.connection_note='Anthropic key loaded; API access not yet verified.' if self.key else 'No Anthropic API key loaded.'
    def cancel_active(self,requested_id=None):
        if requested_id is not None and (not isinstance(requested_id,str) or len(requested_id)>100):raise ValueError('Invalid review identifier.')
        with self.lock:
            if requested_id is not None and requested_id!=self.active:
                raise ValueError('That review is no longer active. Check the local connection before stopping another review.')
            if self.active is None or self.cancel is None:return False
            if not self.store.request_cancel(self.active):return False
            self.cancel.set();return True
    def start(self,body):
        prompt,files=validate_input(body)
        workflow=body.get('workflow','researcher')
        if workflow not in WORKFLOW_ROLES:raise ValueError('Invalid workflow.')
        news,cutoff=validate_news(body.get('news',[]),body.get('cutoff',''))
        plan=decision_rules.validate_plan(body.get('plan'))
        if workflow!='full_research' and any(plan.values()):raise ValueError('Strategy rules and risk limits are used only by the six-role workflow.')
        if workflow!='researcher' and self.provider!='ollama':raise ValueError('Multi-role workflows support local Ollama only.')
        request_id=body.get('request_id')
        if request_id is not None and (not isinstance(request_id,str) or not re.fullmatch('[0-9a-f]{32}',request_id)):
            raise ValueError('Invalid review request identifier.')
        def existing_request():
            if request_id is None:return None
            previous=self.store.get(request_id)
            if previous is None:return None
            configuration=next((event['value'] for event in previous['events'] if event['type']=='configuration'),{})
            if not isinstance(configuration,dict):configuration={}
            if (previous['prompt'],previous['files'],previous['news'],previous['cutoff'],previous['workflow'],previous['plan'],configuration.get('provider'))!=(prompt,files,news,cutoff,workflow,plan,self.provider):
                raise ValueError('This review identifier already belongs to different submitted inputs. Start a new review.')
            return previous['id']
        with self.lock:
            existing=existing_request()
            if existing:return existing
            if self.active:raise ValueError('One review is already active. Open it or wait for it to finish.')
        self.refresh_connection()
        if not self.connected:raise ValueError(self.connection_note)
        if self.provider=='ollama' and len(prompt.encode())+sum(len(v.encode()) for v in files.values())+len(json.dumps(news,ensure_ascii=False).encode())+plan_bytes(plan)>LOCAL_INPUT_BYTES:
            raise ValueError('Use a small sample: prompt, files, headlines, strategy rules and risk limits must be below 8 KB combined.')
        with self.lock:
            existing=existing_request()
            if existing:return existing
            if self.active:raise ValueError('One review is already active. Open it or wait for it to finish.')
            ident=request_id or uuid.uuid4().hex;cancel=threading.Event()
            self.store.create(ident,prompt,files,news,cutoff,workflow,build=self.build,
                              configuration={'provider':self.provider,'model':self.model,'workflow':workflow},plan=plan)
            self.active=ident;self.cancel=cancel
        def work():
            try:
                emit=lambda k,v:self.store.event(ident,k,v)
                if workflow=='full_research':result=run_full_workflow(self.key,prompt,files,cancel,emit,news,cutoff,plan)
                elif workflow=='researcher_news':result=run_workflow(self.key,prompt,files,cancel,emit,news,cutoff)
                else:result=self.runner(self.key,prompt,files,cancel,emit)
                result['provider']=self.provider
                with self.lock:
                    if cancel.is_set():result={'status':'cancelled','reason':'Cancelled; partial output is not a completed handoff.'}
                    self.store.finish(ident,result['status'],result)
            except Cancelled:
                self.store.finish(ident,'cancelled',{'reason':'Local run cancelled.' if self.provider=='ollama' else 'Cancelled. In-flight API usage may still be billed.'})
            except Exception as exc:
                # API/connection errors are sanitized in researcher.py; never log request headers or keys.
                message=str(exc) if isinstance(exc,RuntimeError) else 'Workflow failed. See stage statuses; no approval was completed.'
                if self.key:message=message.replace(self.key,'[redacted]')
                with self.lock:
                    if cancel.is_set():self.store.finish(ident,'cancelled',{'reason':'Cancelled; processing stopped without a completed handoff.'})
                    else:self.store.finish(ident,'error',{'reason':message})
            finally:
                with self.lock:self.active=None;self.cancel=None
        try:threading.Thread(target=work,daemon=True).start()
        except RuntimeError:
            with self.lock:self.active=None;self.cancel=None
            self.store.finish(ident,'error',{'reason':'A local worker could not be started. No model call was made.'})
            raise ValueError('The local review could not start. Its saved record is marked error; try again after checking system resources.') from None
        return ident

def handler_for(app):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def valid_host(self):
            port=self.server.server_port
            return self.headers.get('Host') in (f'127.0.0.1:{port}',f'localhost:{port}')
        def send(self,status,value,content_type='application/json; charset=utf-8'):
            body=json.dumps(value).encode() if isinstance(value,(dict,list)) else value.encode() if isinstance(value,str) else value
            self.send_response(status);self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
            self.end_headers();self.wfile.write(body)
        def authorized(self):
            if not self.valid_host():return False
            origin=self.headers.get('Origin')
            permitted={f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}'}
            if origin and origin not in permitted:return False
            if self.headers.get('Sec-Fetch-Site')=='cross-site':return False
            return secrets.compare_digest(self.headers.get('X-Dashboard-Token',''),app.token)
        def do_GET(self):
            if not self.valid_host():return self.send(403,{'error':'Local access only.'})
            path=urlsplit(self.path).path
            assets={'/':('index.html','text/html; charset=utf-8'),'/app.js':('workflow.js','text/javascript; charset=utf-8'),'/input-helpers.js':('input_helpers.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
            if path in assets:
                name,kind=assets[path];return self.send(200,(ROOT/'web'/name).read_bytes(),kind)
            if path=='/api/session':
                if self.headers.get('Sec-Fetch-Site')=='cross-site':return self.send(403,{'error':'Local access only.'})
                app.refresh_connection()
                return self.send(200,{'token':app.token,'workspace_id':WORKSPACE_ID,'build_id':app.build['id'],'connected':app.connected,'provider':app.provider,'connection_note':app.connection_note,'model':app.model,'active':app.active,'max_calls':MAX_CALLS,'max_output_tokens':MAX_OUTPUT_TOKENS,'input_bytes':LOCAL_INPUT_BYTES if app.provider=='ollama' else 90000,'connected_roles':list(ROLE_TITLES) if app.provider=='ollama' and app.connected else ['researcher'] if app.connected else [],'role_titles':ROLE_TITLES,'role_scopes':ROLE_SCOPES,'workflows':list(WORKFLOW_ROLES) if app.provider=='ollama' else ['researcher']})
            if not self.authorized():return self.send(403,{'error':'Refresh the dashboard to restore the local session.'})
            if path=='/api/runs':return self.send(200,app.store.recent())
            if path=='/api/history':
                try:
                    query=parse_qs(urlsplit(self.path).query)
                    return self.send(200,app.store.history(query=query.get('q',[''])[0],status=query.get('status',[''])[0],workflow=query.get('workflow',[''])[0],cursor=query.get('cursor',[''])[0]))
                except ValueError as exc:return self.send(400,{'error':str(exc)})
            if path=='/api/trade-log':
                try:
                    query=parse_qs(urlsplit(self.path).query)
                    return self.send(200,app.store.trade_log(query=query.get('q',[''])[0],status=query.get('status',[''])[0]),'text/csv; charset=utf-8')
                except ValueError as exc:return self.send(400,{'error':str(exc)})
            if path.startswith('/api/runs/'):
                item=app.store.get(path.rsplit('/',1)[-1])
                if item is None:return self.send(404,{'error':'Run not found.'})
                return self.send(200,item)
            return self.send(404,{'error':'Not found.'})
        def do_POST(self):
            if not self.authorized():return self.send(403,{'error':'Local session rejected.'})
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send(415,{'error':'JSON required.'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=600000:raise ValueError('Request is too large or empty.')
                body=json.loads(self.rfile.read(length))
                path=urlsplit(self.path).path
                if path=='/api/preview':return self.send(200,preview_input(body,LOCAL_INPUT_BYTES if app.provider=='ollama' else 90000))
                if path=='/api/runs':return self.send(202,{'id':app.start(body)})
                if path=='/api/cancel':
                    if not isinstance(body,dict):raise ValueError('Expected a review identifier.')
                    accepted=app.cancel_active(body.get('id'))
                    return self.send(200,{'message':('Cancellation requested. Local processing will stop when the stream responds.' if app.provider=='ollama' else 'Cancellation requested; in-flight API usage may still be billed.') if accepted else 'No active review remains to stop.'})
                return self.send(404,{'error':'Not found.'})
            except (ValueError,UnicodeDecodeError):
                return self.send(400,{'error':str(__import__('sys').exception())[:250]})
    return Handler

def get_key(no_key=False):
    if no_key:return ''
    existing=os.environ.get('ANTHROPIC_API_KEY','').strip()
    if existing:return existing
    try:
        import tkinter as tk
        from tkinter import simpledialog
        root=tk.Tk();root.withdraw()
        key=simpledialog.askstring('Connect Claude Researcher','Paste your Anthropic API key. It stays in server memory.\nCancel opens the dashboard without connecting.',show='*',parent=root)
        root.destroy();return (key or '').strip()
    except ImportError:
        return getpass.getpass('Anthropic API key (hidden; blank opens offline): ').strip()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--provider',choices=('ollama','anthropic'),default='ollama')
    parser.add_argument('--no-key',action='store_true');parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--auto-port',action='store_true',help='Try nearby loopback ports without stopping another workspace.')
    args=parser.parse_args()
    if not 0<=args.port<=65535:parser.error('Choose a loopback port from 0 to 65535.')
    (ROOT/'runtime').mkdir(exist_ok=True)
    lock_path=ROOT/'runtime/server.lock'
    def reuse_existing():
        for port in dict.fromkeys((args.port,owner_port(lock_path),8767)):
            if port is None:continue
            try:
                with local_open(f'http://127.0.0.1:{port}/api/session',timeout=3) as response:session=json.load(response)
                if session.get('workspace_id')!=WORKSPACE_ID or session.get('provider')!=args.provider:continue
                url=f'http://127.0.0.1:{port}/'
                print('This workspace is already running: '+url)
                if not args.no_browser:webbrowser.open(url)
                return True
            except (OSError,ValueError):pass
        return False
    # Reserve the port before App/Store can mark interrupted runs. A second
    # launcher must never initialize the live database and then fail to bind.
    server=None
    for candidate in range(args.port,min(args.port+(10 if args.auto_port else 1),65536)):
        try:
            server=ThreadingHTTPServer(('127.0.0.1',candidate),BaseHTTPRequestHandler);break
        except OSError:
            if reuse_existing():return 0
    if server is None:
        print('Dashboard port is busy. Keep active reviews running; use --port 8767 for this workspace.');return 1
    lease=WorkspaceLease(lock_path,server.server_port)
    try:lease.__enter__()
    except RuntimeError as exc:
        server.server_close()
        if reuse_existing():return 0
        print(str(exc));return 1
    try:
        app=App(get_key(args.no_key) if args.provider=='anthropic' else '',provider=args.provider)
        app.refresh_connection();server.RequestHandlerClass=handler_for(app)
    except Exception:
        server.server_close();lease.__exit__();raise
    url=f'http://127.0.0.1:{server.server_port}/'
    print('6man research dashboard: '+url)
    print(app.connection_note)
    print('Leave this window open. Press Ctrl+C to stop. Research runs only when you click Start review.')
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        if app.cancel:app.cancel.set()
        server.server_close();lease.__exit__()
    return 0

if __name__=='__main__':raise SystemExit(main())
