"""Provider adapter interfaces used by Personal AI Brain."""
from providers.base import (
    CallableProviderAdapter,
    ProviderCapabilities,
    normalize_error_code,
    normalize_provider_result,
)
from providers.registry import ProviderRegistry

__all__ = [
    "CallableProviderAdapter",
    "ProviderCapabilities",
    "ProviderRegistry",
    "normalize_error_code",
    "normalize_provider_result",
]
