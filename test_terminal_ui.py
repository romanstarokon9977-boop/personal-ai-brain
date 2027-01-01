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

    def test_waiting_reports_pending_then_joins_worker(self):
        out = InteractiveOutput()
        seen = threading.Event()
        real_print = print
        def observe(*args, **kwargs):
            real_print(*args, **kwargs)
            if args and "ожидаю ответ" in str(args[0]):
                seen.set()
        with redirect_stdout(out), patch.object(terminal_ui, "_WAIT_INTERVAL", 0.01), \
                patch("builtins.print", side_effect=observe):
            with terminal_ui.waiting("Готовлю пункты 1–10"):
                self.assertTrue(seen.wait(3))
            print("Проверенный ответ")
        self.assertIn("Brain · Готовлю пункты 1–10…", out.getvalue())
        self.assertIn("ожидаю ответ", out.getvalue())
        self.assertTrue(out.getvalue().endswith("Проверенный ответ\n"))
        self.assertFalse(any(t.name == "brain-wait-indicator" for t in threading.enumerate()))

    def test_exception_joins_worker_and_propagates(self):
        with redirect_stdout(InteractiveOutput()):
            with self.assertRaisesRegex(RuntimeError, "synthetic"):
                with terminal_ui.waiting():
                    raise RuntimeError("synthetic")
        self.assertFalse(any(t.name == "brain-wait-indicator" for t in threading.enumerate()))

    def test_unavailable_display_does_not_block_execution(self):
        with redirect_stdout(InteractiveOutput()), patch("builtins.print", side_effect=OSError):
            with terminal_ui.waiting():
                result = 42
        self.assertEqual(result, 42)
