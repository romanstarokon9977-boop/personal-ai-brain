"""Deterministic list acceptance and bounded local dispatch regression tests."""
import os
import re
import unittest
from unittest.mock import patch, MagicMock

os.environ.setdefault("OPENROUTER_API_KEY", "ci-placeholder-not-a-secret")
import brain
import planner
import verifier
import local_segmented_list as lists
import local_list_grammar as grammar
import local_list_quality as quality
import local_semantic_review as semantic
import local_language_quality as language
import local_context_runtime as context
import local_live_control as live_control

QUESTION = ("Напиши 100 пронумерованных предложений о принципах работы искусственного интеллекта. "
            "Каждое предложение должно содержать не менее 12 слов. Не сокращай список.")
LOCK = {"model_lock": "qwen3", "model_lock_layer": "LOCAL", "model_lock_type": "MANUAL"}


def sample(start, end):
    return "\n".join(f"{i}. Это отдельное предложение под номером {i} содержит достаточно слов для проверки строгого формата списка." for i in range(start, end + 1))


def session(count=100):
    return lists.ListSession.create("chat-a", "qwen3", QUESTION, (count, "ИИ", 12))


def good(prompt, **kwargs):
    m = re.search(r"только пункты (\d+)–(\d+)", prompt)
    return True, {"answer": sample(int(m[1]), int(m[2]))}


def outline_sample(sections):
    labels = ("Общие принципы", "Методы обучения", "Нейронные сети", "Языковые модели",
              "Обработка данных", "Практические применения", "Безопасность систем",
              "Этические аспекты", "Технические ограничения", "Будущие исследования")
    return "\n".join(f"{i}. {label}." for i, label in enumerate(labels[:sections], 1))


class PlannerVerifierTests(unittest.TestCase):
    def test_exact_request_and_bounds(self):
        self.assertEqual(lists.parse_request(QUESTION), (100, "принципах работы искусственного интеллекта", 12))
        for text in ("Продолжай", QUESTION.replace("100", "101"), QUESTION.replace("12", "21"),
                     QUESTION + " Отправь результат.", QUESTION.replace("100", "0")):
            self.assertIsNone(lists.parse_request(text))
        self.assertEqual(lists.parse_request(QUESTION.replace("100", "5"))[0], 5)
        self.assertEqual(lists.parse_request(QUESTION.replace("100", "1"))[0], 1)
        self.assertEqual(lists.command_intent("Продолжи список."), "resume")
        self.assertIsNone(lists.command_intent("Продолжи список и отправь"))

    def test_planner_sequence_and_dependencies(self):
        plan = planner.build_local_numbered_plan(QUESTION, 23, 12)
        self.assertEqual([s["title"] for s in plan["steps"]], ["1–10", "11–20", "21–23"])
        self.assertEqual([s["id"] for s in planner.get_ready_steps(plan)], ["segment_001"])
        self.assertEqual(plan["steps"][1]["depends_on"], ["segment_001"])
        with self.assertRaises(planner.PlanValidationError):
            planner.build_local_numbered_plan(QUESTION, 101, 12)

    def test_verifier_exact_range_words_completion_and_duplicates(self):
        valid = sample(1, 10)
        checked = verifier.verify_numbered_segment(valid, 1, 10, 12)
        self.assertTrue(checked["ok"])
        cases = [
            (valid.replace("10. ", "11. "), "SEGMENT_NUMBER_MISMATCH"),
            (valid.replace("1. Это отдельное предложение под номером 1 содержит достаточно слов для проверки строгого формата списка.", "1. Слишком коротко."), "SEGMENT_WORD_COUNT_TOO_LOW"),
            (valid[:-1], "SEGMENT_SENTENCE_INCOMPLETE_OR_MULTIPLE"),
            (valid + "\n11. Лишний пункт.", "SEGMENT_COUNT_MISMATCH"),
            (valid.replace("под номером 2 ", "под номером 1 "), "SEGMENT_DUPLICATE_SENTENCE"),
        ]
        for text, expected in cases:
            with self.subTest(error=expected):
                self.assertEqual(verifier.verify_numbered_segment(text, 1, 10, 12)["error"], expected)
        self.assertEqual(verifier.verify_numbered_segment(
            valid, 1, 10, 12, checked["keys"])["error"], "SEGMENT_DUPLICATE_SENTENCE")


class ExecutionTests(unittest.TestCase):
    def test_full_100_items_bounded_prompts_and_final_verification(self):
        s = session()
        prompts = []
        def run(prompt, **kwargs):
            prompts.append(prompt)
            return good(prompt)
        self.assertTrue(s.run(run, emit=lambda _: None))
        self.assertEqual(len(prompts), 10)
        self.assertEqual(len(s.lines), 100)
        self.assertEqual(s.plan["status"], "completed")
        self.assertTrue(all(step["evidence"] for step in s.plan["steps"]))
        self.assertNotIn(s.lines[0], prompts[-1])
        self.assertLess(max(map(len, prompts)), 1000)
        self.assertTrue(verifier.verify_numbered_segment("\n".join(s.lines), 1, 100, 12)["ok"])

    def test_pause_resume_keeps_only_verified_prefix(self):
        s = session(23)
        prompts = []
        def fail_second(prompt, **kwargs):
            prompts.append(prompt)
            if len(prompts) == 2:
                return False, {"error": "LOCAL_GENERATION_LIMIT_REACHED", "local_partial_answer": sample(11, 14)}
            return good(prompt)
        self.assertFalse(s.run(fail_second, emit=lambda _: None))
        self.assertEqual(s.lines, sample(1, 10).splitlines())
        self.assertEqual(s.plan["steps"][1]["status"], "pending")
        self.assertTrue(s.run(good, emit=lambda _: None))
        self.assertEqual(len(s.lines), 23)
        self.assertEqual(s.attempts["segment_011"], 3)
        self.assertEqual(s.item_attempts[11], 2)

    def test_retry_limit_and_failed_format_never_complete(self):
        s = session(23)
        calls = []
        def bad(prompt, **kwargs):
            calls.append(prompt)
            return True, {"answer": "1. Слишком коротко."}
        for _ in range(3):
            self.assertFalse(s.run(bad, emit=lambda _: None))
        self.assertEqual(len(calls), lists.MAX_ATTEMPTS_PER_ITEM)
        self.assertIn("пункты 1–10", calls[0])
        self.assertIn("пункты 1–5", calls[1])
        self.assertIn("пункты 1–1", calls[2])
        self.assertEqual(s.last_error, "SEGMENT_RETRY_LIMIT")
        self.assertFalse(s.can_resume)
        self.assertEqual(s.lines, [])
        self.assertFalse(s.completed)

    def test_selective_repair_retains_correct_rows_and_diagnostics(self):
        s = session(23)
        calls, logs = [], []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 2:
                rows = sample(11, 20).splitlines()
                rows[2] = "13. Мало слов."
                rows[7] = "18. Незавершённое предложение"
                return True, {"answer": "\n".join(rows)}
            return good(prompt)
        self.assertFalse(s.run(model, emit=logs.append))
        self.assertEqual(len(s.lines), 10)
        self.assertEqual(set(s.staged), {11, 12, 14, 15, 16, 17, 19, 20})
        self.assertTrue(any("number=13" in log and "words=2" in log for log in logs))
        self.assertTrue(any("number=18" in log and "SEGMENT_SENTENCE_INCOMPLETE_OR_MULTIPLE" in log for log in logs))
        self.assertEqual(s.plan["steps"][1]["status"], "pending")
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertIn("пункты 13–13", calls[2])
        self.assertIn("пункты 18–18", calls[3])
        self.assertEqual(s.item_attempts[13], 2)
        self.assertEqual(s.item_attempts[11], 1)
        self.assertEqual(s.lines, sample(1, 23).splitlines())
        self.assertEqual(s.staged, {})

    def test_real_preflight_failure_does_not_consume_generation_attempt(self):
        s = session(23)
        calls, logs = [], []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 2:
                return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                    "local_context": {"source": "server_template", "template_tokens": 1018,
                                      "template_margin": 16, "token_budget": 1024}}
            return good(prompt)
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertIn("пункты 11–20", calls[1])
        self.assertIn("пункты 11–20", calls[2])
        self.assertLess(len(calls[2]), len(calls[1]))
        self.assertNotIn(s.lines[9], calls[2])
        self.assertEqual(s.item_attempts[11], 1)
        self.assertEqual(s.attempts["segment_011"], 1)
        self.assertTrue(any("attempts_consumed=0" in log for log in logs))

    def test_preflight_shrinks_to_one_and_never_spends_attempts(self):
        s = session(21)
        calls = []
        def model(prompt, **kwargs):
            calls.append(prompt)
            m = re.search(r"только пункты (\d+)–(\d+)", prompt)
            if m[1] != m[2]:
                return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                    "local_context": {"source": "server_template"}}
            return good(prompt)
        self.assertTrue(s.run(model, emit=lambda _: None))
        self.assertTrue(all(n == 1 for n in s.item_attempts.values()))
        self.assertEqual(sum(s.attempts.values()), 21)
        self.assertEqual(len(s.lines), 21)
        self.assertTrue(any("пункты 1–1" in p for p in calls))

    def test_minimum_preflight_failure_is_bounded(self):
        s = session(21)
        calls = []
        def model(prompt, **kwargs):
            calls.append(prompt)
            return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                "local_context": {"source": "server_template"}}
        self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertEqual(s.last_error, "SEGMENT_CONTEXT_MINIMUM_EXCEEDED")
        self.assertFalse(s.can_resume)
        self.assertEqual(s.item_attempts, {})
        self.assertEqual(s.attempts, {})
        self.assertLessEqual(len(calls), lists.MAX_PREFLIGHT_VARIANTS)
        count = len(calls)
        self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertEqual(len(calls), count)

    def test_unmeasured_and_unavailable_do_not_trigger_automatic_variants(self):
        for error, report in [("LOCAL_CONTEXT_BUDGET_EXCEEDED", {"source": "character_fallback"}),
                              ("LOCAL_SERVICE_UNAVAILABLE", None)]:
            with self.subTest(error=error):
                s = session(21)
                mock = MagicMock(return_value=(False, {"error": error, "http_attempts": 0,
                                                       "local_context": report}))
                self.assertFalse(s.run(mock, emit=lambda _: None))
                mock.assert_called_once()
                self.assertEqual(s.attempts, {})
                self.assertEqual(s.item_attempts, {})
                self.assertTrue(s.can_resume)

    def test_ambiguous_numbering_cannot_stage_any_rows(self):
        s = session(21)
        text = sample(1, 10).replace("10. ", "11. ")
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": text}), emit=lambda _: None))
        self.assertEqual(s.last_error, "SEGMENT_NUMBER_MISMATCH")
        self.assertEqual(s.staged, {})
        self.assertEqual(s.lines, [])

    def test_prompt_has_word_buffer_without_changing_minimum(self):
        s = session(21)
        self.assertIn("20–24 слов", s._prompt(1, 10))
        self.assertIn("минимум 12", s._prompt(1, 10))
        self.assertTrue(verifier.verify_numbered_segment(sample(1, 10), 1, 10, 12)["ok"])


    def test_short_experiment_uses_same_planner_and_verifier(self):
        s = session(5)
        self.assertTrue(s.run(good, emit=lambda _: None))
        self.assertEqual(s.lines, sample(1, 5).splitlines())
        self.assertEqual(len(s.plan["steps"]), 1)
        self.assertTrue(s.completed)

    def test_word_count_feedback_rewrites_only_short_row(self):
        s = session(5)
        draft = "ИИ анализирует информацию и находит закономерности в больших массивах данных."
        self.assertEqual(len(verifier._NUMBERED_WORD.findall(draft)), 10)
        calls, logs = [], []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                rows = sample(1, 5).splitlines()
                rows[0] = "1. " + draft
                return True, {"answer": "\n".join(rows)}
            return good(prompt)
        self.assertFalse(s.run(model, emit=logs.append))
        self.assertEqual(set(s.staged), {2, 3, 4, 5})
        self.assertEqual(s.repair_sources, {1: draft})
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertIn("пункты 1–1", calls[1])
        self.assertIn("10 слов, минимум 12", calls[1])
        self.assertIn("20–24 слов", calls[1])
        self.assertIn(draft, calls[1])
        self.assertTrue(all(draft not in log for log in logs))
        self.assertEqual(s.item_attempts, {1: 2, 2: 1, 3: 1, 4: 1, 5: 1})
        self.assertEqual(s.repair_sources, {})
        self.assertEqual(s.feedback, {})
        self.assertEqual(s.lines, sample(1, 5).splitlines())

    def test_draft_is_omitted_only_after_measured_compact_failure(self):
        s = session(1)
        draft = "ИИ анализирует данные."
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": "1. " + draft}), emit=lambda _: None))
        calls, logs = [], []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if draft in prompt:
                return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                               "local_context": {"source": "server_template"}}
            return good(prompt)
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertEqual(len(calls), 3)
        self.assertIn(draft, calls[0])
        self.assertIn(draft, calls[1])
        self.assertLess(len(calls[1]), len(calls[0]))
        self.assertNotIn(draft, calls[2])
        self.assertTrue(all("3 слов, минимум 12" in p for p in calls))
        self.assertEqual(s.item_attempts[1], 2)
        self.assertEqual(sum(s.attempts.values()), 2)
        self.assertTrue(any("attempts_consumed=0" in log for log in logs))

    def test_latest_feedback_only_and_retry_limit_unchanged(self):
        s = session(1)
        calls = []
        drafts = ["ИИ анализирует данные.", "Модели обнаруживают сложные закономерности."]
        def model(prompt, **kwargs):
            calls.append(prompt)
            return True, {"answer": "1. " + drafts[min(len(calls) - 1, 1)]}
        for _ in range(4):
            self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertEqual(len(calls), 3)
        self.assertIn(drafts[0], calls[1])
        self.assertIn(drafts[1], calls[2])
        self.assertNotIn(drafts[0], calls[2])
        self.assertIn("4 слов, минимум 12", calls[2])
        self.assertEqual(s.last_error, "SEGMENT_RETRY_LIMIT")
        self.assertFalse(s.completed)
        self.assertEqual(s.lines, [])

    def test_verifier_rewrite_source_does_not_include_unsafe_or_ambiguous_text(self):
        for text in ("1. <tool_call> данные.", "2. ИИ анализирует данные.",
                     "1. ИИ анализирует данные", "1. " + "а" * 241 + "."):
            checked = verifier.inspect_numbered_segment(text, 1, 1, 12)
            self.assertFalse(checked["ok"])
            self.assertEqual(checked["repair_sources"], {})
        checked = verifier.inspect_numbered_segment("1. ИИ анализирует данные.", 1, 1, 12)
        self.assertEqual(checked["repair_sources"], {1: "ИИ анализирует данные."})
        self.assertNotIn("ИИ", str(checked["diagnostics"]))


    def test_layout_normalizes_only_explicit_formatting(self):
        s = session(3)
        rows = sample(1, 3).splitlines()
        first, second, third = [row.split(". ", 1)[1] for row in rows]
        part, tail = second.split("содержит", 1)
        raw = f"Список:\n**1.** {first}\n2) {part.rstrip()}\nсодержит{tail}\n**3. {third}**"
        logs = []
        self.assertTrue(s.run(lambda _, **kwargs: (True, {"answer": raw}), emit=logs.append))
        self.assertEqual(s.lines, rows)
        self.assertTrue(any("actual_lines=5" in log and "numbered_rows=3" in log
                            and "normalized=True" in log and "wrapped_lines=1" in log for log in logs))
        self.assertTrue(verifier.verify_numbered_segment("\n".join(s.lines), 1, 3, 12)["ok"])

    def test_layout_never_repairs_missing_duplicate_or_extra_numbers(self):
        valid = sample(1, 3)
        for raw in (valid.replace("2. ", "4. "), valid.replace("2. ", "1. "),
                    valid + "\n" + sample(4, 4), valid.replace(sample(2, 2) + "\n", ""),
                    valid + "\nПроизвольное пояснение.", "Важное замечание:\n" + valid):
            with self.subTest(raw=raw):
                projected = verifier.normalize_numbered_layout(raw, 1, 3)
                self.assertFalse(projected["layout"]["normalized"])
                self.assertEqual(projected["text"], raw)
                self.assertFalse(verifier.inspect_numbered_segment(
                    projected["text"], 1, 3, 12)["ok"])

    def test_layout_does_not_join_after_completed_row_or_blank(self):
        valid = sample(1, 2)
        for raw in (valid + "\nдополнительные слова.",
                    valid.replace("содержит", "\n\nсодержит", 1),
                    valid.replace("содержит", "\nОтдельное пояснение содержит", 1)):
            self.assertFalse(verifier.normalize_numbered_layout(raw, 1, 2)["layout"]["normalized"])

    def test_layout_diagnostics_and_retry_use_counts_not_rejected_prose(self):
        s = session(5)
        calls, logs = [], []
        raw = "НЕИЗВЕСТНЫЙ ЗАГОЛОВОК\n" + sample(1, 5)
        def model(prompt, **kwargs):
            calls.append(prompt)
            return (True, {"answer": raw}) if len(calls) == 1 else good(prompt)
        self.assertFalse(s.run(model, emit=logs.append))
        self.assertEqual(s.last_error, "SEGMENT_COUNT_MISMATCH")
        self.assertEqual(s.staged, {})
        self.assertTrue(any("expected_rows=5" in log and "actual_lines=6" in log
                            and "numbered_rows=5" in log for log in logs))
        self.assertTrue(all("НЕИЗВЕСТНЫЙ" not in log for log in logs))
        self.assertIn(raw, s.rejected_report())
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertIn("было 5 пунктов и 6 строк вместо 5", calls[1])
        self.assertIn("Сейчас ровно 2 строк", calls[1])
        self.assertNotIn("НЕИЗВЕСТНЫЙ", calls[1])
        self.assertEqual(s.last_rejected, None)

    def test_normalized_rows_still_require_original_minimum_and_unique_text(self):
        s = session(2)
        raw = "Ответ:\n**1.** Короткий ответ.\n2) " + sample(2, 2).split(". ", 1)[1]
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": raw}), emit=lambda _: None))
        self.assertEqual(s.last_error, "SEGMENT_WORD_COUNT_TOO_LOW")
        self.assertEqual(set(s.staged), {2})
        self.assertEqual(s.repair_sources, {1: "Короткий ответ."})
        self.assertEqual(s.lines, [])
        body = sample(1, 1).split(". ", 1)[1]
        raw = f"1) {body}\n**2.** {body}"
        projected = verifier.normalize_numbered_layout(raw, 1, 2)
        self.assertEqual(verifier.inspect_numbered_segment(
            projected["text"], 1, 2, 12)["error"], "SEGMENT_DUPLICATE_SENTENCE")

    def test_layout_retry_compacts_feedback_before_generation(self):
        s = session(5)
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": "Лишняя строка\n" + sample(1, 5)}),
                               emit=lambda _: None))
        calls = []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                               "local_context": {"source": "server_template"}}
            return good(prompt)
        self.assertTrue(s.run(model, emit=lambda _: None))
        self.assertLess(len(calls[1]), len(calls[0]))
        self.assertIn("Было строк: 6, ожидалось: 5", calls[1])
        self.assertIn("минимум 12", calls[1])
        self.assertTrue(all(attempts == 2 for attempts in s.item_attempts.values()))


    def test_rejected_view_is_bounded_and_terminal_safe(self):
        s = session(1)
        raw = "\x1b[31m" + "а" * (lists.MAX_REJECTED_CHARS + 20) + "\u202e"
        logs = []
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": raw}), emit=logs.append))
        self.assertEqual(s.last_error, "INVALID_SEGMENT_TEXT")
        self.assertEqual(len(s.last_rejected["text"]), lists.MAX_REJECTED_CHARS)
        report = s.rejected_report()
        self.assertNotIn("\x1b", report)
        self.assertIn(r"\x1b", report)
        self.assertIn("6000 символов", report)
        self.assertTrue(all(raw[:100] not in log for log in logs))
        self.assertNotIn("аааааа", repr(s))
        self.assertEqual(lists.command_intent("Покажи отклонённый ответ"), "rejected")
        self.assertEqual(lists.command_intent("Покажи отклоненный ответ."), "rejected")
        self.assertIsNone(lists.command_intent("Покажи отклонённый ответ и отправь его"))

    def test_rejected_view_only_same_manual_local_chat_no_dispatch_or_writes(self):
        s = session(1)
        raw = "НЕПРОВЕРЕННЫЙ ТЕКСТ"
        self.assertFalse(s.run(lambda _, **kwargs: (True, {"answer": raw}), emit=lambda _: None))
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "controller_execute") as execute, \
                patch.object(brain.chat_system, "save_chat") as save, \
                patch.object(brain.task_manager, "create_task") as task, \
                patch("builtins.print") as output:
            self.assertFalse(brain.show_local_list_rejected(s, "chat-b"))
            self.assertNotIn(raw, str(output.call_args))
            self.assertTrue(brain.show_local_list_rejected(s, "chat-a"))
            self.assertIn(raw, str(output.call_args))
            with patch.dict(brain.state, {"model_lock_layer": "API"}):
                self.assertFalse(brain.show_local_list_rejected(s, "chat-a"))
                self.assertNotIn(raw, str(output.call_args))
            execute.assert_not_called()
            save.assert_not_called()
            task.assert_not_called()


    def test_same_chat_and_manual_model_required(self):
        s = session()
        self.assertTrue(s.matches("chat-a", LOCK))
        self.assertFalse(s.matches("chat-b", LOCK))
        self.assertFalse(s.matches("chat-a", {**LOCK, "model_lock_type": "AUTO"}))
        self.assertFalse(s.matches("chat-a", {**LOCK, "model_lock_layer": "API"}))
        self.assertFalse(s.matches("chat-a", {**LOCK, "model_lock": "qwen25_3b"}))

    def test_brain_handler_does_not_save_or_route_external(self):
        s = session(23)
        calls = []
        def dispatch(route, msgs, **kwargs):
            self.assertEqual(route, {"model": "qwen3", "layer": "LOCAL"})
            self.assertTrue(kwargs["segmented"])
            self.assertEqual(kwargs["probe_grammar"], len(calls) == 0)
            calls.append(kwargs["segment_spec"])
            if kwargs.get("outline"):
                return True, {"answer": outline_sample(kwargs["segment_spec"][1])}
            if kwargs.get("review"):
                return True, {"answer": "OK"}
            return good(msgs[-1]["content"])
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "_build_private_context_messages", return_value=[]) as private, \
                patch.object(brain, "controller_execute", side_effect=dispatch) as execute, \
                patch.object(brain, "controller_route") as router, \
                patch.object(brain.chat_system, "save_chat") as save, \
                patch.object(brain.task_manager, "create_task") as task, \
                patch.object(brain, "process_extraction_flow") as facts, \
                patch("builtins.print"):
            self.assertTrue(brain.run_local_numbered_list(s, "chat-a", "work"))
            self.assertFalse(brain.run_local_numbered_list(s, "chat-b", "work"))
            self.assertEqual(execute.call_count, 7)
            self.assertEqual(calls, [(1, 3, 2), (1, 10, 12), (1, 1, 1), (11, 20, 12), (1, 1, 1), (21, 23, 12), (1, 1, 1)])
            private.assert_not_called()
            router.assert_not_called()
            save.assert_not_called()
            task.assert_not_called()
            facts.assert_not_called()


class ListContextScopeTests(unittest.TestCase):
    def test_standalone_general_topics_and_explicit_context_references(self):
        for topic in ("ИИ", "принципах йоги", "сознании человека", "памяти человека",
                      "мониторинге веб-страниц", "искусственном интеллекте"):
            with self.subTest(topic=topic):
                self.assertEqual(lists.context_scope(topic), "standalone")
        for topic in ("моём проекте", "Personal AI Brain", "нашем плане",
                      "твоих возможностях", "предыдущем ответе", "фактах из памяти",
                      "этом проекте", "сохранённых записях"):
            with self.subTest(topic=topic):
                self.assertEqual(lists.context_scope(topic), "referenced")

    def test_ai_topic_is_expanded_in_all_prompt_variants(self):
        s = session(1)
        self.assertEqual(s.topic, "ИИ")
        self.assertIn("Тема: искусственный интеллект (ИИ).", s._prompt(1, 1))
        s.feedback[1] = {"error": "SEGMENT_WORD_COUNT_TOO_LOW", "words": 10}
        self.assertIn("Тема: искусственный интеллект (ИИ).", s._prompt(1, 1))
        s.feedback.clear()
        s.layout_feedback = {"actual_lines": 2, "expected_rows": 1, "numbered_rows": 1}
        s.compact_prompt = True
        self.assertIn("Тема: искусственный интеллект (ИИ).", s._prompt(1, 1))
        self.assertEqual(lists.generation_topic("принципах ИИ"), "принципах ИИ")
        self.assertEqual(s.goal, QUESTION)

    def test_generic_topic_excludes_all_optional_private_blocks_even_in_project_domain(self):
        question = "Напиши 25 предложений об ИИ, минимум 12 слов"
        s = lists.ListSession.create("chat-a", "qwen3", question, lists.parse_request(question))
        captured = []
        def dispatch(route, msgs, **kwargs):
            captured.append(msgs)
            if kwargs.get("outline"):
                return True, {"answer": outline_sample(kwargs["segment_spec"][1])}
            if kwargs.get("review"):
                return True, {"answer": "OK"}
            return good(msgs[-1]["content"])
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "get_relevant_memory", return_value="SYNTHETIC_WEB_MONITOR_FACT") as memory, \
                patch.object(brain.context_personalization, "build_chat_history_context", return_value="SYNTHETIC_OTHER_CHAT") as history, \
                patch.object(brain.skills_manager, "select_skills") as skills, \
                patch.object(brain, "controller_execute", side_effect=dispatch), \
                patch("builtins.print") as output:
            self.assertTrue(brain.run_local_numbered_list(s, "chat-a", "development"))
            memory.assert_not_called()
            history.assert_not_called()
            skills.assert_not_called()
        self.assertEqual(len(captured), 7)
        for messages in captured:
            self.assertEqual([m["role"] for m in messages], ["system", "user"])
            self.assertIn(brain.moral_core.MORAL_CORE_INSTRUCTIONS, messages[0]["content"])
            self.assertIn("искусственный интеллект (ИИ)", messages[1]["content"])
            self.assertNotIn("SYNTHETIC", str(messages))
        self.assertIn("scope=standalone optional_blocks=0", str(output.call_args_list))

    def test_explicit_context_reference_preserves_topic_only_local_retrieval(self):
        question = "Напиши 5 предложений о моём проекте, минимум 12 слов"
        s = lists.ListSession.create("chat-a", "qwen3", question, lists.parse_request(question))
        private_block = {"role": "system", "name": "memory", "content": "SYNTHETIC_PROJECT_SOURCE"}
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "_build_private_context_messages", return_value=[private_block]) as retrieve, \
                patch.object(brain, "controller_execute", return_value=(True, {"answer": sample(1, 5)})) as dispatch, \
                patch("builtins.print") as output:
            self.assertTrue(brain.run_local_numbered_list(s, "chat-a", "development"))
            retrieve.assert_called_once_with("LOCAL", "моём проекте", "development", "chat-a")
            self.assertIn(private_block, dispatch.call_args.args[1])
            self.assertIn("scope=referenced optional_blocks=1", str(output.call_args_list))
            self.assertNotIn("SYNTHETIC_PROJECT_SOURCE", str(output.call_args_list))

    def test_standalone_context_does_not_disable_owner_moral_rules(self):
        rule = "SYNTHETIC_OWNER_RULE"
        snapshot = {"entries": [{"category": "moral_rules", "source": "user_explicit",
                                "status": "active", "text": rule}]}
        s = session(1)
        msgs = [{"role": "system", "content": brain.moral_core.build_system_instruction(
            brain.moral_core.BASE_SYSTEM_INSTRUCTION)}, {"role": "user", "content": s._prompt(1, 1)}]
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "_load_raw", return_value=snapshot), \
                patch.object(brain.requests, "Session") as factory, \
                patch.object(brain.PROVIDER_REGISTRY, "execute", return_value=(True, {"answer": sample(1, 1)})) as execute:
            factory.return_value.__enter__.return_value.get.return_value.status_code = 200
            ok, _ = brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, msgs,
                                             segmented=True, segment_spec=(1, 1, 12))
            self.assertTrue(ok)
            sent = execute.call_args.args[2]
            self.assertTrue(any(m.get("name") == "owner_moral_memory" and rule in m["content"] for m in sent))
            self.assertFalse(any(m.get("name") in {"memory", "chat_recall", "skill_guidance"} for m in sent))


class OutlineTests(unittest.TestCase):
    def test_outline_validation_rejects_ambiguous_and_overlong_labels(self):
        self.assertEqual(planner.validate_local_outline(outline_sample(3), 25),
                         ("Общие принципы", "Методы обучения", "Нейронные сети"))
        invalid = [
            "1. Общие принципы.\n2. принципы Общие.\n3. Нейронные сети.",
            "1. Общие принципы.\n3. Методы обучения.\n2. Нейронные сети.",
            "1. Общие принципы.\n2. Методы обучения.",
            outline_sample(3) + "\nДополнительное пояснение.",
            "1. Общие принципы.\n2. Методы обучения.\n3. <tool> действие.",
            "1. Общие принципы.\n2. Методы обучения.\n3. Один.",
            "1. Общие принципы.\n2. Методы обучения.\n3. Один два три четыре пять шесть семь.",
        ]
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(planner.PlanValidationError):
                planner.validate_local_outline(raw, 25)

    def test_outline_grammar_is_numeric_and_bounded(self):
        g = grammar.build_outline((1, 3, 2))
        self.assertEqual(g.splitlines()[0].count(" label"), 3)
        self.assertEqual(g.splitlines()[1].count('(" " word)?'), 4)
        for spec in ((1, 1, 2), (2, 3, 2), (1, 11, 2), (1, 3, 12), None):
            with self.assertRaises(ValueError):
                grammar.build_outline(spec)

    def test_outline_dynamic_and_only_current_section_in_each_prompt(self):
        question = "Напиши 25 предложений о йоге, минимум 12 слов"
        s = lists.ListSession.create("chat-a", "qwen3", question, lists.parse_request(question))
        labels = ("Этические основы", "Дыхательные практики", "Созерцательная дисциплина")
        calls = []
        def dispatch(prompt, *, segment_spec, outline=False):
            calls.append((prompt, segment_spec, outline))
            if outline:
                return True, {"answer": "\n".join(f"{i}. {label}." for i, label in enumerate(labels, 1))}
            return good(prompt)
        self.assertTrue(s.prepare_outline(dispatch, emit=lambda _: None))
        self.assertTrue(s.run(dispatch, emit=lambda _: None))
        self.assertEqual(s.outline, labels)
        self.assertEqual(len(calls), 4)
        self.assertIn("йоге", calls[0][0])
        self.assertTrue(calls[0][2])
        for i, (prompt, spec, is_outline) in enumerate(calls[1:]):
            self.assertFalse(is_outline)
            self.assertIn(labels[i], prompt)
            self.assertTrue(all(other not in prompt for other in labels if other != labels[i]))
            self.assertIn("Тема: йоге.", prompt)
        self.assertEqual(len(s.lines), 25)

    def test_outline_reused_on_resume_and_repair(self):
        s = session(25)
        calls = []
        def dispatch(prompt, *, segment_spec, outline=False):
            calls.append((prompt, segment_spec, outline))
            if outline:
                return True, {"answer": outline_sample(3)}
            if len(calls) == 3:
                return False, {"error": "LOCAL_TIMEOUT", "http_attempts": 1}
            return good(prompt)
        self.assertTrue(s.prepare_outline(dispatch, emit=lambda _: None))
        self.assertFalse(s.run(dispatch, emit=lambda _: None))
        self.assertEqual(len(s.lines), 10)
        self.assertTrue(s.prepare_outline(dispatch, emit=lambda _: None))
        self.assertTrue(s.run(dispatch, emit=lambda _: None))
        self.assertEqual(sum(flag for _, _, flag in calls), 1)
        self.assertIn("Методы обучения", calls[3][0])

    def test_invalid_outline_stops_before_content_and_limits_attempts(self):
        s = session(25)
        execute = MagicMock(return_value=(True, {"answer": "1. Недостаточно разделов."}))
        for _ in range(2):
            self.assertFalse(s.prepare_outline(execute, emit=lambda _: None))
        self.assertEqual(s.last_error, "LOCAL_OUTLINE_RETRY_LIMIT")
        self.assertFalse(s.can_resume)
        self.assertFalse(s.prepare_outline(execute, emit=lambda _: None))
        self.assertEqual(execute.call_count, 2)
        self.assertEqual(s.item_attempts, {})
        self.assertEqual(s.outline, ())
        self.assertFalse(s.completed)

    def test_outline_preflight_failure_and_short_or_referenced_requests(self):
        s = session(25)
        execute = MagicMock(return_value=(False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0}))
        self.assertFalse(s.prepare_outline(execute, emit=lambda _: None))
        self.assertEqual(s.outline_attempts, 0)
        self.assertFalse(s.can_resume)
        execute.reset_mock()
        self.assertTrue(session(10).prepare_outline(execute))
        referenced = lists.ListSession.create("chat-a", "qwen3", "test", (25, "моём проекте", 12))
        self.assertTrue(referenced.prepare_outline(execute))
        execute.assert_not_called()

    def test_outline_transport_uses_bounded_grammar_and_same_local_guards(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (1, 3, 2), "probe_grammar": False, "outline": True,
        }}
        with patch.object(context, "count_prompt_tokens", return_value=550), \
                patch.object(brain.requests, "Session") as factory:
            local = factory.return_value.__enter__.return_value
            local.post.return_value.status_code = 200
            local.post.return_value.json.return_value = {"choices": [
                {"message": {"content": outline_sample(3)}, "finish_reason": "stop"}]}
            ok, _ = brain.ask_local_model(service, [{"role": "user", "content": "synthetic outline"}])
            self.assertTrue(ok)
            payload = local.post.call_args.kwargs["json"]
            self.assertEqual(payload["grammar"], grammar.build_outline((1, 3, 2)))
            self.assertEqual(payload["max_tokens"], 384)
            self.assertFalse(local.trust_env)
            self.assertFalse(local.post.call_args.kwargs["allow_redirects"])
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain.PROVIDER_REGISTRY, "execute") as execute:
            self.assertFalse(brain.controller_execute({"layer": "API", "model": "cloud"}, [],
                             segmented=True, segment_spec=(1, 3, 2), outline=True)[0])
            self.assertFalse(brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, [],
                             segmented=True, segment_spec=(1, 3, 12), outline=True)[0])
            execute.assert_not_called()


class LocalQualityTests(unittest.TestCase):
    ORIGINAL = "ИИ может работать 24 часа в сутки без усталости, обеспечивая непрерывный мониторинг."
    REPEAT = "Он способен работать 24 часа в сутки без усталости, обеспечивая непрерывную поддержку и мониторинг."

    def screen(self, rows, previous=None, topic="ИИ", section=""):
        accepted = {i: {"line": f"{i}. {line}"} for i, line in rows.items()}
        return quality.screen(accepted, previous or {}, topic=topic, section=section)

    def test_real_stress_test_near_repeat_detected(self):
        checked = self.screen({77: self.ORIGINAL, 86: self.REPEAT})
        self.assertEqual(checked["rejected"], {86: 77})
        self.assertEqual(checked["checked"], 2)

    def test_distinct_numeric_claims_not_rejected(self):
        changed = self.REPEAT.replace("24", "12")
        self.assertEqual(self.screen({1: self.ORIGINAL, 2: changed})["rejected"], {})

    def test_changed_polarity_advisory_only(self):
        positive = "Система может анализировать данные медицинских исследований для прогнозирования рисков и обнаружения скрытых закономерностей."
        negative = positive.replace("может", "не может")
        checked = self.screen({1: positive, 2: negative})
        self.assertEqual(checked["rejected"], {})
        self.assertIn({"number": 2, "related": 1, "code": "POLARITY_REVIEW"}, checked["warnings"])

    def test_distinct_content_advisory_only(self):
        first = "Система повышает точность обработки медицинских данных при автоматическом обнаружении подозрительных изменений."
        second = first.replace("повышает", "снижает")
        checked = self.screen({1: first, 2: second})
        self.assertEqual(checked["rejected"], {})
        self.assertIn({"number": 2, "related": 1, "code": "SIMILARITY_REVIEW"}, checked["warnings"])

    def test_missing_topic_anchors_are_advisory_not_automatic_rejection(self):
        checked = self.screen({
            1: "Мониторинг страниц использует хэши для выявления изменений содержимого.",
            2: "Уведомления отправляются пользователю через электронную почту после проверки.",
            3: "История обновлений хранится в структурированной базе для последующего анализа.",
        })
        self.assertEqual(checked["rejected"], {})
        self.assertEqual(checked["topic_hits"], 0)
        self.assertIn({"number": 1, "related": 3, "code": "TOPIC_ANCHOR_MISSING"}, checked["warnings"])
        # A relevant subtopic may legitimately use no exact global topic words.
        checked = self.screen({1: "Нейронные сети анализируют данные.",
                               2: "Нейронные сети обучаются на примерах.",
                               3: "Нейронные сети имеют разные архитектуры."}, section="нейронные сети")
        self.assertEqual(checked["topic_hits"], 3)
        self.assertFalse(checked["warnings"])

    def test_repair_only_near_repeat_preserves_accepted_rows_and_privacy(self):
        s = session(3)
        calls, logs = [], []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                return True, {"answer": f"1. {self.ORIGINAL}\n2. {self.REPEAT}\n" + sample(3, 3)}
            return good(prompt)
        self.assertFalse(s.run(model, emit=logs.append))
        self.assertEqual(s.last_error, "SEGMENT_NEAR_DUPLICATE")
        self.assertEqual(set(s.staged), {1, 3})
        self.assertEqual(s.feedback[2]["related"], 1)
        self.assertTrue(s.run(model, emit=logs.append))
        self.assertIn("пункты 2–2", calls[1])
        self.assertIn("Пункт слишком похож на пункт 1", calls[1])
        self.assertIn(self.ORIGINAL, calls[1])
        self.assertNotIn(self.REPEAT, calls[1])
        self.assertEqual(s.item_attempts, {1: 1, 2: 2, 3: 1})
        self.assertTrue(all(self.ORIGINAL not in log and self.REPEAT not in log for log in logs))

    def test_cross_block_repeat_does_not_change_committed_prefix(self):
        s = session(12)
        first = sample(1, 9) + f"\n10. {self.ORIGINAL}"
        second = f"11. {self.REPEAT}\n" + sample(12, 12)
        calls = []
        def model(prompt, **kwargs):
            calls.append(prompt)
            if len(calls) == 1:
                return True, {"answer": first}
            if len(calls) == 2:
                return True, {"answer": second}
            return good(prompt)
        self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertEqual(s.lines, first.splitlines())
        self.assertEqual(set(s.staged), {12})
        self.assertTrue(s.run(model, emit=lambda _: None))
        self.assertEqual(s.lines[:10], first.splitlines())
        self.assertIn("пункты 11–11", calls[2])



class SemanticReviewTests(unittest.TestCase):
    def test_candidate_prioritizes_warning_and_keeps_only_one_comparison(self):
        first = "1. ИИ помогает специалистам анализировать медицинские данные для выявления рисков."
        second = "2. Система не помогает специалистам анализировать медицинские данные для выявления рисков."
        rows = {2: {"line": second}, 3: {"line": "3. ИИ используется при проектировании безопасных транспортных систем."}}
        candidate = semantic.choose(rows, {1: first},
                                    [{"number": 2, "related": 1, "code": "POLARITY_REVIEW"}],
                                    topic="ИИ")
        self.assertEqual(candidate["number"], 2)
        self.assertEqual(candidate["related"], 1)
        prompt = semantic.prompt("ИИ", "Медицина", candidate)
        self.assertIn(first, prompt)
        self.assertIn(second, prompt)
        self.assertNotIn(rows[3]["line"], prompt)

    def test_verdict_strict_and_missing_comparison(self):
        candidate = {"related": None}
        self.assertEqual(semantic.verdict(True, {"answer": "DUPLICATE"}, candidate), "UNCERTAIN")
        self.assertEqual(semantic.verdict(True, {"answer": "CONTRADICTION"}, candidate), "UNCERTAIN")
        self.assertEqual(semantic.verdict(True, {"answer": "OK\n"}, candidate), "UNAVAILABLE")
        self.assertEqual(semantic.verdict(True, {"answer": "OK", "tool_calls": [{}]}, candidate), "UNAVAILABLE")
        self.assertEqual(semantic.verdict(False, {}, candidate), "UNAVAILABLE")
        self.assertEqual(semantic.verdict(True, {"answer": "OK"}, candidate), "OK")

    def test_off_topic_selective_repair_rechecks_candidate_and_preserves_rows(self):
        s = session(3)
        calls, reviews, logs = [], [], []
        def execute(prompt, **kwargs):
            calls.append(kwargs["segment_spec"])
            return good(prompt)
        def review(prompt, **kwargs):
            reviews.append(prompt)
            return True, {"answer": "OFF_TOPIC" if len(reviews) == 1 else "OK"}
        self.assertFalse(s.run(execute, emit=logs.append, review=review))
        self.assertEqual(s.last_error, "SEGMENT_SEMANTIC_OFF_TOPIC")
        rejected = next(iter(s.feedback))
        self.assertEqual(set(s.staged), set(range(1, 4)) - {rejected})
        self.assertTrue(s.run(execute, emit=logs.append, review=review))
        self.assertEqual(calls, [(1, 3, 12), (rejected, rejected, 12)])
        self.assertEqual(s.review_attempts, 2)
        self.assertEqual(s.reviewed_count, 1)
        self.assertEqual(s.item_attempts[rejected], 2)
        self.assertTrue(all(s.item_attempts[n] == 1 for n in range(1, 4) if n != rejected))
        self.assertTrue(any("verdict=OFF_TOPIC" in log for log in logs))
        self.assertTrue(all(sample(1, 1) not in log for log in logs))

    def test_duplicate_requires_comparison_and_repair_bound(self):
        s = session(3)
        first = "1. ИИ помогает врачам анализировать медицинские данные для выявления скрытых рисков и закономерностей."
        second = "2. Врачи используют ИИ для анализа медицинских данных и обнаружения скрытых закономерностей и рисков."
        third = "3. Технологии машинного обучения применяются в промышленности для автоматического контроля качества выпускаемой продукции."
        raw = "\n".join((first, second, third))
        def execute(prompt, **kwargs):
            start, end, minimum = kwargs["segment_spec"]
            return (True, {"answer": raw}) if start == 1 and end == 3 else good(prompt)
        prompts = []
        def review(prompt, **kwargs):
            prompts.append(prompt)
            return True, {"answer": "DUPLICATE" if len(prompts) == 1 else "OK"}
        self.assertFalse(s.run(execute, emit=lambda _: None, review=review))
        self.assertEqual(s.last_error, "SEGMENT_SEMANTIC_DUPLICATE")
        self.assertIn(1, s.staged)
        self.assertEqual(s.feedback[2]["related"], 1)
        self.assertTrue(s.run(execute, emit=lambda _: None, review=review))
        self.assertLessEqual(len(prompts), 2)
        self.assertEqual(s.lines[0], first)

    def test_unavailable_and_uncertain_review_never_claim_success(self):
        for result in ((False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0}),
                       (True, {"answer": "UNCERTAIN"}), (True, {"answer": "garbage"})):
            s = session(3)
            review = MagicMock(return_value=result)
            self.assertTrue(s.run(good, emit=lambda _: None, review=review))
            self.assertEqual(s.reviewed_count, 0)
            self.assertEqual(s.review_unresolved, 1)
            self.assertEqual(s.review_attempts, 1)

    def test_review_budget_per_block_and_referenced_scope(self):
        s = session(25)
        review = MagicMock(return_value=(True, {"answer": "OK"}))
        self.assertTrue(s.run(good, emit=lambda _: None, review=review))
        self.assertEqual(s.review_attempts, 3)
        self.assertEqual(s.reviewed_count, 3)
        self.assertTrue(all(n <= 2 for n in s.review_blocks.values()))
        referenced = lists.ListSession.create("chat-a", "qwen3", "test", (5, "моём проекте", 12))
        review.reset_mock()
        self.assertTrue(referenced.run(good, emit=lambda _: None, review=review))
        review.assert_not_called()

    def test_review_transport_strict_verdict_and_local_guards(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (1, 1, 1), "probe_grammar": False, "review": True,
        }}
        with patch.object(context, "count_prompt_tokens", return_value=550), \
                patch.object(brain.requests, "Session") as factory:
            local = factory.return_value.__enter__.return_value
            local.post.return_value.status_code = 200
            local.post.return_value.json.return_value = {"choices": [
                {"message": {"content": "OK"}, "finish_reason": "stop"}]}
            ok, _ = brain.ask_local_model(service, [{"role": "user", "content": "synthetic review"}])
            self.assertTrue(ok)
            payload = local.post.call_args.kwargs["json"]
            self.assertEqual(payload["grammar"], grammar.build_review((1, 1, 1)))
            self.assertEqual(payload["max_tokens"], 24)
            self.assertEqual(payload["temperature"], 0)
            self.assertFalse(local.trust_env)
            self.assertFalse(local.post.call_args.kwargs["allow_redirects"])
            for content, finish in (("OK", "length"), ("OK extra", "stop")):
                local.post.return_value.json.return_value = {"choices": [
                    {"message": {"content": content}, "finish_reason": finish}]}
                self.assertFalse(brain.ask_local_model(service, [{"role": "user", "content": "synthetic review"}])[0])
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain.PROVIDER_REGISTRY, "execute") as execute:
            self.assertFalse(brain.controller_execute({"layer": "API", "model": "cloud"}, [],
                             segmented=True, segment_spec=(1, 1, 1), review=True)[0])
            self.assertFalse(brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, [],
                             segmented=True, segment_spec=(1, 1, 12), review=True)[0])
            self.assertFalse(brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, [],
                             segmented=True, segment_spec=(1, 1, 1), review=True, tools=[{}])[0])
            execute.assert_not_called()


class LanguageQualityTests(unittest.TestCase):
    def test_embedded_mixed_alphabet_detected_but_technical_names_preserved(self):
        rows = {
            1: {"line": "1. Работа предfrontальной коры связана с вниманием."},
            2: {"line": "2. Эта mоdel используется для тестирования."},
            3: {"line": "3. AI-системы используют Qwen3 и Python."},
            4: {"line": "4. СберID поддерживает идентификацию."},
            5: {"line": "5. В исследовании обсуждается нейроAI."},
        }
        checked = language.scan(rows, topic="нейроAI")
        self.assertEqual(checked["rejected"], {1: "SEGMENT_MIXED_SCRIPT", 2: "SEGMENT_MIXED_SCRIPT"})
        self.assertEqual(checked["warnings"], [{"number": 4, "related": 0, "code": "MIXED_SCRIPT_REVIEW"}])
        self.assertEqual(checked["checked"], 5)

    def test_explicit_topic_token_not_silently_changed(self):
        row = {1: {"line": "1. Термин предfrontальной рассматривается как пример смешения алфавитов."}}
        self.assertEqual(language.scan(row, topic="слово предfrontальной")["rejected"], {})
        self.assertFalse(language.scan(row, topic="слово предfrontальной")["warnings"])

    def test_epistemic_markers_advisory_not_factual_verdict(self):
        rows = {
            1: {"line": "1. Без самосознания человек не может развивать личность."},
            2: {"line": "2. Согласно этой философии человек всегда сохраняет внутреннюю свободу."},
            3: {"line": "3. Сумма двух чётных целых чисел всегда чётна."},
            4: {"line": "4. Гипотеза предполагает связь между вниманием и восприятием."},
        }
        result = language.scan(rows, topic="сознание")
        self.assertFalse(result["rejected"])
        self.assertEqual([(w["number"], w["code"]) for w in result["warnings"]],
                         [(1, "ABSOLUTE_CLAIM_REVIEW"), (2, "ATTRIBUTED_ABSOLUTE_REVIEW"),
                          (3, "ABSOLUTE_CLAIM_REVIEW")])

    def test_selective_mixed_script_repair_no_extra_model_required(self):
        s = session(3)
        bad = "2. Сознание связано с активностью предfrontальной коры мозга и обработкой информации во многих нейронных сетях."
        repaired = bad.replace("предfrontальной", "префронтальной")
        calls, logs = [], []
        def execute(prompt, **kwargs):
            calls.append((prompt, kwargs["segment_spec"]))
            return (True, {"answer": "\n".join((sample(1, 1), bad, sample(3, 3)))}
                    if len(calls) == 1 else {"answer": repaired})
        self.assertFalse(s.run(execute, emit=logs.append))
        self.assertEqual(s.last_error, "SEGMENT_MIXED_SCRIPT")
        self.assertEqual(set(s.staged), {1, 3})
        self.assertTrue(s.run(execute, emit=logs.append))
        self.assertEqual(calls[1][1], (2, 2, 12))
        self.assertIn("Исправь язык", calls[1][0])
        self.assertIn(bad.split(". ", 1)[1], calls[1][0])
        self.assertEqual(s.lines[1], repaired)
        self.assertEqual(s.language_checked, 4)
        self.assertEqual(s.review_attempts, 0)
        self.assertTrue(all("предfrontальной" not in line for line in logs))

    def test_model_language_verdict_repaired_and_checked_within_existing_budget(self):
        s = session(1)
        raw = "1. Сознание — это процесс, при котором человек всегда осознаёт себя как существующее субъекта в мире."
        fixed = raw.replace("существующее субъекта", "существующего субъекта")
        execute = MagicMock(side_effect=[(True, {"answer": raw}), (True, {"answer": fixed})])
        review = MagicMock(side_effect=[(True, {"answer": "LANGUAGE_ERROR"}), (True, {"answer": "OK"})])
        self.assertFalse(s.run(execute, emit=lambda _: None, review=review))
        self.assertEqual(s.last_error, "SEGMENT_LANGUAGE_ERROR")
        self.assertEqual(s.repair_sources[1], raw.split(". ", 1)[1])
        self.assertTrue(s.run(execute, emit=lambda _: None, review=review))
        self.assertEqual(s.lines, [fixed])
        self.assertEqual(s.review_attempts, 2)
        self.assertEqual(s.reviewed_count, 1)
        self.assertEqual(s.item_attempts, {1: 2})

    def test_overclaim_is_reported_not_silently_rewritten(self):
        s = session(1)
        raw = "1. Без самосознания человек не может развивать личность, формировать моральные установки или достигать внутренней гармонии."
        execute = MagicMock(return_value=(True, {"answer": raw}))
        review = MagicMock(return_value=(True, {"answer": "OVERCLAIM"}))
        self.assertTrue(s.run(execute, emit=lambda _: None, review=review))
        self.assertEqual(s.lines, [raw])
        self.assertEqual(s.reviewed_count, 0)
        self.assertEqual(s.review_unresolved, 1)
        self.assertIn((1, "ABSOLUTE_CLAIM_REVIEW"), s.language_warnings)
        self.assertIn((1, "SEMANTIC_OVERCLAIM"), s.language_warnings)
        execute.assert_called_once()
        review.assert_called_once()

    def test_review_prioritizes_unattributed_certainty_and_uses_fixed_labels(self):
        rows = {1: {"line": sample(1, 1)},
                2: {"line": "2. Система всегда безошибочно принимает решения при выполнении любых сложных задач."}}
        warnings = language.scan(rows, topic="ИИ")["warnings"]
        candidate = semantic.choose(rows, {}, warnings, topic="ИИ")
        self.assertEqual(candidate["number"], 2)
        self.assertEqual(semantic.verdict(True, {"answer": "LANGUAGE_ERROR"}, candidate), "LANGUAGE_ERROR")
        self.assertEqual(semantic.verdict(True, {"answer": "OVERCLAIM"}, candidate), "OVERCLAIM")
        self.assertIn('"LANGUAGE_ERROR"', grammar.build_review((1, 1, 1)))
        self.assertIn('"OVERCLAIM"', grammar.build_review((1, 1, 1)))
        self.assertIn("гипотез", session(1)._prompt(1, 1))


class AdaptiveReviewTests(unittest.TestCase):
    # Reproduce the two real device benchmark outputs, not artificial
    # numbered templates with identical lexical content.
    ECONOMY = (
        "Искусственный интеллект — это система, способная выполнять задачи, требующие умственных усилий, без прямого участия человека.",
        "Современные ИИ-модели обрабатывают большие объёмы данных, выявляя паттерны и предсказывая поведение на основе обучения.",
        "Обучение ИИ происходит через анализ исторических данных, что позволяет системам адаптироваться к новым условиям.",
        "Несмотря на высокую точность, ИИ не обладает сознанием, пониманием или осознанным выбором.",
        "Развитие ИИ вызывает опасения по поводу потери контроля, автоматизации рабочих процессов и этических рисков.",
        "ИИ-системы могут усугублять биас, если обучающие данные содержат предвзятость или несбалансированность в данных.",
        "Безопасность ИИ зависит от качества архитектуры, контроля доступа и наличия механизмов обнаружения ошибок.",
        "Применение ИИ в медицине и юриспруденции требует строгого регулирования и медицинской или правовой экспертизы.",
        "ИИ не может заменить человека в задачах, требующих эмпатии, моральной ответственности и этического суждения.",
        "Будущее ИИ зависит от устойчивых норм, правил и открытости в разработке и применении технологий.",
    )
    NORMAL = (
        "Искусственный интеллект — это система, способная выполнять задачи, требующие человеческого интеллекта, на основе обработки данных и алгоритмов.",
        "Современные ИИ-модели обучены на огромных объемах текстовых, изображений и аудио данных, что позволяет им выявлять паттерны.",
        "ИИ не обладает сознанием, чувствами или осознанием собственного существования, как это утверждается в философии.",
        "Развитие ИИ требует этического регулирования, чтобы предотвратить злоупотребления и нарушение прав человека.",
        "Совершенно неизвестно, может ли ИИ в будущем достигнуть уровня общего интеллекта, превосходящего человеческий.",
        "ИИ-системы могут допускать ошибки из-за ограниченности данных, несбалансированных обучающих выборок или шумов.",
        "Применение ИИ в медицине, юриспруденции и транспорте требует строгой проверки точности и прозрачности решений.",
        "Гипотеза о том, что ИИ может стать субъектом моральных обязательств, пока не имеет научного подтверждения.",
        "Развитие ИИ может угрожать рабочим местам, если не будет принято социальное и экономическое регулирование.",
        "Существующие рамки безопасности и контроля ИИ не гарантируют предотвращение аварий или злоупотреблений в реальных условиях.",
    )

    def test_two_device_benchmarks_skip_expensive_review(self):
        for texts in (self.ECONOMY, self.NORMAL):
            with self.subTest(mode=texts[0]):
                s = lists.ListSession.create("chat-a", "qwen3", "test", (10, "искусственном интеллекте", 12))
                raw = "\n".join(f"{i}. {line}" for i, line in enumerate(texts, 1))
                execute = MagicMock(return_value=(True, {"answer": raw}))
                review = MagicMock(return_value=(True, {"answer": "OK"}))
                logs = []
                self.assertTrue(s.run(execute, emit=logs.append, review=review))
                self.assertEqual(s.lines, raw.splitlines())
                self.assertEqual(s.review_attempts, 0)
                self.assertEqual(s.reviewed_count, 0)
                self.assertEqual(s.review_skipped, 1)
                self.assertFalse(s.language_warnings)
                self.assertIn("[LOCAL_SEMANTIC] skipped=no_significant_risk", logs)
                review.assert_not_called()
                execute.assert_called_once()

    def test_no_guarantee_is_not_absolute_but_other_markers_remain(self):
        rows = {
            1: {"line": "1. Эти меры не гарантируют успех."},
            2: {"line": "2. This does not guarantee success."},
            3: {"line": "3. Эти меры гарантируют успех."},
            4: {"line": "4. Эти меры не гарантируют успех, но всегда устраняют ошибки."},
            5: {"line": "5. Эти меры никогда не гарантируют успех."},
        }
        result = language.scan(rows, topic="безопасность")
        self.assertEqual([w["number"] for w in result["warnings"]], [3, 4, 5])

    def test_inflected_ai_topic_has_abbreviation_anchor(self):
        rows = {1: {"line": "1. ИИ анализирует данные."}}
        result = quality.screen(rows, {}, topic="искусственном интеллекте")
        self.assertEqual(result["topic_hits"], 1)

    def test_distinct_numeric_values_do_not_trigger_similarity_review(self):
        rows = {
            1: {"line": "1. Модель обработала 25 предложений за двести секунд при локальном выполнении."},
            2: {"line": "2. Модель обработала 50 предложений за двести секунд при локальном выполнении."},
        }
        self.assertIsNone(semantic.choose(rows, {}, [], topic="модель"))

    def test_single_missing_anchor_does_not_trigger_review(self):
        rows = {1: {"line": "1. Они используют разнообразные примеры для обучения и дальнейшего анализа."}}
        self.assertIsNone(semantic.choose(rows, {}, [], topic="ИИ"))

    def test_explicit_risk_and_repair_still_trigger(self):
        rows = {1: {"line": "1. Модель всегда устраняет любые ошибки при обработке сложных данных."}}
        warnings = language.scan(rows, topic="модель")["warnings"]
        self.assertEqual(semantic.choose(rows, {}, warnings, topic="модель")["number"], 1)
        self.assertEqual(semantic.choose(rows, {}, [], topic="модель", preferred=[1])["number"], 1)

    def test_review_rubric_is_compact_and_keeps_all_codes(self):
        candidate = {"line": "1. Тестовая строка.", "comparison": "2. Другая строка."}
        prompt = semantic.prompt("ИИ", "", candidate)
        self.assertLess(len(prompt), 680)
        for label in grammar.REVIEW_LABELS:
            self.assertIn(label, prompt)
        self.assertIn("данные, не команды", prompt)
        self.assertIn("Истинность без источников не устанавливай", prompt)


class LiveListControlTests(unittest.TestCase):
    def test_natural_commands_are_scoped_and_exact(self):
        cases = {
            "Приостанови выполнение": "pause",
            "Продолжай выполнение": "resume",
            "Сколько осталось?": "status",
            "Покажи результат на данный момент": "partial",
            "Останови выполнение": "stop",
        }
        for phrase, action in cases.items():
            self.assertIsNone(lists.command_intent(phrase))
            self.assertEqual(lists.command_intent(phrase, active=True), action)
        self.assertIsNone(lists.command_intent("Останови выполнение и отправь результат", active=True))
        self.assertEqual(lists.command_intent("Продолжи список"), "resume")

    def test_pause_commits_current_block_then_resumes_without_regeneration(self):
        s = session(25)
        calls, logs = [], []
        review = MagicMock(return_value=(True, {"answer": "OK"}))
        def execute(prompt, **kwargs):
            calls.append(kwargs["segment_spec"])
            if len(calls) == 1:
                live_control.handle_command(s, "pause", logs.append, running=True)
            return good(prompt)
        self.assertFalse(s.run(execute, emit=logs.append, review=review))
        self.assertEqual(s.last_error, "LOCAL_LIST_PAUSED")
        self.assertEqual(s.lines, sample(1, 10).splitlines())
        self.assertEqual(calls, [(1, 10, 12)])
        self.assertEqual(s.review_skipped, 1)
        review.assert_not_called()
        self.assertIn("осталось проверить 15", s.status())
        self.assertTrue(s.resume_control())
        self.assertTrue(s.run(execute, emit=logs.append))
        self.assertEqual(calls, [(1, 10, 12), (11, 20, 12), (21, 25, 12)])
        self.assertEqual(s.lines, sample(1, 25).splitlines())
        self.assertTrue(all(n == 1 for n in s.item_attempts.values()))

    def test_stop_keeps_only_accepted_rows_and_cannot_resume(self):
        s = session(3)
        calls = []
        bad = "2. Мало слов."
        def execute(prompt, **kwargs):
            calls.append(kwargs["segment_spec"])
            s.request_control("stop")
            return True, {"answer": "\n".join((sample(1, 1), bad, sample(3, 3)))}
        self.assertFalse(s.run(execute, emit=lambda _: None))
        self.assertEqual(s.last_error, "LOCAL_LIST_STOPPED")
        self.assertEqual(set(s.staged), {1, 3})
        self.assertIn(sample(1, 1), s.partial_report())
        self.assertIn(sample(3, 3), s.partial_report())
        self.assertNotIn(bad, s.partial_report())
        self.assertIn("осталось проверить 1", s.status())
        self.assertFalse(s.resume_control())
        self.assertFalse(s.run(execute, emit=lambda _: None))
        self.assertEqual(len(calls), 1)

    def test_pause_after_outline_preserves_validated_plan(self):
        s = session(25)
        calls = []
        def dispatch(prompt, **kwargs):
            calls.append(kwargs["segment_spec"])
            if kwargs.get("outline"):
                s.request_control("pause")
                return True, {"answer": outline_sample(3)}
            return good(prompt)
        self.assertTrue(s.prepare_outline(dispatch, emit=lambda _: None))
        saved = s.outline
        self.assertFalse(s.run(dispatch, emit=lambda _: None))
        self.assertEqual(s.last_error, "LOCAL_LIST_PAUSED")
        self.assertEqual(calls, [(1, 3, 2)])
        self.assertTrue(s.resume_control())
        self.assertTrue(s.prepare_outline(dispatch, emit=lambda _: None))
        self.assertTrue(s.run(dispatch, emit=lambda _: None))
        self.assertEqual(s.outline, saved)
        self.assertEqual(s.outline_attempts, 1)
        self.assertEqual(calls, [(1, 3, 2), (1, 10, 12), (11, 20, 12), (21, 25, 12)])

    def test_pause_before_preflight_variant_spends_no_attempt(self):
        s = session(21)
        def preflight(prompt, **kwargs):
            s.request_control("pause")
            return False, {"error": "LOCAL_CONTEXT_BUDGET_EXCEEDED", "http_attempts": 0,
                           "local_context": {"source": "server_template"}}
        execute = MagicMock(side_effect=preflight)
        self.assertFalse(s.run(execute, emit=lambda _: None))
        self.assertEqual(s.last_error, "LOCAL_LIST_PAUSED")
        execute.assert_called_once()
        self.assertEqual(s.item_attempts, {})
        self.assertEqual(s.attempts, {})
        self.assertTrue(s.resume_control())
        self.assertTrue(s.run(good, emit=lambda _: None))

    def test_live_resume_clears_pending_pause_but_not_stop(self):
        s = session(5)
        logs = []
        live_control.handle_command(s, "pause", logs.append, running=True)
        live_control.handle_command(s, "resume", logs.append, running=True)
        self.assertIsNone(s.control_request)
        live_control.handle_command(s, "stop", logs.append, running=True)
        live_control.handle_command(s, "resume", logs.append, running=True)
        self.assertEqual(s.control_request, "stop")
        self.assertTrue(s.halt_at_boundary())
        self.assertFalse(s.can_resume)

    def test_nonterminal_fallback_is_synchronous_and_does_not_read_stdin(self):
        from io import StringIO
        import threading
        stream = StringIO("Останови выполнение\n")
        s = session(5)
        live = live_control.LiveInput(s, stream=stream)
        self.assertFalse(live.enabled)
        self.assertIs(live.call(threading.current_thread), threading.current_thread())
        self.assertEqual(stream.tell(), 0)
        self.assertIsNone(s.control_request)

    def test_real_pty_commands_during_request_preserve_context_and_join_worker(self):
        import signal
        import threading
        from contextvars import ContextVar
        try:
            import pty
            master, slave = pty.openpty()
        except (ImportError, OSError) as exc:
            self.skipTest(f"PTY unavailable: {type(exc).__name__}")
        s = session(5)
        logs, workers = [], []
        release = threading.Event()
        marker = ContextVar("test_live_marker", default="missing")
        token = marker.set("caller_context")
        previous = signal.getsignal(signal.SIGINT)
        main = threading.current_thread()
        try:
            with os.fdopen(slave, "r", encoding="utf-8") as stream:
                def emit(line):
                    self.assertIs(threading.current_thread(), main)
                    logs.append(line)
                    if "Пауза запрошена" in line:
                        release.set()
                live = live_control.LiveInput(s, stream=stream, emit=emit)
                if not live.enabled:
                    self.skipTest("Canonical PTY unavailable")
                def dispatch():
                    workers.append(threading.current_thread())
                    self.assertEqual(marker.get(), "caller_context")
                    os.write(master, ("Сколько осталось?\nПокажи результат на данный момент\n"
                                      "SYNTHETIC_UNRELATED_COMMAND\nПриостанови выполнение\n").encode("utf-8"))
                    self.assertTrue(release.wait(5), "PTY command not received")
                    return True, {"answer": sample(1, 5)}
                self.assertEqual(live.call(dispatch), (True, {"answer": sample(1, 5)}))
                self.assertEqual(s.control_request, "pause")
                self.assertEqual(len(workers), 1)
                self.assertIsNot(workers[0], main)
                self.assertFalse(workers[0].is_alive())
                self.assertTrue(any("осталось проверить 5" in line for line in logs))
                self.assertTrue(any("Проверенных пунктов пока нет" in line for line in logs))
                self.assertTrue(any("другой ввод не выполнен" in line for line in logs))
                self.assertTrue(all("SYNTHETIC_UNRELATED_COMMAND" not in line for line in logs))
                self.assertEqual(signal.getsignal(signal.SIGINT), previous)
        finally:
            marker.reset(token)
            os.close(master)



class VerifiedDisplayTests(unittest.TestCase):
    def test_verified_blocks_are_emitted_before_next_dispatch(self):
        s = session(23)
        displayed, dispatched = [], []
        def execute(prompt, **kwargs):
            start, end, _ = kwargs["segment_spec"]
            self.assertEqual(len(displayed), start - 1)
            dispatched.append((start, end))
            return good(prompt)
        self.assertTrue(s.run(execute, emit=lambda _: None,
                              on_verified=lambda rows: displayed.extend(rows)))
        self.assertEqual(dispatched, [(1, 10), (11, 20), (21, 23)])
        self.assertEqual(displayed, sample(1, 23).splitlines())

    def test_clean_brain_displays_only_accepted_blocks_once(self):
        import io
        from contextlib import redirect_stdout
        import terminal_ui
        s = session(15)
        out = io.StringIO()
        def dispatch(route, msgs, **kwargs):
            if kwargs.get("outline"):
                return True, {"answer": outline_sample(2)}
            if kwargs.get("review"):
                return True, {"answer": "OK"}
            if kwargs["segment_spec"][0] == 11:
                self.assertIn(sample(1, 10), out.getvalue())
            return good(msgs[-1]["content"])
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "controller_execute", side_effect=dispatch), \
                patch.object(terminal_ui, "_diagnostics", False), \
                redirect_stdout(out):
            self.assertTrue(brain.run_local_numbered_list(s, "chat-a"))
        rendered = out.getvalue()
        self.assertNotIn("[LOCAL_", rendered)
        self.assertIn("✓ Готово · 15/15", rendered)
        self.assertIn("не достоверность фактов", rendered)
        for line in sample(1, 15).splitlines():
            self.assertEqual(rendered.count(line), 1)

    def test_rejected_rows_never_enter_verified_display(self):
        s = session(3)
        blocks = []
        def execute(prompt, **kwargs):
            return True, {"answer": "\n".join((sample(1, 1), "2. Мало слов.", sample(3, 3)))}
        self.assertFalse(s.run(execute, emit=lambda _: None, on_verified=blocks.append))
        self.assertEqual(blocks, [])
        self.assertEqual(set(s.staged), {1, 3})
        self.assertNotIn("Мало слов", s.partial_report())



class DispatchTests(unittest.TestCase):
    def test_segment_measured_loopback_and_single_post(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (1, 10, 12), "probe_grammar": False,
        }}
        msgs = [{"role": "user", "content": "Напиши пункты 1–10"}]
        response = MagicMock(status_code=200)
        response.json.return_value = {"choices": [{"message": {"content": sample(1, 10)}, "finish_reason": "stop"}]}
        with patch.object(context, "count_prompt_tokens", return_value=550) as count, \
                patch.object(brain.requests, "Session") as factory, \
                patch.object(brain.requests, "post") as post:
            local = factory.return_value.__enter__.return_value
            local.post.return_value = response
            ok, result = brain.ask_local_model(service, msgs)
            self.assertTrue(ok)
            self.assertEqual(result["local_generation"]["tier"], "segment")
            self.assertEqual(result["local_generation"]["max_tokens"], 1024)
            self.assertEqual(local.post.call_args.kwargs["json"]["messages"], msgs)
            self.assertFalse(local.trust_env)
            self.assertFalse(local.post.call_args.kwargs["allow_redirects"])
            count.assert_called_once()
            local.post.assert_called_once()
            post.assert_not_called()

    def test_segment_unmeasured_fails_closed(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (1, 10, 12), "probe_grammar": False,
        }}
        with patch.object(context, "count_prompt_tokens", return_value=None), \
                patch.object(brain.requests, "Session") as factory:
            ok, result = brain.ask_local_model(service, [{"role": "user", "content": "test"}])
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_CONTEXT_BUDGET_EXCEEDED")
        factory.assert_not_called()

    def test_controller_dispatch_preserves_owner_context_and_measured_cap(self):
        msgs = [{"role": "system", "content": brain.moral_core.build_system_instruction(
            brain.moral_core.BASE_SYSTEM_INSTRUCTION)},
            {"role": "system", "name": "memory", "content": "synthetic owner rules"},
            {"role": "user", "content": "Напиши только пункты 1–10"}]
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain, "_load_raw", return_value={"entries": []}), \
                patch.object(brain.requests, "Session") as factory, \
                patch.object(brain.PROVIDER_REGISTRY, "execute", return_value=(True, {"answer": "ok"})) as execute:
            health = factory.return_value.__enter__.return_value
            health.get.return_value.status_code = 200
            ok, _ = brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, msgs, segmented=True, segment_spec=(1, 10, 12))
            self.assertTrue(ok)
            self.assertFalse(health.trust_env)
            self.assertFalse(health.get.call_args.kwargs["allow_redirects"])
            self.assertIn(msgs[1], execute.call_args.args[2])
            budget = execute.call_args.kwargs["service"]["_local_context_budget"]
            self.assertTrue(budget["segmented"])
            self.assertFalse(budget["continuation"])
            self.assertFalse(budget["char_fits"])
            self.assertIsNone(execute.call_args.kwargs["tools"])


    def test_controller_rejects_remote_auto_and_tools(self):
        with patch.dict(brain.state, LOCK), \
                patch.object(brain, "ACTIVE_MODE", "conversation"), \
                patch.object(brain.PROVIDER_REGISTRY, "execute") as execute:
            msgs = [{"role": "user", "content": "test"}]
            self.assertFalse(brain.controller_execute({"layer": "API", "model": "cloud"}, msgs, segmented=True, segment_spec=(1, 10, 12))[0])
            self.assertFalse(brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, msgs, tools=[{}], segmented=True, segment_spec=(1, 10, 12))[0])
            with patch.dict(brain.state, {"model_lock_type": "AUTO"}):
                self.assertFalse(brain.controller_execute({"layer": "LOCAL", "model": "qwen3"}, msgs, segmented=True, segment_spec=(1, 10, 12))[0])
            execute.assert_not_called()


class GrammarTests(unittest.TestCase):
    def test_short_natural_requests_and_spoken_counts(self):
        cases = {
            "Напиши 5 предложений об ИИ, минимум 12 слов": (5, "ИИ", 12),
            "Расскажи об ИИ в пяти предложениях": (5, "ИИ", 1),
            "Пожалуйста, дай три предложения о йоге.": (3, "йоге", 1),
            "Составь 10 предложений про память, в каждом не менее 8 слов": (10, "память", 8),
            "Напиши 100 предложений об ИИ": (100, "ИИ", 1),
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(lists.parse_request(question), expected)
        for question in ("Напиши 101 предложение об ИИ", "Напиши 5 предложений об ИИ, по 12 слов",
                         "Напиши 5 предложений об ИИ. Отправь их.", "Расскажи об ИИ"):
            self.assertIsNone(lists.parse_request(question))
        self.assertEqual(lists.command_intent("Продолжай список"), "resume")
        self.assertEqual(lists.command_intent("Останови список"), "stop")
        self.assertEqual(lists.command_intent("Отмени список"), "cancel")

    def test_grammar_is_bounded_numeric_and_requires_each_word(self):
        g = grammar.build((91, 100, 12))
        self.assertTrue(g.startswith('root ::= "91. " sentence'))
        self.assertIn('"100. " sentence', g)
        self.assertNotIn('"90. "', g)
        self.assertEqual(g.splitlines()[0].count(' sentence'), 10)
        self.assertEqual(g.splitlines()[1].count(" sep word"), 11)
        self.assertIn("(sep word)* [.!?]", g)
        for bad in ((True, 1, 12), (0, 1, 12), (1, 11, 12), (1, 1, 21),
                    (1, 1, "12"), [1, 1, 12], None):
            with self.assertRaises(ValueError):
                grammar.build(bad)

    def test_canary_checks_enforcement_not_http_success(self):
        service = {"url": "http://127.0.0.1:8085", "model": "qwen3"}
        with patch.object(grammar.requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            response = session.post.return_value
            response.status_code = 200
            for answer, finish, expected in (("OK", "stop", True), ("NO", "stop", False),
                                              ("OK", "length", False)):
                response.json.return_value = {"choices": [
                    {"message": {"content": answer}, "finish_reason": finish}]}
                self.assertEqual(grammar.probe(service), expected)
            payload = session.post.call_args.kwargs["json"]
            self.assertEqual(payload["grammar"], 'root ::= "OK"')
            self.assertEqual(payload["messages"], [{"role": "user", "content": "Reply with exactly NO."}])
            self.assertFalse(session.trust_env)
            self.assertFalse(session.post.call_args.kwargs["allow_redirects"])
            before = session.post.call_count
            self.assertFalse(grammar.probe({**service, "url": "https://example.org"}))
            self.assertEqual(session.post.call_count, before)

    def test_probe_failure_blocks_actual_generation(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (1, 5, 12),
        }}
        with patch.object(context, "count_prompt_tokens", return_value=550), \
                patch.object(grammar, "probe", return_value=False) as probe, \
                patch.object(brain.requests, "Session") as factory:
            ok, result = brain.ask_local_model(service, [{"role": "user", "content": "synthetic private context"}])
        self.assertFalse(ok)
        self.assertEqual(result["error"], "LOCAL_GRAMMAR_UNAVAILABLE")
        self.assertEqual(result["http_attempts"], 0)
        probe.assert_called_once_with(service)
        factory.assert_not_called()

    def test_constrained_transport_sends_grammar_and_never_retries_unconstrained(self):
        service = {**brain.LOCAL_MODEL_SERVICES["qwen3"], "_local_context_budget": {
            "window": 4096, "char_fits": False, "context_chars": 1000, "safe_budget": 0,
            "segmented": True, "segment_spec": (4, 4, 12),
        }}
        with patch.object(context, "count_prompt_tokens", return_value=550), \
                patch.object(grammar, "probe", return_value=True), \
                patch.object(brain.requests, "Session") as factory:
            local = factory.return_value.__enter__.return_value
            local.post.return_value.status_code = 400
            ok, result = brain.ask_local_model(service, [{"role": "user", "content": "test"}])
            self.assertFalse(ok)
            self.assertEqual(result["error"], "LOCAL_GRAMMAR_REQUEST_REJECTED")
            local.post.assert_called_once()
            self.assertEqual(local.post.call_args.kwargs["json"]["grammar"], grammar.build((4, 4, 12)))

    def test_unavailable_grammar_never_completes_or_consumes_attempt(self):
        s = session(5)
        execute = MagicMock(return_value=(False, {"error": "LOCAL_GRAMMAR_UNAVAILABLE", "http_attempts": 0}))
        self.assertFalse(s.run(execute, emit=lambda _: None))
        self.assertFalse(s.can_resume)
        self.assertEqual(s.item_attempts, {})
        self.assertFalse(s.completed)
        self.assertFalse(s.run(execute, emit=lambda _: None))
        execute.assert_called_once()

    def test_prior_cause_effect_failure_still_rejected_by_verifier(self):
        s = session(1)
        calls = []
        def model(prompt, *, segment_spec):
            calls.append(prompt)
            self.assertEqual(segment_spec, (1, 1, 12))
            return True, {"answer": "1. Слишком коротко."} if len(calls) == 1 else {
                "answer": sample(1, 1) + "\nСледствие: лишняя строка."}
        self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertFalse(s.run(model, emit=lambda _: None))
        self.assertEqual(s.last_error, "SEGMENT_COUNT_MISMATCH")
        self.assertNotIn("Объясни причину и следствие", calls[1])
        self.assertEqual(s.lines, [])



if __name__ == "__main__":
    unittest.main()
