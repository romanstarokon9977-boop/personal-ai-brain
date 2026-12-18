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
    MODEL_STATUS = "model_status"
    LOCAL_LIST = "local_list"
    LOCAL_QWEN3 = "local_qwen3"
    LOCAL_STOP = "local_stop"
    MODEL_AUTO = "model_auto"
    LOCAL_QWEN25 = "local_qwen25"
    MODE_STATUS = "mode_status"
    MODE_CONVERSATION = "mode_conversation"
    MODE_RESEARCH = "mode_research"
    MODE_PROGRAMMING = "mode_programming"
    MODE_LEARNING = "mode_learning"
    MODE_AUTONOMOUS = "mode_autonomous"
    CLOUD_LIST = "cloud_list"
    MEMORY_SHOW = "memory_show"
    MEMORY_ALL = "memory_all"
    MEMORY_CANDIDATES = "memory_candidates"
    CHAT_CONTEXT = "chat_context"
    DASHBOARD = "dashboard"
    MODEL_RATING = "model_rating"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Resolution:
    intent: Intent
    original: str


# Deliberately bounded grammar, not a semantic classifier.
# Full matches prevent instructions embedded in quotations or longer requests.
_RULES = (
    (Intent.MEMORY_SHOW, r"покажи (?:мою |сохраненную )?память"),
    (Intent.MEMORY_ALL, r"покажи все записи памяти"),
    (Intent.MEMORY_CANDIDATES, r"покажи (?:очередь|кандидатов) памяти"),
    (Intent.CHAT_CONTEXT, r"покажи (?:текущий )?контекст чата"),
    (Intent.DASHBOARD, r"покажи (?:панель управления|панель brain|панель брейна)"),
    (Intent.MODEL_RATING, r"покажи рейтинг моделей"),
    (Intent.LOCAL_QWEN25, r"(?:включи|выбери|запусти) локальную модель qwen\s*2\.5(?: 3b)?"),
    (Intent.MODE_STATUS, r"(?:какой сейчас режим работы|покажи текущий режим работы)"),
    (Intent.MODE_CONVERSATION, r"(?:включи|выбери) режим общения"),
    (Intent.MODE_RESEARCH, r"(?:включи|выбери) режим исследования"),
    (Intent.MODE_PROGRAMMING, r"(?:включи|выбери) режим программирования"),
    (Intent.MODE_LEARNING, r"(?:включи|выбери) режим обучения"),
    (Intent.MODE_AUTONOMOUS, r"(?:включи|выбери) режим автономного исполнения"),
    (Intent.CLOUD_LIST, r"покажи (?:доступные |список )?(?:облачные|бесплатные) модели"),

    (Intent.MODEL_STATUS, r"(?:какая модель сейчас выбрана|покажи выбранную модель)"),
    (Intent.LOCAL_LIST, r"(?:покажи (?:доступные |список )?локальные модели|какие локальные модели доступны)"),
    (Intent.LOCAL_QWEN3, r"(?:включи|выбери|запусти) локальную модель qwen3"),
    (Intent.LOCAL_STOP, r"останови локальн(?:ую модель|ые модели|ый сервер)"),
    (Intent.MODEL_AUTO, r"(?:верни|включи) автоматический (?:выбор модели|подбор модели)"),
    (Intent.SYSTEM_STATUS, r"(?:статус|status|(?:покажи|проверь) (?:текущий )?(?:статус|состояние) (?:системы|brain|брейна)|каково (?:текущее )?состояние (?:системы|brain|брейна))"),
    (Intent.AUDIT_VERIFY, r"(?:журнал проверить|audit verify|(?:проверь|проверить) (?:целостность )?журнал(?:а)?(?: (?:действий|аудита))?)"),
    (Intent.HELP, r"(?:меню команд|покажи (?:меню|список) команд|какие команды доступны)"),
    (Intent.TASK_LIST, r"(?:задачи|tasks|покажи (?:список )?задач(?:и)?|какие задачи у меня есть)"),
    (Intent.CHAT_LIST, r"(?:чаты|покажи (?:список )?чат(?:ы|ов))"),
    (Intent.MEMORY_STATUS, r"(?:память статус|покажи (?:статус|состояние) памяти|каково состояние памяти)"),
)


def resolve(text: str) -> Resolution:
    """Recognize only direct, single-line, bounded system requests.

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
    Intent.CLOUD_LIST: "модели",
    Intent.MEMORY_SHOW: "память",
    Intent.MEMORY_ALL: "память показать",
    Intent.MEMORY_CANDIDATES: "память кандидаты",
    Intent.DASHBOARD: "панель",
    Intent.MODEL_RATING: "рейтинг",
}


def read_only_command(text: str) -> str | None:
    """Return an existing read-only CLI command, or leave input untouched."""
    return _READ_ONLY_COMMANDS.get(resolve(text).intent)


# Explicit direct-terminal model commands only. No free-form model aliases.
_MODEL_COMMANDS = {
    Intent.MODEL_STATUS: "model",
    Intent.LOCAL_LIST: "local list",
    Intent.LOCAL_QWEN3: "local use qwen3",
    Intent.LOCAL_QWEN25: "local use granite",
    Intent.LOCAL_STOP: "local stop",
    Intent.MODEL_AUTO: "model auto",
}


def model_command(text: str) -> str | None:
    """Translate explicit user model intent, not model output or history."""
    return _MODEL_COMMANDS.get(resolve(text).intent)


_MODE_COMMANDS = {
    Intent.MODE_STATUS: "режим",
    Intent.MODE_CONVERSATION: "режим общение",
    Intent.MODE_RESEARCH: "режим исследование",
    Intent.MODE_PROGRAMMING: "режим программирование",
    Intent.MODE_LEARNING: "режим обучение",
    Intent.MODE_AUTONOMOUS: "режим автономное исполнение",
}


def mode_command(text: str) -> str | None:
    return _MODE_COMMANDS.get(resolve(text).intent)


def cloud_model_id(text: str, aliases=()) -> str | None:
    """Accept an explicit full provider/model identifier, preserving its case."""
    if not isinstance(text, str) or len(text) > 512:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    match = re.fullmatch(
        r"(?:выбери|включи) облачную модель (?:([a-z0-9_~-]+/[a-z0-9_.-]*[a-z0-9_-](?::[a-z0-9_-]+)?|gemini-[0-9]+(?:\.[0-9]+)*-[a-z0-9-]+))[.!?]?",
        text.strip(), re.IGNORECASE,
    )
    if match and match.group(1).isascii():
        return match.group(1)
    alias = re.fullmatch(r"(?:выбери|включи) (?:облачную модель|модель gemini) ([a-z0-9_.-]+)[.!?]?", text.strip(), re.IGNORECASE)
    if alias and alias.group(1).isascii():
        return next((name for name in aliases if name.casefold() == alias.group(1).casefold()), None)
    return None


def inspection_command(text: str) -> str | None:
    """Bounded read-only arguments; no arbitrary command generation."""
    if resolve(text).intent == Intent.CHAT_CONTEXT:
        return "контекст"
    if not isinstance(text, str) or len(text) > 512:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    match = re.fullmatch(r"покажи (?:подробности|состояние) задачи ([0-9a-f]{8})[.!?]?",
                         text.strip(), re.IGNORECASE)
    if match and match.group(1).isascii():
        return "задача " + match.group(1).lower()
    return None


def chat_task_command(text: str) -> str | None:
    """Translate explicit terminal requests; preserve user payload verbatim."""
    if not isinstance(text, str) or len(text) > 512:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    text = text.strip()
    rules = (
        (r"создай новый чат", "новый чат"),
        (r'создай (?:новый )?чат(?: с названием)? (.+)', "новый чат "),
        (r'переименуй (?:текущий |активный )?чат в (.+)', "чат название "),
        (r"открой чат (?:номер )?([1-9][0-9]{0,8})[.!?]?", "чат "),
        (r"создай задачу(?: с названием)? (.+)", "задача создать "),
        (r"начни задачу ([0-9a-f]{8})[.!?]?", "задача начать "),
        (r"продолжи задачу ([0-9a-f]{8})[.!?]?", "задача продолжить "),
        (r"прерви задачу ([0-9a-f]{8})[.!?]?", "задача прервать "),
        (r"заверши задачу ([0-9a-f]{8})[.!?]?", "задача завершить "),
    )
    for pattern, prefix in rules:
        match = re.fullmatch(pattern, text, re.IGNORECASE)
        if match:
            return prefix + (match.group(1).strip() if match.lastindex else "")
    return None


def memory_command(text: str) -> str | None:
    """Translate bounded direct memory requests; never authorize deletion."""
    if not isinstance(text, str) or len(text) > 512:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    rules = (
        (r"найди в памяти[: ]+(.+)", "память найти "),
        (r"покажи (?:карточку|происхождение) записи памяти (?:id )?([0-9a-f]{8,36})[.!?]?", "память карточка "),
        (r"подтверди кандидата памяти (?:id )?(cand_[0-9]{8}_[0-9]{6}_[0-9a-f]{12}|[0-9a-f]{8,36})[.!?]?", "память подтвердить "),
    )
    for pattern, prefix in rules:
        match = re.fullmatch(pattern, text.strip(), re.IGNORECASE)
        if match:
            return prefix + match.group(1).strip()
    return None


def memory_edit_request(text: str):
    """Parse an explicit owner-terminal edit; authorization stays in the handler."""
    if not isinstance(text, str) or len(text) > 8192:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    match = re.fullmatch(
        r"измени запись памяти ([0-9a-f]{8}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}) на:\s*(.+)",
        text.strip(), re.IGNORECASE,
    )
    if match:
        return match.group(1).lower(), match.group(2).strip()
    return None


def categorized_memory_request(text):
    """Explicit owner category, independent of model classification."""
    if not isinstance(text, str) or len(text) > 8192 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return None
    aliases = {
        "моральные принципы": "moral_rules",
        "архитектурные принципы": "arch_rules",
        "правила разработки": "dev_rules",
        "мои предпочтения": "preferences",
        "информацию о себе": "brain_info",
        "факт": "facts",
    }
    for phrase, category in aliases.items():
        match = re.fullmatch(r"запомни " + phrase + r"(?:\s*:\s*|\s+)(.+)", text.strip(), re.IGNORECASE)
        if match and match.group(1).strip():
            return category, match.group(1).strip()
    return None


def moral_principles_read_request(text):
    """Bounded read-only terminal command, never a model-generated action."""
    if not isinstance(text, str) or len(text) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in text):
        return False
    return re.fullmatch(
        r"(?:покажи (?:свои |действующие )?моральные принципы(?: владельца)?|какие моральные принципы владельца ты обязан учитывать при принятии решений)[.!?]?",
        text.strip(), re.IGNORECASE,
    ) is not None
