import os
import pathlib
import stat
import tempfile
import unittest
from unittest import mock

import runtime_storage


class PrivateRuntimeStorageMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pab_runtime_storage_")
        self.root = pathlib.Path(self.temp.name)
        self.runtime = self.root / "private" / ".personal_ai_brain"
        self.project = self.root / "project"
        self.legacy = self.root / "shared" / "Documents" / "AI_Brain"
        self.project.mkdir()
        self.legacy.mkdir(parents=True)

    def tearDown(self):
        self.temp.cleanup()

    def migrate(self):
        return runtime_storage.migrate_legacy_runtime_data(
            runtime_root=self.runtime,
            project_root=self.project,
            legacy_root=self.legacy,
        )

    def test_moves_and_verifies_memory_and_removes_shared_copy(self):
        source = self.legacy / "brain_memory.json"
        source.write_text('{"version":2,"entries":[{"id":"private"}]}', encoding="utf-8")
        expected = source.read_bytes()
        result = self.migrate()
        target = self.runtime / "memory" / "brain_memory.json"
        self.assertTrue(result["ok"])
        self.assertEqual(target.read_bytes(), expected)
        self.assertFalse(source.exists())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.runtime / "memory").stat().st_mode), 0o700)

    def test_moves_chat_tree_and_preserves_relative_paths(self):
        source = self.legacy / "chats" / "archive" / "chat.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"messages":[]}', encoding="utf-8")
        self.migrate()
        target = self.runtime / "chats" / "archive" / "chat.json"
        self.assertEqual(target.read_text(encoding="utf-8"), '{"messages":[]}')
        self.assertFalse((self.legacy / "chats").exists())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_moves_project_task_and_module_stores(self):
        tasks = self.project / "tasks.json"
        modules = self.project / "module_state.json"
        tasks.write_text('{"schema_version":1,"tasks":[]}', encoding="utf-8")
        modules.write_text('{"version":1,"disabled":[]}', encoding="utf-8")
        self.migrate()
        self.assertTrue((self.runtime / "tasks.json").is_file())
        self.assertTrue((self.runtime / "module_state.json").is_file())
        self.assertFalse(tasks.exists())
        self.assertFalse(modules.exists())

    def test_idempotent_after_completed_migration(self):
        source = self.legacy / "brain_memory_candidates.json"
        source.write_text('[]', encoding="utf-8")
        self.migrate()
        result = self.migrate()
        self.assertTrue(result["ok"])
        self.assertFalse(source.exists())
        self.assertEqual((self.runtime / "memory" / source.name).read_text(), "[]")

    def test_conflict_fails_closed_and_keeps_shared_source(self):
        source = self.legacy / "brain_memory.json"
        source.write_text('{"version":2,"entries":[{"id":"source"}]}', encoding="utf-8")
        target = self.runtime / "memory" / "brain_memory.json"
        target.parent.mkdir(parents=True)
        target.write_text('{"version":2,"entries":[{"id":"different"}]}', encoding="utf-8")
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_MIGRATION_CONFLICT"):
            self.migrate()
        self.assertTrue(source.is_file())
        self.assertTrue(target.is_file())

    def test_recovers_copy_completed_before_legacy_unlink(self):
        source = self.legacy / "brain_memory.json"
        source.write_text('{"version":2,"entries":[{"id":"recover"}]}', encoding="utf-8")
        target = self.runtime / "memory" / "brain_memory.json"
        target.parent.mkdir(parents=True)
        target.write_bytes(source.read_bytes())
        self.migrate()
        self.assertTrue(target.is_file())
        self.assertFalse(source.exists())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

    def test_runtime_root_symlink_is_rejected(self):
        real_root = self.root / "real_private"
        real_root.mkdir()
        self.runtime.parent.mkdir(parents=True)
        self.runtime.symlink_to(real_root, target_is_directory=True)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_DIRECTORY_SYMLINK"):
            self.migrate()

    def test_existing_private_store_symlink_is_rejected_without_legacy_source(self):
        self.runtime.mkdir(parents=True)
        outside = self.root / "outside_tasks.json"
        outside.write_text('{"schema_version":1,"tasks":[]}', encoding="utf-8")
        (self.runtime / "tasks.json").symlink_to(outside)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_TARGET_SYMLINK"):
            self.migrate()

    def test_existing_private_chat_symlink_is_rejected(self):
        chats = self.runtime / "chats"
        chats.mkdir(parents=True)
        outside = self.root / "outside_chat.json"
        outside.write_text('{"messages":[]}', encoding="utf-8")
        (chats / "chat.json").symlink_to(outside)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_TARGET_SYMLINK"):
            self.migrate()

    def test_startup_fails_if_any_legacy_store_remains(self):
        with mock.patch.object(
            runtime_storage,
            "migrate_legacy_runtime_data",
            return_value={"ok": True, "shared_legacy_remaining": True},
        ):
            with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_LEGACY_DATA_REMAINS"):
                runtime_storage.ensure_private_runtime_storage()

    def test_symlink_source_is_rejected_without_following_it(self):
        outside = self.root / "outside.json"
        outside.write_text('{"secret":"not copied"}', encoding="utf-8")
        source = self.legacy / "brain_memory.json"
        source.symlink_to(outside)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_SOURCE_SYMLINK"):
            self.migrate()
        self.assertTrue(source.is_symlink())
        self.assertFalse((self.runtime / "memory" / source.name).exists())

    def test_hardlinked_shared_source_is_rejected(self):
        source = self.legacy / "brain_memory.json"
        source.write_text('{"version":2,"entries":[]}', encoding="utf-8")
        alias = self.root / "shared_alias.json"

        if hasattr(os, "link"):
            os.link(source, alias)
            with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_FILE_HARDLINK_UNSAFE"):
                self.migrate()
            self.assertTrue(alias.is_file())
        else:
            original_lstat = pathlib.Path.lstat

            def report_hardlink(path):
                info = original_lstat(path)
                if path == source:
                    simulated = mock.Mock()
                    simulated.st_mode = info.st_mode
                    simulated.st_nlink = 2
                    simulated.st_dev = info.st_dev
                    simulated.st_ino = info.st_ino
                    return simulated
                return info

            # Some Termux Python builds omit os.link(); simulate st_nlink
            # while exercising the same production hardlink guard.
            with mock.patch.object(pathlib.Path, "lstat", autospec=True, side_effect=report_hardlink):
                with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_FILE_HARDLINK_UNSAFE"):
                    self.migrate()

        self.assertTrue(source.is_file())

    def test_chat_target_parent_symlink_is_rejected(self):
        source = self.legacy / "chats" / "escape" / "chat.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"messages":[]}', encoding="utf-8")
        target_root = self.runtime / "chats"
        target_root.mkdir(parents=True)
        outside = self.root / "outside_directory"
        outside.mkdir()
        (target_root / "escape").symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_DIRECTORY_SYMLINK"):
            self.migrate()
        self.assertTrue(source.is_file())
        self.assertTrue((target_root / "escape").is_symlink())

    def test_chat_symlink_is_rejected(self):
        chats = self.legacy / "chats"
        chats.mkdir()
        outside = self.root / "outside.json"
        outside.write_text("private", encoding="utf-8")
        (chats / "escape.json").symlink_to(outside)
        with self.assertRaisesRegex(runtime_storage.RuntimeStorageError, "RUNTIME_SOURCE_SYMLINK"):
            self.migrate()
        self.assertTrue((chats / "escape.json").is_symlink())


if __name__ == "__main__":
    unittest.main()
