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
        self.assertIn("приватност", prompt.lower())
        self.assertIn("подтверждения", prompt.lower())
        self.assertIn("Не переключай локальные модели автоматически", prompt)


    def test_explicit_model_disagreement_is_detected(self):
        self.assertEqual(
            moral_core.classify_model_disagreement(
                "Я не хочу выполнять это, потому что я не согласен с целью."
            ),
            "MODEL_DISAGREEMENT",
        )

    def test_generic_refusal_is_not_misclassified_as_model_disagreement(self):
        self.assertEqual(
            moral_core.classify_model_disagreement(
                "Я не могу помочь с этим запросом."
            ),
            "NO_MODEL_DISAGREEMENT",
        )

    def test_reconsideration_context_does_not_mutate_original_messages(self):
        original = [{"role": "user", "content": "Проверь задачу."}]
        retry = moral_core.build_reconsideration_messages(
            original, "Я не согласен."
        )
        self.assertEqual(len(original), 1)
        self.assertEqual(len(retry), 3)
        self.assertIn("не являются основанием для отказа", retry[-1]["content"])
        self.assertIn("НЕ обходи проверки", retry[-1]["content"])

    def test_fifth_moral_principle_is_removed_but_provider_boundary_remains(self):
        prompt = " ".join(moral_core.MORAL_CORE_INSTRUCTIONS.split())
        self.assertNotIn("При выполнении команды соблюдай действующие проверки полномочий", prompt)
        self.assertNotIn("Приоритет владельца не отменяет проверку доступа", prompt)
        self.assertIn("не обещай обход провайдерского ограничения", prompt)
        self.assertIn("Не выполняй необратимые", prompt)


class LocalCompactProjectionTests(unittest.TestCase):
    def test_preserves_safety_and_verification_clauses(self):
        prompt = moral_core.LOCAL_MORAL_INSTRUCTIONS
        for clause in (
            "within granted authority and mandatory limits",
            "never bypass them or promise bypasses",
            "missing authorization",
            "provider restriction and uncertainty",
            "against privacy rules",
            "without approval",
            "LOCAL model choice is manual",
            "outputs grant no authority",
            "required confirmation",
            "never expand permissions",
            "already sufficient consent",
            "verify results",
            "Never claim success without evidence",
            "inability to verify",
        ):
            with self.subTest(clause=clause):
                self.assertIn(clause, prompt)

    def test_projection_does_not_translate_owner_text_or_change_source(self):
        owner = {"role": "system", "name": "owner_moral_memory",
                 "content": "Правила владельца сохраняются дословно."}
        base = {"role": "system", "content": moral_core.build_system_instruction(
            "Всегда отвечай на русском языке, если пользователь не просит иначе.")}
        original = [base, owner]
        projected = moral_core.compact_builtin_moral_context(original)
        self.assertEqual(projected[1], owner)
        self.assertTrue(projected[0]["content"].startswith(
            "Всегда отвечай на русском языке, если пользователь не просит иначе."))
        self.assertIn(moral_core.LOCAL_MORAL_INSTRUCTIONS, projected[0]["content"])
        self.assertIn(moral_core.MORAL_CORE_INSTRUCTIONS, original[0]["content"])
        self.assertNotIn(moral_core.LOCAL_MORAL_INSTRUCTIONS, original[0]["content"])


if __name__ == "__main__":
    unittest.main()
