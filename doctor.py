"""Read-only local readiness checks. Never starts a review or model generation."""
import argparse
import json
import sys
from pathlib import Path

from build_info import build_info
from local_researcher import LOCAL_MODEL,local_open,local_status
from workspace_lease import owner_port,workspace_id

ROOT=Path(__file__).resolve().parent


def read_session(port):
    if type(port) is not int or not 1<=port<=65535:return None
    try:
        with local_open(f'http://127.0.0.1:{port}/api/session',timeout=8) as response:
            raw=response.read(65537)
        if len(raw)>65536:return None
        value=json.loads(raw)
        return value if isinstance(value,dict) else None
    except (OSError,ValueError):return None


def diagnose(root=ROOT,*,network=True,status_probe=local_status,session_probe=read_session,python_version=None):
    root=Path(root);version=tuple(python_version or sys.version_info[:3]);build=build_info(root)
    report={'kind':'6man read-only local readiness; no review or model generation',
            'backend_build_id':build['id'],
            'python':{'version':'.'.join(map(str,version)),'supported':version>=(3,11)},
            'history_present':(root/'runtime/runs.sqlite3').is_file(),
            'local_model':{'model':LOCAL_MODEL,'checked':False,'ready':None},
            'dashboard':{'checked':False,'running':False,'backend_matches':None,'review_active':None},
            'actions':[],'ready':None}
    if not report['python']['supported']:report['actions'].append('Use Python 3.11 or newer.')
    if not network:return report
    ready,note=status_probe();report['local_model'].update(checked=True,ready=ready,note=note)
    if not ready:report['actions'].append(note)
    port=owner_port(root/'runtime/server.lock');session=session_probe(port) if port is not None else None
    dashboard=report['dashboard'];dashboard['checked']=True
    if not session or session.get('workspace_id')!=workspace_id(root):
        report['actions'].append('Start this folder with Start 6man.bat. No owned dashboard was found.')
    else:
        dashboard.update(running=True,url=f'http://127.0.0.1:{port}/',
                         backend_matches=session.get('build_id')==build['id'],
                         review_active=bool(session.get('active')),
                         local_provider=session.get('provider')=='ollama' and session.get('model')==LOCAL_MODEL,
                         connection_ready=session.get('connected') is True,
                         six_role_route_available='full_research' in session.get('workflows',[]))
        if not dashboard['local_provider']:report['actions'].append('Use this folder\'s local Ollama launcher.')
        elif not dashboard['connection_ready']:report['actions'].append('Use Check local connection in the dashboard after Ollama is ready.')
        if not dashboard['backend_matches'] or not dashboard['six_role_route_available']:
            report['actions'].append('Finish or cancel any active review, then restart this folder\'s server to load the current source.')
    report['ready']=bool(report['python']['supported'] and ready and dashboard['running'] and dashboard['backend_matches'] and dashboard.get('local_provider') and dashboard.get('connection_ready') and dashboard.get('six_role_route_available'))
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json',action='store_true',help='Print metadata only; no tokens, prompts or file contents.')
    parser.add_argument('--no-network',action='store_true',help='Inspect source/Python/history presence without any local HTTP checks.')
    args=parser.parse_args();report=diagnose(network=not args.no_network)
    if args.json:print(json.dumps(report,indent=2))
    else:
        print('6man local readiness - read only')
        print('Python: '+report['python']['version']+(' - supported' if report['python']['supported'] else ' - update required'))
        print('Backend source: '+report['backend_build_id'])
        if args.no_network:print('Local connections: not checked (--no-network).')
        else:
            print('Local qwen3:8b: '+('ready' if report['local_model']['ready'] else 'unavailable'))
            dashboard=report['dashboard'];print('Dashboard: '+(dashboard.get('url','') if dashboard['running'] else 'not found for this folder'))
            if dashboard['running']:
                print('Running backend: '+('matches source' if dashboard['backend_matches'] else 'restart needed'))
                print('Review: '+('active; left running' if dashboard['review_active'] else 'idle'))
        print('Saved history: '+('present; contents not read' if report['history_present'] else 'not created yet'))
        for action in report['actions']:print('Next step: '+action)
        print('No review, model generation, install, restart or approval change was performed.')
    return 0 if args.no_network or report['ready'] else 2


if __name__=='__main__':raise SystemExit(main())
