"""Presentation only: opt-in diagnostics and a compact waiting indicator.

No changes to model requests, verification, authorization or persistent data.
Imported callers keep historical diagnostics. No stdout replacement.
"""
from contextlib import contextmanager
import os
import sys
import threading

_diagnostics = True
_WAIT_INTERVAL = 0.2
_FRAMES = ("⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏")


def configure(*, diagnostics=False):
    global _diagnostics
    _diagnostics = bool(diagnostics)


def diagnostics_enabled():
    return _diagnostics


def diagnostic(*args, **kwargs):
    if _diagnostics:
        print(*args, **kwargs)


@contextmanager
def waiting(label="Готовлю ответ", *, live_input=False):
    """Animate one transient terminal line, not an estimate of generation progress.

    Live-input requests must not redraw the user's echoed commands. Tool paths
    may also print notices while waiting; use a single plain status there.
    Non-TTY/debug output stays unchanged. A joined worker only updates display.
    """
    out = sys.stdout
    try:
        interactive = out is not None and out.isatty()
    except (OSError, ValueError, AttributeError):
        interactive = False
    if _diagnostics or not interactive:
        yield
        return

    if live_input or os.environ.get("TERM", "").lower() in {"", "dumb"}:
        try:
            print(f"Brain · {label}…", flush=True)
        except (OSError, ValueError):
            pass
        yield
        return

    # Use a single glyph and a short label. Avoid wrapping on narrow phones.
    # The label is internal presentation metadata, never user/model content.
    try:
        width = os.get_terminal_size(out.fileno()).columns
    except (OSError, ValueError, AttributeError):
        width = 40
    suffix = f" {label}…"
    if len(suffix) + 1 >= width:
        suffix = ""
    finished = threading.Event()

    def draw(frame):
        out.write("\r" + frame + suffix)
        out.flush()

    try:
        draw(_FRAMES[0])
    except (OSError, ValueError, UnicodeError):
        yield
        return

    def pulse():
        index = 1
        while not finished.wait(_WAIT_INTERVAL):
            try:
                draw(_FRAMES[index % len(_FRAMES)])
            except (OSError, ValueError, UnicodeError):
                return
            index += 1

    worker = threading.Thread(target=pulse, name="brain-wait-indicator", daemon=True)
    started = False
    try:
        try:
            worker.start()
            started = True
        except RuntimeError:
            pass
        yield
    finally:
        finished.set()
        if started:
            worker.join()
        try:
            # Erase only the indicator line after the worker has exited.
            out.write("\r\x1b[2K")
            out.flush()
        except (OSError, ValueError):
            pass
