import unittest
from unittest import mock

import brain_auto_update
import mcp_bridge
import module_manager


class LifecycleAuditTests(unittest.TestCase):
    def test_module_state_lifecycle_uses_fixed_metadata(self):
        with mock.patch("action_audit.record_tool_event") as record:
            module_manager._audit_module_lifecycle("enable", True)
        record.assert_called_once_with(
            "module.enable", "INTERNAL", "MODULE_MANAGER", "MODULE_STATE_CHANGE",
            "SUCCESS", kind="MODULE_LIFECYCLE",
        )

    def test_mcp_lifecycle_does_not_record_server_payload(self):
        with mock.patch("action_audit.record_tool_event") as record:
            mcp_bridge._audit_mcp_lifecycle("start", False)
        record.assert_called_once_with(
            "mcp.start", "INTERNAL", "MCP_BRIDGE", "MCP_LIFECYCLE",
            "FAILED", kind="MCP_LIFECYCLE",
        )

    def test_update_lifecycle_records_only_result_category(self):
        with mock.patch("action_audit.record_tool_event") as record:
            brain_auto_update._audit_update_result({
                "status": "updated",
                "from": "private-commit-id",
                "to": "another-private-commit-id",
                "backup": "/private/path/to/backup.bundle",
            })
        record.assert_called_once_with(
            "update.apply", "INTERNAL", "UPDATE_MANAGER", "UPDATE_APPLIED",
            "SUCCESS", kind="UPDATE_LIFECYCLE",
        )

    def test_skipped_update_does_not_create_lifecycle_event(self):
        with mock.patch("action_audit.record_tool_event") as record:
            brain_auto_update._audit_update_result({"status": "skipped", "reason": "private"})
        record.assert_not_called()


    def test_lifecycle_metadata_is_persisted_with_allowed_codes(self):
        import json
        import tempfile
        from pathlib import Path
        import action_audit

        cases = (
            ("module.enable", "MODULE_MANAGER", "MODULE_STATE_CHANGE", "MODULE_LIFECYCLE"),
            ("mcp.start", "MCP_BRIDGE", "MCP_LIFECYCLE", "MCP_LIFECYCLE"),
            ("update.apply", "UPDATE_MANAGER", "UPDATE_APPLIED", "UPDATE_LIFECYCLE"),
        )
        with tempfile.TemporaryDirectory(
            prefix="brain_lifecycle_audit_", dir=str(Path.home())
        ) as root:
            audit_path = str(Path(root) / "audit" / "actions.jsonl")
            with mock.patch.object(action_audit, "_DEFAULT_PATH", audit_path):
                for tool, source, reason, kind in cases:
                    result = action_audit.record_tool_event(
                        tool, "INTERNAL", source, reason, "SUCCESS", kind=kind
                    )
                    self.assertTrue(result["ok"])
            rows = [
                json.loads(line)
                for line in Path(audit_path).read_text(encoding="utf-8").splitlines()
            ]
        self.assertEqual(len(rows), len(cases))
        for row, (tool, source, reason, kind) in zip(rows, cases):
            with self.subTest(kind=kind):
                self.assertEqual(row["tool"], tool.upper())
                self.assertEqual(row["permission_source"], source)
                self.assertEqual(row["authorization_reason"], reason)
                self.assertEqual(row["kind"], kind)
                self.assertNotIn("UNKNOWN", (row["tool"], row["permission_source"], row["authorization_reason"], row["kind"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)


    def test_module_exception_is_audited_as_failure(self):
        with mock.patch.object(module_manager, "_apply_op", side_effect=OSError("private path")):
            with mock.patch.object(module_manager, "_audit_module_lifecycle") as audit:
                with self.assertRaises(OSError):
                    module_manager.enable("private-module-name")
        audit.assert_called_once_with("enable", False)

    def test_mcp_start_requires_explicit_true_result(self):
        with mock.patch.object(mcp_bridge._bridge, "start", return_value=None):
            with mock.patch.object(mcp_bridge, "_audit_mcp_lifecycle") as audit:
                self.assertIsNone(mcp_bridge.mcp_start())
        audit.assert_called_once_with("start", False)
