"""Deterministic goal/postcondition verification for Tool Bridge.

PASS is limited to explicit postconditions: persisted file writes/edits,
read-only repository status, validated tool-catalog output and solution-library
readback. Unsupported operations remain UNCERTAIN; tool-envelope success alone
is never treated as proof.
"""
import os
from typing import Any, Dict


def _result(status: str, tool_name: str, reasons: list[str]) -> Dict[str, Any]:
    return {
        "status": status,
        "verified": status == "PASS",
        "tool": tool_name if isinstance(tool_name, str) else "",
        "reasons": reasons,
    }


def extract_error_code(error: Any) -> Any:
    """Extract a stable uppercase machine code from a wrapped tool error."""
    if not isinstance(error, str):
        return None
    candidate = error.strip().rsplit(": ", 1)[-1].strip()
    if (
        candidate
        and candidate.replace("_", "").isalnum()
        and candidate.upper() == candidate
    ):
        return candidate
    return None


def _read_persisted(path: str) -> str:
    real_path = os.path.realpath(os.path.expanduser(path))
    with open(real_path, "r", encoding="utf-8") as stream:
        return stream.read()


def verify_goal_result(
    goal: str,
    tool_name: str,
    params: Dict[str, Any],
    tool_result: Dict[str, Any],
) -> Dict[str, Any]:
    """Verify whether a successful tool call demonstrably achieved its goal.

    PASS is intentionally limited to deterministic file postconditions:
    write_file must persist the exact requested content; file_edit must have
    passed its own postcondition and the requested replacement must be present.
    Other tools return UNCERTAIN until they expose explicit verifiable
    postconditions. No language-model self-approval is treated as evidence.
    """
    if not isinstance(tool_result, dict) or tool_result.get("ok") is not True:
        reasons = ["TOOL_EXECUTION_NOT_SUCCESSFUL"]
        error_code = tool_result.get("error_code") if isinstance(tool_result, dict) else None
        if not (
            isinstance(error_code, str)
            and error_code
            and error_code.replace("_", "").isalnum()
            and error_code.upper() == error_code
        ):
            # Early Tool Bridge rejections may not pass through tool_execute's
            # metadata enrichment. Recover the machine code from the original
            # error envelope so Goal Verifier does not discard the root cause.
            error_code = extract_error_code(
                tool_result.get("error") if isinstance(tool_result, dict) else None
            )
        if (
            isinstance(error_code, str)
            and error_code
            and error_code.replace("_", "").isalnum()
            and error_code.upper() == error_code
        ):
            reasons.append("TOOL_ERROR_CODE:" + error_code)
        return _result("FAIL", tool_name, reasons)

    if not isinstance(goal, str) or not goal.strip():
        return _result("UNCERTAIN", tool_name, ["USER_GOAL_UNAVAILABLE"])

    if not isinstance(params, dict):
        return _result("UNCERTAIN", tool_name, ["TOOL_PARAMETERS_UNAVAILABLE"])

    if tool_name == "tool_catalog":
        output = tool_result.get("result")
        if not isinstance(output, list) or not output:
            return _result("FAIL", tool_name, ["TOOL_CATALOG_RESULT_INVALID"])

        names = []
        allowed_risks = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
        allowed_sources = {"NATIVE", "MCP"}
        allowed_authorizations = {"AUTO", "CONFIRM", "BLOCK"}
        required_string_fields = (
            "name", "description", "capability", "authorization_reason"
        )

        for item in output:
            if not isinstance(item, dict):
                return _result("FAIL", tool_name, ["TOOL_CATALOG_ENTRY_INVALID"])
            if any(
                not isinstance(item.get(field), str) or not item[field].strip()
                for field in required_string_fields
            ):
                return _result("FAIL", tool_name, ["TOOL_CATALOG_REQUIRED_FIELD_INVALID"])
            names.append(item["name"])

            risk = item.get("risk")
            if not isinstance(risk, str) or risk not in allowed_risks:
                return _result("FAIL", tool_name, ["TOOL_CATALOG_RISK_INVALID"])
            source = item.get("source")
            if not isinstance(source, str) or source not in allowed_sources:
                return _result("FAIL", tool_name, ["TOOL_CATALOG_SOURCE_INVALID"])
            authorization = item.get("authorization")
            if not isinstance(authorization, str) or authorization not in allowed_authorizations:
                return _result("FAIL", tool_name, ["TOOL_CATALOG_AUTHORIZATION_INVALID"])
            if not isinstance(item.get("parameters"), dict):
                return _result("FAIL", tool_name, ["TOOL_CATALOG_PARAMETERS_INVALID"])

            confirmation = item.get("requires_user_confirmation")
            if (
                not isinstance(confirmation, bool)
                or confirmation != (item["authorization"] == "CONFIRM")
            ):
                return _result("FAIL", tool_name, ["TOOL_CATALOG_CONFIRMATION_FLAG_MISMATCH"])

            limitations = item.get("limitations")
            if (
                not isinstance(limitations, list)
                or not limitations
                or any(not isinstance(value, str) or not value.strip() for value in limitations)
            ):
                return _result("FAIL", tool_name, ["TOOL_CATALOG_LIMITATIONS_INVALID"])

        if len(names) != len(set(names)):
            return _result("FAIL", tool_name, ["TOOL_CATALOG_DUPLICATE_TOOL_NAME"])
        if names != sorted(names):
            return _result("FAIL", tool_name, ["TOOL_CATALOG_ORDER_INVALID"])
        if "tool_catalog" not in names:
            return _result("FAIL", tool_name, ["TOOL_CATALOG_SELF_ENTRY_MISSING"])

        return _result("PASS", tool_name, ["TOOL_CATALOG_SCHEMA_AND_POLICY_METADATA_CONFIRMED"])

    if tool_name == "self_improvement_report":
        output = tool_result.get("result")
        if not isinstance(output, dict):
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_RESULT_INVALID"])
        if type(output.get("schema_version")) is not int or output.get("schema_version") != 1:
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_SCHEMA_INVALID"])
        status = output.get("status")
        if not isinstance(status, str) or status not in {
            "HEALTHY", "WARNING", "DEGRADED", "UNKNOWN"
        }:
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_STATUS_INVALID"])
        if output.get("mutations_performed") is not False:
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_NOT_READ_ONLY"])
        checks = output.get("checks")
        if not isinstance(checks, dict):
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_CHECKS_INVALID"])
        allowed_check_states = {"OK", "WARNING", "ERROR", "UNKNOWN"}
        if any(
            not isinstance(key, str) or not key.strip()
            or not isinstance(value, str) or value not in allowed_check_states
            for key, value in checks.items()
        ):
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_CHECK_STATE_INVALID"])
        findings = output.get("findings")
        if not isinstance(findings, list):
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_FINDINGS_INVALID"])
        for finding in findings:
            if not isinstance(finding, dict):
                return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_FINDING_INVALID"])
            if (
                not isinstance(finding.get("code"), str) or not finding["code"].strip()
                or not isinstance(finding.get("severity"), str)
                or finding.get("severity") not in allowed_check_states
                or not isinstance(finding.get("evidence"), str)
            ):
                return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_FINDING_FIELDS_INVALID"])
        quality = output.get("quality")
        if quality is not None and not isinstance(quality, dict):
            return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_QUALITY_INVALID"])
        if isinstance(quality, dict) and "storage" in quality:
            storage = quality.get("storage")
            if (
                not isinstance(storage, dict)
                or storage.get("status") != "READ_OK"
                or isinstance(storage.get("event_count"), bool)
                or not isinstance(storage.get("event_count"), int)
                or storage["event_count"] < 0
            ):
                return _result("FAIL", tool_name, ["SELF_IMPROVEMENT_REPORT_QUALITY_STORAGE_INVALID"])
        return _result(
            "PASS", tool_name,
            ["SELF_IMPROVEMENT_REPORT_SCHEMA_VALID", "READ_ONLY_FLAG_CONFIRMED"],
        )

    if tool_name == "read_file":
        path = params.get("path")
        reported = tool_result.get("result")
        if not isinstance(path, str) or not path.strip():
            return _result("UNCERTAIN", tool_name, ["READ_POSTCONDITION_INPUT_MISSING"])
        if not isinstance(reported, str):
            return _result("UNCERTAIN", tool_name, ["READ_RESULT_NOT_TEXT"])
        if "[OUTPUT_TRUNCATED]" in reported:
            return _result("UNCERTAIN", tool_name, ["READ_RESULT_TRUNCATED"])
        try:
            actual = _read_persisted(path)
        except (OSError, UnicodeError, ValueError) as error:
            return _result("FAIL", tool_name, [f"READ_READBACK_FAILED:{type(error).__name__}"])
        if reported != actual:
            return _result("FAIL", tool_name, ["READ_CONTENT_MISMATCH"])
        return _result("PASS", tool_name, ["READ_FILE_CONTENT_MATCHES_PERSISTED_FILE"])

    if tool_name == "write_file":
        path = params.get("path")
        expected = params.get("content")
        if not isinstance(path, str) or not path.strip() or not isinstance(expected, str):
            return _result("UNCERTAIN", tool_name, ["WRITE_POSTCONDITION_INPUT_MISSING"])
        try:
            actual = _read_persisted(path)
        except (OSError, UnicodeError, ValueError) as error:
            return _result("FAIL", tool_name, [f"WRITE_READBACK_FAILED:{type(error).__name__}"])
        if actual != expected:
            return _result("FAIL", tool_name, ["WRITE_CONTENT_MISMATCH"])
        return _result("PASS", tool_name, ["PERSISTED_CONTENT_EXACT_MATCH"])

    if tool_name == "file_edit":
        path = params.get("path")
        replacement = params.get("new_text")
        verifier_report = tool_result.get("verifier")
        if not isinstance(path, str) or not path.strip() or not isinstance(replacement, str):
            return _result("UNCERTAIN", tool_name, ["EDIT_POSTCONDITION_INPUT_MISSING"])
        if not isinstance(verifier_report, dict) or verifier_report.get("postcondition") != "PASS":
            return _result("FAIL", tool_name, ["FILE_EDIT_POSTCONDITION_NOT_CONFIRMED"])
        try:
            _read_persisted(path)
        except (OSError, UnicodeError, ValueError) as error:
            return _result("FAIL", tool_name, [f"EDIT_READBACK_FAILED:{type(error).__name__}"])
        # verify_file_edit already compares the complete persisted file with
        # the exact expected new_content; do not replace that proof with a
        # substring heuristic that can produce false positives.
        return _result("PASS", tool_name, ["EXACT_FILE_EDIT_POSTCONDITION_CONFIRMED"])

    if tool_name == "git_inspect":
        requested_operation = params.get("operation")
        if requested_operation == "show":
            import re
            if tool_result.get("operation") != "show":
                return _result("FAIL", tool_name, ["GIT_OPERATION_MISMATCH"])
            output = tool_result.get("result")
            if not isinstance(output, str) or "[OUTPUT_TRUNCATED]" in output:
                return _result("FAIL", tool_name, ["GIT_SHOW_OUTPUT_INVALID"])
            lines = output.strip().splitlines()
            if not lines or not re.fullmatch(r"[0-9a-f]{4,64}(?: .*)?", lines[0]):
                return _result("FAIL", tool_name, ["GIT_SHOW_OUTPUT_INVALID"])
            # Empty commits and merge commits may have no diffstat.
            if len(lines) > 1 and (len(lines) < 3 or not re.fullmatch(
                r"\d+ files? changed(?:, \d+ insertions?\(\+\))?(?:, \d+ deletions?\(-\))?",
                lines[-1].strip()
            ) or not all(" | " in line for line in lines[1:-1])):
                return _result("FAIL", tool_name, ["GIT_SHOW_OUTPUT_INVALID"])
            return _result("PASS", tool_name, ["GIT_SHOW_OPERATION_AND_OUTPUT_CONFIRMED"])

        if requested_operation == "diff":
            import re
            if tool_result.get("operation") != "diff":
                return _result("FAIL", tool_name, ["GIT_OPERATION_MISMATCH"])
            output = tool_result.get("result")
            if not isinstance(output, str) or "[OUTPUT_TRUNCATED]" in output:
                return _result("FAIL", tool_name, ["GIT_DIFF_OUTPUT_INVALID"])
            if output == "(no output)":
                return _result("PASS", tool_name, ["GIT_DIFF_NO_UNSTAGED_CHANGES_CONFIRMED"])
            lines = output.strip().splitlines()
            if len(lines) < 2 or not re.fullmatch(
                r"\d+ files? changed(?:, \d+ insertions?\(\+\))?(?:, \d+ deletions?\(-\))?",
                lines[-1].strip()
            ) or not all(" | " in line for line in lines[:-1]):
                return _result("FAIL", tool_name, ["GIT_DIFF_OUTPUT_INVALID"])
            return _result("PASS", tool_name, ["GIT_DIFF_OPERATION_AND_OUTPUT_CONFIRMED"])

        if requested_operation == "log":
            import re
            if tool_result.get("operation") != "log":
                return _result("FAIL", tool_name, ["GIT_OPERATION_MISMATCH"])
            output = tool_result.get("result")
            if not isinstance(output, str) or "[OUTPUT_TRUNCATED]" in output:
                return _result("FAIL", tool_name, ["GIT_LOG_OUTPUT_INVALID"])
            lines = output.splitlines()
            if not 1 <= len(lines) <= 10 or not all(
                re.fullmatch(r"[0-9a-f]{4,64}(?: .*)?", line) for line in lines
            ):
                return _result("FAIL", tool_name, ["GIT_LOG_OUTPUT_INVALID"])
            return _result("PASS", tool_name, ["GIT_LOG_OPERATION_AND_OUTPUT_CONFIRMED"])
        if requested_operation != "status":
            return _result("UNCERTAIN", tool_name, ["GIT_OPERATION_POSTCONDITION_UNSUPPORTED"])

        reported_operation = tool_result.get("operation")
        if not isinstance(reported_operation, str):
            return _result("UNCERTAIN", tool_name, ["GIT_STATUS_OPERATION_UNCONFIRMED"])
        if reported_operation != requested_operation:
            return _result("FAIL", tool_name, ["GIT_OPERATION_MISMATCH"])

        output = tool_result.get("result")
        if not isinstance(output, str) or not output.strip():
            return _result("FAIL", tool_name, ["GIT_STATUS_OUTPUT_MISSING"])
        if "[OUTPUT_TRUNCATED]" in output:
            return _result("FAIL", tool_name, ["GIT_STATUS_OUTPUT_TRUNCATED"])
        first_line = output.strip().splitlines()[0]
        if not first_line.startswith("## "):
            return _result("FAIL", tool_name, ["GIT_STATUS_OUTPUT_NOT_CONFIRMED"])

        return _result("PASS", tool_name, ["GIT_STATUS_OPERATION_AND_OUTPUT_CONFIRMED"])

    if tool_name == "solution_library":
        operation = params.get("operation")
        output = tool_result.get("result")

        if operation == "add_candidate":
            if not isinstance(output, dict):
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_RESULT_MISSING"])
            expected_fields = {
                "name": params.get("name"),
                "problem": params.get("problem"),
                "algorithm": params.get("algorithm"),
                "conditions": params.get("conditions", []),
                "limitations": params.get("limitations", []),
                "compatibility": params.get("compatibility", []),
                "test_references": params.get("test_references", []),
                "source_sha": (params.get("source_sha").lower() if isinstance(params.get("source_sha"), str) else params.get("source_sha")),
            }
            for field, expected in expected_fields.items():
                if isinstance(expected, str):
                    expected = expected.strip()
                elif isinstance(expected, list):
                    expected = [item.strip() if isinstance(item, str) else item for item in expected]
                if output.get(field) != expected:
                    return _result("FAIL", tool_name, [f"SOLUTION_CANDIDATE_FIELD_MISMATCH:{field}"])
            candidate_id = output.get("id")
            if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_ID_INVALID"])
            if output.get("status") != "CANDIDATE":
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_STATUS_NOT_CANDIDATE"])
            if output.get("verification") is not None:
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_ALREADY_VERIFIED"])
            expected_sha = params.get("source_sha")
            if output.get("source_sha") != (expected_sha.lower() if isinstance(expected_sha, str) else None):
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_SOURCE_SHA_MISMATCH"])
            created_at = output.get("created_at")
            if not isinstance(created_at, str) or not created_at.strip():
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_TIMESTAMP_MISSING"])
            try:
                from datetime import datetime
                datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            except ValueError:
                return _result("FAIL", tool_name, ["SOLUTION_CANDIDATE_TIMESTAMP_INVALID"])
            return _result("PASS", tool_name, ["SOLUTION_CANDIDATE_PERSISTED_READBACK_CONFIRMED"])

        if operation == "list":
            if not isinstance(output, dict) or not isinstance(output.get("solutions"), list):
                return _result("FAIL", tool_name, ["SOLUTION_LIST_RESULT_INVALID"])
            requested_status = params.get("status")
            if requested_status is not None and any(
                not isinstance(item, dict) or item.get("status") != requested_status
                for item in output["solutions"]
            ):
                return _result("FAIL", tool_name, ["SOLUTION_LIST_STATUS_FILTER_MISMATCH"])
            if any(not isinstance(item, dict) for item in output["solutions"]):
                return _result("FAIL", tool_name, ["SOLUTION_LIST_RECORD_INVALID"])
            return _result("PASS", tool_name, ["SOLUTION_LIST_READ_CONFIRMED"])

    return _result("UNCERTAIN", tool_name, ["NO_DETERMINISTIC_GOAL_POSTCONDITION"])
