"""Small registry for provider adapters selected by controller layer."""
from __future__ import annotations

from providers.base import (
    ProviderAdapter,
    ProviderCapabilities,
    normalize_provider_result,
)


class ProviderRegistry:
    def __init__(self):
        self._adapters = {}

    @staticmethod
    def _layer_key(layer):
        if not isinstance(layer, str):
            return None
        key = layer.strip().upper()
        return key or None

    def register(self, layer: str, adapter: ProviderAdapter) -> None:
        key = self._layer_key(layer)
        if key is None:
            raise ValueError("INVALID_PROVIDER_LAYER")
        if key in self._adapters:
            raise ValueError("PROVIDER_LAYER_ALREADY_REGISTERED")
        if (
            not isinstance(getattr(adapter, "name", None), str)
            or not adapter.name.strip()
            or not isinstance(getattr(adapter, "capabilities", None), ProviderCapabilities)
            or not callable(getattr(adapter, "execute", None))
        ):
            raise ValueError("INVALID_PROVIDER_ADAPTER")
        self._adapters[key] = adapter

    def get(self, layer: str):
        key = self._layer_key(layer)
        return self._adapters.get(key) if key is not None else None

    def capabilities(self, layer: str):
        adapter = self.get(layer)
        return adapter.capabilities if adapter else None

    def execute(self, layer: str, model_id: str, messages: list, tools=None, service=None):
        key = self._layer_key(layer)
        adapter = self.get(key)
        if adapter is None:
            return False, {
                "error": "PROVIDER_NOT_REGISTERED",
                "provider_error_code": "PROVIDER_NOT_REGISTERED",
                "retryable": False,
                "model": model_id,
            }
        if not isinstance(model_id, str) or not model_id.strip() or not isinstance(messages, list):
            return normalize_provider_result(
                adapter.name, model_id, False, {"error": "INVALID_REQUEST"}
            )
        try:
            result = adapter.execute(
                model_id, messages, tools=tools, service=service
            )
            if not isinstance(result, tuple) or len(result) != 2:
                return normalize_provider_result(
                    adapter.name, model_id, False,
                    {"error": "INVALID_PROVIDER_RESPONSE"},
                )
            ok, raw = result
            return normalize_provider_result(adapter.name, model_id, ok, raw)
        except Exception:
            return normalize_provider_result(
                adapter.name, model_id, False, {"error": "PROVIDER_EXCEPTION"}
            )
