import json
import threading
import time
import unittest
from unittest.mock import patch
import sqlite3
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from server import App,Store,handler_for,main,WORKSPACE_ID
import io
from concurrent.futures import ThreadPoolExecutor

class ServerTests(unittest.TestCase):
    def test_restart_preserves_risk_rejection_and_exportable_decision(self):
        import decision_rules as rules
        store=Store(self.database)
        store.create('restart','SYNTHETIC',{},workflow='full_research')
        result={'status':'completed','risk_decision':{'model_proposal':rules.APPROVE,'final':rules.REJECT,'overridden':True,'code_limit':rules.REJECT,'code_reasons':['Data issue']}}
        store.event('restart','stage',{'agent':'risk','status':'completed','result':result})
        store.event('restart','stage',{'agent':'boss','status':'running'})
        recovered=Store(self.database);run=recovered.get('restart')
        self.assertEqual(run['status'],'interrupted')
        self.assertEqual(run['result']['decision']['final_status'],rules.REJECT)
        self.assertFalse(run['result']['briefing_complete'])
        self.assertTrue(all(v is False for v in run['result']['authority'].values()))
        self.assertIn('REJECT',recovered.trade_log())
        self.assertEqual(Store(self.database).get('restart'),run)

    def setUp(self):
        self.temp=TemporaryDirectory();self.database=Path(self.temp.name)/'runs.sqlite3'
    def tearDown(self):self.temp.cleanup()
    def test_no_key_cannot_start_paid_request(self):
        app=App(database=self.database,provider='anthropic')
        with self.assertRaises(ValueError):app.start({'prompt':'review','files':[]})
        self.assertEqual(app.store.recent(),[])
    def test_busy_port_reuses_owned_dashboard_without_opening_database(self):
        session={'workspace_id':WORKSPACE_ID,'provider':'ollama'}
        with patch('server.ROOT',Path(self.temp.name)),patch('sys.argv',['server.py','--no-browser']),\
             patch('server.ThreadingHTTPServer',side_effect=OSError('busy')),\
             patch('server.local_open',side_effect=lambda *args,**kwargs:io.BytesIO(json.dumps(session).encode())),\
             patch('server.App') as app,patch('server.get_key') as key:
            self.assertEqual(main(),0)
        app.assert_not_called();key.assert_not_called()
        self.assertFalse(self.database.exists())
    def test_other_workspace_on_port_never_initializes_our_database(self):
        session={'workspace_id':'another-workspace','provider':'ollama'}
        with patch('server.ROOT',Path(self.temp.name)),patch('sys.argv',['server.py','--no-browser']),\
             patch('server.ThreadingHTTPServer',side_effect=OSError('busy')),\
             patch('server.local_open',side_effect=lambda *args,**kwargs:io.BytesIO(json.dumps(session).encode())),\
             patch('server.App') as app:
            self.assertEqual(main(),1)
        app.assert_not_called()
    def test_worker_start_failure_clears_active_and_records_error(self):
        app=App('dummy',self.database,provider='anthropic')
        with patch('server.threading.Thread.start',side_effect=RuntimeError('thread limit')):
            with self.assertRaises(ValueError):app.start({'prompt':'test','files':[]})
        self.assertIsNone(app.active);self.assertIsNone(app.cancel)
        run=app.store.get(app.store.recent()[0]['id'])
        self.assertEqual(run['status'],'error')
        self.assertIn('No model call',run['result']['reason'])
        self.assertTrue(run['result']['build']['id'])
    def test_unchanged_request_retry_returns_existing_run_without_another_call(self):
        calls=[];ready=threading.Event();release=threading.Event()
        def fake(key,prompt,files,cancel,emit):
            calls.append(1);ready.set();release.wait(2)
            emit('text','Unit-test handoff');return {'status':'completed'}
        body={'prompt':'Review','files':[],'request_id':'a'*32}
        with patch('server.local_status',return_value=(True,'test')):
            app=App(database=self.database,runner=fake);ident=app.start(body);self.assertTrue(ready.wait(1))
        with patch('server.local_status',side_effect=AssertionError('Retry must not contact a model')):
            self.assertEqual(app.start(body),ident)
            with self.assertRaises(ValueError):app.start({**body,'prompt':'Different input'})
            release.set()
            for _ in range(100):
                if app.active is None:break
                time.sleep(.01)
            self.assertEqual(app.start(body),ident)
        self.assertEqual(calls,[1]);self.assertEqual(len(app.store.recent()),1)
    def test_concurrent_matching_request_ids_create_only_one_worker(self):
        release=threading.Event();calls=[]
        def fake(*args):calls.append(1);release.wait(2);return {'status':'completed'}
        body={'prompt':'Review','files':[],'request_id':'b'*32}
        with patch('server.local_status',return_value=(True,'test')):
            app=App(database=self.database,runner=fake)
            with ThreadPoolExecutor(max_workers=2) as pool:
                ids=list(pool.map(app.start,[body,body]))
            release.set()
            for _ in range(100):
                if app.active is None:break
                time.sleep(.01)
        self.assertEqual(ids,['b'*32,'b'*32]);self.assertEqual(calls,[1])
    def test_invalid_request_identifiers_never_start_a_model(self):
        app=App(database=self.database)
        with patch('server.local_status',side_effect=AssertionError('Invalid ID contacted model status')):
            for ident in ('../path','x'*32,12,True):
                with self.assertRaises(ValueError):app.start({'prompt':'Review','files':[],'request_id':ident})
        self.assertEqual(app.store.recent(),[])
    def test_cancel_target_cannot_stop_a_different_active_review(self):
        ready=threading.Event();release=threading.Event()
        def fake(key,prompt,files,cancel,emit):ready.set();release.wait(2);return {'status':'completed'}
        with patch('server.local_status',return_value=(True,'test')):
            app=App(database=self.database,runner=fake);ident=app.start({'prompt':'test','files':[]});ready.wait(1)
            with self.assertRaises(ValueError):app.cancel_active('other-review')
            self.assertFalse(app.cancel.is_set())
            self.assertTrue(app.cancel_active(ident));self.assertTrue(app.cancel.is_set())
            self.assertEqual(app.store.get(ident)['status'],'cancel_requested')
            self.assertTrue(app.cancel_active(ident))
            self.assertEqual(sum(e['type']=='cancel' for e in app.store.get(ident)['events']),1)
            release.set()
            for _ in range(100):
                if app.active is None:break
                time.sleep(.01)
        self.assertEqual(app.store.get(ident)['status'],'cancelled')
    def test_connection_failure_after_accepted_stop_stays_cancelled(self):
        ready=threading.Event()
        def fake(key,prompt,files,cancel,emit):
            ready.set();cancel.wait(2);raise RuntimeError('Synthetic connection closed after stop')
        with patch('server.local_status',return_value=(True,'test')):
            app=App(database=self.database,runner=fake);ident=app.start({'prompt':'test','files':[]});ready.wait(1)
            self.assertTrue(app.cancel_active(ident))
            for _ in range(100):
                if app.active is None:break
                time.sleep(.01)
        self.assertEqual(app.store.get(ident)['status'],'cancelled')
    def test_saved_handoff_and_key_not_persisted(self):
        def fake(key,prompt,files,cancel,emit):
            emit('text','Real transport replaced in this TEST only.');return {'status':'completed','reason':'test'}
        app=App('test-secret-key',self.database,runner=fake,provider='anthropic')
        ident=app.start({'prompt':'review','files':[]})
        for _ in range(100):
            if app.active is None:break
            time.sleep(.01)
        run=app.store.get(ident)
        self.assertEqual(run['status'],'completed');self.assertTrue(run['output'])
        self.assertNotIn(b'test-secret-key',self.database.read_bytes())
    def test_concurrent_runs_are_blocked_and_stop_does_not_restart(self):
        ready=threading.Event()
        def fake(key,prompt,files,cancel,emit):
            ready.set();cancel.wait(2);return {'status':'completed','reason':'test'}
        app=App('dummy',self.database,runner=fake,provider='anthropic');ident=app.start({'prompt':'review','files':[]});ready.wait(1)
        with self.assertRaises(ValueError):app.start({'prompt':'review','files':[]})
        app.cancel.set()
        for _ in range(100):
            if app.active is None:break
            time.sleep(.01)
        self.assertEqual(app.store.get(ident)['status'],'cancelled')
    def test_restart_marks_inflight_run_interrupted(self):
        store=Store(self.database);store.create('a','review',{})
        self.assertEqual(Store(self.database).get('a')['status'],'interrupted')
    def test_six_role_history_output_and_interrupted_statuses(self):
        store=Store(self.database);store.create('six','review',{},workflow='full_research')
        self.assertEqual(list(store.get('six')['stages']),['researcher','news','strategist','coder','risk','boss'])
        store.event('six','stage',{'agent':'researcher','status':'completed'})
        store.event('six','stage_text',{'agent':'researcher','text':'CSV findings'})
        store.event('six','stage',{'agent':'news','status':'running'})
        store.event('six','stage_text',{'agent':'news','text':'Partial news'})
        item=Store(self.database).get('six')
        self.assertEqual(item['status'],'interrupted')
        self.assertEqual(item['stages']['researcher']['status'],'completed')
        self.assertEqual(item['stages']['news']['status'],'interrupted')
        self.assertEqual(item['stages']['boss']['status'],'not_started')
        self.assertIn('CSV findings',item['output']);self.assertIn('Partial news',item['output'])
        self.assertEqual(store.recent()[0]['workflow'],'full_research')
    def test_saved_boss_is_named_and_preserved_on_later_finish(self):
        store=Store(self.database);store.create('six','review',{},workflow='full_research')
        store.event('six','stage_text',{'agent':'boss','text':'Manual research briefing'})
        store.event('six','stage',{'agent':'boss','status':'completed'})
        store.finish('six','completed',{'briefing_complete':True})
        item=store.get('six')
        self.assertIn('## Boss\n\nManual research briefing',item['output'])
        self.assertEqual(item['stages']['boss']['status'],'completed')
        self.assertFalse(item['result']['briefing_complete'])
    def test_metadata_cannot_claim_approval_or_unfinished_briefing(self):
        store=Store(self.database);store.create('a','review',{},workflow='full_research')
        store.event('a','build',{'id':'test-build'})
        store.finish('a','incomplete',{'briefing_complete':True,'authority':{'risk_approval':True,'execution_authorized':True}})
        result=store.get('a')['result']
        self.assertFalse(result['briefing_complete'])
        self.assertTrue(all(value is False for value in result['authority'].values()))
        self.assertEqual(result['build']['id'],'test-build')
    def test_terminal_run_marks_waiting_role_not_started(self):
        for status in ('cancelled','incomplete','error'):
            with self.subTest(status=status):
                store=Store(self.database);store.create(status,'review',{},workflow='researcher_news')
                store.event(status,'stage',{'agent':'researcher','status':'running'})
                store.finish(status,status,{'reason':'test'})
                item=store.get(status)
                self.assertEqual(item['stages']['researcher']['status'],status)
                self.assertEqual(item['stages']['news']['status'],'not_started')
    def test_cancellation_after_researcher_preserves_completed_stage(self):
        store=Store(self.database);store.create('a','review',{},workflow='researcher_news')
        store.event('a','stage_text',{'agent':'researcher','text':'Saved handoff'})
        store.event('a','stage',{'agent':'researcher','status':'completed'})
        store.finish('a','cancelled',{'reason':'test'})
        item=store.get('a')
        self.assertEqual(item['stages']['researcher']['status'],'completed')
        self.assertEqual(item['stages']['news']['status'],'not_started')
        self.assertIn('Saved handoff',item['output'])
    def test_legacy_database_migration_preserves_saved_reviews(self):
        with sqlite3.connect(self.database) as db:
            db.execute('CREATE TABLE runs(id TEXT PRIMARY KEY,created TEXT,status TEXT,prompt TEXT,files TEXT,output TEXT,events TEXT,result TEXT)')
            db.execute('INSERT INTO runs VALUES(?,?,?,?,?,?,?,?)',('legacy','date','completed','original prompt','{}','original output','[]','{}'))
        db.close()
        item=Store(self.database).get('legacy')
        self.assertEqual(item['output'],'original output');self.assertEqual(item['workflow'],'researcher')
        self.assertEqual(item['stages'],{})
    def test_news_failure_keeps_researcher_handoff(self):
        def fake(*args):
            emit=args[4]
            emit('stage',{'agent':'researcher','status':'running'})
            emit('stage_text',{'agent':'researcher','text':'Preserved handoff'})
            emit('stage',{'agent':'researcher','status':'completed'})
            emit('stage',{'agent':'news','status':'running'})
            raise RuntimeError('News test failure')
        with patch('server.local_status',return_value=(True,'test')),patch('server.run_workflow',side_effect=fake):
            app=App(database=self.database)
            ident=app.start({'prompt':'review','files':[],'workflow':'researcher_news'})
            for _ in range(100):
                if app.active is None:break
                time.sleep(.01)
        item=app.store.get(ident)
        self.assertEqual(item['status'],'error');self.assertIn('Preserved handoff',item['output'])
        self.assertEqual(item['stages']['researcher']['status'],'completed')
        self.assertEqual(item['stages']['news']['status'],'error')
    def test_pipeline_does_not_use_paid_provider(self):
        app=App('dummy',self.database,provider='anthropic')
        for mode in ('researcher_news','full_research'):
            with self.assertRaises(ValueError):app.start({'prompt':'review','files':[],'workflow':mode})
    def test_http_blocks_cross_origin_and_wrong_token(self):
        app=App(database=self.database,provider='anthropic');server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+'/api/session') as response:session=json.load(response)
            self.assertFalse(session['connected']);self.assertNotIn('key',session)
            for path in ('/api/runs','/api/preview'):
                for headers in ({'X-Dashboard-Token':'wrong'},{'X-Dashboard-Token':session['token'],'Origin':'https://evil.example'}):
                    req=Request(base+path,data=b'{"prompt":"review","files":[]}',headers={'Content-Type':'application/json',**headers})
                    with self.assertRaises(HTTPError) as got:urlopen(req)
                    self.assertEqual(got.exception.code,403)
                    got.exception.close()
            request=Request(base+'/api/preview',data=b'{"prompt":"","files":[]}',headers={'Content-Type':'application/json','X-Dashboard-Token':session['token']})
            with urlopen(request) as response:
                preview=json.load(response);self.assertFalse(preview['model_called'])
            self.assertEqual(app.store.recent(),[])
            with urlopen(Request(base+'/api/runs',headers={'X-Dashboard-Token':session['token']})) as response:
                self.assertEqual(json.load(response),[])
            with urlopen(base+'/') as response:
                self.assertIn(b'Researcher',response.read())
                self.assertIn("connect-src 'self'",response.headers['Content-Security-Policy'])
        finally:server.shutdown();server.server_close();thread.join()
    def wait_idle(self,app):
        for _ in range(200):
            if app.active is None:return
            time.sleep(.01)
        self.fail('worker did not finish')
    def test_plan_is_saved_bounded_and_bound_to_request_id(self):
        plan={'market':'SPY','entry_rule':'Supplied entry'}
        body={'prompt':'Review','files':[],'workflow':'full_research','plan':plan,'request_id':'c'*32,'cutoff':'2099-01-07T16:00:00-05:00'}
        fake=lambda *args:{'status':'completed','stages':{}}
        with patch('server.local_status',return_value=(True,'test')),patch('server.run_full_workflow',side_effect=fake) as run:
            app=App(database=self.database);ident=app.start(body);self.wait_idle(app)
            self.assertEqual(run.call_args[0][7]['market'],'SPY')
            self.assertEqual(app.start(body),ident)
            with self.assertRaises(ValueError):app.start({**body,'plan':{**plan,'entry_rule':'Changed'}})
            with self.assertRaises(ValueError):app.start({**body,'request_id':None,'plan':{'entry_rule':'x'*500,'exit_rule':'y'*500,'prompt':'z'}})
            with self.assertRaises(ValueError):app.start({**body,'request_id':None,'workflow':'researcher_news'})
            big={key:'x'*500 for key in ('market','timeframe','data_source','setup_name','entry_rule','stop_rule','exit_rule','position_size','fees_slippage','max_loss_per_trade','max_daily_loss','liquidity_assumption')}
            with self.assertRaises(ValueError) as got:app.start({**body,'request_id':None,'prompt':'p'*2500,'plan':big})
            self.assertIn('8 KB',str(got.exception))
        item=app.store.get(ident)
        self.assertEqual(item['plan']['market'],'SPY');self.assertEqual(item['plan']['stop_rule'],'')
        self.assertEqual(item['result']['decision']['final_status'],'INCOMPLETE')
        self.assertEqual(item['result']['decision']['trade_log']['MARKET'],'SPY')
        self.assertTrue(all(value is False for value in item['result']['authority'].values()))
    def test_every_six_role_ending_records_a_decision(self):
        store=Store(self.database)
        for ident,status in (('cancel','cancelled'),('error','error'),('done','completed')):
            store.create(ident,'review',{},workflow='full_research',plan={'market':'SPY'})
            store.finish(ident,status,{})
            decision=store.get(ident)['result']['decision']
            self.assertEqual(decision['final_status'],'INCOMPLETE');self.assertEqual(decision['trade_log']['MARKET'],'SPY')
        store.create('two','review',{},workflow='researcher_news');store.finish('two','completed',{})
        self.assertNotIn('decision',store.get('two')['result'])
    def test_saved_risk_reject_survives_a_failed_boss(self):
        store=Store(self.database);store.create('r','review',{},workflow='full_research')
        decision={'model_proposal':'APPROVE FOR SIMULATION ONLY','code_limit':'REJECT','final':'REJECT','overridden':True,'code_reasons':['x']}
        store.event('r','stage',{'agent':'risk','status':'completed','result':{'status':'completed','risk_decision':decision}})
        store.event('r','stage',{'agent':'boss','status':'running'})
        store.finish('r','error',{'reason':'Boss failed'})
        item=store.get('r')
        self.assertEqual(item['stages']['boss']['status'],'error')
        self.assertEqual(item['result']['decision']['final_status'],'REJECT')
        self.assertEqual(item['result']['decision']['trade_log']['RISK DECISION'],'REJECT')
    def test_database_without_plan_column_migrates_and_old_results_have_no_decision(self):
        with sqlite3.connect(self.database) as db:
            db.execute('CREATE TABLE runs(id TEXT PRIMARY KEY,created TEXT,status TEXT,prompt TEXT,files TEXT,output TEXT,events TEXT,result TEXT,stages TEXT NOT NULL DEFAULT \'{}\',news TEXT NOT NULL DEFAULT \'[]\',cutoff TEXT NOT NULL DEFAULT \'\',workflow TEXT NOT NULL DEFAULT \'researcher\')')
            db.execute('INSERT INTO runs(id,created,status,prompt,files,output,events,result,workflow) VALUES(?,?,?,?,?,?,?,?,?)',('old','date','completed','six role','{}','briefing','[]','{"briefing_complete":true}','full_research'))
        db.close()
        store=Store(self.database);item=store.get('old')
        self.assertEqual(item['output'],'briefing');self.assertEqual(item['plan']['market'],'')
        self.assertNotIn('decision',item['result'])
        self.assertEqual(store.trade_log(),store.trade_log().splitlines()[0]+'\r\n')
    def test_trade_log_export_is_authorized_csv(self):
        app=App(database=self.database,provider='anthropic')
        app.store.create('t1','first review',{},workflow='full_research',plan={'market':'SPY'});app.store.finish('t1','completed',{})
        app.store.create('t2','second review',{},workflow='full_research',plan={'market':'=cmd'});app.store.finish('t2','cancelled',{})
        server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+'/api/session') as response:token=json.load(response)['token']
            with self.assertRaises(HTTPError) as got:urlopen(Request(base+'/api/trade-log',headers={'X-Dashboard-Token':'wrong'}))
            self.assertEqual(got.exception.code,403);got.exception.close()
            with urlopen(Request(base+'/api/trade-log',headers={'X-Dashboard-Token':token})) as response:
                self.assertTrue(response.headers['Content-Type'].startswith('text/csv'))
                text=response.read().decode()
            self.assertTrue(text.startswith('DATE AND TIME,MARKET,'));self.assertEqual(len(text.strip().splitlines()),3)
            self.assertIn("'=cmd",text)
            with urlopen(Request(base+'/api/trade-log?status=cancelled',headers={'X-Dashboard-Token':token})) as response:
                self.assertEqual(len(response.read().decode().strip().splitlines()),2)
        finally:server.shutdown();server.server_close();thread.join()


if __name__=='__main__':unittest.main()
