import threading
import time
import unittest
from unittest import mock

import brain
import context_manager
import privacy_policy


class SensitiveCloudConsentTests(unittest.TestCase):
    def setUp(self):
        self.old_until = brain.state.pop("cloud_sensitive_consent_until", None)
        self.old_mode = brain.ACTIVE_MODE
        brain.ACTIVE_MODE = "conversation"
        self.context_token = brain._CLOUD_PERSONAL_CONSENT_ACTIVE.set(False)

    def tearDown(self):
        brain._CLOUD_PERSONAL_CONSENT_ACTIVE.reset(self.context_token)
        brain.ACTIVE_MODE = self.old_mode
        brain.state.pop("cloud_sensitive_consent_until", None)
        if self.old_until is not None:
            brain.state["cloud_sensitive_consent_until"] = self.old_until

    @staticmethod
    def personal_messages():
        return [{"role": "user", "content": "My home address is 123 Main Street"}]

    def test_controller_blocks_personal_data_without_consent(self):
        ok, result = brain.controller_execute(
            {"model": "test-model", "layer": "API"},
            self.personal_messages(),
        )
        self.assertFalse(ok)
        self.assertEqual(result["error"], "PERSONAL_DATA_BLOCKED")

    def test_secrets_remain_blocked_even_with_personal_consent(self):
        token = brain._CLOUD_PERSONAL_CONSENT_ACTIVE.set(True)
        try:
            ok, result = brain.controller_execute(
                {"model": "test-model", "layer": "API"},
                [{"role": "user", "content": "OPENROUTER_API_KEY=sk-or-v1-abcdefghijklmnopqrstuv"}],
            )
        finally:
            brain._CLOUD_PERSONAL_CONSENT_ACTIVE.reset(token)
        self.assertFalse(ok)
        self.assertEqual(result["error"], "SENSITIVE_DATA_BLOCKED")

    def test_one_request_consent_is_consumed_and_not_reused(self):
        brain.state["cloud_sensitive_consent_until"] = time.monotonic() + 120
        observed = []

        def fake_impl(task, route, messages, max_attempts=3):
            observed.append(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())
            return True, {"content": "ok"}

        with mock.patch.object(brain, "_execute_with_fallback_impl", side_effect=fake_impl):
            first = brain.execute_with_fallback(
                "test", {"model": "test-model", "layer": "API"},
                self.personal_messages(),
            )
            second = brain.execute_with_fallback(
                "test", {"model": "test-model", "layer": "API"},
                self.personal_messages(),
            )
        self.assertTrue(first[0])
        self.assertTrue(second[0])
        self.assertEqual(observed, [True, False])
        self.assertNotIn("cloud_sensitive_consent_until", brain.state)
        self.assertFalse(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())

    def test_local_route_does_not_consume_cloud_consent(self):
        brain.state["cloud_sensitive_consent_until"] = time.monotonic() + 120
        observed = []

        def fake_impl(task, route, messages, max_attempts=3):
            observed.append(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())
            return True, {"content": "local"}

        with mock.patch.object(brain, "_execute_with_fallback_impl", side_effect=fake_impl):
            brain.execute_with_fallback(
                "test", {"model": "local-model", "layer": "LOCAL"},
                self.personal_messages(),
            )
        self.assertEqual(observed, [False])
        self.assertGreater(brain.state.get("cloud_sensitive_consent_until", 0), time.monotonic())

    def test_expired_consent_is_consumed_but_not_activated(self):
        brain.state["cloud_sensitive_consent_until"] = time.monotonic() - 1
        observed = []

        def fake_impl(task, route, messages, max_attempts=3):
            observed.append(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())
            return True, {"content": "ok"}

        with mock.patch.object(brain, "_execute_with_fallback_impl", side_effect=fake_impl):
            brain.execute_with_fallback(
                "test", {"model": "test-model", "layer": "API"},
                self.personal_messages(),
            )
        self.assertEqual(observed, [False])
        self.assertNotIn("cloud_sensitive_consent_until", brain.state)

    def test_non_user_personal_context_does_not_consume_user_consent(self):
        brain.state["cloud_sensitive_consent_until"] = time.monotonic() + 120
        messages = [
            {"role": "user", "content": "ordinary request"},
            {"role": "assistant", "content": "My diagnosis is private"},
            {"role": "tool", "content": "Contact roman@example.com"},
        ]
        observed = []

        def fake_impl(task, route, messages, max_attempts=3):
            observed.append(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())
            return True, {"content": "ok"}

        with mock.patch.object(brain, "_execute_with_fallback_impl", side_effect=fake_impl):
            brain.execute_with_fallback(
                "test", {"model": "test-model", "layer": "API"}, messages
            )
        self.assertEqual(observed, [False])
        self.assertGreater(brain.state.get("cloud_sensitive_consent_until", 0), time.monotonic())
        self.assertFalse(privacy_policy.contains_personal_user_input(messages))

    def test_consent_context_does_not_leak_into_other_threads(self):
        token = brain._CLOUD_PERSONAL_CONSENT_ACTIVE.set(True)
        values = []
        try:
            worker = threading.Thread(
                target=lambda: values.append(brain._CLOUD_PERSONAL_CONSENT_ACTIVE.get())
            )
            worker.start()
            worker.join(timeout=2)
        finally:
            brain._CLOUD_PERSONAL_CONSENT_ACTIVE.reset(token)
        self.assertEqual(values, [False])

    def test_privacy_rejection_stops_fallback_chain(self):
        route = {"model": "test-model", "layer": "API"}
        messages = [{"role": "user", "content": "ordinary request"}]
        for error in ("PERSONAL_DATA_BLOCKED", "SENSITIVE_DATA_BLOCKED"):
            with self.subTest(error=error):
                with mock.patch.object(
                    brain, "controller_execute", return_value=(False, {"error": error})
                ) as execute, mock.patch.object(brain, "controller_route") as fallback:
                    ok, result = brain.execute_with_fallback(
                        "test", route, messages, max_attempts=3
                    )
                self.assertFalse(ok)
                self.assertEqual(result["error"], error)
                execute.assert_called_once()
                fallback.assert_not_called()

    def test_cloud_consent_command_grant_and_revoke(self):
        with mock.patch("brain.time.monotonic", return_value=1000):
            granted = brain.handle_cloud_consent_command(
                "облако разрешить личные данные один раз"
            )
        self.assertTrue(granted["ok"])
        self.assertEqual(brain.state["cloud_sensitive_consent_until"], 1120)
        revoked = brain.handle_cloud_consent_command("облако запретить")
        self.assertTrue(revoked["revoked"])
        self.assertNotIn("cloud_sensitive_consent_until", brain.state)

    def test_dispatch_filter_allows_only_user_personal_input(self):
        messages = [
            {"role": "user", "content": "My home address is 123 Main Street"},
            {"role": "assistant", "content": "My diagnosis is private"},
            {"role": "tool", "content": "Contact roman@example.com"},
            {"role": "system", "content": "My home address is 12 Main Street"},
            {"role": "system", "name": "memory", "content": "private fact"},
        ]
        filtered = context_manager.enforce_private_context_boundary(
            messages, "API", allow_personal_user_input=True
        )
        rendered = repr(filtered)
        self.assertIn("My home address is 123 Main Street", rendered)
        self.assertNotIn("My diagnosis", rendered)
        self.assertNotIn("roman@example.com", rendered)
        self.assertNotIn("12 Main Street", rendered)
        self.assertNotIn("private fact", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
