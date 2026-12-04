import json
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from build_info import build_info
from doctor import diagnose,read_session
from workspace_lease import workspace_id


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);(self.root/'runtime').mkdir()
        (self.root/'server.py').write_text('synthetic source')
        (self.root/'runtime/server.lock').write_bytes(b' '+json.dumps({'pid':123,'port':19001}).encode())
        self.session={'workspace_id':workspace_id(self.root),'provider':'ollama','model':'qwen3:8b',
                      'build_id':build_info(self.root)['id'],'active':None,'connected':True,'workflows':['full_research'],
                      'token':'PRIVATE_TOKEN','prompt':'PRIVATE_PROMPT'}
    def report(self,**kwargs):
        return diagnose(self.root,status_probe=lambda:(True,'Local model ready.'),session_probe=lambda port:self.session,**kwargs)
    def test_ready_report_omits_tokens_prompts_and_never_changes_files(self):
        (self.root/'runtime/runs.sqlite3').write_bytes(b'PRIVATE_DATABASE_BODY')
        before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result=self.report();serialized=json.dumps(result)
        self.assertTrue(result['ready']);self.assertTrue(result['history_present'])
        for private in ('PRIVATE_TOKEN','PRIVATE_PROMPT','PRIVATE_DATABASE_BODY'):self.assertNotIn(private,serialized)
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
    def test_stale_backend_active_review_is_reported_without_stopping_it(self):
        self.session.update(build_id='older-build',active='PRIVATE_REVIEW_ID')
        result=self.report();self.assertFalse(result['ready']);self.assertTrue(result['dashboard']['review_active'])
        self.assertTrue(any('Finish or cancel' in action for action in result['actions']))
        self.assertNotIn('PRIVATE_REVIEW_ID',json.dumps(result));self.assertEqual(self.session['active'],'PRIVATE_REVIEW_ID')
    def test_offline_mode_does_not_probe_any_endpoint(self):
        def forbidden(*args):raise AssertionError('No network checks allowed')
        result=diagnose(self.root,network=False,status_probe=forbidden,session_probe=forbidden)
        self.assertIsNone(result['ready']);self.assertFalse(result['local_model']['checked']);self.assertFalse(result['dashboard']['checked'])
    def test_wrong_workspace_and_paid_provider_do_not_pass_readiness(self):
        self.session['workspace_id']='another-folder'
        result=self.report();self.assertFalse(result['ready']);self.assertFalse(result['dashboard']['running'])
        self.session['workspace_id']=workspace_id(self.root);self.session['provider']='anthropic'
        self.assertFalse(self.report()['ready'])
    def test_old_python_is_not_ready(self):
        result=self.report(python_version=(3,10,9));self.assertFalse(result['ready']);self.assertFalse(result['python']['supported'])
    def test_unavailable_dashboard_connection_does_not_pass_readiness(self):
        self.session['connected']=False
        self.assertFalse(self.report()['ready'])
    def test_session_probe_is_bounded_and_uses_valid_loopback_ports_only(self):
        with patch('doctor.local_open') as opened:
            for port in (None,True,0,65536,'https://outside.invalid'):
                self.assertIsNone(read_session(port))
            opened.assert_not_called()
        for raw in (b'[]',b'invalid JSON',b' '*65537):
            with patch('doctor.local_open',return_value=io.BytesIO(raw)):
                self.assertIsNone(read_session(19001))
        with patch('doctor.local_open',return_value=io.BytesIO(b'{"active": null}')) as opened:
            self.assertEqual(read_session(19001),{'active':None})
            opened.assert_called_once_with('http://127.0.0.1:19001/api/session',timeout=8)


if __name__=='__main__':unittest.main()
