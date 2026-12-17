import unittest

from dashboard import build_dashboard_snapshot, render_dashboard


class DashboardTests(unittest.TestCase):
    def test_manual_selection_is_distinct_from_last_request(self):
        snapshot = build_dashboard_snapshot(
            router_state={"controller_mode": "MANUAL", "model_lock": "gemini-3.6-flash",
                          "model_lock_layer": "GEMINI", "active_model": "provider/old-model",
                          "active_provider": "API"},
            memory_status={}, tasks=[], tools=[], enabled_tool_names=set(),
            local_processes=[], mcp_alive=False,
        )
        self.assertEqual(snapshot["selected_model"], "gemini-3.6-flash")
        self.assertEqual(snapshot["selection_mode"], "MANUAL")
        self.assertEqual(snapshot["selected_layer"], "GEMINI")
        self.assertEqual(snapshot["model"], "old-model")
        self.assertIn("Выбранная модель: gemini-3.6-flash", render_dashboard(snapshot))
        snapshot["selected_model"] = "sk-or-v1-123456789012345678901234"
        self.assertNotIn("sk-or-v1-", render_dashboard(snapshot))

    def test_snapshot_counts_tasks_tools_memory_and_processes(self):
        snapshot = build_dashboard_snapshot(
            router_state={
                "active_model": "provider/model-x:free",
                "active_provider": "API",
                "total_requests": 12,
                "successful_requests": 10,
                "failed_requests": 2,
                "models": ["a", "b"],
            },
            memory_status={"total": 7, "categories": {"facts": 5, "preferences": 2}},
            tasks=[
                {"status": "active", "priority": "critical"},
                {"status": "pending", "priority": "high"},
                {"status": "completed"},
            ],
            tools=["read_file", "write_file", "directory_list"],
            enabled_tool_names={"read_file", "directory_list"},
            local_processes=["llama-8085"],
            mcp_alive=True,
            candidate_count=2,
        )
        self.assertEqual(snapshot["model"], "model-x:free")
        self.assertEqual(snapshot["memory_total"], 7)
        self.assertEqual(snapshot["task_statuses"]["active"], 1)
        self.assertEqual(snapshot["task_priorities"]["critical"], 1)
        self.assertEqual(snapshot["tools_enabled"], 2)
        self.assertEqual(snapshot["local_processes"], ["llama-8085"])
        self.assertEqual(snapshot["candidate_count"], 2)

    def test_render_is_compact_and_contains_required_panels(self):
        snapshot = build_dashboard_snapshot(
            router_state={}, memory_status={"total": 0, "categories": {}},
            tasks=[], tools=[], enabled_tool_names=set(),
            local_processes=[], mcp_alive=False, candidate_count=0,
        )
        rendered = render_dashboard(snapshot)
        for label in ("Система:", "Выбранная модель:", "Последняя модель:", "Память:", "Задачи:", "Инструменты:", "MCP filesystem:"):
            self.assertIn(label, rendered)
        self.assertNotIn("None", rendered)

    def test_unavailable_memory_stats_are_not_reported_as_zero(self):
        snapshot = build_dashboard_snapshot(
            router_state={}, memory_status={"total": None, "categories": None},
            tasks=[], tools=[], enabled_tool_names=set(),
            local_processes=[], mcp_alive=False,
        )
        self.assertIsNone(snapshot["memory_total"])
        self.assertIn("Память: н/д", render_dashboard(snapshot))

    def test_dashboard_does_not_render_task_or_memory_content(self):
        snapshot = build_dashboard_snapshot(
            router_state={}, memory_status={"total": 1, "categories": {"facts": 1}},
            tasks=[{"status": "pending", "priority": "normal", "title": "PRIVATE_TASK_TITLE"}],
            tools=["read_file"], enabled_tool_names={"read_file"},
            local_processes=[], mcp_alive=False,
        )
        rendered = render_dashboard(snapshot)
        self.assertNotIn("PRIVATE_TASK_TITLE", rendered)

    def test_untrusted_fields_are_sanitized_before_rendering(self):
        snapshot = build_dashboard_snapshot(
            router_state={
                "active_model": "https://provider/model?api_key=sk-or-v1-123456789012345678901234",
                "active_provider": "OpenRouter",
                "models": ["a"],
            },
            memory_status={
                "total": 1,
                "categories": {"facts": 1, "PRIVATE_PERSONAL_CATEGORY": 999},
            },
            tasks=[{"status": [], "priority": {}}],
            tools=["read_file"],
            enabled_tool_names={"read_file"},
            local_processes=["/storage/emulated/0/private/model.gguf", "qwen3"],
            mcp_alive=True,
        )
        rendered = render_dashboard(snapshot)
        self.assertNotIn("sk-or-v1-", rendered)
        self.assertNotIn("PRIVATE_PERSONAL_CATEGORY", rendered)
        self.assertNotIn("/storage/emulated/0", rendered)
        self.assertIn("qwen3", rendered)
        self.assertEqual(snapshot["memory_categories"], {"facts": 1})
        self.assertEqual(snapshot["local_processes"], ["qwen3"])
        self.assertEqual(snapshot["model"], "скрыта")

    def test_renderer_revalidates_caller_supplied_snapshot(self):
        rendered = render_dashboard({
            "brain": "RUNNING",
            "model": "sk-or-v1-123456789012345678901234",
            "provider": "API",
            "requests": 4,
            "successes": 3,
            "failures": 1,
            "memory_categories": {"PRIVATE": 42, "facts": 2},
            "local_processes": ["/private/model.gguf", "qwen25_3b"],
            "task_statuses": {"pending": 2, "active": 0},
            "task_priorities": {"critical": 1},
            "tools_total": 3,
            "tools_enabled": 2,
            "mcp_alive": True,
        })
        self.assertNotIn("sk-or-v1-", rendered)
        self.assertNotIn("PRIVATE", rendered)
        self.assertNotIn("/private/", rendered)
        self.assertIn("qwen25_3b", rendered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
