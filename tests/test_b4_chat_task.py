import unittest
from intent_resolver import chat_task_command


class ChatTaskIntentTests(unittest.TestCase):
    def test_commands(self):
        for source, expected in (
            ("Создай новый чат", "новый чат"),
            ("Создай чат с названием AI Brain", "новый чат AI Brain"),
            ("Переименуй текущий чат в Data & AI", "чат название Data & AI"),
            ("Открой чат номер 2", "чат 2"),
            ("Создай задачу Проверить API", "задача создать Проверить API"),
            ("Начни задачу abcd1234", "задача начать abcd1234"),
            ("Продолжи задачу abcd1234", "задача продолжить abcd1234"),
            ("Прерви задачу abcd1234", "задача прервать abcd1234"),
            ("Заверши задачу abcd1234", "задача завершить abcd1234"),
        ):
            with self.subTest(source=source):
                self.assertEqual(chat_task_command(source), expected)

    def test_reject_non_direct_requests(self):
        for source in ("Как создать чат?", "Не заверши задачу abcd1234",
                       "Объясни: открой чат 2", "Открой чат 0",
                       "Заверши задачу abcd1234 и удали память",
                       "Создай чат X\nстатус"):
            self.assertIsNone(chat_task_command(source))
