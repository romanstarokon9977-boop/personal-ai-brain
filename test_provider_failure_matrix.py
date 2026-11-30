"""Deterministic provider failure matrix; all HTTP calls are mocked."""

import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import MagicMock, patch

import requests

import brain


def response(status_code, payload=None):
    item = MagicMock()
    item.status_code = status_code
    item.json.return_value = payload if payload is not None else {}
    item.headers = {}
    item.text = ""
    return item


class ProviderFailureMatrixTests(unittest.TestCase):
    def setUp(self):
        self.model_id = "test/provider-failure-matrix"
        self.gemini_model = "gemini-failure-matrix-test"
        self.old_stats = brain.state["model_stats"].copy()
        self.old_lock = {
            key: brain.state.get(key)
            for key in ("model_lock", "model_lock_type", "model_lock_layer")
        }
        brain.state["model_stats"] = self.old_stats.copy()
        brain.state["model_stats"].pop(self.model_id, None)
        brain.state["model_stats"].pop(self.gemini_model, None)
        brain.controller_unlock()

    def tearDown(self):
        brain.state["model_stats"] = self.old_stats
        for key, value in self.old_lock.items():
            brain.state[key] = value

    def test_openrouter_http_503_is_normalized_as_retryable_transient(self):
        mocked = response(503, {
            "error": {"message": "upstream temporarily unavailable"}
        })
        with patch.object(brain.requests, "post", return_value=mocked):
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "API", self.model_id, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(result["error"], "HTTP_503")
        self.assertEqual(result["provider_error_code"], "TRANSIENT")
        self.assertTrue(result["retryable"])
        stats = brain.get_model_stats(self.model_id)
        self.assertEqual(stats["fail"], 1)
        self.assertEqual(stats["last_status_code"], 503)

    def test_connection_error_retries_twice_then_normalizes_as_transient(self):
        with patch.object(
            brain.requests, "post",
            side_effect=[
                requests.ConnectionError("Connection reset"),
                requests.ConnectionError("Connection reset"),
            ],
        ) as post:
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "API", self.model_id, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(post.call_count, 2)
        self.assertEqual(result["provider_error_code"], "TRANSIENT")
        self.assertTrue(result["retryable"])
        self.assertIn("Connection reset", result["error"])

    def test_malformed_openrouter_json_is_not_retried_or_misreported_as_success(self):
        mocked = response(200)
        mocked.json.side_effect = ValueError("invalid JSON")
        with patch.object(brain.requests, "post", return_value=mocked) as post:
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "API", self.model_id, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(post.call_count, 1)
        self.assertIn("некорректный JSON", result["error"])
        self.assertEqual(result["provider_error_code"], "PROVIDER_ERROR")
        self.assertFalse(result["retryable"])

    def test_gemini_http_503_sets_cooldown_and_clears_manual_lock(self):
        mocked = response(503, {
            "error": {"message": "service unavailable", "status": "UNAVAILABLE"}
        })
        brain.state["model_lock"] = self.gemini_model
        brain.state["model_lock_type"] = "MANUAL"
        brain.state["model_lock_layer"] = "GEMINI"

        with patch.object(brain, "GEMINI_API_KEY", "test-only-key"), patch.object(
            brain.requests, "post", return_value=mocked
        ):
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "GEMINI", self.gemini_model,
                [{"role": "user", "content": "synthetic"}],
            )

        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "TRANSIENT")
        self.assertTrue(result["retryable"])
        stats = brain.get_model_stats(self.gemini_model)
        self.assertEqual(stats["fail"], 1)
        self.assertGreater(stats["cooldown_until"], brain.time.time())
        self.assertIsNone(brain.state["model_lock"])
        self.assertIsNone(brain.state["model_lock_type"])
        self.assertIsNone(brain.state["model_lock_layer"])

    def test_gemini_timeout_is_normalized_as_retryable_timeout(self):
        with patch.object(brain, "GEMINI_API_KEY", "test-only-key"), patch.object(
            brain.requests, "post", side_effect=requests.Timeout("simulated timeout")
        ):
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "GEMINI", self.gemini_model,
                [{"role": "user", "content": "synthetic"}],
            )

        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "TIMEOUT")
        self.assertTrue(result["retryable"])
        self.assertEqual(result["error"], "TIMEOUT")

    def test_openrouter_auth_failure_is_not_retryable(self):
        mocked = response(401, {
            "error": {"message": "invalid API key"}
        })
        with patch.object(brain.requests, "post", return_value=mocked):
            ok, result = brain.PROVIDER_REGISTRY.execute(
                "API", self.model_id, [{"role": "user", "content": "synthetic"}]
            )

        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "AUTH")
        self.assertFalse(result["retryable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
