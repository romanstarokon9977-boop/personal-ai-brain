"""End-to-end orchestration tests for persisted multi-step Brain tasks.

Provider/model and Tool Bridge calls are mocked. The real planner transition
engine, task-runner orchestration and verifier integration remain under test.
"""

import os
os.environ.setdefault("OPENROUTER_API_KEY", "ci-dummy-key-not-a-secret")

import unittest
from unittest.mock import patch

import brain
import planner


def make_plan():
    return planner.validate_plan("Build a synthetic report", [
        {
            "id": "step_read",
            "title": "Read synthetic source",
            "description": "Read the prepared synthetic source file",
            "depends_on": [],
            "acceptance_criteria": ["Source content was read"],
        },
        {
            "id": "step_report",
            "title": "Prepare synthetic report",
            "description": "Prepare the report from the synthetic source",
            "depends_on": ["step_read"],
            "acceptance_criteria": ["Report was prepared"],
        },
    ])


class MultiStepRuntimeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.old_lock = {
            key: brain.state.get(key)
            for key in ("model_lock", "model_lock_type", "model_lock_layer")
        }
        brain.state["model_lock"] = "test/api-model"
        brain.state["model_lock_type"] = "MANUAL"
        brain.state["model_lock_layer"] = "API"

    def tearDown(self):
        for key, value in self.old_lock.items():
            brain.state[key] = value

    def test_persisted_task_runs_through_execute_verify_checkpoint_and_completion(self):
        task_id = "synthetic-task-001"
        task_record = {
            "id": task_id,
            "title": "Build a synthetic report",
            "status": "active",
            "plan": make_plan(),
        }
        execution_calls = []
        checkpoints = []

        def fake_run_with_tools(route, messages, **kwargs):
            self.assertEqual(route["layer"], "API")
            self.assertEqual(route["model"], "test/api-model")
            step_messages = str(messages)
            step_name = "step_report" if "step_report" in step_messages else "step_read"
            execution_calls.append(step_name)

            tool_results = kwargs["_tool_results"]
            tool_results[("read_file", '{"path":"~/personal_ai_brain/synthetic.txt"}')] = {
                "ok": True,
                "tool": "read_file",
                "result": "SYNTHETIC_SOURCE_CONTENT",
                "goal_verification": {
                    "status": "PASS",
                    "reasons": ["SYNTHETIC_READBACK_CONFIRMED"],
                },
            }
            return True, {"answer": "Synthetic step response", "model": "test/api-model"}

        with (
            patch.object(brain.task_manager, "get_task", return_value=task_record),
            patch.object(brain.task_manager, "update_progress", side_effect=lambda *a, **k: checkpoints.append(k)),
            patch.object(brain.task_manager, "complete_task", return_value={"id": task_id, "status": "completed"}) as complete,
            patch.object(brain, "get_tool_definitions", return_value=[{
                "type": "function",
                "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}},
            }]),
            patch.object(brain, "run_with_tools", side_effect=fake_run_with_tools) as run_tools,
        ):
            report = brain.run_brain_multistep_execution(task_id=task_id)

        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["completed_steps"], ["step_read", "step_report"])
        self.assertEqual(execution_calls, ["step_read", "step_report"])
        self.assertEqual(run_tools.call_count, 2)
        self.assertGreaterEqual(len(checkpoints), 4)
        complete.assert_called_once_with(task_id)

    def test_local_manual_route_is_rejected_before_task_or_tool_execution(self):
        brain.state["model_lock"] = "qwen3"
        brain.state["model_lock_layer"] = "LOCAL"

        with (
            patch.object(brain.task_manager, "get_task") as get_task,
            patch.object(brain, "run_with_tools") as run_tools,
        ):
            report = brain.run_brain_multistep_execution(task_id="synthetic-task-local")

        self.assertIsNone(report)
        get_task.assert_not_called()
        run_tools.assert_not_called()

    def test_uncertain_step_verification_pauses_and_interrupts_task(self):
        task_id = "synthetic-task-uncertain"
        task_record = {
            "id": task_id,
            "title": "Build a synthetic report",
            "status": "active",
            "plan": planner.validate_plan("Build a synthetic report", [{
                "id": "step_read",
                "title": "Read synthetic source",
                "description": "Read the prepared synthetic source file",
                "depends_on": [],
                "acceptance_criteria": ["Source content was read"],
            }]),
        }

        def fake_run_with_tools(route, messages, **kwargs):
            kwargs["_tool_results"][("read_file", '{"path":"~/personal_ai_brain/synthetic.txt"}')] = {
                "ok": True,
                "tool": "read_file",
                "result": "synthetic",
                "goal_verification": {
                    "status": "UNCERTAIN",
                    "reasons": ["INSUFFICIENT_EVIDENCE"],
                },
            }
            return True, {"answer": "Uncertain synthetic response"}

        with (
            patch.object(brain.task_manager, "get_task", return_value=task_record),
            patch.object(brain.task_manager, "update_progress"),
            patch.object(brain.task_manager, "interrupt_task") as interrupt,
            patch.object(brain, "get_tool_definitions", return_value=[{
                "type": "function",
                "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}},
            }]),
            patch.object(brain, "run_with_tools", side_effect=fake_run_with_tools),
            patch("builtins.input", return_value=""),
        ):
            report = brain.run_brain_multistep_execution(task_id=task_id)

        self.assertEqual(report["status"], "paused")
        self.assertEqual(report["reason"], "HUMAN_VERIFICATION_REQUIRED")
        interrupt.assert_called_once_with(task_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
