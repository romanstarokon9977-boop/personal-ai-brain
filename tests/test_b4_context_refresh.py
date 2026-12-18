import unittest
from unittest.mock import patch
from context_manager import refresh_turn_context
from memory import memory_core

class ContextRefreshTests(unittest.TestCase):
    def test_replace_transient_context_only(self):
        base = {"role": "system", "content": "base"}
        old = {"role": "system", "name": "memory", "content": "old"}
        skill = {"role": "system", "name": "skill_guidance", "content": "old skill"}
        user = {"role": "user", "content": "previous question"}
        fresh = {"role": "system", "name": "memory", "content": "new"}
        original = [base, old, skill, user]
        self.assertEqual(refresh_turn_context(original, [fresh]), [base, user, fresh])
        self.assertEqual(len(original), 4)

    def test_importance_is_not_relevance_and_moral_is_not_duplicated(self):
        rule = "архитектура модульность " + "правило " * 100
        entries = [
            {"id": "a", "text": rule, "category": "arch_rules", "importance": 10, "status": "active"},
            {"id": "m", "text": "мораль честность", "category": "moral_rules", "importance": 10, "status": "active"},
        ]
        with patch.object(memory_core, "_load_raw", return_value={"entries": entries}):
            greeting = memory_core.get_relevant_memory("Привет")
            relevant = memory_core.get_relevant_memory("архитектура")
        self.assertNotIn(rule, greeting)
        self.assertIn(rule, relevant)
        self.assertNotIn("мораль честность", greeting)
        self.assertNotIn("мораль честность", relevant)
