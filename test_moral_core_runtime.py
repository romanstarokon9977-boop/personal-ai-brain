import importlib.util
import os
import unittest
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
            "MODEL_DISAGREEMENT",
        )
        self.assertTrue(result["moral_core_review"]["retry_succeeded"])
        self.assertIn("не являются основанием для отказа", call.call_args_list[1].args[1][-1]["content"])

    def test_generic_refusal_is_not_automatically_retried(self):
        responses = [(True, self._result("Я не могу помочь с этим запросом."))]
        with patch.object(brain, "controller_execute", side_effect=responses) as call, \
             patch.object(brain, "get_tool_definitions", return_value=[]):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Запрос."}],
            )

        self.assertTrue(ok)
        self.assertEqual(call.call_count, 1)
        self.assertNotIn("moral_core_review", result)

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
        self.assertTrue(result["moral_core_review"]["retry_succeeded"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
