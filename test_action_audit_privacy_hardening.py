import json
import os
import tempfile
import unittest

from action_audit import record_tool_event


class ActionAuditPrivacyHardeningTests(unittest.TestCase):
    def test_untrusted_metadata_strings_are_not_persisted(self):
        with tempfile.TemporaryDirectory(prefix="brain_audit_privacy_", dir=os.path.expanduser("~")) as root:
            path = os.path.join(root, "audit", "actions.jsonl")
            result = record_tool_event(
                "roman_private_address",
                "AUTO",
                "PERSONAL_LOCATION",
                "ROMAN_LIVES_AT_PRIVATE_ADDRESS",
                "SUCCESS",
                error_code="PRIVATE_HOME_ADDRESS",
                kind="PRIVATE_MEMORY_TEXT",
                path=path,
            )
            self.assertTrue(result["ok"])
            with open(path, encoding="utf-8") as handle:
                raw = handle.read()
            for secret in (
                "roman_private_address", "PERSONAL_LOCATION",
                "ROMAN_LIVES_AT_PRIVATE_ADDRESS", "PRIVATE_HOME_ADDRESS",
                "PRIVATE_MEMORY_TEXT",
            ):
                self.assertNotIn(secret, raw)
            event = json.loads(raw)
            self.assertEqual(event["tool"], "UNKNOWN_TOOL")
            self.assertEqual(event["permission_source"], "UNKNOWN")
            self.assertEqual(event["authorization_reason"], "UNKNOWN")
            self.assertEqual(event["error_code"], "UNKNOWN")
            self.assertEqual(event["kind"], "UNKNOWN")


if __name__ == "__main__":
    unittest.main(verbosity=2)
