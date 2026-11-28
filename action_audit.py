"""Privacy-preserving append-only audit journal for tool execution events.

Only authorization metadata and coarse outcomes are recorded. Tool arguments,
memory text, prompts, tool outputs, credentials and filesystem contents are
intentionally excluded.
"""
from __future__ import annotations

import json
import os
import re
import stat
import threading
import uuid
from datetime import datetime, timezone
from typing import Optional

_DEFAULT_PATH = os.path.join(
    os.path.expanduser("~"), ".personal_ai_brain", "audit", "actions.jsonl"
)
_LOCK = threading.Lock()
_SAFE_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{0,79}")


def _code(value: object, fallback: str = "UNKNOWN") -> str:
    text = str(value or "")
    upper = text.upper()
    if any(marker in upper for marker in ("TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY", "APIKEY")):
        return "REDACTED"
    if not _SAFE_CODE.fullmatch(text):
        return fallback
    return text.upper()


def _open_private_directory(directory: str) -> int:
    """Open/create a directory chain without following symlinks.

    Directory traversal is anchored to open directory descriptors, so replacing
    a path component with a symlink cannot redirect the final journal write.
    Only the final audit directory is chmodded; parent directories are untouched.
    """
    if (
        not hasattr(os, "O_DIRECTORY")
        or not hasattr(os, "O_NOFOLLOW")
        or os.open not in os.supports_dir_fd
        or os.mkdir not in os.supports_dir_fd
        or not hasattr(os, "fchmod")
    ):
        raise OSError("SAFE_DIRECTORY_OPEN_UNAVAILABLE")

    absolute = os.path.abspath(directory)
    if absolute == os.path.sep:
        raise OSError("UNSAFE_AUDIT_DIRECTORY")

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(os.path.sep, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for component in (part for part in absolute.split(os.path.sep) if part):
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                os.mkdir(component, 0o700, dir_fd=descriptor)
                child = os.open(component, flags, dir_fd=descriptor)
            metadata = os.fstat(child)
            if not stat.S_ISDIR(metadata.st_mode):
                os.close(child)
                raise OSError("UNSAFE_AUDIT_DIRECTORY")
            os.close(descriptor)
            descriptor = child
        os.fchmod(descriptor, 0o700)
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def record_tool_event(
    tool_name: str,
    decision: str,
    permission_source: str,
    authorization_reason: str,
    outcome: str,
    error_code: Optional[str] = None,
    elapsed_ms: Optional[int] = None,
    *,
    kind: str = "tool_execution",
    path: Optional[str] = None,
) -> dict:
    """Append one bounded metadata-only event; never serialize caller data."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        return {"ok": False, "error": "INVALID_TOOL_NAME"}
    if elapsed_ms is not None and (
        isinstance(elapsed_ms, bool) or not isinstance(elapsed_ms, int) or elapsed_ms < 0
    ):
        elapsed_ms = None

    event = {
        "schema": 1,
        "event_id": uuid.uuid4().hex,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": _code(kind, "TOOL_EXECUTION"),
        "tool": _code(tool_name, "UNKNOWN_TOOL"),
        "decision": _code(decision),
        "permission_source": _code(permission_source),
        "authorization_reason": _code(authorization_reason),
        "outcome": "SUCCESS" if outcome == "SUCCESS" else "FAILED",
        "error_code": _code(error_code) if error_code else None,
        "elapsed_ms": elapsed_ms,
    }
    encoded = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")

    try:
        target = os.path.abspath(path or _DEFAULT_PATH)
        directory = os.path.dirname(target)
        filename = os.path.basename(target)
        if not filename or filename in {".", ".."}:
            raise OSError("UNSAFE_AUDIT_FILENAME")

        with _LOCK:
            directory_fd = _open_private_directory(directory)
            try:
                flags = (
                    os.O_WRONLY | os.O_CREAT | os.O_APPEND
                    | getattr(os, "O_NONBLOCK", 0) | os.O_NOFOLLOW
                )
                fd = os.open(filename, flags, 0o600, dir_fd=directory_fd)
                try:
                    metadata = os.fstat(fd)
                    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                        raise OSError("UNSAFE_AUDIT_TARGET")
                    os.fchmod(fd, 0o600)
                    view = memoryview(encoded)
                    while view:
                        written = os.write(fd, view)
                        if written <= 0:
                            raise OSError("AUDIT_SHORT_WRITE")
                        view = view[written:]
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                os.close(directory_fd)
        return {"ok": True, "event_id": event["event_id"]}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}
