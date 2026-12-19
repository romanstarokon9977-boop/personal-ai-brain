import unittest
from unittest.mock import MagicMock, patch
import local_context_runtime as local

SERVICE = {"url": "http://127.0.0.1:8085", "model": "test"}
BUDGET = {"window": 4096, "char_fits": False, "context_chars": 5000, "safe_budget": 3200}


class LocalContextRuntimeTests(unittest.TestCase):
    def test_prefix_retains_content_and_dialogue(self):
        base = {"role": "system", "content": "base"}
        moral = {"role": "system", "name": "owner_moral_memory", "content": "owner rule"}
        memory = {"role": "system", "name": "memory", "content": "dynamic"}
        first = {"role": "user", "content": "previous"}
        answer = {"role": "assistant", "content": "answer"}
        last = {"role": "user", "content": "current"}
        original = [base, memory, moral, first, answer, last]
        result = local.stable_prefix(original)
        self.assertEqual(result, [base, moral, memory, first, answer, last])
        self.assertEqual(original, [base, memory, moral, first, answer, last])
        changed = local.stable_prefix([base, {**memory, "content": "changed"}, moral, first, answer, last])
        self.assertEqual(result[:2], changed[:2])

    def test_measured_budget_and_fallback(self):
        for count, expected in [(500, True), (1020, False), (None, False)]:
            with self.subTest(count=count), patch.object(local, "count_prompt_tokens", return_value=count):
                self.assertEqual(local.check_budget(SERVICE, [], BUDGET)["fits"], expected)
        with patch.object(local, "count_prompt_tokens", return_value=None):
            self.assertTrue(local.check_budget(SERVICE, [], {**BUDGET, "char_fits": True})["fits"])

    def test_count_uses_rendered_template_and_loopback_only(self):
        first = MagicMock(status_code=200)
        first.json.return_value = {"prompt": "rendered"}
        second = MagicMock(status_code=200)
        second.json.return_value = {"tokens": [1, 2, 3]}
        with patch.object(local.requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.post.side_effect = [first, second]
            self.assertEqual(local.count_prompt_tokens(SERVICE, [{"role": "user", "content": "q"}]), 3)
            self.assertFalse(session.trust_env)
            self.assertFalse(session.post.call_args.kwargs["allow_redirects"])
            self.assertEqual(session.post.call_args.kwargs["json"]["content"], "rendered")
            self.assertIsNone(local.count_prompt_tokens({"url": "https://outside.invalid"}, []))
            self.assertEqual(session.post.call_count, 2)

    def test_numeric_metrics_only(self):
        data = {"usage": {"prompt_tokens": 16, "completion_tokens": 3,
                          "prompt_tokens_details": {"cached_tokens": 15}},
                "timings": {"prompt_per_second": 6.2, "predicted_per_second": 4.3,
                            "prompt": "private", "predicted_ms": float("nan")}}
        self.assertEqual(local.performance_metrics(data), {
            "prompt_tokens": 16, "completion_tokens": 3, "cached_tokens": 15,
            "prompt_per_second": 6.2, "predicted_per_second": 4.3})
