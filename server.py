"""Loopback-only dashboard; API key lives in server memory, never in browser/storage."""
import argparse
import getpass
import json
import os
import secrets
import sqlite3
import threading
import time
import uuid
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from researcher import MODEL, MAX_CALLS, MAX_OUTPUT_TOKENS, Cancelled, research, validate_input

ROOT=Path(__file__).resolve().parent

def now():return datetime.now(timezone.utc).isoformat()

class Store:
    def __init__(self,path):
        self.path=str(path)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, created TEXT, status TEXT, prompt TEXT, files TEXT, output TEXT, events TEXT, result TEXT)')
            db.execute("UPDATE runs SET status='interrupted' WHERE status IN ('running','cancel_requested')")
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15)
        try:
            with db:yield db
        finally:db.close()
    def create(self,ident,prompt,files):
        with self.connect() as db:
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',(ident,now(),'running',prompt,json.dumps(files),'','[]','{}'))
    def get(self,ident):
        with self.connect() as db:
            row=db.execute('SELECT * FROM runs WHERE id=?',(ident,)).fetchone()
        if not row:return None
        return dict(zip(('id','created','status','prompt','files','output','events','result'),(row[0],row[1],row[2],row[3],json.loads(row[4]),row[5],json.loads(row[6]),json.loads(row[7]))))
    def event(self,ident,kind,value):
        with self.connect() as db:
            output,events=db.execute('SELECT output,events FROM runs WHERE id=?',(ident,)).fetchone()
            entries=json.loads(events)
            if kind=='text':output+=value
            else:entries.append({'time':now(),'type':kind,'value':value})
            db.execute('UPDATE runs SET output=?,events=? WHERE id=?',(output,json.dumps(entries),ident))
    def finish(self,ident,status,result):
        with self.connect() as db:
            db.execute('UPDATE runs SET status=?,result=? WHERE id=?',(status,json.dumps(result),ident))
    def recent(self):
        with self.connect() as db:
            rows=db.execute('SELECT id,created,status,substr(prompt,1,90) FROM runs ORDER BY created DESC LIMIT 20').fetchall()
        return [dict(zip(('id','created','status','prompt'),r)) for r in rows]

class App:
    def __init__(self,key='',database=None,runner=research):
        self.key=key;self.store=Store(database or ROOT/'runtime/runs.sqlite3')
        self.token=secrets.token_urlsafe(32);self.lock=threading.Lock();self.active=None;self.cancel=None;self.runner=runner
    def start(self,body):
        prompt,files=validate_input(body)
        if not self.key:raise ValueError('No API key connected. Close this window and reopen Start Researcher Dashboard.bat to enter your Anthropic key.')
        with self.lock:
            if self.active:raise ValueError('One Researcher run is already active.')
            ident=uuid.uuid4().hex;cancel=threading.Event()
            self.store.create(ident,prompt,files)
            self.active=ident;self.cancel=cancel
        def work():
            try:
                result=self.runner(self.key,prompt,files,cancel,lambda k,v:self.store.event(ident,k,v))
                if cancel.is_set():result={'status':'cancelled','reason':'Cancelled; partial output is not a completed handoff.'}
                self.store.finish(ident,result['status'],result)
            except Cancelled:
                self.store.finish(ident,'cancelled',{'reason':'Cancelled. In-flight API usage may still be billed.'})
            except Exception as exc:
                # API/connection errors are sanitized in researcher.py; never log request headers or keys.
                message=str(exc) if isinstance(exc,RuntimeError) else 'Researcher failed. No handoff or approval was completed.'
                if self.key:message=message.replace(self.key,'[redacted]')
                self.store.finish(ident,'error',{'reason':message})
            finally:
                with self.lock:self.active=None;self.cancel=None
        threading.Thread(target=work,daemon=True).start()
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
            assets={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
            if path in assets:
                name,kind=assets[path];return self.send(200,(ROOT/'web'/name).read_bytes(),kind)
            if path=='/api/session':
                if self.headers.get('Sec-Fetch-Site')=='cross-site':return self.send(403,{'error':'Local access only.'})
                return self.send(200,{'token':app.token,'connected':bool(app.key),'model':MODEL,'active':app.active,'max_calls':MAX_CALLS,'max_output_tokens':MAX_OUTPUT_TOKENS})
            if not self.authorized():return self.send(403,{'error':'Refresh the dashboard to restore the local session.'})
            if path=='/api/runs':return self.send(200,app.store.recent())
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
                if path=='/api/runs':return self.send(202,{'id':app.start(body)})
                if path=='/api/cancel':
                    with app.lock:
                        if app.cancel:app.cancel.set()
                    return self.send(200,{'message':'Cancellation requested; in-flight API usage may still be billed.'})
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
    parser.add_argument('--no-key',action='store_true');parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args();(ROOT/'runtime').mkdir(exist_ok=True)
    app=App(get_key(args.no_key))
    try:server=ThreadingHTTPServer(('127.0.0.1',args.port),handler_for(app))
    except OSError:print('Dashboard port is busy. Close its previous server window or use --port 8767.');return 1
    url=f'http://127.0.0.1:{server.server_port}/'
    print('Researcher dashboard: '+url)
    print('API key loaded.' if app.key else 'No API key loaded. Explore the interface; real runs remain disabled.')
    print('Leave this window open. Press Ctrl+C to stop. API calls occur only when you click Run Researcher.')
    if not args.no_browser:webbrowser.open(url)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:
        if app.cancel:app.cancel.set()
        server.server_close()
    return 0

if __name__=='__main__':raise SystemExit(main())
