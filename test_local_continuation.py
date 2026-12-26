"""Regression coverage for bounded guidance and one-shot private continuation."""
import os
import unittest
from unittest.mock import patch, MagicMock

os.environ.setdefault("OPENROUTER_API_KEY", "ci-placeholder-not-a-secret")
import brain
import local_continuation as continuation
import local_context_runtime as context
import local_generation_policy as policy
from test_local_generation_policy import BUDGET, SERVICE, response


QUESTION = "Объясни подробно"
PARTIAL = "Первая часть ответа. Незавершённая мысль"
MESSAGES = [
    {"role": "system", "content": brain.moral_core.local_public_prefix()},
    {"role": "system", "name": "memory", "content": "synthetic private context"},
    {"role": "user", "content": QUESTION},
]
TRUNCATED = {
    "error": "LOCAL_GENERATION_LIMIT_REACHED",
    "local_generation": {"tier": "extended"},
    "local_partial_answer": PARTIAL,
}
LOCK = {"model_lock_layer": "LOCAL", "model_lock": "qwen3", "model_lock_type": "MANUAL"}
ROUTE = {"layer": "LOCAL", "model": "qwen3"}


def make_pending():
    with continuation.capture_turn() as collected:
        continuation.capture_failure("qwen3", MESSAGES, TRUNCATED)
    return continuation.bind_pending(collected, "chat-a", "qwen3", QUESTION, TRUNCATED)


class ContinuationStateTests(unittest.TestCase):
    def test_direct_commands_only(self):
        for text in ("Продолжи незавершённый ответ.", "local continue",
                     "Продолжить незавершенный ответ"):
            self.assertTrue(continuation.command_intent(text))
        for text in ("Продолжай", "Умножь предыдущий результат на 2",
                     "Напиши команду local continue",
                     "Продолжи незавершённый ответ и отправь его"):
            self.assertFalse(continuation.command_intent(text))

    def test_capture_bound_to_exact_chat_question_model_and_partial(self):
        with continuation.capture_turn() as collected:
            continuation.capture_failure("qwen3", MESSAGES, TRUNCATED)
        pending = continuation.bind_pending(collected, "chat-a", "qwen3", QUESTION, TRUNCATED)
        self.assertIsNotNone(pending)
        self.assertTrue(continuation.route_matches(pending, "chat-a", LOCK))
        self.assertFalse(continuation.route_matches(pending, "chat-b", LOCK))
        self.assertFalse(continuation.route_matches(pending, "chat-a", {**LOCK, "model_lock_layer": "API"}))
        self.assertFalse(continuation.route_matches(pending, "chat-a", {**LOCK, "model_lock": "qwen25_3b"}))
        self.assertIsNone(continuation.bind_pending(collected, "chat-a", "qwen3", "other", TRUNCATED))
        self.assertIsNone(continuation.bind_pending(collected, "chat-a", "qwen3", QUESTION,
                                                   {**TRUNCATED, "local_partial_answer": "other"}))
        self.assertNotIn(PARTIAL, repr(pending))
        built = pending.messages()
        self.assertEqual(built[:-2], MESSAGES)
        self.assertEqual(built[-2], {"role": "assistant", "content": PARTIAL})
        self.assertEqual(built[-1]["content"], continuation.CONTINUATION_PROMPT)
        built[0]["content"] = "mutation"
        self.assertEqual(pending.messages()[0], MESSAGES[0])

    def test_capture_rejects_tools_oversized_and_non_partial_results(self):
        cases = [
            (MESSAGES + [{"role": "tool", "content": "synthetic"}], TRUNCATED),
            (MESSAGES, {**TRUNCATED, "local_partial_answer": "x" * (continuation.MAX_PARTIAL_CHARS + 1)}),
            (MESSAGES, {**TRUNCATED, "local_generation": {"tier": "greeting"}}),
            (MESSAGES, {**TRUNCATED, "error": "LOCAL_TIMEOUT"}),
            (MESSAGES, {**TRUNCATED, "local_generation": None}),
        ]
        for msgs, result in cases:
            with self.subTest(error=result.get("error")), continuation.capture_turn() as collected:
                continuation.capture_failure("qwen3", msgs, result)
                self.assertEqual(collected, [])
        # No capture outside the direct interactive scope.
        continuation.capture_failure("qwen3", MESSAGES, TRUNCATED)
        with continuation.capture_turn() as collected:
            self.assertEqual(collected, [])


class GuidanceTests(unittest.TestCase):
    def test_guidance_uses_exact_measured_payload_and_preserves_prefix(self):
        before = [dict(m) for m in MESSAGES]
        with patch.object(context, "count_prompt_tokens", side_effect=[565, 602]) as count, \
                patch.object(brain.requests, "post", return_value=response()) as post:
            ok, result = brain.ask_local_model(SERVICE, MESSAGES)
        self.assertTrue(ok)
        self.assertEqual(MESSAGES, before)
        self.assertEqual(count.call_count, 2)
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["messages"][:2], MESSAGES[:2])
        self.assertEqual(payload["messages"][-1], MESSAGES[-1])
        self.assertEqual(payload["messages"][-2]["name"], "local_generation_guidance")
        self.assertIn("716", payload["messages"][-2]["content"])
        self.assertEqual(payload["messages"], count.call_args.args[1])
        self.assertEqual(result["local_generation"]["prompt_tokens"], 602)
        self.assertEqual(payload["max_tokens"], 1024)
        post.assert_called_once()

    def test_guidance_dropped_if_new_measurement_exceeds_cap_or_unavailable(self):
        for measured in (1020, None):
            with self.subTest(measured=measured), \
                    patch.object(context, "count_prompt_tokens", side_effect=[1000, measured]), \
                    patch.object(brain.requests, "post", return_value=response()) as post:
                ok, result = brain.ask_local_model(SERVICE, MESSAGES)
                self.assertTrue(ok)
                self.assertEqual(post.call_args.kwargs["json"]["messages"], MESSAGES)
                self.assertEqual(result["local_generation"]["prompt_tokens"], 1000)

    def test_short_answers_do_not_add_guidance_or_second_preflight(self):
        with patch.object(context, "count_prompt_tokens", return_value=440) as count, \
                patch.object(brain.requests, "post", return_value=response()) as post:
            ok, _ = brain.ask_local_model(SERVICE, [{"role": "user", "content": "Привет"}])
        self.assertTrue(ok)
        count.assert_called_once()
        self.assertEqual(post.call_args.kwargs["json"]["max_tokens"], 64)

    def test_partial_result_reports_numeric_telemetry(self):
        r = response(PARTIAL, "length")
        r.json.return_value.update({
            "usage": {"prompt_tokens": 602, "completion_tokens": 1024},
            "timings": {"predicted_per_second": 3.8, "private": "must not log"},
        })
        with patch.object(context, "count_prompt_tokens", side_effect=[565, 602]), \
                patch.object(brain.requests, "post", return_value=r):
            ok, result = brain.ask_local_model(SERVICE, MESSAGES)
        self.assertFalse(ok)
        self.assertNotIn("answer", result)
        self.assertEqual(result["local_partial_answer"], PARTIAL)
        self.assertEqual(result["local_performance"], {
            "prompt_tokens": 602, "completion_tokens": 1024, "predicted_per_second": 3.8})
        self.assertEqual(result["local_context"]["template_tokens"], 602)


class ContinuationDispatchTests(unittest.TestCase):
    def test_continuation_requires_measured_fit_and_does_not_raise_regular_cap(self):
        budget = {**BUDGET, "continuation": True}
        for tokens, expected in [(1500, True), (2801, False), (None, False)]:
            with self.subTest(tokens=tokens), patch.object(context, "count_prompt_tokens", return_value=tokens):
                result = context.check_budget(SERVICE, MESSAGES, budget)
                self.assertEqual(result["fits"], expected)
                self.assertEqual(result["token_budget"], 2816)
        with patch.object(context, "count_prompt_tokens", return_value=1500):
            self.assertFalse(context.check_budget(SERVICE, MESSAGES, BUDGET)["fits"])

    def test_continuation_dispatch_only_direct_managed_loopback_no_redirects(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"],
                   "_local_context_budget": {**BUDGET, "continuation": True}}
        msgs = make_pending().messages()
        with patch.object(context, "count_prompt_tokens", side_effect=[1500, 1540]), \
                patch.object(brain.requests, "Session") as factory, \
                patch.object(brain.requests, "post") as external:
            session = factory.return_value.__enter__.return_value
            session.post.return_value = response("Continuation")
            ok, result = brain.ask_local_model(service, msgs)
        self.assertTrue(ok)
        self.assertEqual(result["local_generation"]["tier"], "continuation")
        self.assertEqual(result["local_generation"]["max_tokens"], 1024)
        self.assertFalse(session.trust_env)
        self.assertFalse(session.post.call_args.kwargs["allow_redirects"])
        self.assertEqual(session.post.call_args.args[0], "http://127.0.0.1:8085/v1/chat/completions")
        self.assertEqual(session.post.call_args.kwargs["json"]["messages"][-2]["content"], PARTIAL)
        external.assert_not_called()
        session.post.assert_called_once()

    def test_continuation_cannot_use_external_or_unmanaged_service(self):
        service = {**SERVICE, "url": "https://outside.invalid",
                   "_local_context_budget": {**BUDGET, "continuation": True}}
        with patch.object(context, "count_prompt_tokens") as count, \
                patch.object(brain.requests, "post") as post, \
                patch.object(brain.requests, "Session") as session:
            ok, result = brain.ask_local_model(service, make_pending().messages())
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_CONTINUATION_ROUTE_BLOCKED")
        count.assert_not_called()
        post.assert_not_called()
        session.assert_not_called()

    def test_controller_checks_same_local_lock_and_preserves_full_partial(self):
        msgs = make_pending().messages()
        with patch.dict(brain.state, LOCK, clear=False), \
                patch.object(brain, "_load_raw", return_value={"entries": []}), \
                patch.object(brain, "check_local_health", return_value=True), \
                patch.object(brain.PROVIDER_REGISTRY, "execute", return_value=(True, {"answer": "ok"})) as dispatch, \
                patch.object(brain.context_manager, "prepare_context") as trim:
            ok, _ = brain.controller_execute(ROUTE, msgs, continuation=True)
            self.assertTrue(ok)
            self.assertEqual(dispatch.call_args.args[:2], ("LOCAL", "qwen3"))
            sent = dispatch.call_args.args[2]
            self.assertIn({"role": "assistant", "content": PARTIAL}, sent)
            self.assertIn(MESSAGES[0], sent)
            self.assertTrue(dispatch.call_args.kwargs["service"]["_local_context_budget"]["continuation"])
            self.assertIsNone(dispatch.call_args.kwargs["tools"])
            trim.assert_not_called()
            dispatch.reset_mock()
            for route in ({"layer": "API", "model": "cloud"},
                          {"layer": "LOCAL", "model": "qwen25_3b"}):
                self.assertFalse(brain.controller_execute(route, msgs, continuation=True)[0])
            dispatch.assert_not_called()

    def test_handler_displays_only_no_save_memory_or_router(self):
        pending = make_pending()
        result = {"answer": "Continuation", "model": "qwen3", "time": 1.0}
        with patch.dict(brain.state, LOCK, clear=False), \
                patch.object(brain, "controller_execute", return_value=(True, result)) as execute, \
                patch.object(brain, "log_decision"), \
                patch.object(brain.chat_system, "save_chat") as save, \
                patch.object(brain, "process_extraction_flow") as extract, \
                patch.object(brain, "controller_route") as router:
            self.assertTrue(brain.handle_local_continuation(pending, "chat-a"))
            self.assertFalse(brain.handle_local_continuation(pending, "chat-b"))
            execute.assert_called_once()
            self.assertTrue(execute.call_args.kwargs["continuation"])
            save.assert_not_called()
            extract.assert_not_called()
            router.assert_not_called()

    def test_handler_rejects_tool_proposal(self):
        with patch.dict(brain.state, LOCK, clear=False), \
                patch.object(brain, "controller_execute", return_value=(True, {"answer": "", "tool_calls": [{}]})), \
                patch.object(brain, "log_decision") as log:
            self.assertFalse(brain.handle_local_continuation(make_pending(), "chat-a"))
        self.assertEqual(log.call_args.kwargs["error"], "LOCAL_UNVERIFIED_TOOL_CLAIM")


if __name__ == "__main__":
    unittest.main()
