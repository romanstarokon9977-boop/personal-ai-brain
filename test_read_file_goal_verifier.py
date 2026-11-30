"""Deterministic read_file postcondition tests."""
import os
import tempfile
import unittest

import goal_verifier


class ReadFileGoalVerifierTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(prefix="read_file_verifier_")
        self.addCleanup(self.temp_dir.cleanup)
        self.path = os.path.join(self.temp_dir.name, "source.txt")

    def test_read_file_exact_persisted_content_passes(self):
        expected = "private file content\n"
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write(expected)
        result = goal_verifier.verify_goal_result(
            "Read the requested file", "read_file", {"path": self.path},
            {"ok": True, "result": expected},
        )
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["verified"])
        self.assertIn("READ_FILE_CONTENT_MATCHES_PERSISTED_FILE", result["reasons"])

    def test_read_file_mismatched_output_fails(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("actual content")
        result = goal_verifier.verify_goal_result(
            "Read the requested file", "read_file", {"path": self.path},
            {"ok": True, "result": "different content"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertIn("READ_CONTENT_MISMATCH", result["reasons"])

    def test_read_file_truncated_output_remains_uncertain(self):
        with open(self.path, "w", encoding="utf-8") as stream:
            stream.write("actual content")
        result = goal_verifier.verify_goal_result(
            "Read the requested file", "read_file", {"path": self.path},
            {"ok": True, "result": "actual [OUTPUT_TRUNCATED]"},
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertIn("READ_RESULT_TRUNCATED", result["reasons"])

    def test_read_file_missing_path_fails(self):
        result = goal_verifier.verify_goal_result(
            "Read the requested file", "read_file", {"path": self.path},
            {"ok": True, "result": "content"},
        )
        self.assertEqual(result["status"], "FAIL")
        self.assertTrue(result["reasons"][0].startswith("READ_READBACK_FAILED:"))


if __name__ == "__main__":
    unittest.main()
