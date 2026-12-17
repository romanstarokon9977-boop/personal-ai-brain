import os
import tempfile
import unittest

import goal_verifier


class GoalVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="goal_verifier_")
        self.addCleanup(self.temp_dir.cleanup)
        self.path = os.path.join(self.temp_dir.name, "result.txt")

    def test_self_improvement_report_read_only_schema_passes(self):
        report = {
            "schema_version": 1,
            "status": "WARNING",
            "checks": {"git": "OK", "module_manager_state": "UNKNOWN"},
            "findings": [],
            "mutations_performed": False,
        }
        result = goal_verifier.verify_goal_result(
            "Inspect Brain self-improvement capabilities",
            "self_improvement_report", {},
            {"ok": True, "result": report},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["verified"])
        self.assertIn("READ_ONLY_FLAG_CONFIRMED", result["reasons"])

    def test_self_improvement_report_rejects_unhashable_schema_values(self):
        malformed_reports = [
            {
                "schema_version": 1, "status": [], "checks": {},
                "findings": [], "mutations_performed": False,
            },
            {
                "schema_version": 1, "status": "HEALTHY", "checks": {"git": []},
                "findings": [], "mutations_performed": False,
            },
            {
                "schema_version": 1, "status": "HEALTHY", "checks": {},
                "findings": [{"code": "BAD", "severity": [], "evidence": "test"}],
                "mutations_performed": False,
            },
        ]
        for report in malformed_reports:
            with self.subTest(report=report):
                result = goal_verifier.verify_goal_result(
                    "Inspect Brain", "self_improvement_report", {},
                    {"ok": True, "result": report},
                )
                self.assertEqual(result["status"], "FAIL")

    def test_self_improvement_report_rejects_mutation_claim(self):
        report = {
            "schema_version": 1, "status": "HEALTHY", "checks": {},
            "findings": [], "mutations_performed": True,
        }
        result = goal_verifier.verify_goal_result(
            "Inspect Brain", "self_improvement_report", {},
            {"ok": True, "result": report},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("SELF_IMPROVEMENT_REPORT_NOT_READ_ONLY", result["reasons"])

    def test_self_improvement_report_rejects_invalid_check_state(self):
        report = {
            "schema_version": 1, "status": "WARNING",
            "checks": {"git": "PASSED"}, "findings": [],
            "mutations_performed": False,
        }
        result = goal_verifier.verify_goal_result(
            "Inspect Brain", "self_improvement_report", {},
            {"ok": True, "result": report},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("SELF_IMPROVEMENT_REPORT_CHECK_STATE_INVALID", result["reasons"])

    def test_self_improvement_report_validates_quality_storage_metadata(self):
        report = {
            "schema_version": 1, "status": "HEALTHY", "checks": {},
            "findings": [], "mutations_performed": False,
            "quality": {"storage": {"status": "READ_OK", "event_count": 2}},
        }
        result = goal_verifier.verify_goal_result(
            "Inspect Brain", "self_improvement_report", {},
            {"ok": True, "result": report},
        )
        self.assertEqual(result["status"], "PASS")

    def test_write_file_exact_persisted_content_passes(self):
        expected = "requested content\n"
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write(expected)
        result = goal_verifier.verify_goal_result(
            "Create the requested file", "write_file",
            {"path": self.path, "content": expected},
            {"ok": True, "result": "created"},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["verified"])

    def test_write_file_content_mismatch_fails(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("different")
        result = goal_verifier.verify_goal_result(
            "Create the requested file", "write_file",
            {"path": self.path, "content": "expected"},
            {"ok": True, "result": "created"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("WRITE_CONTENT_MISMATCH", result["reasons"])

    def test_write_file_missing_file_fails(self):
        result = goal_verifier.verify_goal_result(
            "Create the requested file", "write_file",
            {"path": self.path, "content": "expected"},
            {"ok": True, "result": "created"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(result["reasons"][0].startswith("WRITE_READBACK_FAILED:"))

    def test_file_edit_requires_existing_postcondition_and_replacement(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("before after")
        result = goal_verifier.verify_goal_result(
            "Replace before with after", "file_edit",
            {"path": self.path, "old_text": "before", "new_text": "after"},
            {"ok": True, "verifier": {"postcondition": "PASS"}},
        )
        self.assertEqual(result["status"], "PASS")

    def test_file_edit_missing_readback_fails(self):
        result = goal_verifier.verify_goal_result(
            "Edit file", "file_edit",
            {"path": self.path, "new_text": "expected"},
            {"ok": True, "verifier": {"postcondition": "PASS"}},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(result["reasons"][0].startswith("EDIT_READBACK_FAILED:"))

    def test_file_edit_missing_postcondition_fails(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("after")
        result = goal_verifier.verify_goal_result(
            "Edit file", "file_edit",
            {"path": self.path, "new_text": "after"},
            {"ok": True, "verifier": {"postcondition": "SKIP"}},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("FILE_EDIT_POSTCONDITION_NOT_CONFIRMED", result["reasons"])

    def test_git_status_with_matching_operation_and_branch_header_passes(self):
        result = goal_verifier.verify_goal_result(
            "Check repository status", "git_inspect", {"operation": "status"},
            {"ok": True, "result": "## main...origin/main", "error": None, "operation": "status"},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["verified"])
        self.assertIn("GIT_STATUS_OPERATION_AND_OUTPUT_CONFIRMED", result["reasons"])

    def test_git_status_without_branch_header_fails_closed(self):
        result = goal_verifier.verify_goal_result(
            "Check repository status", "git_inspect", {"operation": "status"},
            {"ok": True, "result": "safe output", "error": None, "operation": "status"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("GIT_STATUS_OUTPUT_NOT_CONFIRMED", result["reasons"])

    def test_git_status_operation_mismatch_fails(self):
        result = goal_verifier.verify_goal_result(
            "Check repository status", "git_inspect", {"operation": "status"},
            {"ok": True, "result": "## main", "error": None, "operation": "diff"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("GIT_OPERATION_MISMATCH", result["reasons"])

    def test_git_status_missing_operation_metadata_is_uncertain(self):
        result = goal_verifier.verify_goal_result(
            "Check repository status", "git_inspect", {"operation": "status"},
            {"ok": True, "result": "## main", "error": None},
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertIn("GIT_STATUS_OPERATION_UNCONFIRMED", result["reasons"])

    def test_git_status_truncated_output_fails_closed(self):
        result = goal_verifier.verify_goal_result(
            "Check repository status", "git_inspect", {"operation": "status"},
            {"ok": True, "result": "## main\\n... [OUTPUT_TRUNCATED]", "error": None, "operation": "status"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("GIT_STATUS_OUTPUT_TRUNCATED", result["reasons"])

    def test_unknown_git_inspection_operation_remains_uncertain(self):
        result = goal_verifier.verify_goal_result(
            "Inspect unknown", "git_inspect", {"operation": "unknown"},
            {"ok": True, "result": "diff --stat", "error": None, "operation": "unknown"},
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertIn("GIT_OPERATION_POSTCONDITION_UNSUPPORTED", result["reasons"])

    def test_git_show_verification(self):
        for operation, output, expected in (
            ("show", "7c1e4a3 Latest commit\n brain.py | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)", "PASS"),
            ("show", "7c1e4a3 Empty commit", "PASS"),
            ("log", "7c1e4a3 Latest commit", "FAIL"),
            ("show", "(no output)", "FAIL"),
            ("show", "not-a-hash commit", "FAIL"),
            ("show", "7c1e4a3 Latest commit\n arbitrary text", "FAIL"),
            ("show", "7c1e4a3 Latest commit\n[OUTPUT_TRUNCATED]", "FAIL"),
        ):
            result = goal_verifier.verify_goal_result("Inspect HEAD", "git_inspect", {"operation": "show"},
                {"ok": True, "operation": operation, "result": output})
            self.assertEqual(result["status"], expected)

    def test_git_diff_verification(self):
        for operation, output, expected in (
            ("diff", "(no output)", "PASS"),
            ("diff", "brain.py | 2 +-\n 1 file changed, 1 insertion(+), 1 deletion(-)", "PASS"),
            ("diff", "image.png | Bin 12 -> 14 bytes\n 1 file changed, 0 insertions(+), 0 deletions(-)", "PASS"),
            ("status", "(no output)", "FAIL"),
            ("diff", "", "FAIL"),
            ("diff", "arbitrary text", "FAIL"),
            ("diff", "[OUTPUT_TRUNCATED]", "FAIL"),
        ):
            result = goal_verifier.verify_goal_result("Inspect diff", "git_inspect", {"operation": "diff"},
                {"ok": True, "operation": operation, "result": output})
            self.assertEqual(result["status"], expected)


    def test_unsupported_tool_is_uncertain_not_false_pass(self):
        result = goal_verifier.verify_goal_result(
            "Search for a value", "file_search", {"query": "value"},
            {"ok": True, "result": "found"},
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertFalse(result["verified"])

    def test_missing_goal_is_uncertain(self):
        result = goal_verifier.verify_goal_result(
            "", "write_file", {"path": self.path, "content": ""},
            {"ok": True, "result": "created"},
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertIn("USER_GOAL_UNAVAILABLE", result["reasons"])

    def test_failed_tool_is_fail(self):
        result = goal_verifier.verify_goal_result(
            "Create file", "write_file", {},
            {"ok": False, "error": "WRITE_ERROR"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_EXECUTION_NOT_SUCCESSFUL", result["reasons"])

    def test_extract_error_code_from_wrapped_tool_error(self):
        self.assertEqual(
            goal_verifier.extract_error_code(
                "SOLUTION_LIBRARY_OPERATION_FAILED: VERIFICATION_REFERENCE_NOT_DECLARED"
            ),
            "VERIFICATION_REFERENCE_NOT_DECLARED",
        )
        self.assertEqual(goal_verifier.extract_error_code("TIMEOUT"), "TIMEOUT")
        self.assertIsNone(goal_verifier.extract_error_code("operation failed"))
        self.assertIsNone(goal_verifier.extract_error_code(None))

    def test_failed_tool_extracts_root_code_when_metadata_field_is_missing(self):
        result = goal_verifier.verify_goal_result(
            "Verify solution candidate", "solution_library", {},
            {
                "ok": False,
                "error": "SOLUTION_LIBRARY_OPERATION_FAILED: VERIFICATION_REFERENCE_NOT_DECLARED",
            },
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_EXECUTION_NOT_SUCCESSFUL", result["reasons"])
        self.assertIn(
            "TOOL_ERROR_CODE:VERIFICATION_REFERENCE_NOT_DECLARED",
            result["reasons"],
        )

    def test_failed_tool_preserves_machine_readable_root_error_code(self):
        result = goal_verifier.verify_goal_result(
            "Verify solution candidate", "solution_library", {},
            {
                "ok": False,
                "error": "SOLUTION_LIBRARY_OPERATION_FAILED: VERIFICATION_REFERENCE_NOT_DECLARED",
                "error_code": "VERIFICATION_REFERENCE_NOT_DECLARED",
            },
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_EXECUTION_NOT_SUCCESSFUL", result["reasons"])
        self.assertIn(
            "TOOL_ERROR_CODE:VERIFICATION_REFERENCE_NOT_DECLARED",
            result["reasons"],
        )


    def test_solution_library_add_candidate_confirms_persisted_record(self):
        params = {
            "operation": "add_candidate", "name": "candidate", "problem": "problem",
            "algorithm": "algorithm", "conditions": ["Android"], "limitations": ["No execution"],
            "compatibility": ["POCO F6"], "test_references": ["test_self_improvement.py"],
        }
        record = {
            "id": 1, "name": "candidate", "problem": "problem", "algorithm": "algorithm",
            "conditions": ["Android"], "limitations": ["No execution"],
            "compatibility": ["POCO F6"], "test_references": ["test_self_improvement.py"],
            "source_sha": None, "status": "CANDIDATE", "verification": None,
            "created_at": "2026-11-20T12:00:00+00:00",
        }
        result = goal_verifier.verify_goal_result(
            "Create a solution candidate", "solution_library", params, {"ok": True, "result": record},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertIn("SOLUTION_CANDIDATE_PERSISTED_READBACK_CONFIRMED", result["reasons"])

    def test_solution_library_add_candidate_normalizes_uppercase_source_sha(self):
        source_sha = "A" * 40
        params = {
            "operation": "add_candidate", "name": "candidate", "problem": "problem",
            "algorithm": "algorithm", "conditions": [], "limitations": [],
            "source_sha": source_sha,
        }
        record = {
            "id": 1, "name": "candidate", "problem": "problem", "algorithm": "algorithm",
            "conditions": [], "limitations": [], "compatibility": [], "test_references": [],
            "source_sha": source_sha.lower(), "status": "CANDIDATE", "verification": None,
            "created_at": "2026-11-20T12:00:00+00:00",
        }
        result = goal_verifier.verify_goal_result(
            "Create a solution candidate", "solution_library", params,
            {"ok": True, "result": record},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertIn("SOLUTION_CANDIDATE_PERSISTED_READBACK_CONFIRMED", result["reasons"])

    def test_solution_library_add_candidate_field_mismatch_fails(self):
        params = {"operation": "add_candidate", "name": "candidate", "problem": "problem",
                  "algorithm": "algorithm", "conditions": [], "limitations": []}
        record = {"id": 1, "name": "different", "problem": "problem", "algorithm": "algorithm",
                  "conditions": [], "limitations": [], "compatibility": [], "test_references": [],
                  "source_sha": None, "status": "CANDIDATE", "verification": None,
                  "created_at": "2026-11-20T12:00:00+00:00"}
        result = goal_verifier.verify_goal_result(
            "Create a solution candidate", "solution_library", params, {"ok": True, "result": record},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("SOLUTION_CANDIDATE_FIELD_MISMATCH:name", result["reasons"])

    def test_solution_library_list_confirms_read_result_and_status_filter(self):
        result = goal_verifier.verify_goal_result(
            "List candidate solutions", "solution_library", {"operation": "list", "status": "CANDIDATE"},
            {"ok": True, "result": {"solutions": [{"id": 1, "status": "CANDIDATE"}]}},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertIn("SOLUTION_LIST_READ_CONFIRMED", result["reasons"])

    def test_solution_library_list_rejects_status_filter_mismatch(self):
        result = goal_verifier.verify_goal_result(
            "List candidate solutions", "solution_library", {"operation": "list", "status": "CANDIDATE"},
            {"ok": True, "result": {"solutions": [{"id": 1, "status": "VERIFIED"}]}},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("SOLUTION_LIST_STATUS_FILTER_MISMATCH", result["reasons"])


    @staticmethod
    def _catalog_entry(name, authorization="AUTO"):
        return {
            "name": name,
            "description": "Read-only tool description",
            "capability": "tools.catalog.read",
            "source": "NATIVE",
            "risk": "LOW",
            "parameters": {"type": "object"},
            "authorization": authorization,
            "authorization_reason": "Policy decision",
            "requires_user_confirmation": authorization == "CONFIRM",
            "limitations": ["Metadata only", "Execution controls remain separate"],
        }

    def test_tool_catalog_validates_sorted_complete_policy_inventory(self):
        output = [
            self._catalog_entry("read_file"),
            self._catalog_entry("tool_catalog"),
        ]
        result = goal_verifier.verify_goal_result(
            "Show registered tools and authorization decisions",
            "tool_catalog", {},
            {"ok": True, "result": output},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["verified"])
        self.assertIn("TOOL_CATALOG_SCHEMA_AND_POLICY_METADATA_CONFIRMED", result["reasons"])

    def test_tool_catalog_rejects_invalid_authorization(self):
        entry = self._catalog_entry("tool_catalog")
        entry["authorization"] = "ALLOW"
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": [entry]},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_AUTHORIZATION_INVALID", result["reasons"])

    def test_tool_catalog_rejects_non_string_policy_values_without_raising(self):
        entry = self._catalog_entry("tool_catalog")
        entry["risk"] = []
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": [entry]},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_RISK_INVALID", result["reasons"])

        entry = self._catalog_entry("tool_catalog")
        entry["authorization"] = []
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": [entry]},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_AUTHORIZATION_INVALID", result["reasons"])

    def test_tool_catalog_rejects_confirmation_flag_mismatch(self):
        entry = self._catalog_entry("tool_catalog", "CONFIRM")
        entry["requires_user_confirmation"] = False
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": [entry]},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_CONFIRMATION_FLAG_MISMATCH", result["reasons"])

    def test_tool_catalog_rejects_duplicate_names(self):
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": [
                self._catalog_entry("tool_catalog"),
                self._catalog_entry("tool_catalog"),
            ]},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_DUPLICATE_TOOL_NAME", result["reasons"])

    def test_tool_catalog_rejects_unsorted_or_missing_self_entry(self):
        unsorted = [
            self._catalog_entry("tool_catalog"),
            self._catalog_entry("read_file"),
        ]
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": unsorted},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_ORDER_INVALID", result["reasons"])

        missing_self = [self._catalog_entry("read_file")]
        result = goal_verifier.verify_goal_result(
            "Show registered tools", "tool_catalog", {},
            {"ok": True, "result": missing_self},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("TOOL_CATALOG_SELF_ENTRY_MISSING", result["reasons"])

if __name__ == "__main__":
    unittest.main(verbosity=2)
