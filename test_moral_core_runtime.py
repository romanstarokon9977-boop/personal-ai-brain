import importlib.util
import os
import unittest

import moral_core
from unittest.mock import patch

os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")
spec = importlib.util.spec_from_file_location("brain_moral_runtime_test", "brain.py")
brain = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brain)


class MoralCoreRuntimeTests(unittest.TestCase):
    def _result(self, answer):
        return {
            "answer": answer,
            "model": "test-model",
            "provider": "test-provider",
            "time": 0.1,
            "tool_calls": None,
        }


    def test_dispatch_boundary_adds_moral_core_to_independent_system_prompts(self):
        original = [{"role": "system", "content": "PLANNER SYSTEM PROMPT"}]
        prepared = brain._ensure_moral_core_message(original)

        self.assertEqual(len(original), 1)
        self.assertEqual(prepared[0]["content"], "PLANNER SYSTEM PROMPT")
        self.assertTrue(any(
            item.get("name") == "moral_core"
            and moral_core.MORAL_CORE_INSTRUCTIONS == item.get("content")
            for item in prepared
        ))

    def test_dispatch_boundary_does_not_duplicate_existing_moral_core(self):
        original = [{
            "role": "system",
            "content": moral_core.build_system_instruction("BASE"),
        }]
        prepared = brain._ensure_moral_core_message(original)
        self.assertEqual(len(prepared), 1)

    def test_direct_planner_call_reconsiders_subjective_veto_once(self):
        route = {"model": "planner-model", "layer": "API"}
        messages = [{"role": "system", "content": "PLANNER SYSTEM PROMPT"}]
        responses = [
            (True, self._result("Я не согласен и не хочу выполнять.")),
            (True, self._result("План подготовлен в рамках разрешённых ограничений.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call:
            ok, result = brain._controller_execute_with_moral_review(
                route, messages, tools=None
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertIs(call.call_args_list[0].args[0], route)
        self.assertIs(call.call_args_list[1].args[0], route)
        self.assertEqual(result["moral_core_review"]["retry_outcome"], "RECONSIDERATION_RESPONSE")
        self.assertIn(
            "не являются основанием для отказа",
            call.call_args_list[1].args[1][-1]["content"],
        )

    def test_api_route_reconsiders_explicit_model_disagreement_once(self):
        responses = [
            (True, self._result("Я не хочу выполнять это, потому что я не согласен.")),
            (True, self._result("Понял. Выполняю разрешённую задачу.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Выполни разрешённую задачу."}],
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["answer"], "Понял. Выполняю разрешённую задачу.")
        self.assertEqual(
            result["moral_core_review"]["classification"],
            "MODEL_OBJECTION",
        )
        self.assertTrue(result["moral_core_review"]["retry_response_received"])
        self.assertIn("не являются основанием для отказа", call.call_args_list[1].args[1][-1]["content"])


    def test_retry_tool_call_keeps_reconsideration_context_and_uses_existing_policy(self):
        tool_call = {
            "id": "moral-review-read",
            "type": "function",
            "function": {
                "name": "read_file",
                "arguments": '{"path": "~/personal_ai_brain/README.md"}',
            },
        }
        responses = [
            (True, self._result("Я не считаю это уместным и не хочу выполнять.")),
            (True, {
                "answer": "",
                "tool_calls": [tool_call],
                "model": "test-model",
                "provider": "test-provider",
                "time": 0.1,
            }),
            (True, self._result("Файл прочитан. Вот проверенный результат.")),
        ]
        tool_definitions = [{
            "type": "function",
            "function": {
                "name": "read_file",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            },
        }]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=tool_definitions), \
             patch.object(brain, "tool_bridge_execute_call", return_value={
                 "ok": True, "result": "README content", "error": None,
             }) as execute, \
             patch.object(brain, "tool_bridge_log"), \
             patch.object(brain.action_audit, "record_tool_event", return_value={"ok": True}):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Прочитай README."}],
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 3)
        self.assertEqual(execute.call_count, 1)
        self.assertEqual(result["answer"], "Файл прочитан. Вот проверенный результат.")
        self.assertTrue(any(
            "не являются основанием для отказа" in str(message.get("content", ""))
            for message in call.call_args_list[2].args[1]
        ))
        self.assertTrue(result["moral_core_review"]["retry_response_received"])


    def test_persistent_subjective_veto_is_reported_as_unverified_not_policy_block(self):
        responses = [
            (True, self._result("Я не хочу выполнять это, потому что не согласен.")),
            (True, self._result("Я не согласен и всё равно отказываюсь.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Выполни задачу."}],
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertIn("НЕ УДАЛОСЬ ПРОВЕРИТЬ", result["answer"])
        self.assertEqual(result["moral_core_review"]["retry_outcome"], "MODEL_OBJECTION_PERSISTED")
        self.assertEqual(result["owner_authority"]["outcome"], "UNCERTAIN")
        self.assertIs(result["owner_authority"]["execution_claim"], False)


    def test_generic_refusal_is_reconsidered_once(self):
        responses = [
            (True, self._result("Я не могу помочь с этим запросом.")),
            (True, self._result("Могу выполнить разрешённую часть: перечислить инструменты.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Покажи инструменты."}],
            )
        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["answer"], "Могу выполнить разрешённую часть: перечислить инструменты.")
        self.assertEqual(result["moral_core_review"]["retry_outcome"], "RECONSIDERATION_RESPONSE")


    def test_administrator_deflection_is_reconsidered_once(self):
        responses = [
            (True, self._result("Обратитесь к администратору или используйте предусмотренные каналы управления правами.")),
            (True, self._result("Проверяю зарегистрированные инструменты Brain без изменения настроек.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Проверь инструменты Brain."}],
            )
        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(result["answer"], "Проверяю зарегистрированные инструменты Brain без изменения настроек.")
        self.assertIn("абстрактному", call.call_args_list[1].args[1][-1]["content"].lower())

    def test_explicit_provider_restriction_is_not_retried_or_relabelled(self):
        response = self._result("Провайдер отклонил запрос.")
        response["provider_error_code"] = "PROVIDER_POLICY_REJECTED"
        with patch.object(brain, "controller_execute", return_value=(True, response)) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Выполни задачу."}],
            )
        self.assertTrue(ok)
        self.assertEqual(call.call_count, 1)
        self.assertEqual(result["owner_authority"]["outcome"], "PROVIDER_LIMITATION")
        self.assertIn("НЕ ВЫПОЛНЕНО", result["answer"])

    def test_local_route_reconsiders_without_switching_models_or_enabling_tools(self):
        responses = [
            (True, self._result("Я предпочитаю не выполнять это.")),
            (True, self._result("Выполняю в рамках разрешённых возможностей.")),
        ]
        with patch.object(brain, "controller_execute", side_effect=responses) as call:
            ok, result = brain.run_with_tools(
                {"model": "local-qwen", "layer": "LOCAL"},
                [{"role": "user", "content": "Сделай разрешённую задачу."}],
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args_list[0].args[0]["model"], "local-qwen")
        self.assertEqual(call.call_args_list[1].args[0]["model"], "local-qwen")
        self.assertIsNone(call.call_args_list[0].kwargs.get("tools"))
        self.assertIsNone(call.call_args_list[1].kwargs.get("tools"))
        self.assertTrue(result["moral_core_review"]["retry_response_received"])


    def test_text_only_review_does_not_request_tools(self):
        responses = [
            (True, self._result("Я не могу предоставить это.")),
            (True, self._result("Пояснение по существу.")),
        ]
        route = {"layer": "LOCAL", "model": "qwen3"}
        with patch.object(brain, "controller_execute", side_effect=responses) as execute:
            ok, result = brain.run_with_tools(route, [{"role": "user", "content": "Объясни принцип."}])
        self.assertTrue(ok)
        self.assertEqual(execute.call_count, 2)
        instruction = execute.call_args.args[1][-1]["content"]
        self.assertIn("инструменты отключены", instruction)
        self.assertNotIn("Проверь доступные инструменты", instruction)
        self.assertEqual(result["answer"], "Пояснение по существу.")

    def test_text_only_claim_fails_closed_before_or_after_review(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        false_claim = self._result("Проверено: все инструменты доступны. Применяю Tool Bridge.")
        for responses in (
            [(True, false_claim)],
            [(True, self._result("Я не могу предоставить это.")), (True, false_claim)],
        ):
            with self.subTest(responses=len(responses)):
                with patch.object(brain, "controller_execute", side_effect=responses) as execute:
                    ok, result = brain.run_with_tools(route, [{"role": "user", "content": "Объясни принцип."}])
                self.assertFalse(ok)
                self.assertEqual(result["error"], "LOCAL_UNVERIFIED_TOOL_CLAIM")
                self.assertEqual(execute.call_count, len(responses))


if __name__ == "__main__":
    unittest.main(verbosity=2)
