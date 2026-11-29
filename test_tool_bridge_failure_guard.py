import unittest
from unittest.mock import patch

import brain


class ToolBridgeFailureGuardTests(unittest.TestCase):
    def _run(self, tool_calls, tool_results, final_answer):
        model_call = {"count": 0}

        def fake_controller_execute(route, messages, tools=None):
            model_call["count"] += 1
            index = model_call["count"] - 1
            if index < len(tool_calls):
                return True, {
                    "answer": "",
                    "tool_calls": [tool_calls[index]],
                    "model": "test-model",
                    "provider": "test",
                    "time": 0.1,
                }
            return True, {
                "answer": final_answer,
                "model": "test-model",
                "provider": "test",
                "time": 0.1,
            }

        auto = brain.autonomy_controller.AutonomyResult(
            brain.autonomy_controller.AutonomyDecision.AUTO,
            "TEST_ALLOW",
            "git_inspect",
        )
        with (
            patch.object(brain, "controller_execute", side_effect=fake_controller_execute),
            patch.object(brain, "tool_bridge_execute_call", side_effect=tool_results),
            patch.object(
                brain,
                "get_tool_definitions",
                return_value=[{
                    "type": "function",
                    "function": {
                        "name": "git_inspect",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }],
            ),
            patch.object(brain.autonomy_controller, "decide", return_value=auto),
        ):
            return brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Проверь состояние репозитория"}],
            )

    @staticmethod
    def _call(operation, call_id):
        import json
        return {
            "id": call_id,
            "function": {
                "name": "git_inspect",
                "arguments": json.dumps({"operation": operation}),
            },
        }

    def test_failed_tool_cannot_be_overridden_by_success_claim(self):
        ok, result = self._run(
            [self._call("invalid", "call-fail")],
            [{
                "ok": False,
                "result": None,
                "error": "GIT_INSPECT_OPERATION_FAILED: INVALID_OPERATION",
                "error_code": "INVALID_OPERATION",
                "goal_verification": {
                    "status": "FAIL",
                    "reasons": [
                        "TOOL_EXECUTION_NOT_SUCCESSFUL",
                        "TOOL_ERROR_CODE:INVALID_OPERATION",
                    ],
                },
            }],
            "Операция успешно выполнена. Всё готово.",
        )

        self.assertTrue(ok)
        self.assertEqual(result["tool_execution_status"], "UNCERTAIN")
        self.assertTrue(result["model_answer_suppressed"])
        self.assertIn("НЕ УДАЛОСЬ ПРОВЕРИТЬ", result["answer"])
        self.assertNotIn("успешно выполнена", result["answer"].lower())
        self.assertEqual(result["tool_failure"]["error_code"], "INVALID_OPERATION")

    def test_user_denial_cannot_be_overridden_by_model_success_claim(self):
        ok, result = self._run(
            [self._call("status", "call-denied")],
            [{
                "ok": False,
                "result": None,
                "error": "USER_DENIED: пользователь не подтвердил выполнение инструмента",
                "goal_verification": {
                    "status": "FAIL",
                    "reasons": ["TOOL_EXECUTION_NOT_SUCCESSFUL"],
                },
            }],
            "Действие успешно выполнено.",
        )

        self.assertTrue(ok)
        self.assertEqual(result["tool_execution_status"], "BLOCKED_AUTH")
        self.assertIn("НЕ ВЫПОЛНЕНО", result["answer"])
        self.assertNotIn("успешно выполнено", result["answer"].lower())
        self.assertTrue(result["model_answer_suppressed"])

    def test_uncertain_goal_verification_is_not_reported_as_success(self):
        ok, result = self._run(
            [self._call("status", "call-uncertain")],
            [{
                "ok": True,
                "result": "## main",
                "error": None,
                "goal_verification": {
                    "status": "UNCERTAIN",
                    "reasons": ["INSUFFICIENT_EVIDENCE"],
                },
            }],
            "Все необходимые действия выполнены.",
        )

        self.assertTrue(ok)
        self.assertEqual(result["tool_execution_status"], "failed_or_unverified")
        self.assertTrue(result["model_answer_suppressed"])
        self.assertIn("UNCERTAIN", result["answer"])
        self.assertNotIn("Все необходимые действия выполнены", result["answer"])

    def test_self_improvement_report_read_only_result_reaches_final_answer(self):
        import json

        tool_call = {
            "id": "call-self-improvement-report",
            "type": "function",
            "function": {
                "name": "self_improvement_report",
                "arguments": json.dumps({}),
            },
        }
        report = {
            "schema_version": 1,
            "status": "WARNING",
            "checks": {"git": "OK"},
            "findings": [],
            "mutations_performed": False,
        }
        calls = {"count": 0}

        def fake_controller_execute(route, messages, tools=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return True, {
                    "answer": "",
                    "tool_calls": [tool_call],
                    "model": "test-model",
                    "provider": "test",
                    "time": 0.1,
                }
            return True, {
                "answer": "Отчёт самодиагностики получен. Настройки не изменялись.",
                "model": "test-model",
                "provider": "test",
                "time": 0.1,
            }

        def fake_tool_bridge_execute_call(call, last_user=""):
            result = {"ok": True, "result": report, "error": None, "tool": "self_improvement_report"}
            result["goal_verification"] = brain.goal_verifier.verify_goal_result(
                "Проверь механизмы Brain", "self_improvement_report", {}, result
            )
            return result

        with (
            patch.object(brain, "controller_execute", side_effect=fake_controller_execute),
            patch.object(brain, "tool_bridge_execute_call", side_effect=fake_tool_bridge_execute_call),
            patch.object(brain, "get_tool_definitions", return_value=[{
                "type": "function",
                "function": {"name": "self_improvement_report", "parameters": {"type": "object", "properties": {}}},
            }]),
            patch.object(brain, "tool_bridge_log"),
            patch.object(brain.action_audit, "record_tool_event", return_value={"ok": True}),
        ):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "Проверь механизмы Brain без изменений."}],
            )

        self.assertTrue(ok, result)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(result["answer"], "Отчёт самодиагностики получен. Настройки не изменялись.")
        self.assertNotIn("model_answer_suppressed", result)

    def test_tool_catalog_is_verified_through_live_tool_bridge(self):
        import json

        tool_call = {
            "id": "call-tool-catalog",
            "type": "function",
            "function": {
                "name": "tool_catalog",
                "arguments": json.dumps({}),
            },
        }
        calls = {"count": 0}
        final_text = "Каталог инструментов получен и проверен."

        def fake_controller_execute(route, messages, tools=None):
            calls["count"] += 1
            if calls["count"] == 1:
                return True, {
                    "answer": "",
                    "tool_calls": [tool_call],
                    "model": "test-model",
                    "provider": "test",
                    "time": 0.1,
                }
            return True, {
                "answer": final_text,
                "model": "test-model",
                "provider": "test",
                "time": 0.1,
            }

        with (
            patch.object(brain, "controller_execute", side_effect=fake_controller_execute),
            patch.object(brain.mcp_bridge, "mcp_is_alive", return_value=False),
            patch.object(brain.module_manager, "get_status", return_value="enabled"),
        ):
            ok, result = brain.run_with_tools(
                {"model": "test-model", "layer": "API"},
                [{
                    "role": "user",
                    "content": "Покажи каталог инструментов, риски и решения AUTO/CONFIRM/BLOCK",
                }],
            )

        self.assertTrue(ok, result)
        self.assertEqual(result.get("answer"), final_text)
        self.assertNotIn("model_answer_suppressed", result)
        self.assertEqual(calls["count"], 2)

    def test_later_verified_tool_success_allows_final_answer(self):
        ok, result = self._run(
            [
                self._call("invalid", "call-first"),
                self._call("status", "call-second"),
            ],
            [
                {
                    "ok": False,
                    "result": None,
                    "error": "INVALID_OPERATION",
                    "error_code": "INVALID_OPERATION",
                    "goal_verification": {
                        "status": "FAIL",
                        "reasons": ["TOOL_EXECUTION_NOT_SUCCESSFUL"],
                    },
                },
                {
                    "ok": True,
                    "result": "## main",
                    "error": None,
                    "goal_verification": {
                        "status": "PASS",
                        "reasons": ["READ_ONLY_STATE_CONFIRMED"],
                    },
                },
            ],
            "Состояние репозитория успешно проверено.",
        )

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "Состояние репозитория успешно проверено.")
        self.assertNotIn("model_answer_suppressed", result)


if __name__ == "__main__":
    unittest.main()
