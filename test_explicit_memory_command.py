import unittest

from memory.fact_extractor import detect_fact_candidate, is_explicit_memory_request


class ExplicitMemoryCommandTests(unittest.TestCase):
    def test_plain_save_command_is_recognized(self):
        self.assertTrue(is_explicit_memory_request("сохрани: правило архитектуры"))

    def test_brain_salutation_save_command_is_recognized(self):
        self.assertTrue(is_explicit_memory_request("Brain, сохрани следующие правила"))

    def test_breyne_salutation_save_command_is_recognized(self):
        self.assertTrue(is_explicit_memory_request("Брейн: запомни это правило"))

    def test_ordinary_message_is_not_a_save_command(self):
        self.assertFalse(is_explicit_memory_request("Brain, проверь архитектуру"))

    def test_multiline_payload_is_preserved_and_categorized(self):
        payload = (
            "Brain, сохрани следующие правила:\\n"
            "1. Архитектура должна быть модульной.\\n"
            "2. Каждый модуль должен иметь тесты.\\n"
            "3. Адаптеры сайтов должны быть изолированы."
        )
        candidate = detect_fact_candidate(payload)
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate["source"], "user_explicit")
        self.assertEqual(candidate["confidence"], 1.0)
        self.assertEqual(candidate["category"], "arch_rules")
        self.assertEqual(
            candidate["text"],
            "следующие правила:\\n1. Архитектура должна быть модульной.\\n"
            "2. Каждый модуль должен иметь тесты.\\n"
            "3. Адаптеры сайтов должны быть изолированы.",
        )


if __name__ == "__main__":
    unittest.main()
