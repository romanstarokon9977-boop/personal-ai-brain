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


if __name__ == "__main__":
    unittest.main()
