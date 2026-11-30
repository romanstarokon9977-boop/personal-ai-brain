"""Unit tests for Brain's API fallback and model-list contract.

All provider calls are mocked; importing this module has no runtime side effects.
"""

import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import MagicMock, patch

import brain


class BrainControllerFallbackTests(unittest.TestCase):
    def setUp(self):
        self.old_stats = brain.state.get("model_stats", {})
        self.old_lock = {
            key: brain.state.get(key)
            for key in ("model_lock", "model_lock_type", "model_lock_layer")
        }
        self.old_mode = brain.ACTIVE_MODE
        brain.state["model_stats"] = {}
        brain.controller_unlock()
        brain.ACTIVE_MODE = "conversation"

    def tearDown(self):
        brain.state["model_stats"] = self.old_stats
        for key, value in self.old_lock.items():
            brain.state[key] = value
        brain.ACTIVE_MODE = self.old_mode

    def test_primary_rate_limit_uses_fallback_and_updates_auto_lock(self):
        primary = brain.PRIMARY_MODEL
        fallback = "minimax/minimax-m3:free"
        diag = {
            "input_size": 10, "budget": 100, "output_size": 10,
            "used_pct": 10, "messages_in": 1, "messages_out": 1,
            "trimmed": False,
        }

        def fake_post(url, headers=None, json=None, timeout=None):
            item = MagicMock()
            requested = json.get("model")
            if requested == primary:
                item.status_code = 429
                item.headers = {}
                item.text = ""
                item.json.return_value = {
                    "error": {"metadata": {
                        "retry_after_seconds": 1,
                        "limit_source": "synthetic",
                        "provider_name": "synthetic",
                    }}
                }
            else:
                item.status_code = 200
                item.headers = {}
                item.text = ""
                item.json.return_value = {
                    "choices": [{"message": {"content": "fallback response"}}],
                    "model": requested,
                    "provider": "SyntheticProvider",
                }
            return item

        with (
            patch.object(brain.requests, "post", side_effect=fake_post),
            patch.object(brain, "rank_models", return_value=[{"id": fallback}]) as rank,
            patch.object(
                brain.context_manager,
                "prepare_context",
                side_effect=lambda messages, layer: (messages, diag),
            ),
        ):
            ok, result = brain.controller_execute(
                {"model": primary, "layer": "API", "lock_type": "AUTO"},
                [{"role": "user", "content": "synthetic request"}],
            )

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "fallback response")
        self.assertEqual(result["model"], fallback)
        rank.assert_called_once_with("general")
        self.assertEqual(brain.state["model_lock"], fallback)
        self.assertEqual(brain.state["model_lock_type"], "AUTO")
        self.assertEqual(brain.state["model_lock_layer"], "API")
        self.assertEqual(brain.get_model_stats(primary)["rate_429"], 1)

    def test_non_transient_auth_failure_does_not_select_fallback(self):
        primary = brain.PRIMARY_MODEL
        item = MagicMock()
        item.status_code = 401
        item.headers = {}
        item.text = ""
        item.json.return_value = {"error": {"message": "invalid API key"}}
        diag = {
            "input_size": 10, "budget": 100, "output_size": 10,
            "used_pct": 10, "messages_in": 1, "messages_out": 1,
            "trimmed": False,
        }

        with (
            patch.object(brain.requests, "post", return_value=item),
            patch.object(brain, "rank_models") as rank,
            patch.object(
                brain.context_manager,
                "prepare_context",
                side_effect=lambda messages, layer: (messages, diag),
            ),
        ):
            ok, result = brain.controller_execute(
                {"model": primary, "layer": "API", "lock_type": "AUTO"},
                [{"role": "user", "content": "synthetic request"}],
            )

        self.assertFalse(ok)
        self.assertIn("invalid API key", result["error"])
        rank.assert_not_called()

    def test_show_models_returns_rendered_text(self):
        models = [
            {"id": "synthetic/model-a:free", "context_length": 100_000},
            {"id": "synthetic/model-b:free", "context_length": 200_000},
        ]
        with patch.object(brain, "get_free_models", return_value=models):
            rendered = brain.show_models()

        self.assertIsInstance(rendered, str)
        self.assertIn("model-a", rendered)
        self.assertIn("model-b", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
