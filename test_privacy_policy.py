import unittest

from privacy_policy import (
    INTERNAL,
    PERSONAL,
    SECRET,
    USER_INPUT,
    classify_message,
    contains_secret_data,
    filter_external_messages,
    private_context_allowed,
    redact_secrets,
    contains_personal_data,
    contains_personal_user_input,
)


class PrivacyPolicyTests(unittest.TestCase):
    def test_only_exact_local_route_allows_private_context(self):
        self.assertTrue(private_context_allowed("LOCAL"))
        for layer in ("local", "API", "GEMINI", "REMOTE", "", None):
            self.assertFalse(private_context_allowed(layer))

    def test_message_classification(self):
        self.assertEqual(classify_message({"role": "system", "name": "memory", "content": "x"}), PERSONAL)
        self.assertEqual(classify_message({"role": "system", "content": "Воспоминания из прошлых обсуждений: x"}), PERSONAL)
        self.assertEqual(classify_message({"role": "user", "content": "ordinary question"}), USER_INPUT)
        self.assertEqual(classify_message({"role": "system", "content": "system policy"}), INTERNAL)
        self.assertEqual(classify_message({"role": "system", "name": "public_reference", "content": "public text"}), "PUBLIC")

    def test_secret_patterns_detect_provider_and_bot_tokens(self):
        samples = (
            "OPENROUTER_API_KEY=sk-or-v1-123456789012345678901234",
            "ghp_123456789012345678901234567890",
            "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijk",
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456",
            "-----BEGIN PRIVATE KEY-----",
            "AWS_ACCESS_KEY_ID=AKIA1234567890ABCDEF",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertTrue(contains_secret_data(sample))

    def test_nested_tool_arguments_are_scanned(self):
        self.assertTrue(contains_secret_data({
            "role": "assistant",
            "tool_calls": [{"function": {"arguments": '{"api_key":"sk-123456789012345678901234"}'}}],
        }))

    def test_external_projection_removes_personal_and_secret_messages(self):
        source = [
            {"role": "system", "name": "memory", "content": "private fact"},
            {"role": "system", "name": "credentials", "content": "not for export"},
            {"role": "user", "content": "ordinary request"},
        ]
        result = filter_external_messages(source)
        self.assertEqual(len(result), 2)
        self.assertIn("ordinary request", str(result))
        self.assertNotIn("private fact", str(result))
        self.assertNotIn("not for export", str(result))
        self.assertIn("privacy_boundary", str(result))

    def test_personal_identifiers_and_private_phrases_are_detected(self):
        samples = (
            "Contact me at roman@example.com",
            "My home address is 12 Main Street",
            "Мой номер телефона: +380 67 123 45 67",
            "UA123456789012345678901234567",
            "Мой диагноз: ...",
            "Дата рождения: 01.01.1990",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertTrue(contains_personal_data(sample))
        self.assertEqual(
            classify_message({"role": "system", "content": "My home address is 12 Main Street"}),
            PERSONAL,
        )
        self.assertEqual(
            classify_message({"role": "user", "content": "ordinary question"}),
            USER_INPUT,
        )

    def test_personal_user_consent_never_releases_assistant_tool_or_system_data(self):
        messages = [
            {"role": "user", "content": "My email is roman@example.com"},
            {"role": "assistant", "content": "My diagnosis is private"},
            {"role": "tool", "content": "UA123456789012345678901234567"},
            {"role": "system", "content": "My home address is 12 Main Street"},
            {"role": "system", "name": "memory", "content": "private fact"},
        ]
        self.assertTrue(contains_personal_user_input(messages))
        filtered = filter_external_messages(messages, allow_personal_user_input=True)
        self.assertEqual(len([m for m in filtered if m.get("role") == "user"]), 1)
        rendered = repr(filtered)
        self.assertIn("roman@example.com", rendered)
        self.assertNotIn("My diagnosis", rendered)
        self.assertNotIn("UA123456789012345678901234567", rendered)
        self.assertNotIn("My home address", rendered)
        self.assertNotIn("private fact", rendered)

    def test_assistant_or_tool_personal_data_does_not_count_as_user_consent(self):
        self.assertFalse(contains_personal_user_input([
            {"role": "user", "content": "ordinary request"},
            {"role": "assistant", "content": "My diagnosis is private"},
            {"role": "tool", "content": "Contact roman@example.com"},
        ]))

    def test_private_context_marked_as_user_role_does_not_consume_consent(self):
        self.assertFalse(contains_personal_user_input([
            {"role": "user", "name": "memory", "content": "My home address is private"}
        ]))

    def test_secret_stays_blocked_even_with_personal_consent(self):
        messages = [
            {"role": "user", "content": "My email is roman@example.com and OPENROUTER_API_KEY=sk-or-v1-123456789012345678901234"}
        ]
        filtered = filter_external_messages(messages, allow_personal_user_input=True)
        self.assertNotIn("roman@example.com", repr(filtered))
        self.assertNotIn("sk-or-v1-", repr(filtered))

    def test_malformed_role_and_non_dict_messages_fail_closed(self):
        self.assertTrue(contains_personal_data({"role": [], "content": "roman@example.com"}))
        filtered = filter_external_messages(
            [
                "roman@example.com",
                {"role": "user", "content": "My email is roman@example.com"},
            ],
            allow_personal_user_input=True,
        )
        self.assertFalse(any(not isinstance(item, dict) for item in filtered))
        self.assertIn("My email is roman@example.com", repr(filtered))

    def test_secret_redaction(self):
        token = "sk-or-v1-123456789012345678901234"
        result = redact_secrets("provider token " + token)
        self.assertNotIn(token, result)
        self.assertIn("[REDACTED_SECRET]", result)

    def test_scan_budget_and_depth_fail_closed(self):
        self.assertTrue(contains_secret_data("x" * 300_000))
        self.assertTrue(contains_personal_data("x" * 300_000))
        nested = "ordinary"
        for _ in range(12):
            nested = [nested]
        self.assertTrue(contains_secret_data(nested))


if __name__ == "__main__":
    unittest.main(verbosity=2)
