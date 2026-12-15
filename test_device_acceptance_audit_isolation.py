import pathlib
import tempfile
import unittest
from unittest.mock import patch

from scripts import device_acceptance as acceptance


class AcceptanceAuditIsolationTests(unittest.TestCase):
    def test_runner_redirects_audit_before_discovery(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.object(acceptance, "RUNTIME_ROOT", pathlib.Path(root)), \
                 patch.object(acceptance.subprocess, "run") as run:
                run.return_value.returncode = 0
                run.return_value.stderr = "OK"
                self.assertFalse(acceptance.run_tests())
                argv = run.call_args.args[0]
                self.assertIn("action_audit._DEFAULT_PATH = sys.argv[1]", argv[2])
                self.assertNotEqual(pathlib.Path(argv[3]).parent, pathlib.Path(root))
                self.assertFalse(pathlib.Path(argv[3]).parent.exists())

    def test_changed_journal_fails_acceptance(self):
        with tempfile.TemporaryDirectory() as root:
            directory = pathlib.Path(root) / "audit"
            directory.mkdir()
            journal = directory / "actions.jsonl"
            journal.write_bytes(b"before")
            def mutate(*args, **kwargs):
                journal.write_bytes(b"after")
                return acceptance.subprocess.CompletedProcess(args, 0, "", "OK")
            with patch.object(acceptance, "RUNTIME_ROOT", pathlib.Path(root)), \
                 patch.object(acceptance.subprocess, "run", side_effect=mutate):
                self.assertTrue(acceptance.run_tests())
