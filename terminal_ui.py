"""Presentation only: opt-in technical diagnostics and honest waiting notices.

No change to model requests, verification, authorizations or persistent state.
Imported/library callers keep the historical diagnostic output. The CLI opts
into the clean interface explicitly. No stdout replacement or global filtering.
"""
from contextlib import contextmanager
import sys
import threading
import time

_diagnostics = True
_WAIT_INTERVAL = 30.0


def configure(*, diagnostics=False):
    global _diagnostics
    _diagnostics = bool(diagnostics)


def diagnostics_enabled():
    return _diagnostics


def diagnostic(*args, **kwargs):
    if _diagnostics:
        print(*args, **kwargs)


@contextmanager
def waiting(label="Готовлю ответ"):
    """At most one brief notice every 30 seconds while a request is pending.

    A notice indicates waiting, not actual token generation or progress.
    Plain lines never overwrite an interactive control command with ANSI
    cursor movement. No thread outside an interactive clean CLI.
    """
    try:
        interactive = sys.stdout is not None and sys.stdout.isatty()
    except (OSError, ValueError, AttributeError):
        interactive = False
    if _diagnostics or not interactive:
        yield
        return
    finished = threading.Event()
    started = time.monotonic()
    try:
        print(f"Brain · {label}…", flush=True)
    except (OSError, ValueError):
        yield
        return

    def pulse():
        while not finished.wait(_WAIT_INTERVAL):
            elapsed = int(time.monotonic() - started)
            try:
                print(f"  … ожидаю ответ ({elapsed} с)", flush=True)
            except (OSError, ValueError):
                return

    worker = threading.Thread(target=pulse, name="brain-wait-indicator", daemon=True)
    try:
        worker.start()
    except RuntimeError:
        # Display support cannot prevent the actual request.
        yield
        return
    try:
        yield
    finally:
        finished.set()
        worker.join()
