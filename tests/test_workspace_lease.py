import tempfile
import unittest
from pathlib import Path
from workspace_lease import WorkspaceLease,owner_port,workspace_id


class WorkspaceLeaseTests(unittest.TestCase):
    def test_duplicate_process_cannot_rewrite_owner_and_release_allows_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'server.lock'
            with WorkspaceLease(path,8767):
                self.assertEqual(owner_port(path),8767)
                with self.assertRaises(RuntimeError):
                    with WorkspaceLease(path,9999):pass
                self.assertEqual(owner_port(path),8767)
            with WorkspaceLease(path,8768):self.assertEqual(owner_port(path),8768)
    def test_owner_metadata_is_not_a_network_address(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'server.lock'
            for value in (' {"port":"https://outside.example"}',' {"port":-1}',' broken'):
                path.write_text(value)
                self.assertIsNone(owner_port(path))
    def test_workspace_identity_is_stable(self):
        self.assertEqual(workspace_id(Path.cwd()),workspace_id(Path.cwd()/'.'))


if __name__=='__main__':unittest.main()
