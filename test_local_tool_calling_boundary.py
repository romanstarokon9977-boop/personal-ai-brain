"""Stage A regression tests for the LOCAL Tool Calling execution boundary.

All tests are isolated: no model, MCP server, real tool, or file mutation.
"""
import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import patch

import brain


class LocalToolCallingBoundaryTests(unittest.TestCase):
    def test_local_route_never_receives_tools_or_enters_tool_bridge(self):
        route = {"model": "qwen3", "layer": "LOCAL"}
        messages = [{"role": "user", "content": "Use the synthetic lookup tool."}]
        response = {
            "answer": "LOCAL direct response",
            "model": "qwen3",
            "provider": "local",
            "time": 0.01,
        }

        with (
            patch.object(brain, "controller_execute", return_value=(True, response)) as execute,
            patch.object(brain, "get_tool_definitions", side_effect=AssertionError("LOCAL must not load tools")) as definitions,
            patch.object(brain, "tool_bridge_execute_call", side_effect=AssertionError("LOCAL must not execute tools")) as tool_execute,
            patch.object(brain, "_moral_core_review_response", return_value=(response, None, None)),
        ):
            ok, result = brain.run_with_tools(route, messages)

        self.assertTrue(ok)
        self.assertEqual(result["answer"], "LOCAL direct response")
        execute.assert_called_once_with(route, messages, tools=None)
        definitions.assert_not_called()
        tool_execute.assert_not_called()

    def test_tool_bridge_rejects_malformed_arguments_before_execution(self):
        call = {
            "id": "synthetic-invalid-json",
            "function": {"name": "synthetic_tool", "arguments": "{not-json"},
        }
        with (
            patch.object(brain.mode_manager, "is_tool_allowed", return_value=True),
            patch.object(brain, "tool_execute") as execute,
        ):
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertIn("INVALID_TOOL_ARGUMENTS", result["error"])
        execute.assert_not_called()

    def test_tool_bridge_rejects_non_object_arguments_before_execution(self):
        call = {
            "id": "synthetic-array-arguments",
            "function": {"name": "synthetic_tool", "arguments": "[]"},
        }
        with (
            patch.object(brain.mode_manager, "is_tool_allowed", return_value=True),
            patch.object(brain, "tool_execute") as execute,
        ):
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertIn("INVALID_TOOL_ARGUMENTS", result["error"])
        execute.assert_not_called()

    def test_tool_bridge_rejects_missing_tool_name(self):
        call = {"id": "synthetic-missing-name", "function": {"arguments": "{}"}}
        with patch.object(brain, "tool_execute") as execute:
            result = brain.tool_bridge_execute_call(call)

        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "TOOL_CALL_MISSING_NAME")
        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
