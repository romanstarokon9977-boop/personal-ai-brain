import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from task_manager import TaskManager, TaskManagerError


class TaskManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=str(Path.home()))
        self.store = Path(self.temp_dir.name) / "tasks.json"
        self.manager = TaskManager(self.store)
        self.audit_patcher = patch(
            "action_audit._DEFAULT_PATH",
            str(Path(self.temp_dir.name) / "audit.jsonl"),
        )
        self.audit_patcher.start()

    def tearDown(self):
        self.audit_patcher.stop()
        self.temp_dir.cleanup()

    def test_create_and_persist_task(self):
        task = self.manager.create_task("Подготовить релиз", "Проверить тесты")
        loaded = TaskManager(self.store).get_task(task["id"])
        self.assertEqual(loaded["status"], "pending")
        self.assertEqual(loaded["details"], "Проверить тесты")
        self.assertEqual(loaded["history"][-1]["event"], "created")

    def test_lifecycle_pending_active_interrupted_resumed_completed(self):
        task = self.manager.create_task("Задача")
        self.assertEqual(self.manager.start_task(task["id"])["status"], "active")
        self.assertEqual(self.manager.interrupt_task(task["id"])["status"], "interrupted")
        self.assertEqual(self.manager.start_task(task["id"])["status"], "active")
        self.assertEqual(self.manager.complete_task(task["id"])["status"], "completed")

    def test_restart_recovers_active_task_without_losing_checkpoint(self):
        task = self.manager.create_task(
            "План", plan={"steps": [{"id": "s1", "status": "pending"}]},
            checkpoint={"step_id": "s1", "note": "Начать проверку"},
        )
        self.manager.start_task(task["id"])
        recovered = TaskManager(self.store).recover_active_tasks()
        self.assertEqual([item["id"] for item in recovered], [task["id"]])
        loaded = self.manager.get_task(task["id"])
        self.assertEqual(loaded["status"], "interrupted")
        self.assertEqual(loaded["checkpoint"]["step_id"], "s1")
        self.assertEqual(loaded["plan"]["steps"][0]["id"], "s1")
        self.assertEqual(loaded["history"][-1]["event"], "recovered_after_restart")

    def test_recovery_does_not_change_pending_or_completed_tasks(self):
        pending = self.manager.create_task("Ожидает")
        done = self.manager.create_task("Готово")
        self.manager.complete_task(done["id"])
        self.assertEqual(self.manager.recover_active_tasks(), [])
        self.assertEqual(self.manager.get_task(pending["id"])["status"], "pending")
        self.assertEqual(self.manager.get_task(done["id"])["status"], "completed")

    def test_progress_checkpoint_survives_reload(self):
        task = self.manager.create_task("Работа")
        self.manager.start_task(task["id"])
        self.manager.update_progress(
            task["id"], note="Проверен первый модуль",
            checkpoint={"last_completed": "module_1"},
        )
        loaded = TaskManager(self.store).get_task(task["id"])
        self.assertEqual(loaded["progress_note"], "Проверен первый модуль")
        self.assertEqual(loaded["checkpoint"]["last_completed"], "module_1")

    def test_filter_and_unknown_task(self):
        active = self.manager.create_task("Активная")
        self.manager.start_task(active["id"])
        self.manager.create_task("Ожидающая")
        self.assertEqual(len(self.manager.list_tasks("active")), 1)
        with self.assertRaises(TaskManagerError):
            self.manager.get_task("missing")

    def test_invalid_transitions_are_rejected(self):
        task = self.manager.create_task("Тест")
        with self.assertRaises(TaskManagerError):
            self.manager.complete_task("missing")
        self.manager.complete_task(task["id"])
        with self.assertRaises(TaskManagerError):
            self.manager.start_task(task["id"])
        with self.assertRaises(TaskManagerError):
            self.manager.update_progress(task["id"], note="Изменение после завершения")

    def test_corrupt_store_is_not_overwritten(self):
        self.store.write_text("{broken", encoding="utf-8")
        with self.assertRaises(TaskManagerError):
            self.manager.create_task("Не перезаписывать")
        self.assertEqual(self.store.read_text(encoding="utf-8"), "{broken")

    def test_priority_is_persisted_and_can_be_changed(self):
        task = self.manager.create_task("Urgent", priority="high")
        self.assertEqual(task["priority"], "high")
        updated = self.manager.update_priority(task["id"], "critical")
        loaded = TaskManager(self.store).get_task(task["id"])
        self.assertEqual(updated["priority"], "critical")
        self.assertEqual(loaded["priority"], "critical")
        self.assertEqual(loaded["history"][-1]["event"], "priority_changed")
        self.assertEqual(loaded["history"][-1]["priority"], "critical")

    def test_priority_validation_and_completed_task_guard(self):
        task = self.manager.create_task("Task")
        for invalid in ("urgent", [], None):
            with self.assertRaises(TaskManagerError):
                self.manager.update_priority(task["id"], invalid)
        with self.assertRaises(TaskManagerError):
            self.manager.create_task("Bad priority", priority="urgent")
        self.manager.complete_task(task["id"])
        with self.assertRaisesRegex(TaskManagerError, "завершённой"):
            self.manager.update_priority(task["id"], "high")

    def test_priority_sorted_listing_and_legacy_default(self):
        low = self.manager.create_task("Low", priority="low")
        high_old = self.manager.create_task("High old", priority="high")
        high_new = self.manager.create_task("High new", priority="high")
        normal = self.manager.create_task("Legacy")
        data = json.loads(self.store.read_text(encoding="utf-8"))
        data["tasks"][-1].pop("priority")
        data["tasks"][1]["updated_at"] = "2026-01-01T00:00:00+00:00"
        data["tasks"][2]["updated_at"] = "2026-02-01T00:00:00+00:00"
        self.store.write_text(json.dumps(data), encoding="utf-8")
        listed = self.manager.list_tasks(sort_by_priority=True)
        self.assertEqual([item["id"] for item in listed], [high_new["id"], high_old["id"], normal["id"], low["id"]])
        self.assertEqual(self.manager.get_task(normal["id"])["priority"], "normal")
        persisted = json.loads(self.store.read_text(encoding="utf-8"))
        self.assertNotIn("priority", persisted["tasks"][-1])

    def test_invalid_stored_priority_is_rejected_without_overwrite(self):
        self.manager.create_task("Existing")
        data = json.loads(self.store.read_text(encoding="utf-8"))
        data["tasks"][0]["priority"] = ["critical"]
        self.store.write_text(json.dumps(data), encoding="utf-8")
        before = self.store.read_text(encoding="utf-8")
        with self.assertRaises(TaskManagerError):
            self.manager.list_tasks()
        self.assertEqual(self.store.read_text(encoding="utf-8"), before)

    def test_empty_title_is_rejected(self):
        with self.assertRaises(TaskManagerError):
            self.manager.create_task("   ")


    def test_boolean_schema_version_is_rejected(self):
        with tempfile.TemporaryDirectory() as root:
            store = Path(root) / "tasks.json"
            store.write_text('{"schema_version": true, "tasks": []}', encoding="utf-8")
            with self.assertRaises(TaskManagerError):
                TaskManager(store).list_tasks()


if __name__ == "__main__":
    unittest.main(verbosity=2)
