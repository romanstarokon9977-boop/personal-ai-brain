import unittest
from intent_resolver import cloud_model_id


class CloudAliasTests(unittest.TestCase):
    def test_configured_aliases(self):
        for alias in ("3.6", "3.5-lite", "lite"):
            self.assertEqual(cloud_model_id("Выбери облачную модель " + alias, (alias,)), alias)

    def test_unknown_and_embedded_aliases(self):
        for text in ("выбери облачную модель unknown", "объясни: выбери облачную модель lite", "выбери облачную модель lite\nстатус"):
            self.assertIsNone(cloud_model_id(text, ("lite",)))

    def test_full_identifier_preserved(self):
        self.assertEqual(cloud_model_id("выбери облачную модель vendor/Model:free"), "vendor/Model:free")

    def test_device_reported_phrases(self):
        for phrase in ("включи модель gemini 3.6", "Выбери облачную модель 3.6", "ВКЛЮЧИ МОДЕЛЬ GEMINI 3.6"):
            self.assertEqual(cloud_model_id(phrase, ("3.6",)), "3.6")
