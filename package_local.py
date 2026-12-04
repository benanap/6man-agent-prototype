"""Build the dashboard distribution without private runtime or simulator material."""
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from build_info import build_info

ROOT=Path(__file__).resolve().parent
ROOT_FILES={'.gitignore','AGENTS.md','PROJECT_STATUS.md','README.md','LOCAL_SETUP.md','VERIFICATION.txt',
            'DEVELOPMENT.md','LOCAL_TWO_ROLE_LIVE_TEST.json','RELIABILITY_LIVE_TEST.json','VERIFICATION_SUMMARY.json','FAULT_ISOLATION_SUMMARY.json','two-role-live-preview.png','six-role-preview.png'}
DIRECTORIES={'web':{'.html','.js','.css'},'tests':{'.py','.cjs'},'sample_inputs':{'.csv'}}
FORBIDDEN={'runtime','reference','sources','.git','.codex','.agents','__pycache__'}


def package_project(root,target):
    root=Path(root).resolve();target=Path(target)
    candidates=[p for p in root.iterdir() if p.is_file() and (p.name in ROOT_FILES or p.suffix in ('.py','.bat'))]
    for folder,suffixes in DIRECTORIES.items():
        candidates.extend(p for p in (root/folder).rglob('*') if p.is_file() and p.suffix in suffixes)
    files=[]
    for path in sorted(set(candidates)):
        relative=path.relative_to(root)
        if any(part in FORBIDDEN for part in relative.parts):continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):raise ValueError('External or linked file refused: '+str(relative))
        files.append(path)
    verification_path=root/'VERIFICATION_SUMMARY.json'
    try:verification=json.loads(verification_path.read_text(encoding='utf-8')) if verification_path.is_file() else {}
    except ValueError:verification={}
    current_build=build_info(root)
    live_current=verification.get('all_scenarios_passed') is True and verification.get('build',{}).get('id')==current_build['id']
    fault_path=root/'FAULT_ISOLATION_SUMMARY.json'
    try:faults=json.loads(fault_path.read_text(encoding='utf-8')) if fault_path.is_file() else {}
    except ValueError:faults={}
    faults_current=faults.get('all_cases_passed') is True and faults.get('build',{}).get('id')==current_build['id']
    manifest={'built_at':datetime.now(timezone.utc).isoformat(),'kind':'6man local dashboard source distribution',
              'backend_build_id':current_build['id'],'live_checks_match_backend':live_current,
              'hybrid_fault_checks_match_backend':faults_current,
              'private_runtime_included':False,'simulator_or_approval_files_included':False,
              'files':{p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in files}}
    with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED) as archive:
        for path in files:archive.write(path,path.relative_to(root).as_posix())
        archive.writestr('release-manifest.json',json.dumps(manifest,indent=2))
    with zipfile.ZipFile(target) as archive:
        if archive.testzip() is not None:raise RuntimeError('ZIP integrity check failed')
        if any(set(Path(name).parts)&FORBIDDEN for name in archive.namelist()):raise RuntimeError('Excluded directory found in ZIP')
        for name,digest in manifest['files'].items():
            if hashlib.sha256(archive.read(name)).hexdigest()!=digest:raise RuntimeError('Packaged content hash mismatch')
    return manifest


if __name__=='__main__':
    target=ROOT/'6man-local.zip';manifest=package_project(ROOT,target)
    print(json.dumps({'archive':str(target),'source_files':len(manifest['files']),'bytes':target.stat().st_size,
                      'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'private_runtime_included':False,
                      'backend_build_id':manifest['backend_build_id'],
                      'live_checks_match_backend':manifest['live_checks_match_backend'],
                      'hybrid_fault_checks_match_backend':manifest['hybrid_fault_checks_match_backend']}))
