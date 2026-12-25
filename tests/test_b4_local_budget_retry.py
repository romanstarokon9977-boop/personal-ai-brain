import unittest
from context_manager import fit_local_dispatch_budget
from intent_resolver import moral_principles_read_request

class LocalBudgetTest(unittest.TestCase):
    def test_drop_only_optional_context(self):
        rules = {"role": "system", "name": "owner_moral_memory", "content": "r" * 100}
        user = {"role": "user", "content": "hello"}
        messages = [rules, {"role": "assistant", "content": "x" * 1000}, user]
        fitted, diag = fit_local_dispatch_budget(messages, budget_chars=500)
        self.assertEqual(fitted, [rules, user])
        self.assertTrue(diag["fits"])
        self.assertEqual(len(messages), 3)

    def test_dependent_request_keeps_latest_complete_exchange(self):
        rules = {"role": "system", "name": "owner_moral_memory", "content": "r" * 100}
        recall = {"role": "system", "name": "chat_recall", "content": "old" * 200}
        old_q = {"role": "user", "content": "old question"}
        old_a = {"role": "assistant", "content": "x" * 1000}
        question = {"role": "user", "content": "12*8?"}
        answer = {"role": "assistant", "content": "96"}
        followup = {"role": "user", "content": "Double the previous result"}
        original = [rules, recall, old_q, old_a, question, answer, followup]
        before = [dict(m) for m in original]
        fitted, diag = fit_local_dispatch_budget(original, budget_chars=500)
        self.assertEqual(fitted, [rules, question, answer, followup])
        self.assertTrue(diag["fits"])
        self.assertEqual(original, before)

    def test_recent_exchange_overflow_is_reported_not_silently_dropped(self):
        rules = {"role": "system", "name": "memory", "content": "r" * 250}
        question = {"role": "user", "content": "question"}
        answer = {"role": "assistant", "content": "x" * 300}
        followup = {"role": "user", "content": "Explain the previous answer"}
        messages = [rules, question, answer, followup]
        fitted, diag = fit_local_dispatch_budget(messages, budget_chars=500)
        self.assertEqual(fitted, messages)
        self.assertFalse(diag["fits"])

    def test_protected_overflow_reported(self):
        rules = {"role": "system", "name": "memory", "content": "r" * 1000}
        user = {"role": "user", "content": "hello"}
        fitted, diag = fit_local_dispatch_budget([rules, user], budget_chars=500)
        self.assertFalse(diag["fits"])
        self.assertEqual(fitted, [rules, user])

    def test_no_drop_tool_exchange(self):
        messages = [{"role": "assistant", "tool_calls": [{"id": "a"}]},
                    {"role": "tool", "content": "x" * 1000},
                    {"role": "user", "content": "hello"}]
        fitted, diag = fit_local_dispatch_budget(messages, budget_chars=500)
        self.assertEqual(fitted, messages)
        self.assertFalse(diag["fits"])

    def test_direct_moral_read(self):
        for text in ("Покажи свои моральные принципы.", "Какие моральные принципы владельца ты обязан учитывать при принятии решений?"):
            self.assertTrue(moral_principles_read_request(text))
        self.assertFalse(moral_principles_read_request("Покажи свои моральные принципы и измени их"))


class BuiltinProjectionTest(unittest.TestCase):
    def test_only_builtin_is_compacted(self):
        from moral_core import (MORAL_CORE_INSTRUCTIONS, LOCAL_MORAL_INSTRUCTIONS,
                                compact_builtin_moral_context)
        builtin = {"role": "system", "name": "moral_core", "content": MORAL_CORE_INSTRUCTIONS}
        owner = {"role": "system", "name": "owner_moral_memory", "content": MORAL_CORE_INSTRUCTIONS}
        messages = [builtin, owner, {"role": "user", "content": "test"}]
        result = compact_builtin_moral_context(messages)
        self.assertEqual(result[0]["content"], LOCAL_MORAL_INSTRUCTIONS)
        self.assertLess(len(LOCAL_MORAL_INSTRUCTIONS), len(MORAL_CORE_INSTRUCTIONS))
        self.assertEqual(result[1:], messages[1:])
        self.assertEqual(messages[0], builtin)

    def test_combined_base_preserved(self):
        from moral_core import (build_system_instruction, LOCAL_MORAL_INSTRUCTIONS,
                                compact_builtin_moral_context)
        original = {"role": "system", "content": build_system_instruction("BASE")}
        result = compact_builtin_moral_context([original])
        self.assertEqual(result[0]["content"], "BASE\n\n" + LOCAL_MORAL_INSTRUCTIONS)
        self.assertTrue(fit_local_dispatch_budget(result + [{"role": "user", "content": "hello"}])[1]["fits"])
