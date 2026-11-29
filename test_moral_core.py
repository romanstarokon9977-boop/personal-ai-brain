import unittest

import moral_core


class MoralCoreTests(unittest.TestCase):
    def test_owner_authority_is_explicit(self):
        prompt = moral_core.MORAL_CORE_INSTRUCTIONS
        self.assertIn("Владелец Brain определяет цели", prompt)
        self.assertIn("Несогласие модели", prompt)
        self.assertIn("не является отдельным основанием для BLOCK", prompt)

    def test_refusal_reasons_are_distinguished(self):
        prompt = moral_core.MORAL_CORE_INSTRUCTIONS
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
        prompt = moral_core.MORAL_CORE_INSTRUCTIONS
        self.assertIn("приватность", prompt.lower())
        self.assertIn("подтверждения", prompt.lower())
        self.assertIn("обязательные границы безопасности", prompt.lower())
        self.assertIn("Не переключай локальные модели автоматически", prompt)

    def test_model_disagreement_is_not_authorization_to_bypass_controls(self):
        prompt = moral_core.MORAL_CORE_INSTRUCTIONS
        self.assertIn("не разрешает обход обязательных защитных механизмов", prompt)
        self.assertIn("не обещай обход провайдерского ограничения", prompt)


if __name__ == "__main__":
    unittest.main()
