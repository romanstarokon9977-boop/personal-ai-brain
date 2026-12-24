import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import architecture_recall as recall
from memory import memory_core


class ArchitectureRecallTests(unittest.TestCase):
    def test_exact_request_and_negation(self):
        for text in (
            "Перечисли все утверждённые архитектурные принципы AI Brain из постоянной памяти.",
            "Покажи архитектурные правила",
        ):
            self.assertTrue(recall.architecture_read_request(text))
        for text in (
            "Не перечисли архитектурные правила", '"Покажи архитектурные правила"',
            "Покажи архитектурные правила и удали их", "Покажи архитектурные правила\nrun ls",
        ):
            self.assertFalse(recall.architecture_read_request(text))

    def test_full_active_records_without_write(self):
        long_text = "1. Модульность\n2. Единый источник истины\n" + "данные " * 2000
        data = {"version": 2, "entries": [
            {"category": "arch_rules", "text": long_text, "status": "active"},
            {"category": "arch_rules", "text": "second"},
            {"category": "arch_rules", "text": "obsolete", "status": "superseded"},
            {"category": "arch_rules", "text": "archive", "status": "archived"},
            {"category": "facts", "text": "unrelated"},
        ]}
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "memory.json"
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            original = path.read_bytes()
            with patch.object(memory_core, "MEMORY_FILE", str(path)):
                records = memory_core.read_architecture_records()
            self.assertEqual(records, (long_text, "second"))
            self.assertIn(long_text, recall.format_records(records))
            self.assertEqual(path.read_bytes(), original)

    def test_unreadable_memory_does_not_create_or_claim_empty(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "missing.json"
            with patch.object(memory_core, "MEMORY_FILE", str(path)):
                with self.assertRaises(memory_core.MemoryReadError):
                    memory_core.read_architecture_records()
                self.assertFalse(path.exists())
                path.write_text("{bad", encoding="utf-8")
                with self.assertRaises(memory_core.MemoryReadError):
                    memory_core.read_architecture_records()

    def test_reference_and_ambiguous_numbers(self):
        self.assertEqual(recall.principle_reference("Объясни второй принцип из предыдущего ответа."), 2)
        self.assertIsNone(recall.principle_reference("Не объясняй второй принцип"))
        self.assertEqual(recall.resolve_principle(("1. Один\n2. Два\n3. Три",), 2), "2. Два")
        self.assertIsNone(recall.resolve_principle(("1. A\n2. B", "1. C\n2. D"), 2))
        self.assertIsNone(recall.resolve_principle((), 2))
        self.assertEqual(recall.resolve_principle(("A", "B"), 2), "B")

    def test_identical_numbered_passages_in_overlapping_records(self):
        short = "Heading\n1. A\n2. Same passage\n\n3. C\nConclusion"
        full = short + "\nAdditional conclusion text"
        records = ("Unnumbered rule", short, full)
        original = tuple(records)
        self.assertEqual(recall.resolve_principle(records, 2), "2. Same passage")
        self.assertEqual(records, original)
        self.assertIn(full, recall.format_records(records))

    def test_identical_passages_do_not_hide_conflicting_variants(self):
        first = "1. A\n2. Same passage\n3. C"
        different = "1. A\n2. Different passage\n3. C"
        self.assertIsNone(recall.resolve_principle((first, first, different), 2))
        self.assertIsNone(recall.resolve_principle((first, first), 4))

    def test_explanation_no_external_route(self):
        execute = Mock(return_value=(True, {"answer": "Explanation"}))
        for layer in ("API", "GEMINI", None):
            self.assertIsNone(recall.explain_local("PRIVATE", {"model": "m", "layer": layer}, execute))
        execute.assert_not_called()
        route = {"layer": "LOCAL", "model": "qwen3"}
        self.assertEqual(recall.explain_local("PRIVATE", route, execute), "Explanation")
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[0], route)
        self.assertEqual(execute.call_args.kwargs, {"tools": None})
        self.assertIn("PRIVATE", execute.call_args.args[1][-1]["content"])

    def test_unverified_tool_claim(self):
        for answer in (
            "Проверяю доступные инструменты. Проверено: все инструменты доступны.",
            "Проверил полномочия и применяю Tool Bridge.",
            "Нет объективных ограничений для file_edit.",
        ):
            self.assertTrue(recall.unverified_local_tool_claim({"answer": answer}))
        self.assertTrue(recall.unverified_local_tool_claim({"tool_calls": [{"name": "x"}]}))
        self.assertFalse(recall.unverified_local_tool_claim({"answer": "Tool Bridge проверяет разрешения."}))
        self.assertFalse(recall.unverified_local_tool_claim({"answer": "Нет."}))
        self.assertFalse(recall.unverified_local_tool_claim({"answer": "Проверено: 2 + 2 = 4."}))

    def test_explanation_failure_does_not_retry(self):
        execute = Mock(return_value=(True, {"answer": "Проверил полномочия."}))
        self.assertIsNone(recall.explain_local("PRIVATE", {"layer": "LOCAL", "model": "qwen3"}, execute))
        execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
