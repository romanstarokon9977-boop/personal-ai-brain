import unittest
from moral_core import attach_owner_moral_context

class LiveMoralContextTest(unittest.TestCase):
    def test_refresh_and_isolation(self):
        entry = {"category": "moral_rules", "source": "user_explicit", "status": "active", "text": "Честность"}
        snapshot = {"entries": [entry]}
        first = attach_owner_moral_context([], "LOCAL", snapshot)
        self.assertIn("Честность", first[0]["content"])
        entry["text"] = "Точность"
        second = attach_owner_moral_context(first, "LOCAL", snapshot)
        self.assertEqual(len(second), 1)
        self.assertIn("Точность", second[0]["content"])
        self.assertNotIn("Честность", second[0]["content"])
        for layer in ("API", "GEMINI"):
            self.assertEqual(attach_owner_moral_context(second, layer, snapshot), [])
        entry["status"] = "superseded"
        self.assertEqual(attach_owner_moral_context(second, "LOCAL", snapshot), [])

    def test_non_owner(self):
        snapshot = {"entries": [{"category": "moral_rules", "source": "brain", "status": "active", "text": "test"}]}
        self.assertEqual(attach_owner_moral_context([], "LOCAL", snapshot), [])
