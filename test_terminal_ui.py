"""Clean CLI must hide only diagnostics, not warnings or accepted content."""
import io
import threading
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
import terminal_ui


class InteractiveOutput(io.StringIO):
    def isatty(self):
        return True


class TerminalUITests(unittest.TestCase):
    def setUp(self):
        previous = terminal_ui.diagnostics_enabled()
        self.addCleanup(terminal_ui.configure, diagnostics=previous)
        terminal_ui.configure()

    def test_clean_and_debug_selective_output(self):
        out = io.StringIO()
        with redirect_stdout(out):
            terminal_ui.diagnostic("[LOCAL_PERF] synthetic")
            print("Ответ")
            print("⚠ Требуется подтверждение")
            terminal_ui.configure(diagnostics=True)
            terminal_ui.diagnostic("[LOCAL_PERF] debug")
        self.assertEqual(out.getvalue(), "Ответ\n⚠ Требуется подтверждение\n[LOCAL_PERF] debug\n")

    def test_noninteractive_and_debug_do_not_start_worker(self):
        for diagnostic, out in ((False, io.StringIO()), (True, InteractiveOutput())):
            terminal_ui.configure(diagnostics=diagnostic)
            with redirect_stdout(out), patch.object(terminal_ui.threading, "Thread") as thread:
                with terminal_ui.waiting():
                    print("Ответ")
                thread.assert_not_called()
            self.assertEqual(out.getvalue(), "Ответ\n")

    def test_waiting_animates_one_line_then_joins_worker(self):
        seen = threading.Event()

        class ObservedOutput(InteractiveOutput):
            def write(self, value):
                result = super().write(value)
                if terminal_ui._FRAMES[1] in value:
                    seen.set()
                return result

        out = ObservedOutput()
        with redirect_stdout(out), patch.dict(terminal_ui.os.environ, {"TERM": "xterm-256color"}), \
                patch.object(terminal_ui, "_WAIT_INTERVAL", 0.01):
            with terminal_ui.waiting("Готовлю ответ"):
                self.assertTrue(seen.wait(3))
            print("Проверенный ответ")
        rendered = out.getvalue()
        self.assertIn("\r" + terminal_ui._FRAMES[0], rendered)
        self.assertIn("\r" + terminal_ui._FRAMES[1], rendered)
        self.assertEqual(rendered.count("\n"), 1)
        self.assertTrue(rendered.endswith("\r\x1b[2KПроверенный ответ\n"))
        self.assertFalse(any(t.name == "brain-wait-indicator" for t in threading.enumerate()))

    def test_live_input_has_one_status_and_never_redraws_commands(self):
        out = InteractiveOutput()
        with redirect_stdout(out), patch.object(terminal_ui.threading, "Thread") as thread:
            with terminal_ui.waiting("Готовлю пункты 1–10", live_input=True):
                print("Приостанови выполнение")
                print("Пауза запрошена")
            thread.assert_not_called()
        self.assertEqual(out.getvalue(), "Brain · Готовлю пункты 1–10…\nПриостанови выполнение\nПауза запрошена\n")

    def test_dumb_terminal_uses_plain_status(self):
        out = InteractiveOutput()
        with redirect_stdout(out), patch.dict(terminal_ui.os.environ, {"TERM": "dumb"}), \
                patch.object(terminal_ui.threading, "Thread") as thread:
            with terminal_ui.waiting():
                pass
            thread.assert_not_called()
        self.assertEqual(out.getvalue(), "Brain · Готовлю ответ…\n")

    def test_exception_joins_worker_and_propagates(self):
        with redirect_stdout(InteractiveOutput()), patch.dict(terminal_ui.os.environ, {"TERM": "xterm-256color"}):
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                with terminal_ui.waiting():
                    raise RuntimeError("synthetic")
        self.assertFalse(any(t.name == "brain-wait-indicator" for t in threading.enumerate()))

    def test_unavailable_display_does_not_block_execution(self):
        with redirect_stdout(InteractiveOutput()), patch.dict(terminal_ui.os.environ, {"TERM": "xterm-256color"}), \
                patch.object(InteractiveOutput, "write", side_effect=OSError):
            with terminal_ui.waiting():
                result = 42
        self.assertEqual(result, 42)
