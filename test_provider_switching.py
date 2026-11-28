import unittest

import brain

from providers import CallableProviderAdapter, ProviderCapabilities, ProviderRegistry


class ProviderSwitchingTests(unittest.TestCase):
    def test_registry_switches_adapter_by_controller_layer(self):
        calls = []
        caps = ProviderCapabilities(True, False, False, False)

        def make_call(name):
            def call(model_id, messages, tools=None, service=None):
                calls.append((name, model_id))
                return True, {"answer": name}
            return call

        registry = ProviderRegistry()
        registry.register("API", CallableProviderAdapter("openrouter", caps, make_call("api")))
        registry.register("GEMINI", CallableProviderAdapter("gemini", caps, make_call("gemini")))

        api_ok, api_result = registry.execute("API", "model-a", [])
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

    def test_unregistered_layer_fails_without_calling_a_provider(self):
        registry = ProviderRegistry()
        ok, result = registry.execute("UNKNOWN", "model", [])
        self.assertFalse(ok)
        self.assertEqual(result["provider_error_code"], "PROVIDER_NOT_REGISTERED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
