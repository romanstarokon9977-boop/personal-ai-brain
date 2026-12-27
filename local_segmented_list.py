"""Bounded, RAM-only execution of explicitly formatted LOCAL numbered lists.

Planner owns the DAG, Verifier owns structural acceptance. No tools, external
providers, persistent task records or unverified text are used as checkpoints.
"""
from dataclasses import dataclass, field
import re
import planner
import verifier

_REQUEST = re.compile(
    r"(?:напиши|составь)\s+([0-9]{1,3})\s+пронумерованных\s+предложений\s+"
    r"(?:о|об|про)\s+([^.!?\n]{1,180})\.\s+"
    r"каждое\s+предложение\s+должно\s+содержать\s+не\s+менее\s+"
    r"([0-9]{1,2})\s+слов(?:а)?\.\s*(?:не\s+сокращай\s+список[.!]?)?",
    re.IGNORECASE,
)
RESUME = "Продолжи список"
MAX_ATTEMPTS_PER_SEGMENT = 2


def parse_request(question):
    match = _REQUEST.fullmatch(question.strip()) if isinstance(question, str) else None
    if not match:
        return None
    count, topic, minimum = int(match[1]), match[2].strip(), int(match[3])
    if not 21 <= count <= 100 or not 1 <= minimum <= 20 or not topic:
        return None
    return count, topic, minimum


def command_intent(question):
    text = " ".join(question.lower().strip().split()).rstrip(".!?")
    if text in {"продолжи список", "local list continue"}:
        return "resume"
    if text in {"статус списка", "local list status"}:
        return "status"
    if text in {"отмени список", "local list cancel"}:
        return "cancel"
    return None


@dataclass(repr=False)
class ListSession:
    chat_id: str | None
    model_id: str
    goal: str
    count: int
    topic: str
    minimum_words: int
    plan: dict
    lines: list = field(default_factory=list)
    keys: set = field(default_factory=set)
    attempts: dict = field(default_factory=dict)
    last_error: str | None = None

    @classmethod
    def create(cls, chat_id, model_id, question, spec):
        count, topic, minimum = spec
        return cls(chat_id, model_id, question, count, topic, minimum,
                   planner.build_local_numbered_plan(question, count, minimum))

    @property
    def completed(self):
        return self.plan["status"] == "completed"

    def matches(self, chat_id, state):
        return (self.chat_id == chat_id and state.get("model_lock") == self.model_id
                and state.get("model_lock_layer") == "LOCAL"
                and state.get("model_lock_type") == "MANUAL")

    def status(self):
        return f"Проверено {len(self.lines)}/{self.count}; " + (
            "структура завершена" if self.completed else "список не завершён"
        )

    def run(self, execute, emit=print):
        """Sequential segments; pause on any failure, explicit bounded retry."""
        while not self.completed:
            ready = planner.get_ready_steps(self.plan)
            if len(ready) != 1:
                self.last_error = "SEGMENT_PLAN_INVALID"
                break
            step = ready[0]
            step_id = step["id"]
            start = len(self.lines) + 1
            end = min(start + 9, self.count)
            if step_id != f"segment_{start:03d}":
                self.last_error = "SEGMENT_PLAN_INVALID"
                break
            if self.attempts.get(step_id, 0) >= MAX_ATTEMPTS_PER_SEGMENT:
                self.last_error = "SEGMENT_RETRY_LIMIT"
                break
            self.attempts[step_id] = self.attempts.get(step_id, 0) + 1
            prompt = (
                f"Тема: {self.topic}.\n"
                f"Напиши только пункты {start}–{end} из списка из {self.count} предложений. "
                f"Каждый пункт: номер с точкой, одно законченное предложение "
                f"не менее {self.minimum_words} слов, с точкой в конце. "
                "Без заголовков, пояснений, сокращений с точками и повторов."
            )
            if self.lines:
                # Bounded topic continuity; never feed the whole prior list.
                prompt += "\nПоследняя проверенная строка (не повторяй): " + self.lines[-1][-240:]
            if self.last_error:
                prompt += "\nИсправь формат: строго соблюдай номера, длину и завершённость."
            emit(f"[LOCAL_SEGMENT] range={start}-{end} attempt={self.attempts[step_id]}")
            try:
                ok, result = execute(prompt)
            except Exception:
                self.last_error = "SEGMENT_DISPATCH_FAILED"
                break
            if not ok or not isinstance(result, dict):
                code = result.get("error") if isinstance(result, dict) else None
                self.last_error = code if isinstance(code, str) and re.fullmatch(
                    r"[A-Z0-9_]{1,80}", code) else "SEGMENT_DISPATCH_FAILED"
                break
            checked = verifier.verify_numbered_segment(
                result.get("answer"), start, end, self.minimum_words, self.keys
            )
            if not checked["ok"]:
                self.last_error = checked["error"]
                break
            if end == self.count:
                final = verifier.verify_numbered_segment(
                    "\n".join(self.lines + checked["lines"]), 1, self.count, self.minimum_words
                )
                if not final["ok"]:
                    self.last_error = final["error"]
                    break
            planner.start_step(self.plan, step_id)
            planner.complete_step(self.plan, step_id, checked["criteria"])
            self.lines.extend(checked["lines"])
            self.keys.update(checked["keys"])
            self.last_error = None
            emit(f"[LOCAL_SEGMENT] verified={len(self.lines)}/{self.count}")
        return self.completed
