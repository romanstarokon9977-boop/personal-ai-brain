import json
import os
import tempfile
import unittest
from unittest import mock

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None

from memory.encrypted_backup import create_encrypted_backup
import memory.transactional_restore as restore


@unittest.skipIf(AESGCM is None, "cryptography optional dependency not installed")
class TransactionalRestoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="brain_restore_transaction_")
        self.root = self.temp.name
        self.memory = os.path.join(self.root, "memory.json")
        self.tasks = os.path.join(self.root, "tasks.json")
        self.modules = os.path.join(self.root, "module_state.json")
        self.bundle = os.path.join(self.root, "backup.pabenc")
        self.transactions = os.path.join(self.root, "private", "transactions")
        self.passphrase = "correct horse battery staple"
        self.before = {
            self.memory: json.dumps({"version": 2, "entries": [{"id": "old"}]}).encode(),
            self.tasks: json.dumps({"schema_version": 1, "tasks": []}).encode(),
            self.modules: json.dumps({
                "version": 1, "updated_at": "2026-11-28T00:00:00Z", "disabled": ["old_module"]
            }).encode(),
        }
        for path, raw in self.before.items():
            with open(path, "wb") as handle:
                handle.write(raw)
        create_encrypted_backup(
            self.memory, self.tasks, self.bundle, self.passphrase, self.modules
        )

    def tearDown(self):
        self.temp.cleanup()

    def _write_live_changes(self):
        changed = {
            self.memory: json.dumps({"version": 2, "entries": [{"id": "new"}]}).encode(),
            self.tasks: json.dumps({"schema_version": 1, "tasks": [{"id": "new-task"}]}).encode(),
            self.modules: json.dumps({
                "version": 1, "updated_at": "2026-11-28T01:00:00Z", "disabled": []
            }).encode(),
        }
        for path, raw in changed.items():
            with open(path, "wb") as handle:
                handle.write(raw)
        return changed

    def _restore(self):
        return restore.restore_encrypted_backup_transactionally(
            self.bundle,
            self.passphrase,
            self.memory,
            self.tasks,
            self.modules,
            confirmed=True,
            transaction_root=self.transactions,
        )

    def test_requires_explicit_confirmation(self):
        changed = self._write_live_changes()
        with self.assertRaisesRegex(restore.TransactionalRestoreError, "RESTORE_CONFIRMATION_REQUIRED"):
            restore.restore_encrypted_backup_transactionally(
                self.bundle, self.passphrase, self.memory, self.tasks, self.modules,
                confirmed=False, transaction_root=self.transactions,
            )
        for path, raw in changed.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)

    def test_restores_all_included_stores(self):
        self._write_live_changes()
        result = self._restore()
        self.assertTrue(result["ok"])
        self.assertEqual(set(result["restored_files"]), {"memory.json", "tasks.json", "module_state.json"})
        for path, raw in self.before.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)
        self.assertTrue(os.path.isdir(self.transactions))
        self.assertEqual(os.listdir(self.transactions), [])

    def test_failure_after_first_replace_rolls_back_every_store(self):
        changed = self._write_live_changes()
        original = restore._replace_stage
        calls = {"count": 0}

        def fail_second(stage_path, target_path):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("simulated second target failure")
            return original(stage_path, target_path)

        with mock.patch.object(restore, "_replace_stage", side_effect=fail_second):
            with self.assertRaisesRegex(restore.TransactionalRestoreError, "RESTORE_FAILED_ROLLED_BACK"):
                self._restore()
        for path, raw in changed.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)
        self.assertTrue(os.path.isdir(self.transactions))
        self.assertEqual(os.listdir(self.transactions), [])

    def test_startup_recovery_rolls_back_interrupted_restore(self):
        changed = self._write_live_changes()
        original = restore._write_journal

        def simulate_process_crash(transaction_dir, journal):
            if journal.get("status") == "APPLYING":
                raise SystemExit("simulated process termination")
            return original(transaction_dir, journal)

        with mock.patch.object(restore, "_write_journal", side_effect=simulate_process_crash):
            with self.assertRaises(SystemExit):
                self._restore()

        result = restore.recover_interrupted_restore_transactions(
            self.memory, self.tasks, self.modules, transaction_root=self.transactions
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["recovered"], 1)
        for path, raw in changed.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)
        self.assertTrue(os.path.isdir(self.transactions))
        self.assertEqual(os.listdir(self.transactions), [])

    def test_recovery_fails_closed_on_external_target_change(self):
        self._write_live_changes()
        original = restore._write_journal

        def simulate_process_crash(transaction_dir, journal):
            if journal.get("status") == "APPLYING":
                raise SystemExit("simulated process termination")
            return original(transaction_dir, journal)

        with mock.patch.object(restore, "_write_journal", side_effect=simulate_process_crash):
            with self.assertRaises(SystemExit):
                self._restore()

        unexpected = b'{"unexpected":"external change"}'
        with open(self.memory, "wb") as handle:
            handle.write(unexpected)
        result = restore.recover_interrupted_restore_transactions(
            self.memory, self.tasks, self.modules, transaction_root=self.transactions
        )
        self.assertFalse(result["ok"])
        with open(self.memory, "rb") as handle:
            self.assertEqual(handle.read(), unexpected)
        self.assertTrue(os.path.isdir(self.transactions))

    def test_shared_storage_path_detection(self):
        self.assertTrue(
            restore.is_shared_android_storage_path(
                "/storage/emulated/0/Documents/AI_Brain/brain_memory.json"
            )
        )
        self.assertFalse(
            restore.is_shared_android_storage_path(
                "/data/data/com.termux/files/home/brain_memory.json"
            )
        )

    def test_shared_storage_restore_requires_second_confirmation(self):
        changed = self._write_live_changes()
        with mock.patch.object(restore, "is_shared_android_storage_path", return_value=True):
            with self.assertRaisesRegex(
                restore.TransactionalRestoreError,
                "RESTORE_SHARED_STORAGE_CONFIRMATION_REQUIRED",
            ):
                self._restore()
        for path, raw in changed.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)
        self.assertFalse(os.path.exists(self.transactions))

    def test_shared_storage_restore_runs_after_second_confirmation(self):
        self._write_live_changes()
        with mock.patch.object(restore, "is_shared_android_storage_path", return_value=True):
            result = restore.restore_encrypted_backup_transactionally(
                self.bundle, self.passphrase, self.memory, self.tasks, self.modules,
                confirmed=True, shared_storage_confirmed=True,
                transaction_root=self.transactions,
            )
        self.assertTrue(result["ok"])

    def test_backup_without_module_state_does_not_touch_module_store(self):
        no_module_bundle = os.path.join(self.root, "without_modules.pabenc")
        create_encrypted_backup(self.memory, self.tasks, no_module_bundle, self.passphrase)
        changed = self._write_live_changes()
        result = restore.restore_encrypted_backup_transactionally(
            no_module_bundle, self.passphrase, self.memory, self.tasks, self.modules,
            confirmed=True, transaction_root=self.transactions,
        )
        self.assertTrue(result["ok"])
        with open(self.modules, "rb") as handle:
            self.assertEqual(handle.read(), changed[self.modules])


if __name__ == "__main__":
    unittest.main(verbosity=2)
