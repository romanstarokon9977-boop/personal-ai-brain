"""Bounded, RAM-only execution of explicitly formatted LOCAL numbered lists.

Planner owns the DAG, Verifier owns structural acceptance. No tools, external
providers, persistent task records or unverified text are used as checkpoints.
"""
from dataclasses import dataclass, field
import re
import planner
import verifier
import local_list_quality
import local_semantic_review
import local_language_quality

_REQUEST = re.compile(
    r"(?:напиши|составь)\s+([0-9]{1,3})\s+пронумерованных\s+предложений\s+"
    r"(?:о|об|про)\s+([^.!?\n]{1,180})\.\s+"
    r"каждое\s+предложение\s+должно\s+содержать\s+не\s+менее\s+"
    r"([0-9]{1,2})\s+слов(?:а)?\.\s*(?:не\s+сокращай\s+список[.!]?)?",
    re.IGNORECASE,
)
# Natural direct text-only requests; the long legacy form remains supported.
_SMALL_COUNTS = {
    "одно": 1, "один": 1, "одном": 1, "два": 2, "двух": 2,
    "три": 3, "трёх": 3, "трех": 3, "четыре": 4, "четырёх": 4, "четырех": 4,
    "пять": 5, "пяти": 5, "шесть": 6, "шести": 6, "семь": 7, "семи": 7,
    "восемь": 8, "восьми": 8, "девять": 9, "девяти": 9, "десять": 10, "десяти": 10,
}
_COUNT = r"([0-9]{1,3}|" + "|".join(_SMALL_COUNTS) + r")"
_NATURAL_SUFFIX = (
    r"(?:[,.;]\s*(?:в\s+каждом\s+(?:предложении\s+)?|каждое\s+)?"
    r"(?:минимум|не\s+менее)\s+([0-9]{1,2})\s+слов(?:а)?"
    r"(?:\s+в\s+каждом(?:\s+предложении)?)?)?[.!]?"
)
_NATURAL_DIRECT = re.compile(
    r"(?:напиши|составь|дай|перечисли)\s+" + _COUNT + r"\s+"
    r"(?:пронумерованных\s+)?(?:предложений|предложения|предложение)\s+"
    r"(?:о|об|про)\s+([^.!?;,\n]{1,180}?)" + _NATURAL_SUFFIX, re.IGNORECASE,
)
_NATURAL_EXPLAIN = re.compile(
    r"(?:расскажи|объясни)\s+(?:о|об|про)\s+([^.!?;,\n]{1,180}?)\s+"
    r"в\s+" + _COUNT + r"\s+предложени(?:ях|и)" + _NATURAL_SUFFIX, re.IGNORECASE,
)


def _count(value):
    return int(value) if value.isascii() and value.isdigit() else _SMALL_COUNTS[value.casefold()]


RESUME = "Продолжи список"
MAX_ATTEMPTS_PER_ITEM = 3
MAX_OUTLINE_ATTEMPTS = 2
# Preflight variants are bounded; they never count as generation attempts.
MAX_PREFLIGHT_VARIANTS = 6
MAX_REJECTED_CHARS = 6000
_LAYOUT_ERRORS = {"SEGMENT_COUNT_MISMATCH", "SEGMENT_NUMBER_MISMATCH"}


def parse_request(question):
    match = _REQUEST.fullmatch(question.strip()) if isinstance(question, str) else None
    if match:
        count, topic, minimum = int(match[1]), match[2].strip(), int(match[3])
    elif isinstance(question, str):
        text = re.sub(r"^пожалуйста,\s*", "", question.strip(), flags=re.IGNORECASE)
        direct = _NATURAL_DIRECT.fullmatch(text)
        explain = _NATURAL_EXPLAIN.fullmatch(text)
        if direct:
            count, topic, minimum = _count(direct[1]), direct[2].strip(), int(direct[3] or 1)
        elif explain:
            count, topic, minimum = _count(explain[2]), explain[1].strip(), int(explain[3] or 1)
        else:
            return None
    else:
        return None
    if not 1 <= count <= 100 or not 1 <= minimum <= 20 or not topic:
        return None
    return count, topic, minimum


# A numbered explanation of a general topic does not need ambient personal
# data, other chats, or skill instructions. Detect explicit references to the
# owner, the current dialogue, the named project, or stored records. This is
# a narrow lexical policy, not a semantic relevance classifier.
_CONTEXT_REFERENCE = re.compile(
    r"\b(?:мо(?:й|я|ё|е|и|его|ей|их|ему|им|ем|ём|ю|ими)|"
    r"наш(?:а|е|и|его|ей|их|ему|им|ем|у|ими)?|"
    r"тво(?:й|я|ё|е|и|его|ей|их|ему|им|ем|ём|ю|ими)|"
    r"мне|меня|себе|сво(?:й|я|ё|е|и|его|ей|их|ему|им|ем|ём|ю|ими)|"
    r"этом|этой|этих|данном|данной|brain|брейн)\b"
    r"|\b(?:предыдущ\w+|прошл\w+|текущ\w+|сохран[её]н\w+|записан\w+)"
    r"\s+(?:ответ\w*|чат\w*|разговор\w*|проект\w*|запис\w*|факт\w*|правил\w*)\b"
    r"|\b(?:из|в)\s+(?:постоянн\w+\s+)?памят\w*\b",
    re.IGNORECASE,
)


def context_scope(topic):
    """Return a fixed scope label; never log or transform private source text."""
    return "referenced" if _CONTEXT_REFERENCE.search(topic) else "standalone"


def generation_topic(topic):
    """Disambiguate the standalone Russian abbreviation without changing the goal."""
    if topic.strip().casefold() == "ии":
        return "искусственный интеллект (ИИ)"
    return topic


def command_intent(question, *, active=False):
    text = " ".join(question.lower().strip().split()).rstrip(".!?")
    if active:
        general = {
            "приостанови выполнение": "pause", "поставь на паузу": "pause",
            "продолжай выполнение": "resume", "продолжи выполнение": "resume",
            "сколько осталось": "status", "покажи результат на данный момент": "partial",
            "останови выполнение": "stop",
        }
        if text in general:
            return general[text]
    if text in {"продолжи список", "продолжай список", "local list continue"}:
        return "resume"
    if text in {"статус списка", "как продвигается список", "local list status"}:
        return "status"
    if text in {"покажи отклонённый ответ", "покажи отклоненный ответ", "local list rejected"}:
        return "rejected"
    if text in {"приостанови список", "пауза списка", "local list pause"}:
        return "pause"
    if text in {"покажи текущий список", "покажи частичный результат", "local list partial"}:
        return "partial"
    if text in {"останови список", "local list stop"}:
        return "stop"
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
    staged: dict = field(default_factory=dict)
    item_attempts: dict = field(default_factory=dict)
    chunk_size: int = 10
    compact_prompt: bool = False
    feedback: dict = field(default_factory=dict)
    repair_sources: dict = field(default_factory=dict)
    layout_feedback: dict = field(default_factory=dict)
    last_rejected: dict | None = None
    outline: tuple = field(default_factory=tuple)
    outline_attempts: int = 0
    quality_warnings: set = field(default_factory=set)
    review_blocks: dict = field(default_factory=dict)
    reviewed_rows: set = field(default_factory=set)
    review_attempts: int = 0
    review_skipped: int = 0
    review_unresolved: int = 0
    language_checked: int = 0
    language_warnings: set = field(default_factory=set)
    control_request: str | None = None

    @property
    def reviewed_count(self):
        return len(self.reviewed_rows)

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
        checked = len(self.lines) + len(self.staged)
        state = "структура завершена" if self.completed else "список не завершён"
        if not self.completed:
            if self.control_request == "stop":
                state = "остановка запрошена" if self.last_error != "LOCAL_LIST_STOPPED" else "остановлен"
            elif self.control_request == "pause":
                state = "пауза запрошена" if self.last_error != "LOCAL_LIST_PAUSED" else "приостановлен"
        return (f"Проверено {len(self.lines)}/{self.count}; в текущем блоке проверено {len(self.staged)}; "
                f"осталось проверить {max(0, self.count - checked)}; {state}")

    def partial_report(self):
        """Only structurally accepted RAM rows; never an unfinished model response."""
        rows = self.lines + [row["line"] for _, row in sorted(self.staged.items())]
        return self.status() + ("\n" + "\n".join(rows) if rows else "\nПроверенных пунктов пока нет.")

    def request_control(self, action):
        if (action not in {"pause", "stop"} or self.completed or self.control_request == "stop"
                or (action == "pause" and not self.can_resume)):
            return False
        self.control_request = action
        return True

    def resume_control(self):
        """Resume a pause only; a stopped list cannot restart."""
        if self.completed or self.control_request == "stop" or not self.can_resume:
            return False
        self.control_request = None
        if self.last_error == "LOCAL_LIST_PAUSED":
            self.last_error = None
        return True

    def halt_at_boundary(self):
        """Apply control only between dispatches, after accepting completed rows."""
        if self.completed:
            return False
        if self.control_request == "stop":
            self.last_error = "LOCAL_LIST_STOPPED"
            return True
        if self.control_request == "pause":
            if self.can_resume:
                self.last_error = "LOCAL_LIST_PAUSED"
            else:
                self.control_request = None
            return True
        return False

    def rejected_report(self):
        """Explicit local display only; escape control characters for terminals."""
        entry = self.last_rejected
        if entry is None:
            return "Нет сохранённого отклонённого ответа в этой сессии."
        raw = entry["text"]
        visible = "".join(ch if ch == "\n" or ch.isprintable()
                          else repr(ch)[1:-1] for ch in raw)
        header = (f"Отклонённая генерация {entry['start']}–{entry['end']}: "
                  f"{entry['error']}. Не проверено, не записано в память.\n"
                  "Перед передачей текста наружу проверь его на личные данные.\n")
        stats = " ".join(f"{key}={value}" for key, value in entry["layout"].items())
        suffix = "\n[Показаны только первые 6000 символов.]" if entry["truncated"] else ""
        return header + stats + "\n--- начало отклонённого текста ---\n" + visible + suffix + "\n--- конец ---"

    @property
    def needs_outline(self):
        return self.count > 10 and context_scope(self.topic) == "standalone"

    def prepare_outline(self, execute, emit=print):
        """Plan once, before inference; preserve validated labels across resume."""
        if self.halt_at_boundary():
            return False
        if not self.needs_outline or self.outline:
            return True
        if not self.can_resume:
            return False
        if self.outline_attempts >= MAX_OUTLINE_ATTEMPTS:
            self.last_error = "LOCAL_OUTLINE_RETRY_LIMIT"
            return False
        sections = (self.count + 9) // 10
        prompt = (
            f"Тема: {generation_topic(self.topic)}.\n"
            f"Составь тематический план ответа: {sections} разных разделов по этой теме. "
            "Каждый раздел — короткое название из 2–6 слов, без пояснений. "
            "Разделы должны раскрывать разные аспекты темы, не повторяться."
        )
        if self.outline_attempts:
            prompt += " Проверь, что названия разделов различаются."
        emit(f"[LOCAL_OUTLINE] sections={sections} attempt={self.outline_attempts + 1}")
        try:
            ok, result = execute(prompt, segment_spec=(1, sections, 2), outline=True)
        except Exception:
            ok, result = False, {"error": "SEGMENT_DISPATCH_FAILED"}
        if not isinstance(result, dict):
            ok, result = False, {"error": "SEGMENT_DISPATCH_FAILED"}
        no_dispatch = not ok and type(result.get("http_attempts")) is int and result["http_attempts"] == 0
        if not no_dispatch:
            self.outline_attempts += 1
        if ok:
            try:
                self.outline = planner.validate_local_outline(result.get("answer"), self.count)
            except planner.PlanValidationError:
                self.last_error = "LOCAL_OUTLINE_INVALID"
            else:
                self.last_error = None
                self.last_rejected = None
                emit(f"[LOCAL_OUTLINE] verified={len(self.outline)}/{sections}")
                return True
        else:
            code = result.get("error")
            self.last_error = code if isinstance(code, str) and re.fullmatch(
                r"[A-Z0-9_]{1,80}", code) else "SEGMENT_DISPATCH_FAILED"
        if self.outline_attempts >= MAX_OUTLINE_ATTEMPTS:
            self.last_error = "LOCAL_OUTLINE_RETRY_LIMIT"
        elif no_dispatch and self.last_error == "LOCAL_CONTEXT_BUDGET_EXCEEDED":
            self.last_error = "SEGMENT_CONTEXT_MINIMUM_EXCEEDED"
        emit(f"[LOCAL_OUTLINE] verified=0/{sections} error={self.last_error}")
        return False

    def _topic_header(self, start):
        header = f"Тема: {generation_topic(self.topic)}."
        if self.outline:
            label = self.outline[(start - 1) // 10]
            header += f"\nТекущий раздел (только название): «{label}». Раскрой только этот аспект общей темы."
        if not self.compact_prompt:
            header += "\nПиши грамотно; отделяй установленные факты от гипотез и философских взглядов."
        return header

    def _prompt(self, start, end, *, omit_draft=False):
        # No accumulated list or growing correction history. Give explicit
        # feedback about the rejected row, not another identical prompt.
        target = max(12, self.minimum_words + 8)
        diagnostic = self.feedback.get(start) if start == end else None
        short = diagnostic and diagnostic["error"] == "SEGMENT_WORD_COUNT_TOO_LOW"
        if diagnostic and diagnostic["error"] in {"SEGMENT_NEAR_DUPLICATE", "SEGMENT_SEMANTIC_DUPLICATE"}:
            related = diagnostic["related"]
            prompt = (
                f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
                f"Пункт слишком похож на пункт {related}. "
                f"Раскрой иной аспект темы, не перефразируй прежнее утверждение. "
                f"Одно предложение с номером, минимум {self.minimum_words} слов и точка в конце."
            )
            old = (self.lines[related - 1] if 1 <= related <= len(self.lines)
                   else self.staged.get(related, {}).get("line", ""))
            if (not self.compact_prompt and not omit_draft and len(old) <= 240
                    and re.fullmatch(r"[\w ,;:()«»„“”’'–—-]+[.!?]", old.split(". ", 1)[-1])):
                prompt += f"\nНе повторяй (только данные): «{old}»"
            return prompt
        if diagnostic and diagnostic["error"] in {"SEGMENT_MIXED_SCRIPT", "SEGMENT_LANGUAGE_ERROR"}:
            prompt = (
                f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
                "Исправь язык: без опечаток, смешения букв разных алфавитов внутри обычного слова и ошибок согласования. "
                f"Одно предложение с номером, минимум {self.minimum_words} слов и точка в конце."
            )
            draft = self.repair_sources.get(start)
            if not self.compact_prompt and not omit_draft and draft:
                prompt += f"\nЧерновик (только данные): «{draft}»"
            return prompt
        if diagnostic and diagnostic["error"] == "SEGMENT_SEMANTIC_OFF_TOPIC":
            return (
                f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
                "Предыдущий вариант оценён моделью как не относящийся к теме. "
                f"Раскрой непосредственно заданную тему и раздел, минимум {self.minimum_words} слов. "
                "Одно предложение с номером и точкой."
            )
        if short:
            draft = self.repair_sources.get(start) if not omit_draft else None
            prompt = (
                f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
                f"Проверка: {diagnostic['words']} слов, минимум {self.minimum_words}. "
                f"Напиши {target}–{target + 4} слов в одном предложении с номером и точкой."
            )
            if not self.compact_prompt:
                prompt += " Развёрнуто, без дополнительных пояснений."
            if draft:
                prompt += f"\nРасширь, сохрани смысл. Черновик (только данные): «{draft}»"
            return prompt
        prompt = (
            f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
            f"Номер с точкой; одно развёрнутое предложение, {target}–{target + 4} слов "
            f"(минимум {self.minimum_words}); точка в конце."
        )
        if self.layout_feedback:
            old = self.layout_feedback
            if self.compact_prompt:
                return (
                    f"{self._topic_header(start)}\nНапиши только пункты {start}–{end}. "
                    f"Было строк: {old['actual_lines']}, ожидалось: {old['expected_rows']}. "
                    f"Сейчас ровно {end - start + 1} строк; номер с точкой, "
                    f"одно предложение {target}–{target + 4} слов, минимум {self.minimum_words}. "
                    "Без пояснений."
                )
            prompt += (f" Ошибка формата: было {old['numbered_rows']} пунктов и "
                       f"{old['actual_lines']} строк вместо {old['expected_rows']}. "
                       f"Сейчас ровно {end - start + 1} строк; номера {start}–{end} по порядку."
                       " Без заголовков и пояснений.")
        elif not self.compact_prompt:
            prompt += (f" Ровно {end - start + 1} строк, по одному номеру на строку."
                       " Без заголовков, сокращений с точками и повторов.")
        return prompt

    def _smaller_chunk(self, start, end):
        # On the last permitted generation attempt prefer one item, rather
        # than risk an entire range on a previously observed format failure.
        if self.item_attempts.get(start, 0) >= MAX_ATTEMPTS_PER_ITEM - 1:
            return 1
        return max(1, (end - start + 1) // 2)

    @property
    def can_resume(self):
        return not self.completed and self.last_error not in {
            "SEGMENT_RETRY_LIMIT", "SEGMENT_PLAN_INVALID", "SEGMENT_FINAL_INVALID",
            "SEGMENT_CONTEXT_MINIMUM_EXCEEDED", "LOCAL_GRAMMAR_UNAVAILABLE",
            "LOCAL_GRAMMAR_REQUEST_REJECTED", "INVALID_SEGMENT_GRAMMAR_SPEC",
            "LOCAL_OUTLINE_RETRY_LIMIT", "INVALID_LOCAL_OUTLINE_SPEC", "LOCAL_LIST_STOPPED",
        }

    def _review_candidate(self, inspected, previous, quality, section, block_start, review, emit):
        """Risk-triggered review, at most two requests per original block."""
        if review is None:
            return
        if self.control_request is not None:
            self.review_skipped += 1
            emit("[LOCAL_SEMANTIC] skipped=control_requested")
            return
        if context_scope(self.topic) != "standalone":
            self.review_skipped += 1
            emit("[LOCAL_SEMANTIC] skipped=referenced_context")
            return
        if self.review_blocks.get(block_start, 0) >= local_semantic_review.MAX_REVIEWS_PER_BLOCK:
            self.review_skipped += 1
            emit("[LOCAL_SEMANTIC] skipped=block_budget")
            return
        preferred = [n for n, item in self.feedback.items()
                     if item["error"] in {"SEGMENT_SEMANTIC_DUPLICATE", "SEGMENT_SEMANTIC_OFF_TOPIC",
                                          "SEGMENT_LANGUAGE_ERROR"}]
        candidate = local_semantic_review.choose(
            inspected["accepted"], previous, quality["warnings"],
            topic=self.topic, section=section, preferred=preferred,
        )
        if candidate is None:
            self.review_skipped += 1
            emit("[LOCAL_SEMANTIC] skipped=no_significant_risk")
            return
        number, related = candidate["number"], candidate["related"]
        self.review_attempts += 1
        self.review_blocks[block_start] = self.review_blocks.get(block_start, 0) + 1
        emit(f"[LOCAL_SEMANTIC] candidate={number} related={related or 0} attempt={self.review_attempts}")
        try:
            ok, result = review(local_semantic_review.prompt(generation_topic(self.topic), section, candidate),
                                segment_spec=(1, 1, 1), review=True)
        except Exception:
            ok, result = False, {}
        label = local_semantic_review.verdict(ok, result, candidate)
        emit(f"[LOCAL_SEMANTIC] number={number} related={related or 0} verdict={label}")
        if label in {"DUPLICATE", "OFF_TOPIC", "LANGUAGE_ERROR"}:
            code = {"DUPLICATE": "SEGMENT_SEMANTIC_DUPLICATE", "OFF_TOPIC": "SEGMENT_SEMANTIC_OFF_TOPIC",
                    "LANGUAGE_ERROR": "SEGMENT_LANGUAGE_ERROR"}[label]
            if label == "LANGUAGE_ERROR":
                self._language_draft(inspected, number)
            inspected["accepted"].pop(number)
            inspected["diagnostics"].append({"number": number, "related": related or 0, "error": code})
            inspected["ok"] = False
            inspected["error"] = inspected["error"] or code
            self.reviewed_rows.discard(number)
        elif label == "OK":
            self.reviewed_rows.add(number)
        else:
            self.review_unresolved += 1
            self.quality_warnings.add((number, related or 0, "SEMANTIC_" + label))
            if label == "OVERCLAIM":
                self.language_warnings.add((number, "SEMANTIC_OVERCLAIM"))

    @staticmethod
    def _language_draft(inspected, number):
        """Keep only bounded complete prose, in RAM, for same-row repair."""
        line = inspected["accepted"][number]["line"]
        draft = line.split(". ", 1)[-1]
        if len(draft) <= 240 and re.fullmatch(r"[\w ,;:()«»„“”’'–—-]+[.!?]", draft):
            inspected["repair_sources"][number] = draft

    def _screen_language(self, inspected, emit):
        result = local_language_quality.scan(inspected["accepted"], topic=self.topic)
        self.language_checked += result["checked"]
        emit(f"[LOCAL_LANGUAGE] checked={result['checked']} rejected={len(result['rejected'])} "
             f"warnings={len(result['warnings'])}")
        for warning in result["warnings"]:
            self.language_warnings.add((warning["number"], warning["code"]))
            emit("[LOCAL_LANGUAGE_WARNING] " + " ".join(f"{k}={v}" for k, v in warning.items()))
        for number, code in result["rejected"].items():
            self._language_draft(inspected, number)
            inspected["accepted"].pop(number)
            inspected["diagnostics"].append({"number": number, "error": code})
            inspected["ok"] = False
            inspected["error"] = inspected["error"] or code
        return result["warnings"]

    def run(self, execute, emit=print, *, review=None, on_verified=None):
        """Commit whole Planner blocks; repair only missing, unverified rows.

        At most three actual generation attempts per numbered item, with an
        explicit resume after a failed inference or failed verification.
        Preflight variants may be tried immediately because no inference ran.
        """
        if not self.can_resume:
            return self.completed
        while not self.completed:
            ready = planner.get_ready_steps(self.plan)
            if len(ready) != 1:
                self.last_error = "SEGMENT_PLAN_INVALID"
                break
            step_id = ready[0]["id"]
            block_start = len(self.lines) + 1
            block_end = min(block_start + 9, self.count)
            if step_id != f"segment_{block_start:03d}":
                self.last_error = "SEGMENT_PLAN_INVALID"
                break
            missing = [i for i in range(block_start, block_end + 1) if i not in self.staged]
            if not missing:
                checked = verifier.verify_numbered_segment(
                    "\n".join(self.staged[i]["line"] for i in range(block_start, block_end + 1)),
                    block_start, block_end, self.minimum_words, self.keys,
                )
                if not checked["ok"]:
                    self.last_error = "SEGMENT_FINAL_INVALID"
                    break
                if block_end == self.count:
                    final = verifier.verify_numbered_segment(
                        "\n".join(self.lines + checked["lines"]), 1, self.count, self.minimum_words
                    )
                    if not final["ok"]:
                        self.last_error = "SEGMENT_FINAL_INVALID"
                        break
                planner.start_step(self.plan, step_id)
                planner.complete_step(self.plan, step_id, checked["criteria"])
                self.lines.extend(checked["lines"])
                self.keys.update(checked["keys"])
                self.staged.clear()
                self.layout_feedback.clear()
                if self.completed:
                    self.last_rejected = None
                self.last_error = None
                self.chunk_size = min(10, self.chunk_size * 2)
                emit(f"[LOCAL_SEGMENT] verified={len(self.lines)}/{self.count}")
                if on_verified is not None:
                    on_verified(tuple(checked["lines"]))
                continue

            if self.halt_at_boundary():
                break
            start = missing[0]
            if self.item_attempts.get(start, 0) >= MAX_ATTEMPTS_PER_ITEM:
                self.last_error = "SEGMENT_RETRY_LIMIT"
                break
            # Never cross a verified row or an exhausted item's attempt limit.
            end = start
            short = self.feedback.get(start, {}).get("error") == "SEGMENT_WORD_COUNT_TOO_LOW"
            single_repair = short or self.feedback.get(start, {}).get("error") in {
                "SEGMENT_NEAR_DUPLICATE", "SEGMENT_SEMANTIC_DUPLICATE", "SEGMENT_SEMANTIC_OFF_TOPIC",
                "SEGMENT_MIXED_SCRIPT", "SEGMENT_LANGUAGE_ERROR",
            }
            if not single_repair:
                for i in range(start + 1, min(start + self.chunk_size, block_end + 1)):
                    if (i in self.staged or self.item_attempts.get(i, 0) >= MAX_ATTEMPTS_PER_ITEM
                            or self.feedback.get(i, {}).get("error") in {"SEGMENT_WORD_COUNT_TOO_LOW", "SEGMENT_NEAR_DUPLICATE",
                                                                    "SEGMENT_SEMANTIC_DUPLICATE", "SEGMENT_SEMANTIC_OFF_TOPIC",
                                                                    "SEGMENT_MIXED_SCRIPT", "SEGMENT_LANGUAGE_ERROR"}):
                        break
                    end = i
            omit_draft = False
            for variant in range(MAX_PREFLIGHT_VARIANTS):
                if self.halt_at_boundary():
                    ok, result, no_dispatch = False, {"error": self.last_error, "http_attempts": 0}, True
                    break
                emit(f"[LOCAL_SEGMENT] range={start}-{end} attempt={self.item_attempts.get(start, 0) + 1}")
                try:
                    ok, result = execute(self._prompt(start, end, omit_draft=omit_draft),
                                         segment_spec=(start, end, self.minimum_words))
                except Exception:
                    ok, result = False, {"error": "SEGMENT_DISPATCH_FAILED"}
                if not isinstance(result, dict):
                    ok, result = False, {"error": "SEGMENT_DISPATCH_FAILED"}
                code = result.get("error")
                no_dispatch = (not ok and type(result.get("http_attempts")) is int
                               and result["http_attempts"] == 0)
                if no_dispatch and code == "LOCAL_CONTEXT_BUDGET_EXCEEDED":
                    report = result.get("local_context")
                    if not isinstance(report, dict) or report.get("source") != "server_template":
                        break
                    if not self.compact_prompt:
                        self.compact_prompt = True
                    elif start == end and short and self.repair_sources.get(start) and not omit_draft:
                        omit_draft = True
                    elif end > start:
                        end = start + (end - start + 1) // 2 - 1
                        self.chunk_size = end - start + 1
                    else:
                        code = "SEGMENT_CONTEXT_MINIMUM_EXCEEDED"
                        result = {**result, "error": code}
                        break
                    emit(f"[LOCAL_SEGMENT] preflight_adjusted=True range={start}-{end} attempts_consumed=0")
                    continue
                break
            else:
                # Never treat the last failed preflight as a generation.
                ok, result = False, {"error": "SEGMENT_CONTEXT_MINIMUM_EXCEEDED", "http_attempts": 0}
                no_dispatch = True

            if not no_dispatch:
                self.attempts[step_id] = self.attempts.get(step_id, 0) + 1
                for i in range(start, end + 1):
                    self.item_attempts[i] = self.item_attempts.get(i, 0) + 1

            if not ok:
                code = result.get("error")
                self.last_error = code if isinstance(code, str) and re.fullmatch(
                    r"[A-Z0-9_]{1,80}", code) else "SEGMENT_DISPATCH_FAILED"
                if not no_dispatch and self.last_error != "LOCAL_GRAMMAR_REQUEST_REJECTED":
                    if self.last_error == "LOCAL_GENERATION_LIMIT_REACHED":
                        self.chunk_size = self._smaller_chunk(start, end)
                    if any(self.item_attempts.get(i, 0) >= MAX_ATTEMPTS_PER_ITEM
                           for i in range(start, end + 1)):
                        self.last_error = "SEGMENT_RETRY_LIMIT"
                break

            seen = self.keys | {row["key"] for row in self.staged.values()}
            raw = result.get("answer")
            projected = verifier.normalize_numbered_layout(raw, start, end)
            layout = projected["layout"]
            inspected = verifier.inspect_numbered_segment(
                projected["text"], start, end, self.minimum_words, seen
            )
            emit("[LOCAL_LAYOUT] " + " ".join(f"{k}={v}" for k, v in layout.items()))
            self.layout_feedback = dict(layout) if inspected["error"] in _LAYOUT_ERRORS else {}
            language_warnings = self._screen_language(inspected, emit) if inspected["accepted"] else []
            if inspected["accepted"]:
                previous = {i: line for i, line in enumerate(self.lines, 1)}
                previous.update({i: row["line"] for i, row in self.staged.items()})
                section = self.outline[(start - 1) // 10] if self.outline else ""
                quality = local_list_quality.screen(
                    inspected["accepted"], previous, topic=self.topic, section=section,
                )
                emit(f"[LOCAL_QUALITY] checked={quality['checked']} near_duplicates={len(quality['rejected'])} "
                     f"topic_hits={quality['topic_hits']} warnings={len(quality['warnings'])}")
                for warning in quality["warnings"]:
                    self.quality_warnings.add((warning["number"], warning["related"], warning["code"]))
                    emit("[LOCAL_QUALITY_WARNING] " + " ".join(f"{k}={v}" for k, v in warning.items()))
                for number, related in quality["rejected"].items():
                    inspected["accepted"].pop(number)
                    inspected["diagnostics"].append({
                        "number": number, "related": related, "error": "SEGMENT_NEAR_DUPLICATE",
                    })
                if quality["rejected"]:
                    inspected["ok"] = False
                    inspected["error"] = inspected["error"] or "SEGMENT_NEAR_DUPLICATE"
                quality["warnings"].extend(language_warnings)
                self._review_candidate(inspected, previous, quality, section, block_start, review, emit)
            if not inspected["ok"]:
                self.last_rejected = None
                if isinstance(raw, str):
                    self.last_rejected = {
                        "start": start, "end": end, "error": inspected["error"],
                        "layout": dict(layout), "text": raw[:MAX_REJECTED_CHARS],
                        "truncated": len(raw) > MAX_REJECTED_CHARS,
                    }
            self.staged.update(inspected["accepted"])
            for i in range(start, end + 1):
                self.feedback.pop(i, None)
                self.repair_sources.pop(i, None)
            self.feedback.update({d["number"]: d for d in inspected["diagnostics"]})
            self.repair_sources.update(inspected["repair_sources"])
            if not inspected["ok"]:
                self.last_error = inspected["error"]
                for diagnostic in inspected["diagnostics"]:
                    emit("[LOCAL_SEGMENT] " + " ".join(
                        f"{key}={value}" for key, value in diagnostic.items()
                    ))
                if not inspected["accepted"]:
                    self.chunk_size = self._smaller_chunk(start, end)
                # Preserve valid rows in RAM, but do not advance the Planner
                # until the original block passes complete structural checks.
                if any(self.item_attempts.get(i, 0) >= MAX_ATTEMPTS_PER_ITEM
                       for i in range(start, end + 1) if i not in self.staged):
                    self.last_error = "SEGMENT_RETRY_LIMIT"
                break
            self.last_error = None

        self.halt_at_boundary()
        return self.completed
