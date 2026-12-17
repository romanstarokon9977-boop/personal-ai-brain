import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from action_audit import record_tool_event, verify_action_audit


class ActionAuditTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="brain_action_audit_", dir=os.path.expanduser("~"))
        self.path = os.path.join(self.root, "audit", "actions.jsonl")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.root, ignore_errors=True)

    def test_home_paths_use_home_descriptor_without_opening_root(self):
        import action_audit

        real_open = os.open

        def guarded_open(path, *args, **kwargs):
            if path == os.path.sep:
                raise AssertionError("HOME-contained audit paths must not open /")
            return real_open(path, *args, **kwargs)

        supported_dir_fd = os.supports_dir_fd
        with mock.patch("action_audit.os.open", side_effect=guarded_open) as patched_open:
            with mock.patch(
                "action_audit.os.supports_dir_fd",
                supported_dir_fd | {patched_open},
            ):
                descriptor = action_audit._open_private_directory(os.path.join(self.root, "audit"))
                os.close(descriptor)

    def test_cycle_metadata_appends_without_breaking_legacy_chain(self):
        import action_audit
        cycle_id = "0123456789abcdef0123456789abcdef"
        original = record_tool_event(
            "git_inspect", "AUTO", "policy_auto", "POLICY_AUTO",
            "SUCCESS", path=self.path,
        )
        self.assertTrue(original["ok"])
        stage = record_tool_event(
            "git_inspect", "AUTO", "policy_auto", "POLICY_AUTO",
            "SUCCESS", path=self.path, cycle_id=cycle_id, stage="TOOL_EXECUTION",
        )
        self.assertTrue(stage["ok"])
        with open(self.path, encoding="utf-8") as handle:
            first, second = [json.loads(line) for line in handle]
        self.assertNotIn("cycle_id", first)
        self.assertNotIn("stage", first)
        self.assertEqual(second["cycle_id"], cycle_id)
        self.assertEqual(second["stage"], "TOOL_EXECUTION")
        self.assertEqual(second["schema"], 1)
        self.assertEqual(verify_action_audit(path=self.path)["verified"], True)

    def test_interruption_code_is_preserved_in_terminal_audit(self):
        cycle_id = "0123456789abcdef0123456789abcdef"
        for stage, outcome, error in (
            ("START", "SUCCESS", None),
            ("END", "FAILED", "LOCAL_GIT_PLAN_INTERRUPTED"),
        ):
            self.assertTrue(record_tool_event(
                "git_inspect", "NOT_EVALUATED", "not_recorded",
                "NOT_EVALUATED", outcome, error_code=error,
                path=self.path, cycle_id=cycle_id, stage=stage,
            )["ok"])
        with open(self.path, encoding="utf-8") as handle:
            first, terminal = [json.loads(line) for line in handle]
        self.assertEqual(first["stage"], "START")
        self.assertEqual(terminal["stage"], "END")
        self.assertEqual(terminal["outcome"], "FAILED")
        self.assertEqual(terminal["error_code"], "LOCAL_GIT_PLAN_INTERRUPTED")
        self.assertEqual(terminal["cycle_id"], first["cycle_id"])
        self.assertTrue(verify_action_audit(path=self.path)["verified"])

    def test_cycle_metadata_rejects_malformed_identifiers_before_writing(self):
        for cycle_id, stage in (
            ("user prompt secret", "END"),
            ("0" * 31, "START"),
            (None, "END"),
            ("0" * 32, "EXFILTRATE"),
        ):
            with self.subTest(cycle_id=cycle_id, stage=stage):
                rejected = record_tool_event(
                    "git_inspect", "BLOCK", "policy_block", "POLICY_BLOCK",
                    "FAILED", path=self.path, cycle_id=cycle_id, stage=stage,
                )
                self.assertFalse(rejected["ok"])
                self.assertFalse(os.path.exists(self.path))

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

    def test_hash_chain_detects_modified_event(self):
        record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        record_tool_event(
            "write_file", "CONFIRM", "user_confirmed", "USER_APPROVED", "SUCCESS",
            path=self.path,
        )
        result = verify_action_audit(self.path)
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        with open(self.path, encoding="utf-8") as handle:
            lines = handle.readlines()
        event = json.loads(lines[0])
        event["outcome"] = "FAILED"
        lines[0] = json.dumps(event, separators=(",", ":"), sort_keys=True) + "\n"
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.writelines(lines)
        result = verify_action_audit(self.path)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "AUDIT_CHAIN_BROKEN")

    def test_rotation_is_bounded_and_chain_remains_verifiable(self):
        import action_audit
        with mock.patch.object(action_audit, "MAX_JOURNAL_BYTES", 500), \
             mock.patch.object(action_audit, "MAX_ARCHIVES", 2):
            for index in range(12):
                result = record_tool_event(
                    "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
                    elapsed_ms=index, path=self.path,
                )
                self.assertTrue(result["ok"])
            verified = verify_action_audit(self.path)
        self.assertTrue(verified["ok"])
        self.assertTrue(verified["verified"])
        self.assertLessEqual(verified["archives"], 3)
        self.assertTrue(verified["history_truncated"])
        self.assertLessEqual(verified["events"], 4)

    def test_legacy_journal_is_migrated_before_next_append(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        legacy = {
            "schema": 1, "event_id": "legacy-event", "timestamp": "2026-11-01T00:00:00+00:00",
            "kind": "TOOL_EXECUTION", "tool": "READ_FILE", "decision": "AUTO",
            "permission_source": "POLICY_AUTO", "authorization_reason": "READ_ONLY_ALLOWLIST",
            "outcome": "SUCCESS", "error_code": None, "elapsed_ms": 1,
        }
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(legacy) + "\n")
        before = verify_action_audit(self.path)
        self.assertTrue(before["ok"])
        self.assertTrue(before["legacy_unverified"])
        record_tool_event(
            "read_file", "AUTO", "policy_auto", "READ_ONLY_ALLOWLIST", "SUCCESS",
            path=self.path,
        )
        after = verify_action_audit(self.path)
        self.assertTrue(after["ok"])
        self.assertTrue(after["verified"])
        self.assertEqual(after["events"], 2)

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
