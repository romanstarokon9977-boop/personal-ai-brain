"""Foreground input control for one already-authorized LOCAL list inference.

One worker owns the existing blocking dispatch. The main thread alone reads
terminal commands and updates ListSession control flags. No worker survives
the call, no concurrent model requests, no new network or persistence path.
Pause/stop are cooperative: finish the current request and verify its result.
"""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
import os
import select
import signal
import sys
import threading

import local_segmented_list

_MAX_COMMAND_BYTES = 4096
_POLL_SECONDS = 0.2


def terminal_fd(stream):
    """Only canonical interactive POSIX terminals; never consume piped input."""
    try:
        import termios
    except ImportError:
        return None
    try:
        if threading.current_thread() is not threading.main_thread() or not stream.isatty():
            return None
        fd = stream.fileno()
        if not termios.tcgetattr(fd)[3] & termios.ICANON:
            return None
        return fd
    except (termios.error, AttributeError, OSError, ValueError, TypeError):
        return None


def handle_command(session, action, emit=print, *, running=False):
    """Handle fixed local commands; never forward input to an LLM or tools."""
    if action == "status":
        emit(session.status())
    elif action == "partial":
        emit(session.partial_report())
    elif action in {"pause", "stop", "cancel"}:
        requested = "pause" if action == "pause" else "stop"
        if not session.request_control(requested):
            emit(session.status())
            return
        if running:
            emit("Пауза запрошена: завершу текущий запрос и проверю результат."
                 if requested == "pause" else
                 "Остановка запрошена: завершу текущий запрос и сохраню проверенные пункты в RAM.")
        else:
            session.halt_at_boundary()
            emit(session.status())
    elif action == "resume":
        if session.control_request == "pause" and session.resume_control():
            emit("Пауза отменена: выполнение продолжается.")
        elif session.control_request == "stop":
            emit("Остановленный список нельзя продолжить.")
        else:
            emit(session.status())
    else:
        emit("Во время генерации доступны только команды управления списком; "
             "другой ввод не выполнен. Повтори его после окончания или паузы.")


class LiveInput:
    def __init__(self, session, *, stream=None, emit=print):
        self.session = session
        self.emit = emit
        self.fd = terminal_fd(sys.stdin if stream is None else stream)
        self.interrupted = False

    @property
    def enabled(self):
        return self.fd is not None

    def _sigint(self, signum, frame):
        # No I/O, terminal changes or worker cancellation in a signal handler.
        self.interrupted = True

    def _apply_interrupt(self):
        if self.interrupted:
            self.interrupted = False
            handle_command(self.session, "pause", self.emit, running=True)

    def _poll(self):
        if self.fd is None:
            return
        try:
            ready, _, _ = select.select([self.fd], [], [], _POLL_SECONDS)
            if not ready:
                return
            data = os.read(self.fd, _MAX_COMMAND_BYTES)
        except (OSError, ValueError):
            self.fd = None
            self.emit("Интерактивный ввод недоступен до конца текущего выполнения.")
            return
        if not data:
            self.fd = None
            handle_command(self.session, "pause", self.emit, running=True)
            return
        # Canonical terminals deliver complete lines. Discard incomplete or
        # oversized input rather than accidentally forwarding a partial command.
        if not data.endswith(b"\n"):
            self.emit("Незавершённая команда не выполнена.")
            return
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError:
            self.emit("Команда не распознана.")
            return
        for line in lines:
            if line.strip():
                action = local_segmented_list.command_intent(line, active=True)
                handle_command(self.session, action, self.emit, running=True)

    def call(self, dispatch):
        """Keep exactly one request in flight, with the caller's ContextVars."""
        if not self.enabled:
            return dispatch()
        previous = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, self._sigint)
        try:
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix="local-list") as pool:
                context = copy_context()
                future = pool.submit(context.run, dispatch)
                while not future.done():
                    self._apply_interrupt()
                    if self.enabled:
                        self._poll()
                    else:
                        # Input is closed; continue waiting for the same request
                        # without a busy loop or any new inference.
                        threading.Event().wait(_POLL_SECONDS)
                self._apply_interrupt()
                return future.result()
        finally:
            signal.signal(signal.SIGINT, previous)
