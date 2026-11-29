import unittest

from command_menu import COMMAND_MENU, render_command_menu


class CommandMenuTests(unittest.TestCase):
    def test_menu_has_requested_title(self):
        self.assertIn("МЕНЮ КОМАНД", render_command_menu())

    def test_menu_contains_existing_command_families(self):
        rendered = render_command_menu()
        for command in (
            "статус",
            "панель web",
            "режим <название>",
            "облако разрешить личные данные один раз",
            "исполнить задача <ID>",
            "резервная копия восстановить",
            "предложение одобрить <ID>",
            "long",
            "выход",
        ):
            with self.subTest(command=command):
                self.assertIn(command, rendered)

    def test_menu_entries_are_unique(self):
        self.assertEqual(len(COMMAND_MENU), len(set(COMMAND_MENU)))


if __name__ == "__main__":
    unittest.main()
