import json
import os
import tempfile
import unittest
from unittest import mock

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None

from memory.encrypted_backup import (
    EncryptedBackupError,
    create_encrypted_backup,
    decrypt_backup_to_directory,
)


@unittest.skipIf(AESGCM is None, "cryptography optional dependency not installed")
class EncryptedBackupStagingRaceTests(unittest.TestCase):
    def test_directory_created_after_precheck_is_not_deleted(self):
        with tempfile.TemporaryDirectory(prefix="brain_staging_race_") as root:
            memory = os.path.join(root, "memory.json")
            tasks = os.path.join(root, "tasks.json")
            bundle = os.path.join(root, "backup.pabenc")
            staging = os.path.join(root, "staging")
            with open(memory, "w", encoding="utf-8") as handle:
                json.dump({"version": 2, "entries": []}, handle)
            with open(tasks, "w", encoding="utf-8") as handle:
                json.dump({"schema_version": 1, "tasks": []}, handle)
            create_encrypted_backup(memory, tasks, bundle, "correct horse battery staple")

            real_mkdir = os.mkdir

            def simulate_competing_creator(path, mode=0o777, *args, **kwargs):
                if os.fspath(path) == staging:
                    real_mkdir(path, mode, *args, **kwargs)
                    with open(os.path.join(path, "owned-by-other-process"), "w", encoding="utf-8") as handle:
                        handle.write("preserve")
                    raise FileExistsError("simulated destination race")
                return real_mkdir(path, mode, *args, **kwargs)

            with mock.patch("memory.encrypted_backup.os.mkdir", side_effect=simulate_competing_creator):
                with self.assertRaisesRegex(EncryptedBackupError, "BACKUP_STAGING_WRITE_FAILED"):
                    decrypt_backup_to_directory(
                        bundle, staging, "correct horse battery staple"
                    )

            marker = os.path.join(staging, "owned-by-other-process")
            self.assertTrue(os.path.isfile(marker))
            with open(marker, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "preserve")


if __name__ == "__main__":
    unittest.main(verbosity=2)
