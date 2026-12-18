import unittest
from intent_resolver import memory_edit_request, memory_command


class OwnerMemoryEditTest(unittest.TestCase):
    def test_edit(self):
        self.assertEqual(memory_edit_request("Измени запись памяти ebd0834b на: Новый текст"), ("ebd0834b", "Новый текст"))

    def test_full_id(self):
        identifier = "ebd0834b-2a4d-4d88-a6a2-d138cc165835"
        self.assertEqual(memory_edit_request(f"Измени запись памяти {identifier} на: Правило"), (identifier, "Правило"))

    def test_reject(self):
        for value in ("Измени запись памяти все на: текст", "Объясни: измени запись памяти ebd0834b на: текст", "Измени запись памяти ebd0834b на: ", "Измени запись памяти ebd0834b на: x\ny"):
            self.assertIsNone(memory_edit_request(value))

    def test_candidate(self):
        identifier = "cand_20261105_173420_621b02068d5b"
        self.assertEqual(memory_command(f"Подтверди кандидата памяти {identifier}"), f"память подтвердить {identifier}")
