import unittest
from unittest.mock import MagicMock, patch
import local_context_runtime as local

SERVICE = {"url": "http://127.0.0.1:8085", "model": "test"}
BUDGET = {"window": 4096, "char_fits": False, "context_chars": 5000, "safe_budget": 3200}


class LocalContextRuntimeTests(unittest.TestCase):
    def test_prefix_retains_content_and_dialogue(self):
        base = {"role": "system", "content": "base"}
        moral = {"role": "system", "name": "owner_moral_memory", "content": "owner rule"}
        memory = {"role": "system", "name": "memory", "content": "dynamic"}
        first = {"role": "user", "content": "previous"}
        answer = {"role": "assistant", "content": "answer"}
        last = {"role": "user", "content": "current"}
        original = [base, memory, moral, first, answer, last]
        result = local.stable_prefix(original)
        self.assertEqual(result, [base, moral, memory, first, answer, last])
        self.assertEqual(original, [base, memory, moral, first, answer, last])
        changed = local.stable_prefix([base, {**memory, "content": "changed"}, moral, first, answer, last])
        self.assertEqual(result[:2], changed[:2])

    def test_measured_budget_and_fallback(self):
        for count, expected in [(500, True), (1020, False), (None, False)]:
            with self.subTest(count=count), patch.object(local, "count_prompt_tokens", return_value=count):
                self.assertEqual(local.check_budget(SERVICE, [], BUDGET)["fits"], expected)
        with patch.object(local, "count_prompt_tokens", return_value=None):
            self.assertTrue(local.check_budget(SERVICE, [], {**BUDGET, "char_fits": True})["fits"])

    def test_count_uses_rendered_template_and_loopback_only(self):
        first = MagicMock(status_code=200)
        first.json.return_value = {"prompt": "rendered"}
        second = MagicMock(status_code=200)
        second.json.return_value = {"tokens": [1, 2, 3]}
        with patch.object(local.requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.post.side_effect = [first, second]
            self.assertEqual(local.count_prompt_tokens(SERVICE, [{"role": "user", "content": "q"}]), 3)
            self.assertFalse(session.trust_env)
            self.assertFalse(session.post.call_args.kwargs["allow_redirects"])
            self.assertEqual(session.post.call_args.kwargs["json"]["content"], "rendered")
            self.assertIsNone(local.count_prompt_tokens({"url": "https://outside.invalid"}, []))
            self.assertEqual(session.post.call_count, 2)

    def test_numeric_metrics_only(self):
        data = {"usage": {"prompt_tokens": 16, "completion_tokens": 3,
                          "prompt_tokens_details": {"cached_tokens": 15}},
                "timings": {"prompt_per_second": 6.2, "predicted_per_second": 4.3,
                            "prompt": "private", "predicted_ms": float("nan")}}
        self.assertEqual(local.performance_metrics(data), {
            "prompt_tokens": 16, "completion_tokens": 3, "cached_tokens": 15,
            "prompt_per_second": 6.2, "predicted_per_second": 4.3})


class CompactPublicProjectionTests(unittest.TestCase):
    def _messages(self, query):
        import moral_core
        from memory.memory_core import LOCAL_PROFILE_PREFIX
        return [
            {"role": "system", "content": moral_core.BASE_SYSTEM_INSTRUCTION
             + "\n\n" + moral_core.LOCAL_MORAL_INSTRUCTIONS},
            {"role": "system", "name": "memory", "content": LOCAL_PROFILE_PREFIX
             + "\nДополнительные релевантные факты:\n- [arch_rules] FULL ARCHITECTURE"},
            {"role": "system", "name": "owner_moral_memory",
             "content": moral_core.OWNER_MORAL_HEADER + "- FULL OWNER RULE"},
            {"role": "system", "name": "chat_recall", "content": "OLD RECALL"},
            {"role": "system", "name": "skill_guidance", "content": "KEEP SKILL"},
            {"role": "user", "content": "Previous question"},
            {"role": "assistant", "content": "Previous answer"},
            {"role": "user", "content": query},
        ], LOCAL_PROFILE_PREFIX

    def test_exact_public_prefix_and_private_suffix_preserved(self):
        import moral_core
        original, profile = self._messages("Разработай архитектуру модуля")
        projected, diag = local.compact_public_context(original, profile)
        self.assertTrue(diag["applied"])
        self.assertEqual(diag["history_omitted"], 0)
        self.assertEqual(projected[0]["content"], moral_core.local_public_prefix())
        self.assertIn("POCO F6", projected[1]["content"])
        self.assertIn("FULL ARCHITECTURE", projected[1]["content"])
        self.assertTrue(projected[2]["content"].endswith("- FULL OWNER RULE"))
        self.assertEqual(projected[3:], original[3:])
        self.assertTrue(original[1]["content"].startswith(profile))

    def test_standalone_requests_drop_only_optional_history(self):
        for query in ("Привет.", "Ответь одним словом: готов"):
            with self.subTest(query=query):
                original, profile = self._messages(query)
                projected, diag = local.compact_public_context(original, profile)
                self.assertEqual(diag["history_omitted"], 3)
                self.assertEqual(projected[-1], original[-1])
                self.assertIn("FULL ARCHITECTURE", projected[1]["content"])
                self.assertIn("FULL OWNER RULE", projected[2]["content"])
                self.assertEqual(projected[3], original[4])
                self.assertEqual(len(original), 8)

    def test_trailing_owner_system_does_not_hide_current_request(self):
        original, profile = self._messages("Привет")
        # Match final dispatch, where owner rules are attached after the user.
        owner = original.pop(2)
        original.append(owner)
        # Simulate unanswered requests left by older failures.
        original.insert(-2, {"role": "user", "content": "7*8"})
        original.insert(-2, {"role": "user", "content": "25*4"})
        before = [dict(m) for m in original]
        projected, diag = local.compact_public_context(original, profile)
        self.assertTrue(diag["applied"])
        self.assertEqual(diag["history_omitted"], 5)
        self.assertEqual([m for m in projected if m["role"] != "system"],
                         [{"role": "user", "content": "Привет"}])
        self.assertTrue(any("FULL OWNER RULE" in m["content"] for m in projected))
        self.assertTrue(any("FULL ARCHITECTURE" in m["content"] for m in projected))
        self.assertEqual(original, before)

    def test_trailing_system_preserves_dependent_dialogue(self):
        original, profile = self._messages("Продолжай")
        original.append({"role": "system", "name": "extra", "content": "Keep"})
        projected, diag = local.compact_public_context(original, profile)
        self.assertEqual(diag["history_omitted"], 0)
        self.assertEqual([m for m in projected if m["role"] != "system"],
                         [m for m in original if m["role"] != "system"])
        self.assertEqual(projected[-1], original[-1])

    def test_failed_turn_is_removed_by_identity_only(self):
        previous = {"role": "user", "content": "Привет"}
        answer = {"role": "assistant", "content": "Здравствуйте"}
        failed = dict(previous)
        system = {"role": "system", "name": "memory", "content": "Keep"}
        messages = [system, previous, answer, failed]
        local.discard_failed_user_turn(messages, failed)
        self.assertEqual(messages, [system, previous, answer])
        self.assertIs(messages[1], previous)
        local.discard_failed_user_turn(messages, failed)
        self.assertEqual(messages, [system, previous, answer])

    def test_tool_or_custom_prompt_is_unchanged(self):
        for kind in ("tool", "custom", "non_text"):
            original, profile = self._messages("Привет")
            if kind == "tool":
                original[6] = {"role": "assistant", "content": "", "tool_calls": [{"id": "t"}]}
            elif kind == "custom":
                original[0]["content"] = "Custom instruction"
            else:
                original[6]["content"] = None
            projected, diag = local.compact_public_context(original, profile)
            self.assertEqual(projected, original)
            self.assertFalse(diag["applied"])

    def test_context_dependent_question_retains_history(self):
        for query in ("Продолжай", "Привет, продолжи задачу", "Ответь одним словом: это правильно?",
                      "Можно ли утверждать, что задача выполнена, если результат не проверен?"):
            original, profile = self._messages(query)
            projected, diag = local.compact_public_context(original, profile)
            self.assertEqual(diag["history_omitted"], 0)
            self.assertEqual(projected[-4:], original[-4:])
