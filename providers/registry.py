"""Small registry for provider adapters selected by controller layer."""
from __future__ import annotations

from typing import Optional

from providers.base import CallableProviderAdapter


class ProviderRegistry:
    def __init__(self):
        self._adapters = {}

    def register(self, layer: str, adapter: CallableProviderAdapter) -> None:
        key = str(layer).strip().upper()
        if not key or not hasattr(adapter, "execute") or not hasattr(adapter, "capabilities"):
            raise ValueError("INVALID_PROVIDER_ADAPTER")
        self._adapters[key] = adapter

    def get(self, layer: str) -> Optional[CallableProviderAdapter]:
        return self._adapters.get(str(layer).strip().upper())

    def capabilities(self, layer: str):
        adapter = self.get(layer)
        return adapter.capabilities if adapter else None

    def execute(self, layer: str, model_id: str, messages: list, tools=None, service=None):
        adapter = self.get(layer)
        if adapter is None:
            return False, {
                "error": "PROVIDER_NOT_REGISTERED",
                "provider_error_code": "PROVIDER_NOT_REGISTERED",
                "retryable": False,
                "model": model_id,
            }
        return adapter.execute(model_id, messages, tools=tools, service=service)
