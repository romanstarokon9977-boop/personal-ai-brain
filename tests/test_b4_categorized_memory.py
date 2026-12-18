import unittest
from intent_resolver import categorized_memory_request

class CategorizedMemoryTest(unittest.TestCase):
    def test_moral(self):
        self.assertEqual(categorized_memory_request("Запомни моральные принципы: Честность"), ("moral_rules", "Честность"))

    def test_arch(self):
        self.assertEqual(categorized_memory_request("Запомни архитектурные принципы: Personal AI Brain"), ("arch_rules", "Personal AI Brain"))

    def test_plain(self):
        self.assertIsNone(categorized_memory_request("Запомни: факт"))
        self.assertIsNone(categorized_memory_request("Объясни, как запомни моральные принципы: X"))
