import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from server import App,Store,handler_for

class ServerTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.database=Path(self.temp.name)/'runs.sqlite3'
    def tearDown(self):self.temp.cleanup()
    def test_no_key_cannot_start_paid_request(self):
        app=App(database=self.database)
        with self.assertRaises(ValueError):app.start({'prompt':'review','files':[]})
        self.assertEqual(app.store.recent(),[])
    def test_saved_handoff_and_key_not_persisted(self):
        def fake(key,prompt,files,cancel,emit):
            emit('text','Real transport replaced in this TEST only.');return {'status':'completed','reason':'test'}
        app=App('test-secret-key',self.database,runner=fake)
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
        app=App('dummy',self.database,runner=fake);ident=app.start({'prompt':'review','files':[]});ready.wait(1)
        with self.assertRaises(ValueError):app.start({'prompt':'review','files':[]})
        app.cancel.set()
        for _ in range(100):
            if app.active is None:break
            time.sleep(.01)
        self.assertEqual(app.store.get(ident)['status'],'cancelled')
    def test_restart_marks_inflight_run_interrupted(self):
        store=Store(self.database);store.create('a','review',{})
        self.assertEqual(Store(self.database).get('a')['status'],'interrupted')
    def test_http_blocks_cross_origin_and_wrong_token(self):
        app=App(database=self.database);server=ThreadingHTTPServer(('127.0.0.1',0),handler_for(app))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+'/api/session') as response:session=json.load(response)
            self.assertFalse(session['connected']);self.assertNotIn('key',session)
            for headers in ({'X-Dashboard-Token':'wrong'},{'X-Dashboard-Token':session['token'],'Origin':'https://evil.example'}):
                req=Request(base+'/api/runs',data=b'{"prompt":"review","files":[]}',headers={'Content-Type':'application/json',**headers})
                with self.assertRaises(HTTPError) as got:urlopen(req)
                self.assertEqual(got.exception.code,403)
                got.exception.close()
            with urlopen(Request(base+'/api/runs',headers={'X-Dashboard-Token':session['token']})) as response:
                self.assertEqual(json.load(response),[])
            with urlopen(base+'/') as response:
                self.assertIn(b'Researcher',response.read())
                self.assertIn("connect-src 'self'",response.headers['Content-Security-Policy'])
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
