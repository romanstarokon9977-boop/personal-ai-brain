import unittest
from unittest.mock import Mock

import planner


class PlannerValidationTests(unittest.TestCase):
    def setUp(self):
        self.raw_steps = [
            {
                "id": "step_build",
                "title": "Сборка",
                "description": "Собрать итоговый результат",
                "depends_on": ["step_prepare"],
                "acceptance_criteria": ["Артефакт создан", "Проверка пройдена"],
            },
            {
                "id": "step_prepare",
                "title": "Подготовка",
                "description": "Подготовить входные данные",
                "depends_on": [],
                "acceptance_criteria": ["Входные данные проверены"],
            },
        ]

    def test_format_saved_plan_does_not_claim_unexecuted(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        self.assertIn("Шаги не выполнялись", planner.format_plan(plan))
        for status in ("in_progress", "completed"):
            plan["steps"][0]["status"] = status
            self.assertNotIn("Шаги не выполнялись", planner.format_plan(plan))
        for step in plan["steps"]:
            step["status"] = "completed"
        plan["status"] = "completed"
        self.assertIn("Статус: completed", planner.format_plan(plan))
        self.assertNotIn("Шаги не выполнялись", planner.format_plan(plan))

    def test_topological_order_respects_dependencies(self):
        plan = planner.validate_plan("Создать результат", self.raw_steps)
        self.assertEqual(
            [step["id"] for step in plan["steps"]],
            ["step_prepare", "step_build"],
        )

    def test_independent_steps_have_canonical_order(self):
        raw = [
            {
                "id": "step_zeta",
                "title": "Zeta",
                "description": "Независимый шаг Z",
                "depends_on": [],
                "acceptance_criteria": ["Результат Z проверен"],
            },
            {
                "id": "step_alpha",
                "title": "Alpha",
                "description": "Независимый шаг A",
                "depends_on": [],
                "acceptance_criteria": ["Результат A проверен"],
            },
            {
                "id": "step_beta",
                "title": "Beta",
                "description": "Независимый шаг B",
                "depends_on": [],
                "acceptance_criteria": ["Результат B проверен"],
            },
        ]
        plan = planner.validate_plan("Цель", raw)
        self.assertEqual(
            [step["id"] for step in plan["steps"]],
            ["step_alpha", "step_beta", "step_zeta"],
        )

    def test_topological_order_is_independent_of_input_order(self):
        raw = [
            {
                "id": "step_zeta",
                "title": "Zeta",
                "description": "Зависит от alpha",
                "depends_on": ["step_alpha"],
                "acceptance_criteria": ["Z завершён"],
            },
            {
                "id": "step_beta",
                "title": "Beta",
                "description": "Независимый шаг",
                "depends_on": [],
                "acceptance_criteria": ["B завершён"],
            },
            {
                "id": "step_alpha",
                "title": "Alpha",
                "description": "Базовый шаг",
                "depends_on": [],
                "acceptance_criteria": ["A завершён"],
            },
        ]
        first = planner.validate_plan("Цель", raw)
        second = planner.validate_plan("Цель", list(reversed(raw)))
        first_ids = [step["id"] for step in first["steps"]]
        second_ids = [step["id"] for step in second["steps"]]
        self.assertEqual(first_ids, second_ids)
        self.assertEqual(first_ids, ["step_alpha", "step_beta", "step_zeta"])

    def test_ready_queue_is_reordered_after_new_step_becomes_ready(self):
        raw = [
            {
                "id": "step_zeta",
                "title": "Zeta",
                "description": "Независимый шаг",
                "depends_on": [],
                "acceptance_criteria": ["Z завершён"],
            },
            {
                "id": "step_alpha",
                "title": "Alpha",
                "description": "Базовый шаг",
                "depends_on": [],
                "acceptance_criteria": ["A завершён"],
            },
            {
                "id": "step_beta",
                "title": "Beta",
                "description": "Зависит от alpha",
                "depends_on": ["step_alpha"],
                "acceptance_criteria": ["B завершён"],
            },
        ]
        plan = planner.validate_plan("Цель", raw)
        self.assertEqual(
            [step["id"] for step in plan["steps"]],
            ["step_alpha", "step_beta", "step_zeta"],
        )

    def test_planner_prompt_prioritizes_existing_brain_architecture(self):
        prompt = planner.PLAN_SYSTEM_PROMPT
        self.assertIn("Memory Core", prompt)
        self.assertIn("Context Manager", prompt)
        self.assertIn("Tool Bridge", prompt)
        self.assertIn("Verifier", prompt)
        self.assertIn("не предлагай новую векторную БД", prompt)
        self.assertIn("владелец проекта утверждает", prompt)

    def test_generation_passes_architecture_constraints_to_model(self):
        response = {
            "answer": (
                '{"steps":[{"id":"step_1","title":"Анализ",'
                '"description":"Изучить существующие компоненты",'
                '"depends_on":[],"acceptance_criteria":["Составлен аудит"]}]}'
            )
        }
        callback = Mock(return_value=(True, response))
        result = planner.generate_plan("Аудит Brain", callback, "test-model")
        self.assertTrue(result["ok"])
        messages = callback.call_args.args[1]
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("Memory Core", messages[0]["content"])
        self.assertIn("не предлагай новую векторную БД", messages[0]["content"])

    def test_missing_dependency_is_rejected(self):
        raw = [dict(self.raw_steps[0], depends_on=["unknown"])]
        with self.assertRaises(planner.PlanValidationError):
            planner.validate_plan("Цель", raw)

    def test_cycle_is_rejected(self):
        raw = [
            dict(self.raw_steps[0], depends_on=["step_prepare"]),
            dict(self.raw_steps[1], depends_on=["step_build"]),
        ]
        with self.assertRaises(planner.PlanValidationError):
            planner.validate_plan("Цель", raw)

    def test_duplicate_ids_are_rejected(self):
        raw = [self.raw_steps[0], dict(self.raw_steps[1], id="step_build")]
        with self.assertRaises(planner.PlanValidationError):
            planner.validate_plan("Цель", raw)

    def test_missing_acceptance_criteria_is_rejected(self):
        raw = [dict(self.raw_steps[0], acceptance_criteria=[])]
        with self.assertRaises(planner.PlanValidationError):
            planner.validate_plan("Цель", raw)

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(planner.PlanValidationError):
            planner.parse_plan_response("not json", "Цель")

    def test_fenced_json_is_parsed(self):
        payload = {
            "steps": [{
                "id": "step_1",
                "title": "Анализ",
                "description": "Проверить исходные данные",
                "depends_on": [],
                "acceptance_criteria": ["Отчёт содержит вывод"],
            }]
        }
        plan = planner.parse_plan_response(
            "```json\n" + __import__("json").dumps(payload, ensure_ascii=False)
            + "\n```",
            "Проверить данные",
        )
        self.assertEqual(plan["steps"][0]["id"], "step_1")

    def test_generation_uses_callback_and_returns_validated_plan(self):
        response = {
            "answer": (
                '{"steps":[{"id":"step_1","title":"Анализ",'
                '"description":"Изучить входные данные","depends_on":[],'
                '"acceptance_criteria":["Составлен перечень требований"]}]}'
            )
        }
        callback = Mock(return_value=(True, response))
        result = planner.generate_plan("Изучить проект", callback, "test-model")
        self.assertTrue(result["ok"])
        self.assertEqual(result["plan"]["goal"], "Изучить проект")
        callback.assert_called_once()

    def test_generation_does_not_silently_create_fallback_plan(self):
        callback = Mock(return_value=(True, {"answer": "не JSON"}))
        result = planner.generate_plan(
            "Сложная задача", callback, "test-model", max_attempts=1
        )
        self.assertFalse(result["ok"])
        self.assertIsNone(result["plan"])
        self.assertIn("INVALID_PLAN", result["error"])

    def test_only_ready_steps_are_returned(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        self.assertEqual(
            [step["id"] for step in planner.get_ready_steps(plan)],
            ["step_prepare"],
        )

    def test_step_cannot_start_before_dependencies(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        with self.assertRaises(planner.PlanValidationError):
            planner.start_step(plan, "step_build")

    def test_step_completion_requires_all_criteria_and_evidence(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        planner.start_step(plan, "step_prepare")
        with self.assertRaises(planner.PlanValidationError):
            planner.complete_step(
                plan,
                "step_prepare",
                {"AC1": {"passed": True, "evidence": ""}},
            )
        planner.complete_step(
            plan,
            "step_prepare",
            {"AC1": {"passed": True, "evidence": "Проверка входных данных: PASS"}},
        )
        self.assertEqual(plan["steps"][0]["status"], "completed")
        self.assertEqual(
            [step["id"] for step in planner.get_ready_steps(plan)],
            ["step_build"],
        )

    def test_plan_becomes_completed_only_after_every_step(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        planner.start_step(plan, "step_prepare")
        planner.complete_step(
            plan, "step_prepare",
            {"AC1": {"passed": True, "evidence": "Подтверждение"}},
        )
        planner.start_step(plan, "step_build")
        planner.complete_step(
            plan, "step_build",
            {
                "AC1": {"passed": True, "evidence": "Артефакт существует"},
                "AC2": {"passed": True, "evidence": "Тесты: PASS"},
            },
        )
        self.assertEqual(plan["status"], "completed")

    def test_unknown_or_extra_criterion_result_is_rejected(self):
        plan = planner.validate_plan("Цель", self.raw_steps)
        planner.start_step(plan, "step_prepare")
        with self.assertRaises(planner.PlanValidationError):
            planner.complete_step(
                plan, "step_prepare",
                {
                    "AC1": {"passed": True, "evidence": "Есть"},
                    "AC2": {"passed": True, "evidence": "Лишнее"},
                },
            )


class LocalGitPlanTests(unittest.TestCase):
    def test_preserves_authorized_order_and_dependencies(self):
        operations = ["status", "show", "log", "diff"]
        plan = planner.build_local_git_plan("Inspect repository", operations)
        steps = plan["steps"]
        self.assertEqual([s["id"] for s in steps],
                         ["git_" + op for op in operations])
        self.assertEqual([s["depends_on"] for s in steps],
                         [[], ["git_status"], ["git_show"], ["git_log"]])
        self.assertEqual(plan["status"], "pending")
        for step, operation in zip(steps, operations):
            self.assertEqual(step["status"], "pending")
            self.assertEqual(step["evidence"], {})
            self.assertEqual(step["acceptance_criteria"], [{
                "id": "AC1",
                "description": f"Goal Verifier PASS for git_inspect {operation}",
            }])
        self.assertEqual([s["id"] for s in planner.get_ready_steps(plan)],
                         ["git_status"])
        with self.assertRaises(planner.PlanValidationError):
            planner.start_step(plan, "git_show")

    def test_two_operations_in_reverse_lexical_order(self):
        plan = planner.build_local_git_plan("Inspect", ("show", "diff"))
        self.assertEqual([s["id"] for s in plan["steps"]],
                         ["git_show", "git_diff"])

    def test_rejects_invalid_operations(self):
        for operations in (None, "status", [], ["status"],
                           ["status", "status"], ["status", "push"],
                           ["status", "show HEAD~1"], ["status", {}],
                           ["status", "show", "log", "diff", "status"]):
            with self.subTest(operations=operations):
                with self.assertRaises(planner.PlanValidationError):
                    planner.build_local_git_plan("Inspect", operations)

    def test_rejects_empty_goal(self):
        with self.assertRaises(planner.PlanValidationError):
            planner.build_local_git_plan(" ", ["status", "show"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
