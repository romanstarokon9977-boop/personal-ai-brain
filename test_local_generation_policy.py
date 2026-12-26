"""Pure policy and mocked dispatch regressions; no external network."""
import os
import unittest
from unittest.mock import MagicMock, patch

import requests
import local_generation_policy as policy

os.environ.setdefault("OPENROUTER_API_KEY", "ci-placeholder-not-a-secret")
import brain

PREFLIGHT = {"source": "server_template", "fits": True, "template_tokens": 440,
             "template_margin": 16, "token_budget": 1024}
BUDGET = {"window": 4096, "char_fits": True, "context_chars": 1000, "safe_budget": 3200}
SERVICE = {"url": "http://127.0.0.1:8085", "model": "synthetic",
           "_local_context_budget": BUDGET}


def messages(text):
    return [{"role": "user", "content": text}]


def response(content="ok", finish="stop"):
    r = MagicMock(status_code=200)
    r.json.return_value = {"choices": [{"message": {"content": content}, "finish_reason": finish}]}
    return r


class GenerationPolicyTests(unittest.TestCase):
    def test_tiers_and_timeouts(self):
        cases = [("Привет", 64), ("Ответь одним словом: готов", 32),
                 ("Сколько будет 12*8?", 512), ("Объясни подробно", 1024),
                 ("Составь план", 1536)]
        limits = []
        for query, expected in cases:
            with self.subTest(query=query):
                p = policy.choose_policy(messages(query), PREFLIGHT, 4096)
                self.assertTrue(p["fits"])
                self.assertEqual(p["max_tokens"], expected)
                self.assertGreaterEqual(p["read_timeout_s"], 120)
                self.assertLessEqual(p["read_timeout_s"], 1020)
                limits.append(p["read_timeout_s"])
        self.assertGreater(limits[-1], limits[2])
        self.assertGreater(limits[2], limits[0])

    def test_current_turn_not_previous_and_preserves_input(self):
        msgs = messages("Составь план") + [{"role": "assistant", "content": "answer"}] + messages("Привет")
        msgs.append({"role": "system", "content": "Keep owner rules"})
        before = [dict(m) for m in msgs]
        self.assertEqual(policy.choose_policy(msgs, PREFLIGHT, 4096)["tier"], "greeting")
        self.assertEqual(msgs, before)

    def test_structured_system_and_window_reserve(self):
        msgs = [{"role": "system", "content": "Return valid JSON"}] + messages("short")
        p = policy.choose_policy(msgs, PREFLIGHT, 800)
        self.assertEqual(p["tier"], "structured")
        self.assertEqual(p["max_tokens"], 280)
        self.assertFalse(policy.choose_policy(msgs, PREFLIGHT, 530)["fits"])

    def test_unmeasured_tool_and_invalid_inputs_keep_legacy(self):
        for report in (None, {**PREFLIGHT, "source": "character_fallback"},
                       {**PREFLIGHT, "template_tokens": True}, {**PREFLIGHT, "fits": False}):
            self.assertIsNone(policy.choose_policy(messages("Привет"), report, 4096))
        self.assertIsNone(policy.choose_policy(messages("Привет"), PREFLIGHT, 4096, tools=[{}]))
        self.assertIsNone(policy.choose_policy([{"role": "tool", "content": "result"}], PREFLIGHT, 4096))

    def test_dispatch_ceiling_and_timeout(self):
        with patch.object(brain.local_context_runtime, "count_prompt_tokens", return_value=440), \
                patch.object(brain.requests, "post", return_value=response()) as post:
            ok, result = brain.ask_local_model(SERVICE, messages("Привет"))
        self.assertTrue(ok)
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 64)
        self.assertEqual(post.call_args.kwargs["timeout"], result["local_generation"]["read_timeout_s"])
        post.assert_called_once()

    def test_truncated_answer_not_success(self):
        with patch.object(brain.local_context_runtime, "count_prompt_tokens", return_value=440), \
                patch.object(brain.requests, "post", return_value=response("partial", "length")) as post:
            ok, result = brain.ask_local_model(SERVICE, messages("Привет"))
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_GENERATION_LIMIT_REACHED")
        self.assertEqual(result["local_partial_answer"], "partial")
        self.assertNotIn("answer", result)
        post.assert_called_once()

    def test_managed_timeout_and_connection_failure_do_not_retry(self):
        for exc in (requests.Timeout("test"), requests.ConnectionError("test")):
            with self.subTest(exc=type(exc).__name__), \
                    patch.object(brain.local_context_runtime, "count_prompt_tokens", return_value=440), \
                    patch.object(brain.requests, "post", side_effect=exc) as post:
                ok, result = brain.ask_local_model(SERVICE, messages("Привет"))
                self.assertFalse(ok)
                self.assertEqual(result["http_attempts"], 1)
                post.assert_called_once()

    def test_unmanaged_request_keeps_existing_contract(self):
        with patch.object(brain.requests, "post", return_value=response()) as post:
            ok, result = brain.ask_local_model({"url": "http://127.0.0.1:9999", "model": "test"}, messages("Привет"))
        self.assertTrue(ok)
        self.assertNotIn("max_tokens", post.call_args.kwargs["json"])
        self.assertEqual(post.call_args.kwargs["timeout"], brain.LOCAL_MODEL_RESPONSE_TIMEOUT)


class LocalRecoveryTests(unittest.TestCase):
    def test_recovery_only_for_owned_exited_process_with_cooldown(self):
        service = brain.LOCAL_MODEL_SERVICES["qwen3"]
        proc = MagicMock()
        proc.poll.return_value = 1
        with patch.dict(brain.LOCAL_SERVER_PROCESSES, {"qwen3": proc}, clear=True), \
                patch.dict(brain._LOCAL_RECOVERY_AT, {}, clear=True), \
                patch.object(brain.time, "monotonic", side_effect=[100, 101, 221]), \
                patch.object(brain, "start_local_server", return_value=True) as start:
            self.assertTrue(brain.recover_dead_local_server("qwen3", service))
            self.assertFalse(brain.recover_dead_local_server("qwen3", service))
            self.assertTrue(brain.recover_dead_local_server("qwen3", service))
            self.assertEqual(start.call_count, 2)

    def test_no_recovery_for_live_unknown_or_unowned_process(self):
        service = brain.LOCAL_MODEL_SERVICES["qwen3"]
        proc = MagicMock()
        proc.poll.return_value = None
        with patch.dict(brain.LOCAL_SERVER_PROCESSES, {"qwen3": proc}, clear=True), \
                patch.object(brain, "start_local_server") as start:
            self.assertFalse(brain.recover_dead_local_server("qwen3", service))
            proc.poll.return_value = 1
            self.assertFalse(brain.recover_dead_local_server("qwen3", {**service, "url": "https://outside.invalid"}))
            brain.LOCAL_SERVER_PROCESSES.clear()
            self.assertFalse(brain.recover_dead_local_server("qwen3", service))
            start.assert_not_called()

    def test_adaptive_failure_does_not_route_again_even_with_auto_lock(self):
        route = {"model": "qwen3", "layer": "LOCAL"}
        result = {"error": "LOCAL_GENERATION_LIMIT_REACHED", "local_generation": {"max_tokens": 64}}
        with patch.dict(brain.state, {"model_lock": "qwen3", "model_lock_type": "AUTO",
                                     "model_lock_layer": "LOCAL"}, clear=False), \
                patch.object(brain, "run_with_tools", return_value=(False, result)) as run, \
                patch.object(brain, "controller_route") as router, \
                patch.object(brain, "_local_git_multistep_operations", return_value=[]), \
                patch.object(brain, "_is_local_status_dialog", return_value=False):
            ok, actual = brain._execute_with_fallback_impl("general", route, messages("test"))
            self.assertFalse(ok)
            self.assertEqual(actual, result)
            run.assert_called_once()
            router.assert_not_called()


if __name__ == "__main__":
    unittest.main()
