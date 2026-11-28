"""Provider adapter contracts and normalized response types."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol


@dataclass(frozen=True)
class ProviderCapabilities:
    supports_tools: bool
    supports_streaming: bool
    supports_images: bool
    is_local: bool
    max_context_tokens: Optional[int] = None


class ProviderAdapter(Protocol):
    name: str
    capabilities: ProviderCapabilities

    def execute(self, model_id: str, messages: list, tools=None, service=None):
        ...


def normalize_error_code(error: Any) -> str:
    text = str(error or "UNKNOWN").strip().upper()
    if "429" in text or "RATE LIMIT" in text or "QUOTA" in text:
        return "RATE_LIMIT"
    if "TIMEOUT" in text or "TIMED OUT" in text:
        return "TIMEOUT"
    if "HTTP_5" in text or "LOCAL_HTTP_5" in text or "502" in text or "503" in text or "504" in text:
        return "TRANSIENT"
    if "401" in text or "403" in text or "UNAUTHORIZED" in text or "API KEY" in text:
        return "AUTH"
    if "400" in text or "INVALID" in text or "TOOLS_NOT_SUPPORTED" in text:
        return "INVALID_REQUEST"
    if "EMPTY" in text or "ПУСТ" in text:
        return "EMPTY_RESPONSE"
    if text == "PROVIDER_EXCEPTION":
        return "PROVIDER_ERROR"
    if text == "PROVIDER_NOT_REGISTERED":
        return text
    return "PROVIDER_ERROR"


def normalize_provider_result(provider: str, model_id: str, ok: bool, raw: Any):
    payload = dict(raw) if isinstance(raw, dict) else {"error": "INVALID_PROVIDER_RESPONSE"}
    payload.setdefault("provider", provider)
    payload.setdefault("model", model_id)
    if ok:
        payload["provider_error_code"] = None
        payload["retryable"] = False
        return True, payload

    code = normalize_error_code(payload.get("error"))
    payload["provider_error_code"] = code
    payload["retryable"] = code in {"RATE_LIMIT", "TIMEOUT", "TRANSIENT"}
    return False, payload


class CallableProviderAdapter:
    """Adapter around an existing provider call, preserving the legacy result contract."""

    def __init__(
        self,
        name: str,
        capabilities: ProviderCapabilities,
        call: Callable,
    ):
        self.name = name
        self.capabilities = capabilities
        self._call = call

    def execute(self, model_id: str, messages: list, tools=None, service=None):
        try:
            ok, raw = self._call(
                model_id, messages, tools=tools, service=service
            )
        except Exception:
            ok, raw = False, {"error": "PROVIDER_EXCEPTION"}
        return normalize_provider_result(self.name, model_id, ok, raw)
