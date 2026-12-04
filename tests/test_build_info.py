import tempfile
import unittest
from pathlib import Path
from build_info import build_info


class BuildInfoTests(unittest.TestCase):
    def test_source_changes_change_build_but_private_files_are_never_read(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'runtime').mkdir();(root/'runtime/private.txt').write_text('private')
            (root/'server.py').write_text('first')
            first=build_info(root);same=build_info(root)
            self.assertEqual(first,same)
            self.assertEqual(set(first['source_sha256']),{'server.py'})
            (root/'runtime/private.txt').write_text('changed private')
            self.assertEqual(first,build_info(root))
            (root/'server.py').write_text('second')
            self.assertNotEqual(first['id'],build_info(root)['id'])


if __name__=='__main__':unittest.main()
