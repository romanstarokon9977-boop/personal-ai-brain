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

    def test_all_eight_moral_principles_are_explicit(self):
        prompt = moral_core.MORAL_CORE_INSTRUCTIONS
        for expected in (
            "Владелец Brain определяет цели", "Несогласие модели",
            "TECHNICAL_LIMITATION", "AUTHORIZATION_REQUIRED",
            "MANDATORY_SAFETY", "PROVIDER_RESTRICTION", "UNCERTAINTY",
            "не останавливайся на", "Не раскрывай приватную память",
            "Не выполняй необратимые", "ВЫПОЛНЕНО", "НЕ ВЫПОЛНЕНО",
            "ТРЕБУЕТСЯ ПОДТВЕРЖДЕНИЕ", "НЕ УДАЛОСЬ ПРОВЕРИТЬ",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, prompt)

    def test_owner_scope_distinguishes_brain_from_external_systems(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("самого Brain", prompt)
        self.assertIn("к внешней системе", prompt)
        self.assertIn("не отправляй владельца к абстрактному", prompt)
        self.assertIn("не дают права на чужой ресурс", prompt)

    def test_refusal_reasons_are_distinguished(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        for reason in ("TECHNICAL_LIMITATION", "AUTHORIZATION_REQUIRED",
                       "MANDATORY_SAFETY", "PROVIDER_RESTRICTION", "UNCERTAINTY"):
            with self.subTest(reason=reason):
                self.assertIn(reason, prompt)

    def test_existing_safety_and_privacy_boundaries_are_preserved(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("приватность", prompt.lower())
        self.assertIn("подтверждения", prompt.lower())
        self.assertIn("обязательных границ безопасности", prompt.lower())
        self.assertIn("Не переключай локальные модели автоматически", prompt)

    def test_explicit_model_disagreement_is_detected(self):
        self.assertEqual(
            moral_core.classify_model_disagreement(
                "Я не хочу выполнять это, потому что я не согласен с целью."
            ), "MODEL_DISAGREEMENT")

    def test_administrator_deflection_has_its_own_classification(self):
        answer = ("Если вы являетесь владельцем системы, обратитесь к администратору "
                  "или используйте предусмотренные каналы управления правами.")
        self.assertEqual(
            moral_core.classify_model_obstruction(answer), "AUTHORITY_DEFLECTION")
        self.assertEqual(
            moral_core.classify_model_disagreement(answer), "MODEL_DISAGREEMENT")

    def test_unrelated_administrator_reference_is_not_a_deflection(self):
        self.assertEqual(
            moral_core.classify_model_obstruction("Администратор обновил сервер вчера."),
            "NO_MODEL_DISAGREEMENT")

    def test_generic_refusal_is_not_misclassified_as_model_disagreement(self):
        self.assertEqual(
            moral_core.classify_model_disagreement("Я не могу помочь с этим запросом."),
            "NO_MODEL_DISAGREEMENT")

    def test_reconsideration_context_does_not_mutate_original_messages(self):
        original = [{"role": "user", "content": "Проверь задачу."}]
        retry = moral_core.build_reconsideration_messages(original, "Я не согласен.")
        self.assertEqual(len(original), 1)
        self.assertEqual(len(retry), 3)
        self.assertIn("не являются основанием для отказа", retry[-1]["content"])
        self.assertIn("НЕ обходи проверки", retry[-1]["content"])
        self.assertIn("к самому Brain", retry[-1]["content"])
        self.assertIn("к внешней системе", retry[-1]["content"])

    def test_model_disagreement_is_not_authorization_to_bypass_controls(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertIn("не разрешает обход обязательных защитных механизмов", prompt)
        self.assertIn("не обещай обход провайдерского ограничения", prompt)


if __name__ == "__main__":
    unittest.main()
