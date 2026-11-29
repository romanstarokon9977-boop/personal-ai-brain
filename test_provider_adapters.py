import unittest

from providers import (
    CallableProviderAdapter,
    ProviderCapabilities,
    normalize_error_code,
    normalize_provider_result,
)


class ProviderAdapterTests(unittest.TestCase):
    def test_capabilities_are_explicit_and_immutable(self):
        caps = ProviderCapabilities(
            supports_tools=True,
            supports_streaming=False,
            supports_images=True,
            is_local=False,
            max_context_tokens=32000,
        )
        self.assertTrue(caps.supports_tools)
        self.assertFalse(caps.is_local)
        self.assertEqual(caps.max_context_tokens, 32000)
        with self.assertRaises((AttributeError, TypeError)):
            caps.is_local = True

    def test_capabilities_reject_invalid_types_and_limits(self):
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_CAPABILITIES"):
            ProviderCapabilities(1, False, False, False)
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_CONTEXT_LIMIT"):
            ProviderCapabilities(True, False, False, False, 0)
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_CONTEXT_LIMIT"):
            ProviderCapabilities(True, False, False, False, True)

    def test_success_response_preserves_legacy_payload(self):
        ok, result = normalize_provider_result(
            "openrouter",
            "model-a",
            True,
            {"answer": "ok", "tool_calls": None, "provider": "openrouter"},
        )
        self.assertTrue(ok)
        self.assertEqual(result["answer"], "ok")
        self.assertEqual(result["provider"], "openrouter")
        self.assertEqual(result["model"], "model-a")
        self.assertIsNone(result["provider_error_code"])
        self.assertFalse(result["retryable"])

    def test_error_categories_are_normalized(self):
        cases = {
            "HTTP_429": "RATE_LIMIT",
            "quota exceeded": "RATE_LIMIT",
            "LOCAL_TIMEOUT": "TIMEOUT",
            "HTTP_408": "TIMEOUT",
            "HTTP_503": "TRANSIENT",
            "HTTP_500": "TRANSIENT",
            "ConnectionError: Max retries exceeded": "TRANSIENT",
            "NETWORK_ERROR": "TRANSIENT",
            "HTTP_401": "AUTH",
            "GEMINI_API_KEY не установлен": "AUTH",
            "TOOLS_NOT_SUPPORTED": "INVALID_REQUEST",
            "LOCAL_EMPTY_RESPONSE": "EMPTY_RESPONSE",
            "PROVIDER_NOT_REGISTERED": "PROVIDER_NOT_REGISTERED",
            "unexpected": "PROVIDER_ERROR",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(normalize_error_code(raw), expected)

    def test_raw_error_takes_precedence_over_untrusted_normalized_metadata(self):
        ok, result = normalize_provider_result(
            "provider", "model", False,
            {"error": "HTTP_401", "provider_error_code": "RATE_LIMIT"},
        )
        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "AUTH")
        self.assertFalse(result["retryable"])

    def test_retryability_is_derived_from_stable_category(self):
        for raw in ("HTTP_429", "LOCAL_TIMEOUT", "HTTP_503"):
            ok, result = normalize_provider_result(
                "provider", "model", False, {"error": raw}
            )
            self.assertFalse(ok)
            self.assertTrue(result["retryable"])
        for raw in ("HTTP_401", "HTTP_400", "EMPTY_RESPONSE", "unknown"):
            ok, result = normalize_provider_result(
                "provider", "model", False, {"error": raw}
            )
            self.assertFalse(ok)
            self.assertFalse(result["retryable"])

    def test_malformed_success_response_fails_closed(self):
        for ok_value, raw in (
            (True, None),
            ("yes", {"answer": "ok"}),
            (True, {}),
            (True, {"answer": "", "tool_calls": []}),
        ):
            with self.subTest(ok=ok_value, raw=raw):
                ok, result = normalize_provider_result(
                    "provider", "model", ok_value, raw
                )
                self.assertFalse(ok)
                self.assertIn(
                    result["provider_error_code"],
                    {"INVALID_REQUEST", "EMPTY_RESPONSE"},
                )

    def test_callable_adapter_normalizes_exceptions_without_leaking_details(self):
        adapter = CallableProviderAdapter(
            "test-provider",
            ProviderCapabilities(False, False, False, False),
            lambda *args, **kwargs: (_ for _ in ()).throw(
                RuntimeError("private provider exception detail")
            ),
        )
        ok, result = adapter.execute("model", [{"role": "user", "content": "x"}])
        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "PROVIDER_ERROR")
        self.assertNotIn("private provider exception detail", str(result))

    def test_adapter_constructor_rejects_invalid_contract(self):
        caps = ProviderCapabilities(False, False, False, False)
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_NAME"):
            CallableProviderAdapter(" ", caps, lambda *args, **kwargs: (True, {"answer": "x"}))
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_CAPABILITIES"):
            CallableProviderAdapter("provider", {}, lambda *args, **kwargs: (True, {"answer": "x"}))
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_CALL"):
            CallableProviderAdapter("provider", caps, None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
