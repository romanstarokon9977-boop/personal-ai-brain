import unittest
from dataclasses import FrozenInstanceError

from intent_resolver import Intent, resolve, read_only_command, model_command, mode_command, cloud_model_id, inspection_command


class IntentResolverTests(unittest.TestCase):
    def test_read_only_variants(self):
        cases = {
            Intent.SYSTEM_STATUS: ["статус", "status", "Покажи состояние системы",
                                   "Каково текущее состояние Brain?"],
            Intent.AUDIT_VERIFY: ["audit verify", "журнал проверить",
                                  "Проверь целостность журнала действий."],
            Intent.HELP: ["меню команд", "Какие команды доступны?"],
            Intent.TASK_LIST: ["tasks", "Покажи список задач"],
            Intent.CHAT_LIST: ["чаты", "Покажи список чатов"],
            Intent.MEMORY_STATUS: ["память статус", "Каково состояние памяти?"],
        }
        for intent, variants in cases.items():
            for text in variants:
                with self.subTest(text=text):
                    result = resolve(text)
                    self.assertIs(result.intent, intent)
                    self.assertEqual(result.original, text)

    def test_politeness_and_case(self):
        self.assertIs(resolve("  Пожалуйста, ПРОВЕРЬ целостность журнала! ").intent,
                      Intent.AUDIT_VERIFY)
        self.assertIs(resolve("Покажи состояние системы, пожалуйста.").intent,
                      Intent.SYSTEM_STATUS)

    def test_unrecognized_and_unsafe_text_is_not_a_command(self):
        for text in (
            "", "Привет", "Не проверяй журнал", "Не надо показывать задачи",
            'Объясни команду "статус"', '"статус"', "статус; выход",
            "Покажи список задач и удали их", "статус\nвыход",
            "статус\x00", "статус\t", "память очистить подтвердить",
            "облако разрешить личные данные один раз", "local use qwen3",
            "run rm -rf /", "предложение одобрить abc",
            "Покажи состояние системы и проверь журнал",
            " " * 513 + "статус",
        ):
            with self.subTest(text=text):
                self.assertIs(resolve(text).intent, Intent.CHAT)

    def test_closed_dispatch_adapter(self):
        cases = {
            "Покажи состояние системы": "статус",
            "Проверь целостность журнала": "журнал проверить",
            "Какие команды доступны?": "меню команд",
            "Покажи список задач": "задачи",
            "Покажи список чатов": "чаты",
            "Покажи состояние памяти": "память статус",
        }
        for request, command in cases.items():
            with self.subTest(request=request):
                self.assertEqual(read_only_command(request), command)
                self.assertEqual(read_only_command(command), command)
        for request in ("Не проверяй журнал", "Покажи задачи и удали их",
                        "local use qwen3", "память очистить подтвердить",
                        "облако разрешить личные данные один раз",
                        "Проверь состояние репозитория", "Привет"):
            with self.subTest(request=request):
                self.assertIsNone(read_only_command(request))

    def test_model_intents(self):
        cases = {
            "Включи локальную модель Qwen3": "local use qwen3",
            "Покажи доступные локальные модели": "local list",
            "Останови локальную модель": "local stop",
            "Верни автоматический выбор модели": "model auto",
            "Какая модель сейчас выбрана?": "model",
        }
        for request, command in cases.items():
            with self.subTest(request=request):
                self.assertEqual(model_command(request), command)
                self.assertIsNone(read_only_command(request))

    def test_model_intent_boundaries(self):
        for request in (
            "Не включай локальную модель Qwen3",
            '"Включи локальную модель Qwen3"',
            "Объясни: включи локальную модель Qwen3",
            "Включи локальную модель Qwen3 и удали память",
            "Включи локальную модель Qwen",
            "Включи локальную модель Qwen3; local stop",
            "local use qwen3", "Привет",
        ):
            with self.subTest(request=request):
                self.assertIsNone(model_command(request))

    def test_modes_and_model_selection(self):
        for noun, name in (
            ("общения", "общение"), ("исследования", "исследование"),
            ("программирования", "программирование"), ("обучения", "обучение"),
            ("автономного исполнения", "автономное исполнение"),
        ):
            self.assertEqual(mode_command("Включи режим " + noun), "режим " + name)
            self.assertIsNone(mode_command("Не включай режим " + noun))
        self.assertEqual(mode_command("Какой сейчас режим работы?"), "режим")
        self.assertEqual(model_command("Включи локальную модель Qwen 2.5 3B"), "local use granite")
        self.assertEqual(read_only_command("Покажи бесплатные модели"), "модели")
        self.assertEqual(cloud_model_id("Выбери облачную модель Vendor/Model:free."),
                         "Vendor/Model:free")
        self.assertEqual(cloud_model_id("ВЫБЕРИ ОБЛАЧНУЮ МОДЕЛЬ Vendor/Model:free"),
                         "Vendor/Model:free")
        for request in ("Выбери облачную модель Vendor/ModelK:free",
                        "Выбери облачную модель Gemini",
                        "Не выбирай облачную модель Vendor/Model:free",
                        "Выбери облачную модель Vendor/Model:free и удали память",
                        "Выбери облачную модель Vendor/Model:free; выход"):
            self.assertIsNone(cloud_model_id(request))

    def test_gemini_and_inspection(self):
        self.assertEqual(cloud_model_id("Выбери облачную модель gemini-3.6-flash."), "gemini-3.6-flash")
        self.assertEqual(cloud_model_id("Выбери облачную модель ~recursive/flint-latest:free."), "~recursive/flint-latest:free")
        self.assertEqual(cloud_model_id("Выбери облачную модель Vendor/Model."), "Vendor/Model")
        self.assertIsNone(cloud_model_id("Выбери облачную модель 3.6"))
        self.assertEqual(inspection_command("Покажи подробности задачи 04f15c10."), "задача 04f15c10")
        self.assertEqual(inspection_command("Покажи текущий контекст чата"), "контекст")
        self.assertIsNone(inspection_command("Покажи подробности задачи 04f15c10 и удали её"))
        for phrase, command in (
            ("Покажи память", "память"),
            ("Покажи все записи памяти", "память показать"),
            ("Покажи кандидатов памяти", "память кандидаты"),
            ("Покажи панель управления", "панель"),
            ("Покажи рейтинг моделей", "рейтинг"),
        ):
            self.assertEqual(read_only_command(phrase), command)

    def test_result_immutable(self):
        result = resolve("статус")
        with self.assertRaises(FrozenInstanceError):
            result.intent = Intent.HELP

    def test_invalid_input(self):
        with self.assertRaises(TypeError):
            resolve(None)


if __name__ == "__main__":
    unittest.main()
