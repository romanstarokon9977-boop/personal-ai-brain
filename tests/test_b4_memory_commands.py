import unittest
from intent_resolver import memory_command


class MemoryCommandsTest(unittest.TestCase):
    def test_search(self):
        self.assertEqual(memory_command("Найди в памяти: Data & AI"), "память найти Data & AI")

    def test_inspection(self):
        self.assertEqual(memory_command("Покажи карточку записи памяти id abcd1234"), "память карточка abcd1234")
        self.assertEqual(memory_command("Покажи происхождение записи памяти abcd1234"), "память карточка abcd1234")

    def test_confirm_one(self):
        self.assertEqual(memory_command("Подтверди кандидата памяти abcd1234"), "память подтвердить abcd1234")

    def test_no_broad_mutation(self):
        for text in ("Подтверди кандидата памяти все", "Удали всю память", "Не найди в памяти тест", "Объясни: найди в памяти тест", "Найди в памяти\nтест"):
            self.assertIsNone(memory_command(text))
