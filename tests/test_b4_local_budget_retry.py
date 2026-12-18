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
