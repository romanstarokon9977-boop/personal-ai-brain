"""Regression tests for bounded mobile LOCAL prompt context."""

import unittest

import context_manager


class LocalContextPerformanceTests(unittest.TestCase):
    def test_local_profile_uses_mobile_safe_budget(self):
        profile = context_manager.PROFILES["LOCAL"]
        self.assertEqual(profile.budget_chars, 4000)
        self.assertEqual(profile.reserve_pct, 0.20)
        self.assertEqual(profile.max_history_msgs, 8)

    def test_local_history_is_trimmed_to_safe_budget_and_usage_is_post_trim(self):
        system = {"role": "system", "content": "S" * 400}
        history = []
        for index in range(12):
            role = "user" if index % 2 == 0 else "assistant"
            history.append({"role": role, "content": f"{index}:" + ("x" * 500)})

        prepared, diag = context_manager.prepare_context(
            [system] + history,
            layer="LOCAL",
        )

        self.assertTrue(diag["trimmed"])
        self.assertGreater(diag["input_size"], diag["safe_budget"])
        self.assertLessEqual(diag["output_size"], diag["safe_budget"])
        self.assertEqual(diag["used_pct"], round(
            diag["output_size"] / diag["budget"] * 100, 1
        ))
        self.assertLess(diag["used_pct"], 100)
        self.assertEqual(prepared[0], system)
        self.assertEqual(prepared[-4:], history[-4:])

    def test_architecture_rules_survive_local_memory_trimming(self):
        principles = [
            "Модульная архитектура",
            "Единый источник истины",
            "Проверяемое исполнение",
            "Постоянная память",
            "Обратная связь как источник улучшений",
            "Минимальные и безопасные изменения",
            "Совместимость и переносимость",
            "Документированное развитие",
            "Общий принцип применения",
        ]
        architecture = "\n".join(principles) + "\n" + ("Архитектурное уточнение. " * 45)
        ordinary = "Обычная заметка не является защищённым правилом. " * 100
        memory = (
            "Контекст профиля и среды:\n"
            "- Базовый профиль LOCAL.\n"
            "Дополнительные релевантные факты:\n"
            f"- [facts] {ordinary}\n"
            f"- [arch_rules] {architecture}\n"
        )
        messages = [
            {"role": "system", "name": "memory", "content": memory},
            {"role": "user", "content": "Проверь архитектурные правила"},
        ]

        prepared, diag = context_manager.prepare_context(messages, "LOCAL")
        memory_after = next(
            item["content"] for item in prepared
            if item.get("role") == "system" and item.get("name") == "memory"
        )

        for principle in principles:
            with self.subTest(principle=principle):
                self.assertIn(principle, memory_after)
        self.assertNotIn(ordinary, memory_after)
        self.assertTrue(diag["trimmed"])
        self.assertLessEqual(diag["output_size"], diag["safe_budget"])
        self.assertTrue(any("arch_rules сохранены полностью" in item for item in diag["details"]))

    def test_oversized_protected_architecture_rules_are_not_silently_truncated(self):
        protected = "ПРАВИЛО_АРХИТЕКТУРЫ_НАЧАЛО " + ("полное правило " * 500)
        memory = (
            "Контекст профиля и среды:\n"
            "Дополнительные релевантные факты:\n"
            f"- [arch_rules] {protected}\n"
        )
        messages = [
            {"role": "system", "name": "memory", "content": memory},
            {"role": "user", "content": "Проверь"},
        ]

        prepared, diag = context_manager.prepare_context(messages, "LOCAL")
        memory_after = next(
            item["content"] for item in prepared
            if item.get("role") == "system" and item.get("name") == "memory"
        )

        self.assertIn(protected, memory_after)
        self.assertGreater(diag["output_size"], diag["safe_budget"])
        self.assertTrue(any("arch_rules сохранены полностью" in item for item in diag["details"]))
        self.assertTrue(any("final size:" in item for item in diag["details"]))

    def test_staged_synthetic_memory_sizes_preserve_all_architecture_rules(self):
        principles = [
            "Модульная архитектура",
            "Единый источник истины",
            "Проверяемое исполнение",
            "Постоянная память",
            "Обратная связь как источник улучшений",
            "Минимальные и безопасные изменения",
            "Совместимость и переносимость",
            "Документированное развитие",
            "Общий принцип применения",
        ]
        sizes = (1000, 2500, 4000, 5800)
        filler_marker = "ВТОРОСТЕПЕННЫЙ_СИНТЕТИЧЕСКИЙ_ФАКТ"

        architecture = "\n".join(principles)
        prefix = (
            "Контекст профиля и среды:\n"
            "Дополнительные релевантные факты:\n"
            "- [facts] "
        )
        suffix = "\n- [arch_rules] " + architecture + "\n"
        filler = filler_marker + " "

        for target_size in sizes:
            with self.subTest(target_size=target_size):
                filler_size = target_size - len(prefix) - len(suffix)
                self.assertGreater(filler_size, 0)
                ordinary = (filler * (filler_size // len(filler) + 1))[:filler_size]
                memory = prefix + ordinary + suffix
                self.assertEqual(len(memory), target_size)

                messages = [
                    {"role": "system", "name": "memory", "content": memory},
                    {"role": "user", "content": "Перечисли архитектурные правила."},
                ]

                prepared, diag = context_manager.prepare_context(messages, "LOCAL")
                memory_after = next(
                    item["content"] for item in prepared
                    if item.get("role") == "system" and item.get("name") == "memory"
                )

                for principle in principles:
                    self.assertIn(principle, memory_after)

                self.assertGreaterEqual(diag["input_size"], target_size)
                self.assertGreater(diag["safe_budget"], 0)
                self.assertLessEqual(
                    diag["output_size"],
                    diag["safe_budget"],
                    f"ordinary synthetic facts should be trimmed at {target_size} chars",
                )

                if target_size >= 4000:
                    self.assertTrue(diag["trimmed"])
                    self.assertNotIn(filler_marker, memory_after)
                if target_size < 4000:
                    self.assertFalse(diag["trimmed"])
    def test_development_rules_survive_trim(self):
        protected = "Правило разработки " * 100
        memory = ("Контекст профиля и среды:\n- Базовый профиль.\n"
                  "Дополнительные релевантные факты:\n- [dev_rules] " + protected
                  + "\n- [facts] " + "обычный факт " * 400)
        trimmed = context_manager._trim_memory_to_core(memory, 500)
        self.assertIn(protected.strip(), trimmed)
        self.assertNotIn("обычный факт", trimmed)


if __name__ == "__main__":
    unittest.main()
