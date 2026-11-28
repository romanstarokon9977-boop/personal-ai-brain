import unittest

from providers import (
    CallableProviderAdapter,
    ProviderCapabilities,
    normalize_error_code,
    normalize_provider_result,
)


class ProviderAdapterTests(unittest.TestCase):
    def test_capabilities_are_explicit(self):
        caps = ProviderCapabilities(
            supports_tools=True, supports_streaming=False,
            supports_images=True, is_local=False, max_context_tokens=32000,
        )
        self.assertTrue(caps.supports_tools)
        self.assertFalse(caps.is_local)
        self.assertEqual(caps.max_context_tokens, 32000)

    def test_success_response_preserves_legacy_payload(self):
        ok, result = normalize_provider_result(
            "openrouter", "model-a", True,
            {"answer": "ok", "tool_calls": None},
        )
        self.assertTrue(ok)
        self.assertEqual(result["answer"], "ok")
        self.assertEqual(result["provider"], "openrouter")
        self.assertIsNone(result["provider_error_code"])
        self.assertFalse(result["retryable"])

    def test_error_categories_are_normalized(self):
        self.assertEqual(normalize_error_code("HTTP_429"), "RATE_LIMIT")
        self.assertEqual(normalize_error_code("LOCAL_TIMEOUT"), "TIMEOUT")
        self.assertEqual(normalize_error_code("HTTP_503"), "TRANSIENT")
        self.assertEqual(normalize_error_code("HTTP_401"), "AUTH")
        self.assertEqual(normalize_error_code("LOCAL_EMPTY_RESPONSE"), "EMPTY_RESPONSE")

    def test_callable_adapter_normalizes_exceptions(self):
        adapter = CallableProviderAdapter(
            "test-provider",
            ProviderCapabilities(False, False, False, False),
            lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("private detail")),
        )
        ok, result = adapter.execute("model", [{"role": "user", "content": "x"}])
        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "PROVIDER_ERROR")
        self.assertNotIn("private detail", str(result))


if __name__ == "__main__":
    unittest.main(verbosity=2)
