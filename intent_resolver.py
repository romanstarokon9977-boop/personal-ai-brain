"""Provider-independent intent recognition; never executes or authorizes actions."""

from dataclasses import dataclass
from enum import Enum
import re


class Intent(str, Enum):
    CHAT = "chat"
    SYSTEM_STATUS = "system_status"
    AUDIT_VERIFY = "audit_verify"
    HELP = "help"
    TASK_LIST = "task_list"
    CHAT_LIST = "chat_list"
    MEMORY_STATUS = "memory_status"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Resolution:
    intent: Intent
    original: str


# Deliberately bounded grammar, not a semantic classifier.
# Full matches prevent instructions embedded in quotations or longer requests.
_RULES = (
    (Intent.SYSTEM_STATUS, r"(?:статус|status|(?:покажи|проверь) (?:текущий )?(?:статус|состояние) (?:системы|brain|брейна)|каково (?:текущее )?состояние (?:системы|brain|брейна))"),
    (Intent.AUDIT_VERIFY, r"(?:журнал проверить|audit verify|(?:проверь|проверить) (?:целостность )?журнал(?:а)?(?: (?:действий|аудита))?)"),
    (Intent.HELP, r"(?:меню команд|покажи (?:меню|список) команд|какие команды доступны)"),
    (Intent.TASK_LIST, r"(?:задачи|tasks|покажи (?:список )?задач(?:и)?|какие задачи у меня есть)"),
    (Intent.CHAT_LIST, r"(?:чаты|покажи (?:список )?чат(?:ы|ов))"),
    (Intent.MEMORY_STATUS, r"(?:память статус|покажи (?:статус|состояние) памяти|каково состояние памяти)"),
)


def resolve(text: str) -> Resolution:
    """Recognize only direct, single-line, bounded read-only requests.

    Unknown text remains CHAT. This result is not permission to execute.
    No provider, history, filesystem, or network is consulted.
    """
    if not isinstance(text, str):
        raise TypeError("intent input must be str")
    if len(text) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return Resolution(Intent.CHAT, text)
    normalized = " ".join(text.casefold().replace("ё", "е").split())
    normalized = normalized.rstrip(".?!").strip()
    if normalized.startswith("пожалуйста, "):
        normalized = normalized[len("пожалуйста, "):]
    if normalized.endswith(", пожалуйста"):
        normalized = normalized[:-len(", пожалуйста")]
    matches = [intent for intent, pattern in _RULES
               if re.fullmatch(pattern, normalized)]
    if len(matches) > 1:
        return Resolution(Intent.AMBIGUOUS, text)
    return Resolution(matches[0] if matches else Intent.CHAT, text)


# Closed adapter: no model-generated commands or arguments.
_READ_ONLY_COMMANDS = {
    Intent.SYSTEM_STATUS: "статус",
    Intent.AUDIT_VERIFY: "журнал проверить",
    Intent.HELP: "меню команд",
    Intent.TASK_LIST: "задачи",
    Intent.CHAT_LIST: "чаты",
    Intent.MEMORY_STATUS: "память статус",
}


def read_only_command(text: str) -> str | None:
    """Return an existing read-only CLI command, or leave input untouched."""
    return _READ_ONLY_COMMANDS.get(resolve(text).intent)
