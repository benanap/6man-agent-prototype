"""Reproducible fingerprint of executable dashboard source, never private input."""
import hashlib
from pathlib import Path

MODULES=('server.py','researcher.py','local_researcher.py','news_analyst.py','workflow.py',
         'role_catalog.py','review_roles.py','evidence_summary.py','input_preview.py','workspace_lease.py','build_info.py','handoff_checks.py','history_query.py','decision_rules.py')


def build_info(root):
    root=Path(root)
    hashes={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in MODULES if (root/name).is_file()}
    digest=hashlib.sha256('\n'.join(name+':'+value for name,value in hashes.items()).encode()).hexdigest()
    return {'id':digest[:16],'source_sha256':hashes,'meaning':'Backend source fingerprint; not verification of supplied evidence.'}
