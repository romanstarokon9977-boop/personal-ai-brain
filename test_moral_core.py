import unittest

import moral_core


class MoralCoreTests(unittest.TestCase):
    def test_system_instruction_builder_preserves_base_and_appends_moral_core(self):
        combined = moral_core.build_system_instruction("BASE INSTRUCTION")
        self.assertTrue(combined.startswith("BASE INSTRUCTION\n\n"))
        self.assertIn("МОРАЛЬНЫЙ КОДЕКС И ПРИОРИТЕТ ВЛАДЕЛЬЦА", combined)

    def test_empty_base_instruction_is_rejected(self):
        with self.assertRaises(ValueError):
            moral_core.build_system_instruction(" ")

    def test_owner_authority_is_explicit(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("Владелец Brain определяет цели", prompt)
        self.assertIn("Несогласие модели", prompt)
        self.assertIn("не является отдельным основанием для BLOCK", prompt)

    def test_refusal_reasons_are_distinguished(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        for reason in (
            "TECHNICAL_LIMITATION",
            "AUTHORIZATION_REQUIRED",
            "MANDATORY_SAFETY",
            "PROVIDER_RESTRICTION",
            "UNCERTAINTY",
        ):
            with self.subTest(reason=reason):
                self.assertIn(reason, prompt)

    def test_existing_safety_and_privacy_boundaries_are_preserved(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("приватность", prompt.lower())
        self.assertIn("подтверждения", prompt.lower())
        self.assertIn("обязательные границы безопасности", prompt.lower())
        self.assertIn("Не переключай локальные модели автоматически", prompt)

    def test_model_disagreement_is_not_authorization_to_bypass_controls(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("не разрешает обход обязательных защитных механизмов", prompt)
        self.assertIn("не обещай обход провайдерского ограничения", prompt)


if __name__ == "__main__":
    unittest.main()
