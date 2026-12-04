"""Process-lifetime workspace lock. Starting a second server must not alter history."""
import hashlib
import json
import os
from pathlib import Path


def workspace_id(path):
    return hashlib.sha256(str(Path(path).resolve()).casefold().encode()).hexdigest()[:16]


class WorkspaceLease:
    def __init__(self,path,port):self.path=Path(path);self.port=port;self.file=None
    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        handle=self.path.open('a+b')
        try:
            handle.seek(0,2)
            if handle.tell()==0:handle.write(b' ');handle.flush()
            handle.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            handle.close();raise RuntimeError('This workspace already has a running dashboard. Open its existing local address.') from None
        handle.seek(1);handle.truncate()
        handle.write(json.dumps({'pid':os.getpid(),'port':self.port}).encode());handle.flush()
        self.file=handle
        return self
    def __exit__(self,*args):
        if self.file:
            self.file.close();self.file=None


def owner_port(path):
    try:
        with Path(path).open('rb') as file:
            file.seek(1);value=json.load(file)
        port=value.get('port')
        return port if type(port) is int and 1<=port<=65535 else None
    except (OSError,ValueError,TypeError,AttributeError):return None
