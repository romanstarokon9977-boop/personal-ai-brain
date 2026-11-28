import time
import unittest
from unittest import mock

import brain
import context_manager
import privacy_policy


class SensitiveCloudConsentTests(unittest.TestCase):
    def test_personal_identifiers_are_classified_and_blocked_by_default(self):
        message = {"role": "user", "content": "My home address is 123 Main Street"}
        self.assertTrue(privacy_policy.contains_personal_data([message]))
        self.assertEqual(privacy_policy.classify_message(message), privacy_policy.PERSONAL)
        filtered = privacy_policy.filter_external_messages([message])
        self.assertFalse(any(item.get("role") == "user" for item in filtered))

    def test_explicit_consent_keeps_user_payload_but_never_private_memory(self):
        messages = [
            {"role": "system", "name": "memory", "content": "Контекст профиля и среды: private fact"},
            {"role": "user", "content": "My home address is 123 Main Street"},
        ]
        filtered = privacy_policy.filter_external_messages(
            messages, allow_personal_user_input=True
        )
        self.assertTrue(any(item.get("role") == "user" for item in filtered))
        self.assertFalse(any(item.get("name") == "memory" for item in filtered))
        self.assertFalse(any("private fact" in str(item.get("content", "")) for item in filtered))

    def test_controller_blocks_personal_data_without_consent(self):
        brain.state.pop("_cloud_sensitive_consent_active", None)
        ok, result = brain.controller_execute(
            {"model": "test-model", "layer": "API"},
            [{"role": "user", "content": "My home address is 123 Main Street"}],
        )
        self.assertFalse(ok)
        self.assertEqual(result["error"], "PERSONAL_DATA_BLOCKED")

    def test_secrets_remain_blocked_even_with_personal_consent(self):
        brain.state["_cloud_sensitive_consent_active"] = True
        try:
            ok, result = brain.controller_execute(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "OPENROUTER_API_KEY=sk-or-v1-abcdefghijklmnopqrstuv"}],
            )
        finally:
            brain.state.pop("_cloud_sensitive_consent_active", None)
        self.assertFalse(ok)
        self.assertEqual(result["error"], "SENSITIVE_DATA_BLOCKED")

    def test_one_request_consent_is_scoped_and_cleared(self):
        brain.state["cloud_sensitive_consent_until"] = time.time() + 120
        observed = {}

        def fake_impl(task, route, messages, max_attempts):
            observed["active"] = brain.state.get("_cloud_sensitive_consent_active")
            return True, {"content": "ok"}

        with mock.patch.object(brain, "_execute_with_fallback_impl", side_effect=fake_impl):
            result = brain.execute_with_fallback(
                "test", {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "My home address is 123 Main Street"}],
            )
        self.assertTrue(result[0])
        self.assertTrue(observed["active"])
        self.assertNotIn("_cloud_sensitive_consent_active", brain.state)
        self.assertNotIn("cloud_sensitive_consent_until", brain.state)

    def test_local_route_does_not_consume_cloud_consent(self):
        brain.state["cloud_sensitive_consent_until"] = time.time() + 120
        with mock.patch.object(
            brain, "_execute_with_fallback_impl", return_value=(True, {"content": "local"})
        ):
            brain.execute_with_fallback(
                "test", {"model": "local-model", "layer": "LOCAL"},
                [{"role": "user", "content": "My home address is 123 Main Street"}],
            )
        self.assertGreater(brain.state.get("cloud_sensitive_consent_until", 0), time.time())


if __name__ == "__main__":
    unittest.main(verbosity=2)
