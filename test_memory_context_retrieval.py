"""Regression tests for bounded private-memory context retrieval."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from memory import memory_core


class RelevantMemoryRetrievalTests(unittest.TestCase):
    def test_long_architecture_rules_are_retrieved_but_long_facts_are_not(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "brain_memory.json")
            architecture = (
                "Правило архитектуры: модульность, разделение ответственности, "
                "явные интерфейсы и минимальная связанность. " * 8
            )
            oversized_fact = "Обычная длинная заметка не должна попадать в контекст. " * 12
            with mock.patch.object(memory_core, "MEMORY_FILE", path):
                memory_core._save_raw({
                    "version": 2,
                    "entries": [
                        {
                            "id": "arch-rule-0001",
                            "timestamp": "2026-11-29 10:00:00",
                            "text": architecture,
                            "category": "arch_rules",
                            "importance": 10,
                            "source": "user",
                            "status": "active",
                        },
                        {
                            "id": "long-fact-0001",
                            "timestamp": "2026-11-29 10:01:00",
                            "text": oversized_fact,
                            "category": "facts",
                            "importance": 10,
                            "source": "user",
                            "status": "active",
                        },
                    ],
                })
                result = memory_core.get_relevant_memory(
                    "Разработай архитектуру нового модуля", max_results=3
                )

        self.assertIn("[arch_rules]", result)
        self.assertIn("явные интерфейсы", result)
        self.assertNotIn(oversized_fact, result)

    def test_architecture_rules_over_bound_are_excluded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = str(Path(temp_dir) / "brain_memory.json")
            oversized_rule = "архитектура модуль " + ("правило " * 1000)
            with mock.patch.object(memory_core, "MEMORY_FILE", path):
                memory_core._save_raw({
                    "version": 2,
                    "entries": [{
                        "id": "arch-rule-large",
                        "timestamp": "2026-11-29 10:00:00",
                        "text": oversized_rule,
                        "category": "arch_rules",
                        "importance": 10,
                        "source": "user",
                        "status": "active",
                    }],
                })
                result = memory_core.get_relevant_memory(
                    "архитектура нового модуля", max_results=3
                )

        self.assertNotIn(oversized_rule, result)


    def test_greeting_does_not_load_unrelated_large_rules_or_recent_facts(self):
        first = "Привязка модулей. " + "архитектура " * 190
        second = "Привилегии доступа. " + "проверка " * 290
        entries = [
            {"id": "a", "text": first, "category": "arch_rules", "importance": 10, "status": "active"},
            {"id": "b", "text": second, "category": "arch_rules", "importance": 10, "status": "active"},
            {"id": "c", "text": "Свежий факт", "category": "facts", "importance": 5, "status": "active"},
        ]
        with mock.patch.object(memory_core, "_load_raw", return_value={"entries": entries}) as load:
            greeting = memory_core.get_relevant_memory("Привет!")
            load.assert_not_called()
            self.assertLess(len(greeting), 500)
            self.assertNotIn("Свежий факт", greeting)
            related = memory_core.get_relevant_memory("архитектура")
        self.assertIn(first, related)
        self.assertNotIn(second, related)
        self.assertEqual(len(entries), 3)

    def test_automatic_context_requires_more_than_four_letter_prefix(self):
        score = memory_core._context_relevance_score
        entry = {"text": "Привязка и привилегии доступа", "importance": 10}
        self.assertEqual(score(entry, ["привет"], "привет"), 0)
        entry = {"text": "архитектура модулей", "importance": 10}
        self.assertGreater(score(entry, ["архитектуры"], "архитектуры"), 0)
        self.assertEqual(score({"text": "database", "importance": 10}, ["data"], "data"), 0)
        self.assertGreater(score({"text": "Python", "importance": 5}, ["python"], "python"), 0)


    def test_recent_facts_only_for_time_oriented_requests(self):
        entry = {"id": "recent", "text": "Свежая запись ORBIT-41", "category": "facts",
                 "importance": 5, "status": "active"}
        with mock.patch.object(memory_core, "_load_raw", return_value={"entries": [entry]}):
            ordinary = memory_core.get_relevant_memory("Как дела?")
            recent = memory_core.get_relevant_memory("Что было недавно?")
            explicit = memory_core.get_relevant_memory("ORBIT-41")
        self.assertNotIn("ORBIT-41", ordinary)
        self.assertIn("ORBIT-41", recent)
        self.assertIn("ORBIT-41", explicit)

    def test_generic_chat_does_not_project_large_project_rules(self):
        # Synthetic replicas of the measured sizes, not owner memory text.
        entries = [
            {"id": "a", "text": "Архитектура: ответить готовым решением. "
             + "Задача выполнена, результат проверен. " * 60,
             "category": "arch_rules", "importance": 10, "status": "active"},
            {"id": "b", "text": "Разработка: ответить кратко. "
             + "Проверяй результат задачи. " * 20,
             "category": "dev_rules", "importance": 10, "status": "active"},
            {"id": "c", "text": "Мораль: не заявляй об исполнении без проверки.",
             "category": "moral_rules", "importance": 10, "status": "active"},
        ]
        with mock.patch.object(memory_core, "_load_raw", return_value={"entries": entries}):
            for query in ("Ответь одним словом: готов",
                          "Можно ли утверждать, что задача выполнена, если результат не проверен? Ответь кратко."):
                for domain in ("general", "brain", "development"):
                    with self.subTest(query=query, domain=domain):
                        result = memory_core.get_relevant_memory(query, context_domain=domain)
                        self.assertNotIn("[arch_rules]", result)
                        self.assertNotIn("[dev_rules]", result)
                        self.assertNotIn("[moral_rules]", result)
                        self.assertLess(len(result), 500)
            related = memory_core.get_relevant_memory("Архитектура и разработка")
            self.assertIn(entries[0]["text"], related)
            self.assertIn(entries[1]["text"], related)
            continued = memory_core.get_relevant_memory(
                "Продолжай проверку результата", context_domain="development")
            self.assertIn("[arch_rules]", continued)

    def test_conversation_fact_budget_keeps_complete_records(self):
        entries = [
            {"id": str(i), "text": "Йога " + str(i) + " " + ("практика " * 20),
             "category": "facts", "importance": 5, "status": "active"}
            for i in range(3)
        ]
        with mock.patch.object(memory_core, "_load_raw", return_value={"entries": entries}):
            result = memory_core.get_relevant_memory("Йога")
        self.assertIn(entries[0]["text"], result)
        self.assertIn(entries[1]["text"], result)
        self.assertNotIn(entries[2]["text"], result)
        self.assertEqual(result.count("- [facts]"), 2)


if __name__ == "__main__":
    unittest.main()
