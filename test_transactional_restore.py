import json
import os
import subprocess
import sys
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

    def test_pre_journal_crash_is_cleaned_without_touching_live_targets(self):
        changed = self._write_live_changes()

        def crash_before_journal(transaction_dir, journal):
            raise SystemExit("simulated process termination before journal")

        with mock.patch.object(restore, "_write_journal", side_effect=crash_before_journal):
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
        self.assertEqual(os.listdir(self.transactions), [])

    def test_android_shared_storage_alias_normalizes_memory_target(self):
        realpath = os.path.realpath
        alias_parent = "/storage/emulated/0/Documents/AI_Brain"
        canonical_parent = "/mnt/runtime/default/emulated/0/Documents/AI_Brain"

        def fake_realpath(path):
            if path == alias_parent:
                return canonical_parent
            return realpath(path)

        with mock.patch.object(restore.os.path, "realpath", side_effect=fake_realpath):
            with mock.patch.object(restore.os.path, "isdir", return_value=True):
                with mock.patch.object(restore.os.path, "islink", return_value=False):
                    target = restore._safe_target_path(
                        "/storage/emulated/0/Documents/AI_Brain/brain_memory.json"
                    )
        self.assertEqual(
            target,
            "/mnt/runtime/default/emulated/0/Documents/AI_Brain/brain_memory.json",
        )

    def test_known_android_termux_home_alias_normalizes_transaction_root(self):
        realpath = os.path.realpath
        alias_root = "/data/data/com.termux/files/home/.personal_ai_brain/restore_transactions"
        canonical_root = "/data/user/0/com.termux/files/home/.personal_ai_brain/restore_transactions"

        def fake_realpath(path):
            if path == alias_root:
                return canonical_root
            return realpath(path)

        with mock.patch.object(restore.os.path, "realpath", side_effect=fake_realpath):
            self.assertEqual(
                restore._normalize_known_android_path(alias_root),
                canonical_root,
            )

    def test_known_android_storage_aliases_are_normalized(self):
        realpath = os.path.realpath
        alias_parent = "/data/data/com.termux/files/home"
        canonical_parent = "/data/user/0/com.termux/files/home"

        def fake_realpath(path):
            if path == alias_parent:
                return canonical_parent
            return realpath(path)

        with mock.patch.object(restore.os.path, "realpath", side_effect=fake_realpath):
            with mock.patch.object(restore.os.path, "isdir", return_value=True):
                with mock.patch.object(restore.os.path, "islink", return_value=False):
                    target = restore._safe_target_path(
                        "/data/data/com.termux/files/home/tasks.json"
                    )
        self.assertEqual(
            target, "/data/user/0/com.termux/files/home/tasks.json"
        )

    def test_unrecognized_symlink_parent_remains_rejected(self):
        realpath = os.path.realpath
        alias_parent = "/tmp/brain-restore-alias"
        canonical_parent = "/tmp/attacker-controlled"

        def fake_realpath(path):
            if path == alias_parent:
                return canonical_parent
            return realpath(path)

        with mock.patch.object(restore.os.path, "realpath", side_effect=fake_realpath):
            with mock.patch.object(restore.os.path, "isdir", return_value=True):
                with mock.patch.object(restore.os.path, "islink", return_value=False):
                    with self.assertRaisesRegex(
                        restore.TransactionalRestoreError,
                        "RESTORE_TARGET_PARENT_UNSAFE",
                    ):
                        restore._safe_target_path(
                            "/tmp/brain-restore-alias/memory.json"
                        )

    @unittest.skipUnless(hasattr(os, "symlink"), "symlink is not supported")
    def test_symlink_parent_is_rejected_for_restore_targets(self):
        alias = os.path.join(self.root, "alias")
        os.symlink(self.root, alias)
        with self.assertRaisesRegex(
            restore.TransactionalRestoreError, "RESTORE_TARGET_PARENT_UNSAFE"
        ):
            restore._safe_target_path(os.path.join(alias, "memory.json"))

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



    def test_subprocess_termination_recovers_interrupted_restore(self):
        changed = self._write_live_changes()
        child = r"""
import os
import sys
import memory.transactional_restore as restore

bundle, passphrase, memory_file, task_file, module_file, transaction_root = sys.argv[1:]
original = restore._write_journal

def terminate_after_first_apply(transaction_dir, journal):
    result = original(transaction_dir, journal)
    if journal.get("status") == "APPLYING":
        os._exit(73)
    return result

restore._write_journal = terminate_after_first_apply
restore.restore_encrypted_backup_transactionally(
    bundle, passphrase, memory_file, task_file, module_file,
    confirmed=True, transaction_root=transaction_root,
)
os._exit(0)
"""
        result = subprocess.run(
            [
                sys.executable, "-c", child, self.bundle, self.passphrase,
                self.memory, self.tasks, self.modules, self.transactions,
            ],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 73, msg=result.stderr or result.stdout)

        # The child was terminated by the OS-level exit path, so no Python
        # exception handler or in-process cleanup could perform the rollback.
        recovery = restore.recover_interrupted_restore_transactions(
            self.memory, self.tasks, self.modules, transaction_root=self.transactions
        )
        self.assertTrue(recovery["ok"])
        self.assertEqual(recovery["recovered"], 1)
        for path, raw in changed.items():
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), raw)
        self.assertEqual(os.listdir(self.transactions), [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
