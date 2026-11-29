"""Provider adapter contracts and normalized response types."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol


@dataclass(frozen=True)
class ProviderCapabilities:
    supports_tools: bool
    supports_streaming: bool
    supports_images: bool
    is_local: bool
    max_context_tokens: Optional[int] = None

    def __post_init__(self):
        for field_name in (
            "supports_tools",
            "supports_streaming",
            "supports_images",
            "is_local",
        ):
            if type(getattr(self, field_name)) is not bool:
                raise ValueError("INVALID_PROVIDER_CAPABILITIES")
        if self.max_context_tokens is not None and (
            type(self.max_context_tokens) is not int or self.max_context_tokens <= 0
        ):
            raise ValueError("INVALID_PROVIDER_CONTEXT_LIMIT")


class ProviderAdapter(Protocol):
    name: str
    capabilities: ProviderCapabilities

    def execute(self, model_id: str, messages: list, tools=None, service=None):
        ...


_STABLE_ERROR_CODES = {
    "RATE_LIMIT",
    "TIMEOUT",
    "TRANSIENT",
    "AUTH",
    "INVALID_REQUEST",
    "EMPTY_RESPONSE",
    "PROVIDER_ERROR",
    "PROVIDER_NOT_REGISTERED",
}


def normalize_error_code(error: Any) -> str:
    """Map provider-specific error text to a stable, bounded category."""
    try:
        text = str(error or "UNKNOWN").strip().upper()[:512]
    except Exception:
        return "PROVIDER_ERROR"

    if text in _STABLE_ERROR_CODES:
        return text
    if "429" in text or "RATE LIMIT" in text or "QUOTA" in text:
        return "RATE_LIMIT"
    if (
        "TIMEOUT" in text
        or "TIMED OUT" in text
        or re.search(r"(?<!\d)408(?!\d)", text)
    ):
        return "TIMEOUT"
    if (
        "HTTP_5" in text
        or "LOCAL_HTTP_5" in text
        or "NETWORK_ERROR" in text
        or "CONNECTION_ERROR" in text
        or "CONNECTIONERROR" in text
        or "CONNECTION ERROR" in text
        or "CONNECTION RESET" in text
        or "CONNECTION REFUSED" in text
        or "NETWORK IS UNREACHABLE" in text
        or "MAX RETRIES EXCEEDED" in text
        or "NAME OR SERVICE NOT KNOWN" in text
        or "DNS" in text
        or re.search(r"(?<!\d)(?:500|502|503|504)(?!\d)", text)
    ):
        return "TRANSIENT"
    if (
        re.search(r"(?<!\d)(?:401|403)(?!\d)", text)
        or "UNAUTHORIZED" in text
        or "FORBIDDEN" in text
        or "API KEY" in text
        or "API_KEY" in text
        or text == "AUTH"
        or text.startswith("AUTH_")
        or "AUTHENTICATION" in text
        or "НЕ УСТАНОВЛЕН" in text
    ):
        return "AUTH"
    if (
        "400" in text
        or "INVALID" in text
        or "TOOLS_NOT_SUPPORTED" in text
        or "BAD_REQUEST" in text
        or "UNSUPPORTED" in text
    ):
        return "INVALID_REQUEST"
    if "EMPTY" in text or "ПУСТ" in text:
        return "EMPTY_RESPONSE"
    if "PROVIDER_NOT_REGISTERED" in text:
        return "PROVIDER_NOT_REGISTERED"
    return "PROVIDER_ERROR"


def normalize_provider_result(provider: str, model_id: str, ok: Any, raw: Any):
    """Preserve legacy fields while attaching stable error and retry metadata."""
    if type(ok) is not bool or not isinstance(raw, dict):
        ok = False
        payload = {"error": "INVALID_PROVIDER_RESPONSE"}
    else:
        payload = dict(raw)

    payload.setdefault("provider", provider)
    payload.setdefault("model", model_id)

    if ok and not (payload.get("answer") or payload.get("tool_calls")):
        ok = False
        payload["error"] = "EMPTY_PROVIDER_RESPONSE"

    if ok:
        payload["provider_error_code"] = None
        payload["retryable"] = False
        return True, payload

    error_value = payload.get("error")
    if error_value is None:
        error_value = payload.get("provider_error_code")
    code = normalize_error_code(error_value)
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
        if not isinstance(name, str) or not name.strip():
            raise ValueError("INVALID_PROVIDER_NAME")
        if not isinstance(capabilities, ProviderCapabilities):
            raise ValueError("INVALID_PROVIDER_CAPABILITIES")
        if not callable(call):
            raise ValueError("INVALID_PROVIDER_CALL")
        self.name = name.strip()
        self.capabilities = capabilities
        self._call = call

    def execute(self, model_id: str, messages: list, tools=None, service=None):
        try:
            result = self._call(
                model_id, messages, tools=tools, service=service
            )
            if not isinstance(result, tuple) or len(result) != 2:
                return normalize_provider_result(
                    self.name, model_id, False,
                    {"error": "INVALID_PROVIDER_RESPONSE"},
                )
            ok, raw = result
        except Exception:
            ok, raw = False, {"error": "PROVIDER_EXCEPTION"}
        return normalize_provider_result(self.name, model_id, ok, raw)
