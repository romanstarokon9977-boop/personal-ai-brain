"""Regression tests for bounded mobile LOCAL prompt context."""

import unittest

import context_manager


class LocalContextPerformanceTests(unittest.TestCase):
    def test_local_profile_uses_mobile_safe_budget(self):
        profile = context_manager.PROFILES["LOCAL"]
        self.assertEqual(profile.budget_chars, 4000)
        self.assertEqual(profile.reserve_pct, 0.20)
        self.assertEqual(profile.max_history_msgs, 8)

    def test_local_history_is_trimmed_to_safe_budget_and_usage_is_post_trim(self):
        system = {"role": "system", "content": "S" * 400}
        history = []
        for index in range(12):
            role = "user" if index % 2 == 0 else "assistant"
            history.append({"role": role, "content": f"{index}:" + ("x" * 500)})

        prepared, diag = context_manager.prepare_context(
            [system] + history,
            layer="LOCAL",
        )

        self.assertTrue(diag["trimmed"])
        self.assertGreater(diag["input_size"], diag["safe_budget"])
        self.assertLessEqual(diag["output_size"], diag["safe_budget"])
        self.assertEqual(diag["used_pct"], round(
            diag["output_size"] / diag["budget"] * 100, 1
        ))
        self.assertLess(diag["used_pct"], 100)
        self.assertEqual(prepared[0], system)
        self.assertEqual(prepared[-4:], history[-4:])


if __name__ == "__main__":
    unittest.main()
