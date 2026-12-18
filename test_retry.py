"""Unit tests for bounded provider retry behavior.

All HTTP responses and failures are mocked. Importing this module performs no
network calls and every regression fails through unittest assertions.
"""

import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import MagicMock, patch

import requests

import brain


def _ok_response(content, model="test/retry-model"):
    result = MagicMock()
    result.status_code = 200
    result.json.return_value = {
        "choices": [{"message": {"content": content}}],
        "model": model,
        "provider": "TestProvider",
    }
    return result


class RouterRetryTests(unittest.TestCase):
    def test_api_timeout_then_success_retries_once(self):
        model = "test/retry-api-success"
        with patch.object(
            brain.requests,
            "post",
            side_effect=[requests.Timeout("synthetic timeout"), _ok_response("recovered", model)],
        ) as post:
            ok, result = brain.ask_model(
                model, [{"role": "user", "content": "synthetic"}]
            )

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "recovered")
        self.assertEqual(post.call_count, 2)

    def test_api_exhausted_timeout_returns_failure_after_two_attempts(self):
        model = "test/retry-api-exhausted"
        with patch.object(
            brain.requests,
            "post",
            side_effect=[
                requests.Timeout("synthetic timeout"),
                requests.Timeout("synthetic timeout"),
            ],
        ) as post:
            ok, result = brain.ask_model(
                model, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(result["error"], "TIMEOUT")
        self.assertEqual(post.call_count, 2)

    def test_local_timeout_does_not_repeat_identical_request(self):
        service = {
            "url": "http://127.0.0.1:9999",
            "model": "synthetic-local-model",
        }
        with patch.object(
            brain.requests,
            "post",
            side_effect=[
                requests.Timeout("synthetic local timeout"),
                _ok_response("local recovered", "synthetic-local-model"),
            ],
        ) as post:
            ok, result = brain.ask_local_model(
                service, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_TIMEOUT")
        self.assertEqual(result["http_attempts"], 1)
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["timeout"], brain.LOCAL_MODEL_RESPONSE_TIMEOUT)

    def test_local_timeout_and_budget_overflow_preserve_manual_lock(self):
        route = {"model": "qwen3", "layer": "LOCAL"}
        messages = [{"role": "user", "content": "synthetic"}]
        for error in ("LOCAL_TIMEOUT", "LOCAL_CONTEXT_BUDGET_EXCEEDED"):
            with self.subTest(error=error), patch.dict(brain.state, {
                "model_lock": "qwen3", "model_lock_type": "MANUAL",
                "model_lock_layer": "LOCAL",
            }), patch.object(brain, "run_with_tools", return_value=(False, {
                "error": error, "model": "qwen3",
            })) as run, patch.object(brain, "controller_route") as router, \
                    patch.object(brain, "_local_git_multistep_operations", return_value=[]), \
                    patch.object(brain, "_is_local_status_dialog", return_value=False):
                ok, result = brain._execute_with_fallback_impl("general", route, messages)
                self.assertFalse(ok)
                self.assertEqual(result["error"], error)
                self.assertEqual(brain.state["model_lock"], "qwen3")
                self.assertEqual(brain.state["model_lock_type"], "MANUAL")
                self.assertEqual(brain.state["model_lock_layer"], "LOCAL")
                run.assert_called_once()
                router.assert_not_called()

    def test_first_attempt_success_does_not_issue_extra_request(self):
        model = "test/retry-no-extra-call"
        with patch.object(
            brain.requests,
            "post",
            return_value=_ok_response("normal success", model),
        ) as post:
            ok, result = brain.ask_model(
                model, [{"role": "user", "content": "synthetic"}]
            )

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "normal success")
        post.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
