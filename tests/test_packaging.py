import tempfile
import unittest
import zipfile
from pathlib import Path
from package_local import package_project


class PackagingTests(unittest.TestCase):
    def test_distribution_excludes_private_runtime_and_simulator_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for folder in ('runtime','reference','sources','web','tests','sample_inputs'):(root/folder).mkdir()
            (root/'server.py').write_text('source')
            (root/'runtime/private.py').write_text('private prompt')
            (root/'reference/approval.txt').write_text('approval must not change')
            (root/'sources/synced.py').write_text('synced input')
            (root/'web/app.js').write_text('public JS')
            (root/'tests/test_inputs.cjs').write_text('test')
            (root/'.env').write_text('secret')
            target=root/'release.zip';manifest=package_project(root,target)
            with zipfile.ZipFile(target) as archive:
                self.assertEqual(set(archive.namelist()),{'server.py','web/app.js','tests/test_inputs.cjs','release-manifest.json'})
            self.assertFalse(manifest['private_runtime_included'])
            self.assertFalse(manifest['live_checks_match_backend'])
            self.assertEqual((root/'reference/approval.txt').read_text(),'approval must not change')


if __name__=='__main__':unittest.main()
