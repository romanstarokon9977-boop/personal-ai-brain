import unittest
from unittest import mock

import brain

from providers import (
    CallableProviderAdapter,
    ProviderCapabilities,
    ProviderRegistry,
)


class ProviderSwitchingTests(unittest.TestCase):
    def setUp(self):
        self.old_mode = brain.ACTIVE_MODE
        brain.ACTIVE_MODE = "conversation"

    def tearDown(self):
        brain.ACTIVE_MODE = self.old_mode

    def test_registry_switches_adapter_by_controller_layer(self):
        calls = []
        caps = ProviderCapabilities(True, False, False, False)

        def make_call(name):
            def call(model_id, messages, tools=None, service=None):
                calls.append((name, model_id))
                return True, {"answer": name}
            return call

        registry = ProviderRegistry()
        registry.register(
            "API", CallableProviderAdapter("openrouter", caps, make_call("api"))
        )
        registry.register(
            "GEMINI", CallableProviderAdapter("gemini", caps, make_call("gemini"))
        )

        api_ok, api_result = registry.execute("api", "model-a", [])
        gemini_ok, gemini_result = registry.execute("GEMINI", "model-b", [])

        self.assertTrue(api_ok and gemini_ok)
        self.assertEqual(api_result["answer"], "api")
        self.assertEqual(gemini_result["answer"], "gemini")
        self.assertEqual(calls, [("api", "model-a"), ("gemini", "model-b")])

    def test_brain_registers_all_supported_controller_layers(self):
        for layer in ("API", "GEMINI", "LOCAL"):
            self.assertIsNotNone(brain.PROVIDER_REGISTRY.get(layer))
        self.assertFalse(brain.PROVIDER_REGISTRY.capabilities("API").is_local)
        self.assertTrue(brain.PROVIDER_REGISTRY.capabilities("LOCAL").is_local)
        self.assertFalse(brain.PROVIDER_REGISTRY.capabilities("API").supports_streaming)

    def test_duplicate_layer_registration_is_rejected(self):
        registry = ProviderRegistry()
        adapter = CallableProviderAdapter(
            "provider-a", ProviderCapabilities(False, False, False, False),
            lambda *args, **kwargs: (True, {"answer": "ok"}),
        )
        registry.register("API", adapter)
        with self.assertRaisesRegex(ValueError, "PROVIDER_LAYER_ALREADY_REGISTERED"):
            registry.register("api", adapter)

    def test_invalid_registration_is_rejected(self):
        registry = ProviderRegistry()
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_LAYER"):
            registry.register(" ", object())
        with self.assertRaisesRegex(ValueError, "INVALID_PROVIDER_ADAPTER"):
            registry.register("API", object())

    def test_unregistered_layer_fails_without_calling_a_provider(self):
        registry = ProviderRegistry()
        ok, result = registry.execute("UNKNOWN", "model", [])
        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "PROVIDER_NOT_REGISTERED")
        self.assertFalse(result["retryable"])

    def test_registry_normalizes_custom_adapter_results_and_exceptions(self):
        caps = ProviderCapabilities(False, False, False, False)

        class RawAdapter:
            name = "raw"
            capabilities = caps

            def execute(self, model_id, messages, tools=None, service=None):
                return False, {"error": "HTTP_429"}

        class BrokenAdapter:
            name = "broken"
            capabilities = caps

            def execute(self, model_id, messages, tools=None, service=None):
                raise RuntimeError("must not leak this exception")

        registry = ProviderRegistry()
        registry.register("API", RawAdapter())
        registry.register("LOCAL", BrokenAdapter())
        ok, retry = registry.execute("API", "model", [])
        broken_ok, broken = registry.execute("LOCAL", "model", [])
        self.assertFalse(ok)
        self.assertEqual(retry["provider_error_code"], "RATE_LIMIT")
        self.assertTrue(retry["retryable"])
        self.assertFalse(broken_ok)
        self.assertEqual(broken["provider_error_code"], "PROVIDER_ERROR")
        self.assertNotIn("must not leak", str(broken))

    def test_builtin_adapters_wrap_existing_provider_clients(self):
        service = {"url": "http://127.0.0.1:8085", "model": "local"}
        with mock.patch.object(
            brain, "ask_model", return_value=(True, {"answer": "api"})
        ) as api_call:
            api_ok, api_result = brain.PROVIDER_REGISTRY.execute("API", "api-model", [])
        with mock.patch.object(
            brain, "ask_gemini_model", return_value=(True, {"answer": "gemini"})
        ) as gemini_call:
            gemini_ok, gemini_result = brain.PROVIDER_REGISTRY.execute("GEMINI", "gemini-model", [])
        with mock.patch.object(
            brain, "ask_local_model", return_value=(True, {"answer": "local"})
        ) as local_call:
            local_ok, local_result = brain.PROVIDER_REGISTRY.execute(
                "LOCAL", "local-model", [], service=service
            )
        self.assertTrue(api_ok and gemini_ok and local_ok)
        self.assertEqual(api_result["answer"], "api")
        self.assertEqual(gemini_result["answer"], "gemini")
        self.assertEqual(local_result["answer"], "local")
        api_call.assert_called_once()
        gemini_call.assert_called_once()
        local_call.assert_called_once_with(service, [], tools=None)

    def test_controller_routes_all_layers_through_registry(self):
        diag = {
            "input_size": 10,
            "budget": 100,
            "output_size": 10,
            "used_pct": 10,
            "messages_in": 1,
            "messages_out": 1,
            "trimmed": False,
        }
        original_messages = [{"role": "user", "content": "hello"}]
        for layer in ("API", "GEMINI", "LOCAL"):
            with self.subTest(layer=layer):
                service = {"url": "http://127.0.0.1:8085", "model": "local"}
                with mock.patch.object(
                    brain.context_manager,
                    "prepare_context",
                    side_effect=lambda messages, _layer: (messages, diag),
                ), mock.patch.object(
                    brain.PROVIDER_REGISTRY,
                    "execute",
                    return_value=(True, {"answer": "ok"}),
                ) as execute, mock.patch.object(
                    brain, "controller_resolve_local", return_value=service
                ), mock.patch.object(
                    brain, "check_local_health", return_value=True
                ), mock.patch.object(
                    brain, "get_model_stats", return_value={}
                ):
                    ok, result = brain.controller_execute(
                        {"model": "model-a", "layer": layer},
                        original_messages,
                    )
                self.assertTrue(ok)
                self.assertEqual(result["answer"], "ok")
                self.assertEqual(execute.call_args.args[0], layer)
                self.assertEqual(execute.call_args.args[1], "model-a")
                if layer == "LOCAL":
                    self.assertEqual(execute.call_args.kwargs["service"], service)

    def test_transient_policy_uses_normalized_categories(self):
        self.assertTrue(brain.is_transient_error("LOCAL_TIMEOUT"))
        self.assertTrue(brain.is_transient_error("HTTP_503"))
        self.assertTrue(brain.is_transient_error("RATE_LIMIT"))
        self.assertFalse(brain.is_transient_error("AUTH"))
        self.assertEqual(brain.classify_error("PROVIDER_NOT_REGISTERED"), "PROVIDER_NOT_REGISTERED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
