"""Data classification and fail-closed secret-transfer guardrails.

Classification is metadata-only. This module never reads configuration files,
environment variables, persisted memory, or credentials.
"""
from __future__ import annotations

import re
from typing import Iterator, Optional

PUBLIC = "PUBLIC"
INTERNAL = "INTERNAL"
PERSONAL = "PERSONAL"
SECRET = "SECRET"
USER_INPUT = "USER_INPUT"

_PUBLIC_NAMES = {"public_reference", "public_document", "public_content"}

_PRIVATE_NAMES = {
    "memory",
    "chat_recall",
    "skill_guidance",
    "user_profile",
    "personal_memory",
    "private_context",
}
_SECRET_NAMES = {"secret", "secrets", "credentials", "api_credentials"}

_PRIVATE_MARKERS = (
    "Контекст профиля и среды",
    "Воспоминания из прошлых обсуждений:",
    "Ниже приведены справочные материалы выбранных навыков",
)

_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:or-v1-)?[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(
        r"\b(?:OPENROUTER_API_KEY|GEMINI_API_KEY|TELEGRAM_BOT_TOKEN|"
        r"API_KEY|ACCESS_TOKEN|CLIENT_SECRET|PASSWORD)\s*[:=]\s*"
        r"[\"']?[A-Za-z0-9._~+/=-]{16,}",
        re.IGNORECASE,
    ),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{24,}", re.IGNORECASE),
)

_PERSONAL_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(
        r"(?<!\w)(?:\+?380[\s().-]*\d{2}[\s().-]*\d{3}[\s().-]*\d{2}[\s().-]*\d{2}"
        r"|0\d{2}[\s().-]*\d{3}[\s().-]*\d{2}[\s().-]*\d{2})(?!\w)"
    ),
    re.compile(r"\bUA\d{27}\b", re.IGNORECASE),
    re.compile(r"\b(?:home|residential|private)\s+address\b", re.IGNORECASE),
    re.compile(
        r"\b(?:passport number|passport details|tax id|national id|bank account number|"
        r"account number|credit card number|date of birth|social security number|"
        r"medical record|my diagnosis|diagnosed with|my medication|my salary|"
        r"my bank account|my home address|my phone number|my email address)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:домашний адрес|номер паспорта|паспортные данные|ИНН|РНОКПП|ІПН|"
        r"номер телефона|номер телефону|дата рождения|дата народження|"
        r"банковский счет|банківський рахунок|номер карты|номер картки|"
        r"мой диагноз|моя болезнь|мои лекарства|моя зарплата|мой адрес|"
        r"мій діагноз|мої ліки|моя зарплата|моя адреса)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:вул(?:иця)?\.?|улица|ул\.|проспект|провулок|переулок|"
        r"будинок|дом|квартира|індекс|почтовый индекс)\s+\S+",
        re.IGNORECASE,
    ),
)

_MAX_SCAN_CHARS = 256_000
_MAX_SCAN_DEPTH = 8


def private_context_allowed(layer: str) -> bool:
    """Only an explicitly named LOCAL route may receive private context."""
    return isinstance(layer, str) and layer == "LOCAL"


def _strings(value, depth: int = 0) -> Iterator[Optional[str]]:
    if depth > _MAX_SCAN_DEPTH:
        yield None
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from _strings(child, depth + 1)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _strings(child, depth + 1)


def contains_secret_data(value) -> bool:
    """Detect common credential formats in bounded text/message structures."""
    scanned = 0
    for text in _strings(value):
        if text is None:
            return True
        remaining = _MAX_SCAN_CHARS - scanned
        if remaining <= 0:
            # Fail closed when the scan budget is exceeded.
            return True
        if len(text) > remaining:
            return True
        chunk = text
        scanned += len(chunk)
        if any(pattern.search(chunk) for pattern in _SECRET_PATTERNS):
            return True
    return False


def redact_secrets(value: str) -> str:
    """Redact recognized credential patterns before diagnostics or logs."""
    if not isinstance(value, str):
        return ""
    result = value
    for pattern in _SECRET_PATTERNS:
        result = pattern.sub("[REDACTED_SECRET]", result)
    return result[:_MAX_SCAN_CHARS]


def _personal_payload_strings(value, depth: int = 0) -> Iterator[Optional[str]]:
    if depth > _MAX_SCAN_DEPTH:
        yield None
        return
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        role = value.get("role")
        if role in {"user", "assistant", "tool"}:
            yield from _strings(value.get("content", ""), depth + 1)
            yield from _strings(value.get("tool_calls", []), depth + 1)
        elif role is None:
            yield from _strings(value, depth + 1)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _personal_payload_strings(child, depth + 1)


def contains_personal_data(value) -> bool:
    """Detect common personal identifiers and private-data phrases in message payloads."""
    scanned = 0
    for text in _personal_payload_strings(value):
        if text is None:
            return True
        remaining = _MAX_SCAN_CHARS - scanned
        if remaining <= 0 or len(text) > remaining:
            return True
        scanned += len(text)
        if any(pattern.search(text) for pattern in _PERSONAL_PATTERNS):
            return True
    return False


def _is_private_context_message(message: dict) -> bool:
    if message.get("name") in _PRIVATE_NAMES or message.get("name") in _SECRET_NAMES:
        return True
    content = message.get("content", "")
    return (
        message.get("role") == "system"
        and isinstance(content, str)
        and any(marker in content for marker in _PRIVATE_MARKERS)
    )


def classify_message(message: dict) -> str:
    """Classify a message by trusted structural metadata and known markers."""
    if not isinstance(message, dict):
        return INTERNAL
    if contains_secret_data(message):
        return SECRET
    role = message.get("role")
    name = message.get("name")
    if isinstance(name, str) and name in _SECRET_NAMES:
        return SECRET
    if isinstance(name, str) and name in _PRIVATE_NAMES:
        return PERSONAL
    if isinstance(name, str) and name in _PUBLIC_NAMES:
        return PUBLIC
    content = message.get("content", "")
    if role == "system" and isinstance(content, str) and any(
        marker in content for marker in _PRIVATE_MARKERS
    ):
        return PERSONAL
    if role in {"user", "assistant", "tool"} and contains_personal_data(message):
        return PERSONAL
    if role == "user":
        return USER_INPUT
    return INTERNAL


def filter_external_messages(
    messages: list[dict], *, allow_personal_user_input: bool = False
) -> list[dict]:
    """Remove private context and secrets; personal payloads require explicit consent."""

    source = list(messages) if isinstance(messages, list) else []
    filtered = []
    for message in source:
        classification = classify_message(message)
        if classification == SECRET:
            continue
        if classification == PERSONAL:
            if allow_personal_user_input and not _is_private_context_message(message):
                filtered.append(message)
            continue
        filtered.append(message)
    removed = len(filtered) != len(source)
    if not any(
        isinstance(message, dict)
        and message.get("role") == "system"
        and message.get("name") == "privacy_boundary"
        for message in filtered
    ):
        filtered.append({
            "role": "system",
            "name": "privacy_boundary",
            "content": (
                "Private memory, prior chat history, user-authored skills or "
                "credential-bearing content were withheld from this external route."
            ),
        })
    return filtered
