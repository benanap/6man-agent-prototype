import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless(os.name=='nt','Windows batch entry points')
class LauncherTests(unittest.TestCase):
    def test_launchers_use_working_python_even_when_py_launcher_is_broken(self):
        with tempfile.TemporaryDirectory(prefix='6man launcher ') as temp:
            folder=Path(temp)
            (folder/'server.py').write_text("import json,sys\nfrom pathlib import Path\nPath(__file__).with_name('args.json').write_text(json.dumps(sys.argv[1:]))\n",encoding='utf-8')
            (folder/'py.cmd').write_text('@exit /b 99\n',encoding='ascii')
            env={**os.environ,'PATH':str(Path(sys.executable).parent)+os.pathsep+os.environ.get('PATH','')}
            for name in ('Start 6man.bat','Start Local Researcher.bat','Start Researcher Dashboard.bat'):
                with self.subTest(launcher=name):
                    launcher=folder/name;launcher.write_bytes((ROOT/name).read_bytes())
                    args=folder/'args.json';args.unlink(missing_ok=True)
                    result=subprocess.run([os.environ.get('COMSPEC','cmd.exe'),'/d','/c',str(launcher)],
                                          cwd=folder,env=env,input='\n',capture_output=True,text=True,timeout=15,
                                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                    self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                    self.assertTrue(args.is_file(),result.stdout+result.stderr)
                    self.assertEqual(json.loads(args.read_text()),['--provider','ollama','--auto-port'])


if __name__=='__main__':unittest.main()
