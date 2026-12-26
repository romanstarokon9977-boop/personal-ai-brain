"""Ephemeral, single-attempt continuation of a truncated interactive LOCAL answer.

No persistence, implicit commands, cloud routes or tool execution.
A continuation is a new text inference, not an exact token-level resume.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

_CAPTURE = ContextVar("local_continuation_capture", default=None)
MAX_SNAPSHOT_CHARS = 32000
MAX_PARTIAL_CHARS = 16000
COMMAND = "Продолжи незавершённый ответ"
CONTINUATION_PROMPT = (
    "Продолжи предыдущий незавершённый ответ с места обрыва. "
    "Не повторяй уже изложенное, заверши мысль кратко и полно. "
    "Соблюдай исходный запрос и формат."
)


def command_intent(text):
    return " ".join(str(text).strip().lower().split()).rstrip(".!?") in {
        "продолжи незавершённый ответ", "продолжи незавершенный ответ",
        "продолжить незавершённый ответ", "продолжить незавершенный ответ",
        "local continue",
    }


@contextmanager
def capture_turn():
    collector = []
    token = _CAPTURE.set(collector)
    try:
        yield collector
    finally:
        _CAPTURE.reset(token)


@dataclass(frozen=True, repr=False)
class PendingAnswer:
    chat_id: str | None
    model_id: str
    original_question: str
    # Immutable role/name/content tuples, no tool metadata.
    snapshot: tuple
    partial: str

    def messages(self):
        result = []
        for role, name, content in self.snapshot:
            item = {"role": role, "content": content}
            if name is not None:
                item["name"] = name
            result.append(item)
        result.extend([
            {"role": "assistant", "content": self.partial},
            {"role": "user", "content": CONTINUATION_PROMPT},
        ])
        return result


def capture_failure(model_id, messages, result):
    collector = _CAPTURE.get()
    if collector is None or result.get("error") != "LOCAL_GENERATION_LIMIT_REACHED":
        return
    partial = result.get("local_partial_answer")
    if not isinstance(partial, str) or not partial.strip() or len(partial) > MAX_PARTIAL_CHARS:
        return
    generation = result.get("local_generation")
    if not isinstance(generation, dict) or generation.get("tier") not in {"standard", "extended", "structured"}:
        return
    snapshot = []
    for item in messages:
        if not isinstance(item, dict):
            return
        role, content, name = item.get("role"), item.get("content"), item.get("name")
        if (role not in {"system", "assistant", "user"} or not isinstance(content, str)
                or item.get("tool_calls") or "[РЕЗУЛЬТАТ ИНСТРУМЕНТА]" in content
                or (name is not None and not isinstance(name, str))):
            return
        snapshot.append((role, name, content))
    if not snapshot or sum(len(item[2]) for item in snapshot) > MAX_SNAPSHOT_CHARS:
        return
    last = next((item for item in reversed(snapshot) if item[0] != "system"), None)
    if not last or last[0] != "user":
        return
    # No need to keep multiple failed/review snapshots in RAM.
    collector[:] = [PendingAnswer(None, model_id, last[2], tuple(snapshot), partial)]


def bind_pending(collector, chat_id, model_id, question, result):
    if len(collector) != 1 or result.get("error") != "LOCAL_GENERATION_LIMIT_REACHED":
        return None
    candidate = collector[0]
    if (candidate.model_id != model_id or candidate.original_question != question
            or candidate.partial != result.get("local_partial_answer")):
        return None
    return PendingAnswer(chat_id, model_id, question, candidate.snapshot, candidate.partial)


def route_matches(pending, chat_id, state):
    return (isinstance(pending, PendingAnswer) and pending.chat_id == chat_id
            and state.get("model_lock_layer") == "LOCAL"
            and state.get("model_lock") == pending.model_id)
