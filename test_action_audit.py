import json
import os
import stat
import tempfile
import unittest

from action_audit import record_tool_event


class ActionAuditTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="brain_action_audit_")
        self.path = os.path.join(self.root, "audit", "actions.jsonl")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_records_authorization_and_outcome_without_payloads(self):
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            elapsed_ms=12, path=self.path,
        )
        self.assertTrue(result["ok"])
        with open(self.path, encoding="utf-8") as handle:
            event = json.loads(handle.readline())
        self.assertEqual(event["tool"], "READ_FILE")
        self.assertEqual(event["decision"], "AUTO")
        self.assertEqual(event["permission_source"], "POLICY_AUTO")
        self.assertEqual(event["authorization_reason"], "READ_ONLY_ALLOWLIST")
        self.assertEqual(event["outcome"], "SUCCESS")
        self.assertEqual(event["elapsed_ms"], 12)
        self.assertNotIn("arguments", event)
        self.assertNotIn("result", event)
        self.assertNotIn("prompt", event)

    def test_secret_values_and_tool_payload_are_never_written(self):
        record_tool_event(
            "write_file", "CONFIRM", "user_confirmed", "USER_APPROVED", "FAILED",
            error_code="API_KEY=super-secret-value", path=self.path,
        )
        with open(self.path, encoding="utf-8") as handle:
            raw = handle.read()
        self.assertNotIn("super-secret-value", raw)
        event = json.loads(raw)
        self.assertEqual(event["error_code"], "REDACTED")
        self.assertNotIn("arguments", raw)
        self.assertNotIn("content", raw)

    def test_appends_multiple_events_as_independent_json_lines(self):
        for index in range(3):
            self.assertTrue(record_tool_event(
                "directory_list", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
                elapsed_ms=index, path=self.path,
            )["ok"])
        with open(self.path, encoding="utf-8") as handle:
            rows = [json.loads(line) for line in handle]
        self.assertEqual(len(rows), 3)
        self.assertEqual(len({row["event_id"] for row in rows}), 3)

    def test_invalid_tool_name_fails_without_creating_log(self):
        result = record_tool_event("", "AUTO", "policy_auto", "NONE", "SUCCESS", path=self.path)
        self.assertFalse(result["ok"])
        self.assertFalse(os.path.exists(self.path))

    def test_rejects_symlink_targets(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        target = os.path.join(self.root, "private_target")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("do-not-modify")
        os.symlink(target, self.path)
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        self.assertFalse(result["ok"])
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "do-not-modify")

    @unittest.skipUnless(hasattr(os, "link"), "hard links are not supported by this Python build")
    def test_rejects_hardlink_targets(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        target = os.path.join(self.root, "private_target")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("do-not-modify")
        try:
            os.link(target, self.path)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"hard links are unavailable on this filesystem: {exc}")
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        self.assertFalse(result["ok"])
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "do-not-modify")

    def test_rejects_symlink_audit_directory(self):
        outside = os.path.join(self.root, "outside")
        os.mkdir(outside)
        os.symlink(outside, os.path.dirname(self.path))
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        self.assertFalse(result["ok"])
        self.assertFalse(os.path.exists(os.path.join(outside, "actions.jsonl")))

    def test_rejects_symlink_parent_directory(self):
        outside = os.path.join(self.root, "outside")
        os.mkdir(outside)
        parent = os.path.join(self.root, "private_parent")
        os.symlink(outside, parent)
        path = os.path.join(parent, "audit", "actions.jsonl")
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=path,
        )
        self.assertFalse(result["ok"])
        self.assertFalse(os.path.exists(os.path.join(outside, "audit")))

    def test_restrictive_directory_and_file_permissions(self):
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO is not supported")
    def test_special_file_target_is_rejected_without_blocking(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        os.mkfifo(self.path)
        result = record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
