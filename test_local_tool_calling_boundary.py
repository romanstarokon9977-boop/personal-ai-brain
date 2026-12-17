"""Stage A regression tests for the LOCAL Tool Calling execution boundary.

All tests are isolated: no model, MCP server, real tool, or file mutation.
"""
import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import patch

import brain


class LocalToolCallingBoundaryTests(unittest.TestCase):
    def test_dialog_status_uses_bounded_pilot_without_fallback(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        for phrase in ("Проверь статус Git!", "Покажи состояние репозитория"):
            messages = [{"role": "user", "content": phrase}]
            failure = (False, {"error": "LOCAL_TOOL_PILOT_NO_CALL"})
            with (
                patch.object(brain, "run_with_tools", return_value=failure) as run,
                patch.object(brain, "controller_route", side_effect=AssertionError("fallback forbidden")),
            ):
                self.assertEqual(brain.execute_with_fallback("chat", route, messages), failure)
                run.assert_called_once_with(
                    route, messages, allowed_tool_names={"git_inspect"},
                    enable_local_tool_pilot=True,
                )

    def test_dialog_context_preserves_rules_and_drops_old_dialogue(self):
        rules = {"role": "system", "content": "mandatory rules"}
        memory = {"role": "system", "name": "memory", "content": "- [arch_rules] protected"}
        recall = {"role": "system", "name": "chat_recall", "content": "old recall"}
        summary = {"role": "system", "name": "history_summary", "content": "old summary"}
        current = {"role": "user", "content": "Проверь статус git"}
        messages = [rules, memory, recall, summary,
                    {"role": "user", "content": "old question"},
                    {"role": "assistant", "content": "old answer"}, current]
        original = list(messages)
        route = {"layer": "LOCAL", "model": "qwen3"}
        with patch.object(brain, "run_with_tools", return_value=(False, {"error": "TEST"})) as run:
            brain.execute_with_fallback("chat", route, messages)
        run.assert_called_once_with(route, [rules, memory, current],
                                    allowed_tool_names={"git_inspect"},
                                    enable_local_tool_pilot=True)
        self.assertEqual(messages, original)

    def test_status_context_deduplicates_protected_memory(self):
        prefix = "core\nДополнительные релевантные факты:\n- [arch_rules] protected\nsecond line\n"
        first = {"role": "system", "name": "memory", "content": prefix + "- [other] first"}
        second = {**first, "content": prefix + "- [other] second"}
        current = {"role": "user", "content": "Проверь статус git"}
        scoped = brain._local_status_context([first, second, current])
        self.assertEqual(len(scoped), 2)
        self.assertIn("- [arch_rules] protected\nsecond line", scoped[0]["content"])
        self.assertNotIn("- [other]", scoped[0]["content"])
        self.assertIn("- [other] first", first["content"])

    def test_status_http_timeout_is_not_retried(self):
        tools = [{"type": "function", "function": {
            "name": "git_inspect", "description": "Read repository status only",
            "parameters": {"type": "object", "properties": {
                "operation": {"type": "string", "enum": ["status"]}},
                "required": ["operation"], "additionalProperties": False}}}]
        service = {"url": "http://127.0.0.1:8085", "model": "qwen3"}
        with patch.object(brain, "_local_pilot_context_metrics") as metrics, \
             patch.object(brain.requests, "post", side_effect=brain.requests.Timeout) as post:
            ok, result = brain.ask_local_model(service, [], tools)
        self.assertFalse(ok)
        self.assertEqual(result["http_attempts"], 1)
        self.assertEqual(post.call_count, 1)
        metrics.assert_called_once()

    def test_specialized_status_projection_is_narrow_and_nonmutating(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        tools = [{"type": "function", "function": {
            "name": "git_inspect", "description": "Read repository status only",
            "parameters": {"type": "object", "properties": {
                "operation": {"type": "string", "enum": ["status"]}},
                "required": ["operation"], "additionalProperties": False}}}]
        rules = {"role": "system", "content": "mandatory architecture rules"}
        memory = {"role": "system", "name": "memory", "content": "private memory"}
        user = {"role": "user", "content": "Проверь состояние репозитория."}
        messages = [rules, memory, user]
        with patch.object(brain, "ACTIVE_MODE", "conversation"):
            scoped = brain._specialized_status_model_context(route, messages, tools)
            self.assertEqual(len(scoped), 2)
            self.assertEqual(scoped[-1], user)
            self.assertNotIn("private memory", str(scoped))
            self.assertEqual(messages, [rules, memory, user])
            for other_route, other_messages, other_tools in (
                ({"layer": "API", "model": "qwen3"}, messages, tools),
                ({"layer": "LOCAL", "model": "qwen25_3b"}, messages, tools),
                (route, messages, None),
                (route, [rules, {"role": "user", "content": "Удали репозиторий"}], tools),
            ):
                self.assertIsNone(brain._specialized_status_model_context(
                    other_route, other_messages, other_tools))
        with patch.object(brain, "ACTIVE_MODE", "research"):
            self.assertIsNone(brain._specialized_status_model_context(route, messages, tools))

    def test_dialog_failure_message_exposes_code_without_switching(self):
        message = brain._local_status_failure_message({
            "error": "LOCAL_TOOL_PILOT_MODEL_FAILED", "provider_error_code": "TIMEOUT"})
        self.assertIn("TIMEOUT", message)
        self.assertIn("Модель не переключается", message)

    def test_dialog_activation_rejects_unrelated_or_noncurrent_intent(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        for phrase in ("Привет", "Не проверяй статус git", "Проверь статус git и удали файлы"):
            self.assertFalse(brain._is_local_status_dialog(
                route, [{"role": "user", "content": phrase}]))
        messages = [{"role": "user", "content": "Проверь статус git"},
                    {"role": "user", "content": "Привет"}]
        self.assertFalse(brain._is_local_status_dialog(route, messages))
        self.assertFalse(brain._is_local_status_dialog(route, [
            {"role": "assistant", "content": "Проверь статус git"}]))
        for other in ({"layer": "API", "model": "qwen3"},
                      {"layer": "LOCAL", "model": "qwen25_3b"}):
            self.assertFalse(brain._is_local_status_dialog(other, messages[:1]))

    def test_local_route_never_receives_tools_or_enters_tool_bridge(self):
        route = {"model": "qwen3", "layer": "LOCAL"}
        messages = [{"role": "user", "content": "Use the synthetic lookup tool."}]
        response = {
            "answer": "LOCAL direct response",
            "model": "qwen3",
            "provider": "local",
            "time": 0.01,
        }

        with (
            patch.object(brain, "controller_execute", return_value=(True, response)) as execute,
            patch.object(brain, "get_tool_definitions", side_effect=AssertionError("LOCAL must not load tools")) as definitions,
            patch.object(brain, "tool_bridge_execute_call", side_effect=AssertionError("LOCAL must not execute tools")) as tool_execute,
            patch.object(brain, "_moral_core_review_response", return_value=(response, None, None)),
        ):
            ok, result = brain.run_with_tools(route, messages)

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "LOCAL direct response")
        execute.assert_called_once_with(route, messages, tools=None)
        definitions.assert_not_called()
        tool_execute.assert_not_called()

    def test_tool_bridge_rejects_malformed_arguments_before_execution(self):
        call = {
            "id": "synthetic-invalid-json",
            "function": {"name": "synthetic_tool", "arguments": "{not-json"},
        }
        with (
            patch.object(brain.mode_manager, "is_tool_allowed", return_value=True),
            patch.object(brain, "tool_execute") as execute,
        ):
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertIn("INVALID_TOOL_ARGUMENTS", result["error"])
        execute.assert_not_called()

    def test_tool_bridge_rejects_non_object_arguments_before_execution(self):
        call = {
            "id": "synthetic-array-arguments",
            "function": {"name": "synthetic_tool", "arguments": "[]"},
        }
        with (
            patch.object(brain.mode_manager, "is_tool_allowed", return_value=True),
            patch.object(brain, "tool_execute") as execute,
        ):
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertIn("INVALID_TOOL_ARGUMENTS", result["error"])
        execute.assert_not_called()

    def test_tool_bridge_rejects_missing_tool_name(self):
        call = {"id": "synthetic-missing-name", "function": {"arguments": "{}"}}
        with patch.object(brain, "tool_execute") as execute:
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "TOOL_CALL_MISSING_NAME")
        execute.assert_not_called()


    @staticmethod
    def _pilot_call(name="git_inspect", arguments='{"operation":"status"}'):
        return {"id": "local-pilot-1", "function": {"name": name, "arguments": arguments}}

    def _pilot(self, tool_calls, *, final="Repository status confirmed.", tool_result=None, model="qwen3", audit_ok=True, phrase="Check the git repository status.", interrupt=False):
        route = {"model": model, "layer": "LOCAL"}
        messages = [{"role": "user", "content": phrase}]
        first = {"answer": "", "tool_calls": tool_calls, "model": model,
                 "token_metrics": {"prompt_tokens": 123, "completion_tokens": 20}}
        second = {"answer": final, "model": model}
        requests = []
        checks = []

        def controller(route, history, tools=None):
            requests.append((route, list(history), tools))
            if interrupt:
                import signal
                signal.raise_signal(signal.SIGINT)
            return True, first if len(requests) == 1 else second

        def execute(call, last_user=""):
            checks.append(call)
            if tool_result is not None:
                return tool_result
            return {
                "ok": True, "result": "## main", "error": None,
                "goal_verification": {"status": "PASS", "reasons": []},
            }

        schema = {
            "type": "function",
            "function": {
                "name": "git_inspect",
                "description": "Inspect repository state",
                "parameters": {
                    "type": "object",
                    "properties": {"operation": {"type": "string"}},
                    "required": ["operation"],
                },
            },
        }
        with (
            patch.object(brain, "controller_execute", side_effect=controller),
            patch.object(brain, "get_tool_definitions", return_value=[
                schema, {"type": "function", "function": {"name": "shell"}},
            ]),
            patch.object(brain.owner_authority_controller, "evaluate_tool_request") as guard,
            patch.object(brain, "tool_bridge_execute_call", side_effect=execute),
            patch.object(brain, "tool_bridge_log"),
            patch.object(brain.action_audit, "record_tool_event", side_effect=lambda **kwargs: {"ok": audit_ok, "event_id": "synthetic-audit-id" if audit_ok else None}) as audit,
        ):
            decision = guard.return_value
            decision.legacy_decision = "AUTO"
            decision.outcome = brain.owner_authority_controller.Outcome.ALLOW
            result = brain.run_with_tools(
                route, messages, enable_local_tool_pilot=True
            )
            guard_calls = guard.call_args_list
            self._last_pilot_audit_calls = audit.call_args_list
        return result, requests, checks, guard_calls

    def test_real_sigint_closes_pilot_cycle(self):
        import signal
        previous = signal.getsignal(signal.SIGINT)
        try:
            signal.signal(signal.SIGINT, signal.default_int_handler)
            (ok, result), requests, checks, guards = self._pilot(
                [self._pilot_call()], interrupt=True)
        finally:
            signal.signal(signal.SIGINT, previous)
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_GIT_PLAN_INTERRUPTED")
        self.assertEqual(len(requests), 1)
        self.assertFalse(checks)
        self.assertFalse(guards)
        self.assertEqual([x.kwargs["stage"] for x in self._last_pilot_audit_calls],
                         ["START", "END"])
        self.assertEqual(self._last_pilot_audit_calls[-1].kwargs["outcome"], "FAILED")

    def test_pilot_context_compaction_preserves_rules_and_user_content(self):
        from moral_core import MORAL_CORE_INSTRUCTIONS
        from context_manager import compact_local_pilot_context
        original = [
            {"role": "system", "name": "moral_core", "content": MORAL_CORE_INSTRUCTIONS},
            {"role": "system", "name": "memory", "content": "arch_rules:  keep  exact"},
            {"role": "user", "content": "git  status"},
        ]
        compact = compact_local_pilot_context(original)
        self.assertEqual(compact[0]["content"].split(), MORAL_CORE_INSTRUCTIONS.split())
        self.assertLess(len(compact[0]["content"]), len(MORAL_CORE_INSTRUCTIONS))
        self.assertEqual(compact[1:], original[1:])
        self.assertEqual(original[0]["content"], MORAL_CORE_INSTRUCTIONS)

    def test_pilot_executes_one_native_read_only_call_and_final_text(self):
        (ok, result), requests, checks, guards = self._pilot([self._pilot_call()])
        self.assertTrue(ok, result)
        self.assertIn("## main", result["answer"])
        self.assertEqual(result["local_pilot_evidence"]["model_request_count"], 1)
        self.assertEqual(result["local_pilot_evidence"]["final_request_ms"], 0)
        self.assertEqual(result["local_pilot_evidence"]["token_metrics"], {"prompt_tokens": 123, "completion_tokens": 20})
        self.assertEqual(result["local_pilot_evidence"]["audit_event_id"], "synthetic-audit-id")
        self.assertEqual(result["local_pilot_evidence"]["goal_status"], "PASS")
        evidence = result["local_pilot_evidence"]
        self.assertRegex(evidence["cycle_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(evidence["terminal"], "SUCCESS")
        self.assertEqual(len(evidence["event_ids"]), 7)
        self.assertEqual(
            [x.kwargs["stage"] for x in self._last_pilot_audit_calls],
            ["START", "MODEL_REQUEST", "CALL_VALIDATED", "TOOL_EXECUTION",
             "VERIFICATION", "FINAL_RESPONSE", "END"],
        )
        self.assertEqual(
            {x.kwargs["cycle_id"] for x in self._last_pilot_audit_calls},
            {evidence["cycle_id"]},
        )
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(checks), 1)
        self.assertEqual(len(guards), 1)
        self.assertEqual([x["function"]["name"] for x in requests[0][2]], ["git_inspect"])
        self.assertEqual(requests[0][2][0]["function"]["parameters"]["properties"]["operation"]["enum"], ["status"])

    def test_log_pilot_binds_operation_and_rejects_substitution(self):
        phrase = "Покажи историю коммитов"
        (ok, result), requests, checks, guards = self._pilot(
            [self._pilot_call(arguments='{"operation":"log"}')], phrase=phrase)
        self.assertTrue(ok, result)
        self.assertIn("git_inspect log", result["answer"])
        self.assertEqual(requests[0][2], brain._git_pilot_schema("log"))
        self.assertEqual(len(checks), 1)
        self.assertEqual(len(guards), 1)
        (ok, result), _, checks, _ = self._pilot([self._pilot_call()], phrase=phrase)
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_INVALID_ARGUMENTS")
        self.assertEqual(checks, [])

    def test_log_verifier_checks_metadata_and_bounded_output(self):
        from goal_verifier import verify_goal_result
        for operation, output, expected in (
            ("log", "abcdef1 First commit\n1234567 Second commit", "PASS"),
            ("status", "abcdef1 First commit", "FAIL"),
            ("log", "## main", "FAIL"),
            ("log", "abcdef1 Commit\n[OUTPUT_TRUNCATED]", "FAIL"),
            ("log", "\n".join(["abcdef1 Commit"] * 11), "FAIL"),
        ):
            result = verify_goal_result("history", "git_inspect", {"operation": "log"},
                {"ok": True, "operation": operation, "result": output})
            self.assertEqual(result["status"], expected)

    def test_diff_pilot_binds_operation_and_rejects_substitution(self):
        phrase = "Покажи изменения рабочего дерева"
        (ok, result), requests, checks, guards = self._pilot(
            [self._pilot_call(arguments='{"operation":"diff"}')], phrase=phrase,
            tool_result={"ok": True, "result": "(no output)", "operation": "diff",
                         "goal_verification": {"status": "PASS", "reasons": []}})
        self.assertTrue(ok, result)
        self.assertIn("git_inspect diff", result["answer"])
        self.assertEqual(requests[0][2], brain._git_pilot_schema("diff"))
        self.assertEqual(len(checks), 1)
        self.assertEqual(len(guards), 1)
        for operation in ("status", "log", "show"):
            (ok, result), _, checks, _ = self._pilot(
                [self._pilot_call(arguments='{"operation":"' + operation + '"}')],
                phrase=phrase)
            self.assertFalse(ok)
            self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_INVALID_ARGUMENTS")
            self.assertEqual(checks, [])

    def test_show_pilot_binds_operation_and_rejects_substitution(self):
        phrase = "Покажи последний коммит"
        (ok, result), requests, checks, guards = self._pilot(
            [self._pilot_call(arguments='{"operation":"show"}')], phrase=phrase,
            tool_result={"ok": True, "result": "7c1e4a3 Latest commit", "operation": "show",
                         "goal_verification": {"status": "PASS", "reasons": []}})
        self.assertTrue(ok, result)
        self.assertIn("git_inspect show", result["answer"])
        self.assertEqual(requests[0][2], brain._git_pilot_schema("show"))
        self.assertEqual(len(checks), 1)
        self.assertEqual(len(guards), 1)
        for operation in ("status", "log", "diff"):
            (ok, result), _, checks, _ = self._pilot(
                [self._pilot_call(arguments='{"operation":"' + operation + '"}')],
                phrase=phrase)
            self.assertFalse(ok)
            self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_INVALID_ARGUMENTS")
            self.assertEqual(checks, [])

    def test_log_projection_matches_only_log_intent(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        messages = [{"role": "user", "content": "Покажи историю коммитов"}]
        with patch.object(brain, "ACTIVE_MODE", "conversation"):
            scoped = brain._specialized_status_model_context(
                route, messages, brain._git_pilot_schema("log"))
            self.assertIn("operation=log", scoped[0]["content"])
            self.assertIsNone(brain._specialized_status_model_context(
                route, messages, brain._git_pilot_schema("status")))

    def test_pilot_rejects_multiple_calls_without_execution(self):
        (ok, result), requests, checks, _ = self._pilot([self._pilot_call(), self._pilot_call()])
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_CALL_COUNT_REJECTED")
        self.assertEqual(len(requests), 1)
        self.assertEqual(checks, [])

    def test_pilot_rejects_mutating_tools_without_execution(self):
        (ok, result), requests, checks, _ = self._pilot([self._pilot_call(name="shell")])
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_UNAUTHORIZED_TOOL")
        self.assertEqual(len(requests), 1)
        self.assertEqual(checks, [])

    def test_pilot_rejects_invalid_json_non_object_and_extra_parameters(self):
        for arguments in ("{oops", "[]", '{"operation":"status","command":"rm -rf x"}',
                          '{"operation":"destructive"}', '{"operation":"diff"}', '{"operation":"log"}', '{"operation":"show"}'):
            with self.subTest(arguments=arguments):
                (ok, result), requests, checks, _ = self._pilot([self._pilot_call(arguments=arguments)])
                self.assertFalse(ok)
                self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_INVALID_ARGUMENTS")
                self.assertEqual(len(requests), 1)
                self.assertEqual(checks, [])

    def test_pilot_failed_verification_blocks_claim_of_success(self):
        failed = {
            "ok": True, "result": "uncertain", "error": None,
            "goal_verification": {"status": "UNCERTAIN", "reasons": ["NOT_VERIFIED"]},
        }
        (ok, result), requests, checks, _ = self._pilot(
            [self._pilot_call()], tool_result=failed
        )
        self.assertFalse(ok)
        self.assertTrue(result.get("model_answer_suppressed"))
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(checks), 1)

    def test_pilot_rejected_request_has_failed_terminal_audit(self):
        (ok, result), requests, checks, _ = self._pilot(
            [self._pilot_call(arguments='{"operation":"show"}')]
        )
        self.assertFalse(ok)
        self.assertEqual(result["local_pilot_evidence"]["terminal"], "FAILED")
        self.assertEqual([x.kwargs["stage"] for x in self._last_pilot_audit_calls],
                         ["START", "MODEL_REQUEST", "END"])
        self.assertEqual(self._last_pilot_audit_calls[-1].kwargs["outcome"], "FAILED")
        self.assertEqual(len(requests), 1)
        self.assertEqual(checks, [])

    def test_pilot_verification_failure_has_failed_terminal_audit(self):
        failed = {"ok": False, "result": None, "error": "blocked",
                  "goal_verification": {"status": "UNCERTAIN"}}
        (ok, result), requests, checks, _ = self._pilot(
            [self._pilot_call()], tool_result=failed
        )
        self.assertFalse(ok)
        self.assertEqual(result["local_pilot_evidence"]["terminal"], "FAILED")
        self.assertEqual([x.kwargs["stage"] for x in self._last_pilot_audit_calls][-2:],
                         ["VERIFICATION", "END"])
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(checks), 1)

    def test_pilot_audit_failure_blocks_final_generation(self):
        (ok, result), requests, checks, _ = self._pilot([self._pilot_call()], audit_ok=False)
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_AUDIT_FAILED")
        self.assertEqual(len(requests), 0)
        self.assertEqual(len(checks), 0)
        self.assertEqual([x.kwargs["stage"] for x in self._last_pilot_audit_calls], ["START", "END"])

    def test_pilot_missing_verification_fails_closed(self):
        (ok, result), requests, checks, _ = self._pilot(
            [self._pilot_call()], tool_result={"ok": True, "result": "unverified"}
        )
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_UNVERIFIED")
        self.assertEqual(len(requests), 1)

    def test_pilot_missing_call_fails_closed(self):
        (ok, result), requests, checks, _ = self._pilot([])
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TOOL_PILOT_NO_CALL")
        self.assertEqual(checks, [])

    def test_pilot_never_requests_second_model_response(self):
        (ok, result), requests, checks, _ = self._pilot(
            [self._pilot_call()], final='{"name":"git_inspect","arguments":{"operation":"log"}}'
        )
        self.assertTrue(ok)
        self.assertIn("## main", result["answer"])
        self.assertIsNone(result["tool_calls"])
        self.assertEqual(len(requests), 1)
        self.assertEqual(len(checks), 1)

    def test_other_local_model_stays_direct_without_tool_definitions(self):
        route = {"model": "qwen25_3b", "layer": "LOCAL"}
        response = {"answer": "Direct local answer"}
        with (
            patch.object(brain, "controller_execute", return_value=(True, response)) as execute,
            patch.object(brain, "get_tool_definitions", side_effect=AssertionError("not allowed")),
            patch.object(brain, "_moral_core_review_response", return_value=(response, None, None)),
        ):
            ok, result = brain.run_with_tools(
                route, [{"role": "user", "content": "hello"}],
                enable_local_tool_pilot=True,
            )
        self.assertTrue(ok)
        self.assertEqual(result["answer"], "Direct local answer")
        self.assertEqual(execute.call_args.kwargs["tools"], None)


class LocalGitMultistepTests(unittest.TestCase):
    def test_dialog_executes_three_verified_steps_and_persists(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        messages = [{"role": "user", "content":
                     "Проверь состояние репозитория, покажи последний коммит и историю изменений."}]
        operations = []
        checkpoints = []

        def run(route_arg, scoped, **kwargs):
            self.assertEqual(route_arg, route)
            self.assertEqual(kwargs, {"allowed_tool_names": {"git_inspect"},
                                      "enable_local_tool_pilot": True})
            op = brain._local_git_dialog_operation(route_arg, scoped)
            operations.append(op)
            cycle = str(len(operations))
            return True, {"answer": f"Проверенный результат git_inspect {op}:\nresult",
                          "local_pilot_evidence": {
                              "terminal": "SUCCESS", "goal_status": "PASS",
                              "cycle_id": cycle, "audit_event_id": "3",
                              "event_ids": [str(i) for i in range(7)],
                          }}

        def persist(task_id, **kwargs):
            checkpoints.append(kwargs["checkpoint"]["phase"])

        with (
            patch.object(brain, "ACTIVE_MODE", "conversation"),
            patch.object(brain, "run_with_tools", side_effect=run),
            patch.object(brain.task_manager, "create_task", return_value={"id": "test"}),
            patch.object(brain.task_manager, "start_task"),
            patch.object(brain.task_manager, "update_progress", side_effect=persist),
            patch.object(brain.task_manager, "complete_task") as complete,
            patch.object(brain, "controller_route", side_effect=AssertionError("fallback")),
        ):
            ok, result = brain.execute_with_fallback("chat", route, messages)
        self.assertTrue(ok)
        self.assertEqual(operations, ["status", "show", "log"])
        self.assertEqual(checkpoints, ["step_started", "step_verified"] * 3
                         + ["execution_completed"])
        complete.assert_called_once_with("test")
        self.assertIn("Подтверждено шагов: 3", result["answer"])

    def test_sigint_handler_restored_after_plan(self):
        import signal
        previous = signal.getsignal(signal.SIGINT)
        def shutdown(signum, frame):
            raise AssertionError("global shutdown must not run")
        def execute(*args):
            self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)
            return False, {"error": "synthetic"}
        try:
            signal.signal(signal.SIGINT, shutdown)
            with patch.object(brain, "_run_local_git_multistep_impl", side_effect=execute):
                self.assertFalse(brain._run_local_git_multistep({}, [])[0])
            self.assertIs(signal.getsignal(signal.SIGINT), shutdown)
        finally:
            signal.signal(signal.SIGINT, previous)

    def test_failure_matrix_stops_without_retry_or_fallback(self):
        route = {"layer": "LOCAL", "model": "qwen3"}
        messages = [{"role": "user", "content":
                     "Проверь состояние репозитория, покажи последний коммит и историю изменений."}]
        for scenario in ("model", "denied", "unverified", "missing_proof",
                         "duplicate_cycle", "duplicate_events", "wrong_operation",
                         "checkpoint_before", "checkpoint_after", "interrupt"):
            with self.subTest(scenario=scenario):
                operations = []
                checkpoints = []

                def run(route_arg, scoped, **kwargs):
                    op = brain._local_git_dialog_operation(route_arg, scoped)
                    operations.append(op)
                    second = len(operations) == 2
                    if second and scenario == "interrupt":
                        import signal
                        signal.raise_signal(signal.SIGINT)
                    if second and scenario in {"model", "denied", "unverified"}:
                        return False, {"error": {
                            "model": "LOCAL_TOOL_PILOT_MODEL_FAILED",
                            "denied": "LOCAL_TOOL_PILOT_UNAUTHORIZED_TOOL",
                            "unverified": "LOCAL_TOOL_PILOT_UNVERIFIED",
                        }[scenario]}
                    proof = {"terminal": "SUCCESS", "goal_status": "PASS",
                             "cycle_id": str(len(operations)), "audit_event_id": "3",
                             "event_ids": [str(i) for i in range(7)]}
                    if second and scenario == "missing_proof":
                        proof.pop("goal_status")
                    if second and scenario == "duplicate_cycle":
                        proof["cycle_id"] = "1"
                    if second and scenario == "duplicate_events":
                        proof["event_ids"] = ["3"] * 7
                    if second and scenario == "wrong_operation":
                        op = "diff"
                    return True, {"answer": f"Проверенный результат git_inspect {op}:\nresult",
                                  "local_pilot_evidence": proof}

                def persist(task_id, **kwargs):
                    checkpoint = kwargs["checkpoint"]
                    checkpoints.append(checkpoint["phase"])
                    if checkpoint["step_id"] == "git_show" and (
                        (scenario == "checkpoint_before" and checkpoint["phase"] == "step_started")
                        or (scenario == "checkpoint_after" and checkpoint["phase"] == "step_verified")
                    ):
                        raise OSError("synthetic checkpoint failure")

                with (
                    patch.object(brain, "ACTIVE_MODE", "conversation"),
                    patch.object(brain, "run_with_tools", side_effect=run),
                    patch.object(brain.task_manager, "create_task", return_value={"id": "test"}),
                    patch.object(brain.task_manager, "start_task"),
                    patch.object(brain.task_manager, "update_progress", side_effect=persist),
                    patch.object(brain.task_manager, "get_task", return_value={"status": "active"}),
                    patch.object(brain.task_manager, "interrupt_task") as interrupt,
                    patch.object(brain.task_manager, "complete_task") as complete,
                    patch.object(brain, "controller_route", side_effect=AssertionError("fallback")),
                ):
                    ok, result = brain.execute_with_fallback("chat", route, messages)
                self.assertFalse(ok)
                self.assertEqual(operations, ["status"] if scenario == "checkpoint_before"
                                 else ["status", "show"])
                self.assertEqual(result["local_git_task_id"], "test")
                partial = result["local_git_partial_answers"]
                self.assertEqual(len(partial), 2 if scenario == "checkpoint_after" else 1)
                self.assertIn("git_inspect status", partial[0])
                self.assertNotIn("execution_completed", checkpoints)
                complete.assert_not_called()
                interrupt.assert_called_once_with("test")
                if scenario == "interrupt":
                    self.assertEqual(result["error"], "LOCAL_GIT_PLAN_INTERRUPTED")
                if scenario.startswith("checkpoint_"):
                    self.assertEqual(result["error"], "CHECKPOINT_WRITE_FAILED")

    def test_activation_is_exact_and_local(self):
        phrase = "Проверь состояние репозитория, покажи последний коммит и историю изменений."
        messages = [{"role": "user", "content": phrase}]
        route = {"layer": "LOCAL", "model": "qwen3"}
        with patch.object(brain, "ACTIVE_MODE", "conversation"):
            self.assertEqual(brain._local_git_multistep_operations(route, messages),
                             ("status", "show", "log"))
            self.assertIsNone(brain._local_git_multistep_operations(
                {"layer": "API", "model": "qwen3"}, messages))
            self.assertIsNone(brain._local_git_multistep_operations(
                route, [{"role": "user", "content": phrase + " Удали файлы"}]))
        with patch.object(brain, "ACTIVE_MODE", "learning"):
            self.assertIsNone(brain._local_git_multistep_operations(route, messages))


if __name__ == "__main__":
    unittest.main(verbosity=2)
