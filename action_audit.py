"""Privacy-preserving append-only audit journal for tool execution events.

Only authorization metadata and coarse outcomes are recorded. Tool arguments,
memory text, prompts, tool outputs, credentials and filesystem contents are
intentionally excluded.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import stat
import threading
from functools import lru_cache
import uuid
from datetime import datetime, timezone
from typing import Optional

_DEFAULT_PATH = os.path.join(
    os.path.expanduser("~"), ".personal_ai_brain", "audit", "actions.jsonl"
)
_LOCK = threading.Lock()
MAX_JOURNAL_BYTES = 4 * 1024 * 1024
MAX_ARCHIVES = 3
MAX_EVENT_LINE_BYTES = 8192
_SAFE_TOOL_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,79}$")
_INTERNAL_TOOL_NAMES = frozenset({
    "memory.store_write", "task.store_write", "task.create", "task.started",
    "task.resumed", "task.interrupted", "task.completed",
    "task.checkpoint_saved", "task.recovered_after_restart", "task.progress_updated",
    "module.enable", "module.disable", "module.recover_to_fresh",
    "mcp.start", "mcp.stop", "update.apply",
})
_ALLOWED_DECISIONS = frozenset({
    "AUTO", "BLOCK", "CONFIRM", "INTERNAL", "USER_COMMAND",
    "NOT_EVALUATED", "DEDUP_OR_PRECHECK",
})
_ALLOWED_PERMISSION_SOURCES = frozenset({
    "POLICY_AUTO", "POLICY_BLOCK", "USER_DENIED", "USER_CONFIRMED",
    "ALLOWLIST_BLOCK", "CACHED_OR_PRECHECKED", "NOT_RECORDED",
    "MEMORY_CORE", "TASK_MANAGER", "MODULE_MANAGER", "MCP_BRIDGE",
    "UPDATE_MANAGER",
})
_ALLOWED_REASONS = frozenset({
    "READ_ONLY_ALLOWLIST", "USER_APPROVED", "USER_DENIED_CONFIRMATION",
    "USER_CONFIRMED_AFTER_POLICY", "TOOL_NOT_IN_ALLOWED_SET",
    "ATOMIC_MEMORY_STORE_WRITE", "ATOMIC_TASK_STORE_WRITE",
    "CACHED_OR_PRECHECKED", "POLICY_AUTO", "POLICY_BLOCK",
    "POLICY_CONFIRM", "NOT_EVALUATED", "DEDUP_OR_PRECHECK", "NONE",
    "MODULE_STATE_CHANGE", "MCP_LIFECYCLE", "UPDATE_APPLIED",
})
_ALLOWED_KINDS = frozenset({
    "TOOL_EXECUTION", "MEMORY_MUTATION", "TASK_LIFECYCLE",
    "MODULE_LIFECYCLE", "MCP_LIFECYCLE", "UPDATE_LIFECYCLE",
})
_ALLOWED_ERRORS = frozenset({
    "OSERROR", "MEMORYWRITEERROR", "TASKMANAGERERROR", "VALUEERROR",
    "TYPEERROR", "PERMISSIONERROR", "FILENOTFOUNDERROR", "JSONDECODEERROR",
    "RUNTIMEERROR", "TIMEOUTERROR", "KEYERROR", "ATTRIBUTEERROR",
    "TOOL_EXECUTION_FAILED", "STORE_WRITE_FAILED",
    "LOCAL_TOOL_PILOT_AUDIT_FAILED",
    "LOCAL_TOOL_PILOT_MODEL_FAILED",
    "LOCAL_TOOL_PILOT_NO_CALL",
    "LOCAL_TOOL_PILOT_CALL_COUNT_REJECTED",
    "LOCAL_TOOL_PILOT_INVALID_CALL",
    "LOCAL_TOOL_PILOT_UNAUTHORIZED_TOOL",
    "LOCAL_TOOL_PILOT_INVALID_ARGUMENTS",
    "LOCAL_TOOL_PILOT_UNVERIFIED",
    "LOCAL_GIT_PLAN_INTERRUPTED",
})


def _enum_code(value: object, allowed: frozenset[str], fallback: str = "UNKNOWN") -> str:
    if not isinstance(value, str):
        return fallback
    normalized = value.strip().upper()
    return normalized if normalized in allowed else fallback


@lru_cache(maxsize=1)
def _known_tool_names() -> frozenset[str]:
    try:
        from tool_registry import create_default_registry
        registry = create_default_registry()
        return frozenset(tool.name for tool in registry.all_tools())
    except Exception:
        return frozenset()


def _tool_code(value: object) -> str:
    if not isinstance(value, str):
        return "UNKNOWN_TOOL"
    normalized = value.strip()
    if normalized in _INTERNAL_TOOL_NAMES:
        return normalized.upper()
    if not _SAFE_TOOL_NAME.fullmatch(normalized):
        return "UNKNOWN_TOOL"
    if normalized not in _known_tool_names():
        return "UNKNOWN_TOOL"
    return normalized.upper()


def _error_code(value: object) -> str:
    if not isinstance(value, str):
        return "UNKNOWN"
    upper = value.upper()
    if any(marker in upper for marker in (
        "TOKEN", "SECRET", "PASSWORD", "CREDENTIAL", "API_KEY", "APIKEY"
    )):
        return "REDACTED"
    return _enum_code(value, _ALLOWED_ERRORS)


def _open_private_directory(directory: str) -> int:
    """Open/create a directory chain without following symlinks.

    Paths inside HOME are traversed from an already-open HOME descriptor. This
    avoids opening Android's inaccessible filesystem root while retaining
    descriptor-relative, no-follow traversal for every directory below HOME.
    Paths outside HOME retain the root-anchored behavior.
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
    home = os.path.abspath(os.path.expanduser("~"))
    try:
        inside_home = os.path.commonpath((absolute, home)) == home
    except ValueError:
        inside_home = False

    if inside_home:
        relative = os.path.relpath(absolute, home)
        components = () if relative == os.curdir else tuple(
            part for part in relative.split(os.path.sep) if part
        )
        descriptor = os.open(home, flags)
    else:
        components = tuple(part for part in absolute.split(os.path.sep) if part)
        descriptor = os.open(os.path.sep, flags)

    try:
        if inside_home:
            home_metadata = os.fstat(descriptor)
            if (
                not stat.S_ISDIR(home_metadata.st_mode)
                or home_metadata.st_uid != os.getuid()
                or stat.S_IMODE(home_metadata.st_mode) & 0o022
            ):
                raise OSError("UNSAFE_AUDIT_HOME")

        for component in components:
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


class AuditJournalIntegrityError(OSError):
    """Raised when an existing audit chain cannot be trusted."""


def _event_digest(event: dict) -> str:
    payload = dict(event)
    payload.pop("event_hash", None)
    encoded = json.dumps(
        payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _archive_filename(filename: str, index: int) -> str:
    stem, extension = os.path.splitext(filename)
    return f"{stem}.{index}{extension}"


def _read_file_at(directory_fd: int, filename: str) -> Optional[bytes]:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = None
    try:
        descriptor = os.open(filename, flags, dir_fd=directory_fd)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise AuditJournalIntegrityError("UNSAFE_AUDIT_ARCHIVE")
        if metadata.st_size > MAX_JOURNAL_BYTES:
            raise AuditJournalIntegrityError("AUDIT_ARCHIVE_TOO_LARGE")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = None
            raw = handle.read(MAX_JOURNAL_BYTES + 1)
        if len(raw) > MAX_JOURNAL_BYTES:
            raise AuditJournalIntegrityError("AUDIT_ARCHIVE_TOO_LARGE")
        return raw
    except FileNotFoundError:
        return None
    except AuditJournalIntegrityError:
        raise
    except OSError as exc:
        raise AuditJournalIntegrityError("AUDIT_ARCHIVE_UNREADABLE") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _read_chain_at(directory_fd: int, filename: str) -> dict:
    names = [_archive_filename(filename, i) for i in range(MAX_ARCHIVES, 0, -1)]
    names.append(filename)
    previous_hash = None
    event_count = 0
    archive_count = 0
    history_truncated = False
    legacy_events = []

    for name in names:
        raw = _read_file_at(directory_fd, name)
        if raw is None:
            continue
        archive_count += 1
        if not raw:
            continue
        for line in raw.splitlines():
            if not line or len(line) > MAX_EVENT_LINE_BYTES:
                raise AuditJournalIntegrityError("AUDIT_EVENT_LINE_INVALID")
            try:
                event = json.loads(line.decode("utf-8"))
            except Exception as exc:
                raise AuditJournalIntegrityError("AUDIT_EVENT_JSON_INVALID") from exc
            if not isinstance(event, dict):
                raise AuditJournalIntegrityError("AUDIT_EVENT_INVALID")

            has_hash = "event_hash" in event or "prev_hash" in event
            if not has_hash:
                if event_count or archive_count > 1 or name != filename:
                    raise AuditJournalIntegrityError("AUDIT_LEGACY_CHAIN_MIXED")
                legacy_events.append(event)
                continue
            if legacy_events:
                raise AuditJournalIntegrityError("AUDIT_LEGACY_CHAIN_MIXED")

            event_hash = event.get("event_hash")
            event_previous = event.get("prev_hash")
            if not isinstance(event_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", event_hash):
                raise AuditJournalIntegrityError("AUDIT_EVENT_HASH_INVALID")
            if event_previous is not None and (
                not isinstance(event_previous, str)
                or not re.fullmatch(r"[0-9a-f]{64}", event_previous)
            ):
                raise AuditJournalIntegrityError("AUDIT_PREVIOUS_HASH_INVALID")
            if previous_hash is None:
                if event_previous is not None:
                    history_truncated = True
            elif event_previous != previous_hash:
                raise AuditJournalIntegrityError("AUDIT_CHAIN_LINK_INVALID")
            if not hmac.compare_digest(_event_digest(event), event_hash):
                raise AuditJournalIntegrityError("AUDIT_EVENT_HASH_MISMATCH")
            previous_hash = event_hash
            event_count += 1

    return {
        "events": event_count + len(legacy_events),
        "archives": archive_count,
        "last_hash": previous_hash,
        "history_truncated": history_truncated,
        "legacy": bool(legacy_events),
        "legacy_events": legacy_events,
    }


def _write_at(directory_fd: int, filename: str, raw: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(filename, flags, 0o600, dir_fd=directory_fd)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError("UNSAFE_AUDIT_TARGET")
        os.fchmod(descriptor, 0o600)
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("AUDIT_SHORT_WRITE")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _migrate_legacy_at(directory_fd: int, filename: str, events: list) -> None:
    previous_hash = None
    migrated = []
    for old_event in events:
        event = dict(old_event)
        event["prev_hash"] = previous_hash
        event["event_hash"] = _event_digest(event)
        previous_hash = event["event_hash"]
        migrated.append(
            json.dumps(event, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
        )
    raw = (("\n".join(migrated) + "\n") if migrated else "").encode("utf-8")
    if len(raw) > MAX_JOURNAL_BYTES:
        raise AuditJournalIntegrityError("AUDIT_LEGACY_JOURNAL_TOO_LARGE")
    temporary = ".audit_migrate_" + uuid.uuid4().hex
    try:
        _write_at(directory_fd, temporary, raw)
        os.replace(
            temporary, filename,
            src_dir_fd=directory_fd, dst_dir_fd=directory_fd,
        )
        os.fsync(directory_fd)
    except Exception:
        try:
            os.unlink(temporary, dir_fd=directory_fd)
        except OSError:
            pass
        raise


def _unlink_regular_at(directory_fd: int, filename: str) -> None:
    try:
        metadata = os.stat(filename, dir_fd=directory_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise AuditJournalIntegrityError("UNSAFE_AUDIT_ARCHIVE")
    os.unlink(filename, dir_fd=directory_fd)


def _rotate_if_needed(directory_fd: int, filename: str, incoming_bytes: int) -> None:
    current = _read_file_at(directory_fd, filename)
    current_size = len(current) if current is not None else 0
    if current_size == 0 or current_size + incoming_bytes <= MAX_JOURNAL_BYTES:
        return
    for index in range(MAX_ARCHIVES, 0, -1):
        destination = _archive_filename(filename, index)
        source = filename if index == 1 else _archive_filename(filename, index - 1)
        _unlink_regular_at(directory_fd, destination)
        try:
            metadata = os.stat(source, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise AuditJournalIntegrityError("UNSAFE_AUDIT_ARCHIVE")
        os.rename(
            source, destination,
            src_dir_fd=directory_fd, dst_dir_fd=directory_fd,
        )
    os.fsync(directory_fd)


def _append_at(directory_fd: int, filename: str, encoded: bytes) -> None:
    flags = (
        os.O_WRONLY | os.O_CREAT | os.O_APPEND
        | getattr(os, "O_NONBLOCK", 0) | os.O_NOFOLLOW
    )
    descriptor = os.open(filename, flags, 0o600, dir_fd=directory_fd)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise OSError("UNSAFE_AUDIT_TARGET")
        os.fchmod(descriptor, 0o600)
        view = memoryview(encoded)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("AUDIT_SHORT_WRITE")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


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
    cycle_id: Optional[str] = None,
    stage: Optional[str] = None,
) -> dict:
    """Append a bounded, hash-chained metadata-only event."""
    if not isinstance(tool_name, str) or not tool_name.strip():
        return {"ok": False, "error": "INVALID_TOOL_NAME"}
    if elapsed_ms is not None and (
        isinstance(elapsed_ms, bool) or not isinstance(elapsed_ms, int) or elapsed_ms < 0
    ):
        elapsed_ms = None

    # Optional bounded metadata; legacy schema-1 records remain valid.
    # No prompts, arguments, or tool outputs belong in the audit trail.
    if cycle_id is not None and (
        not isinstance(cycle_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", cycle_id)
    ):
        return {"ok": False, "error": "INVALID_CYCLE_ID"}
    allowed_stages = {
        "START", "MODEL_REQUEST", "CALL_VALIDATED", "TOOL_EXECUTION",
        "VERIFICATION", "FINAL_RESPONSE", "END",
    }
    if stage is not None and stage not in allowed_stages:
        return {"ok": False, "error": "INVALID_CYCLE_STAGE"}
    if stage is not None and cycle_id is None:
        return {"ok": False, "error": "MISSING_CYCLE_ID"}

    event = {
        "schema": 1,
        "event_id": uuid.uuid4().hex,
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": _enum_code(kind, _ALLOWED_KINDS),
        "tool": _tool_code(tool_name),
        "decision": _enum_code(decision, _ALLOWED_DECISIONS),
        "permission_source": _enum_code(permission_source, _ALLOWED_PERMISSION_SOURCES),
        "authorization_reason": _enum_code(authorization_reason, _ALLOWED_REASONS),
        "outcome": "SUCCESS" if outcome == "SUCCESS" else "FAILED",
        "error_code": _error_code(error_code) if error_code else None,
        "elapsed_ms": elapsed_ms,
    }

    if cycle_id is not None:
        event["cycle_id"] = cycle_id
    if stage is not None:
        event["stage"] = stage

    try:
        target = os.path.abspath(path or _DEFAULT_PATH)
        directory = os.path.dirname(target)
        filename = os.path.basename(target)
        if not filename or filename in {".", ".."} or len(filename) > 128:
            raise OSError("UNSAFE_AUDIT_FILENAME")

        with _LOCK:
            directory_fd = _open_private_directory(directory)
            try:
                state = _read_chain_at(directory_fd, filename)
                if state["legacy"]:
                    _migrate_legacy_at(directory_fd, filename, state["legacy_events"])
                    state = _read_chain_at(directory_fd, filename)
                event["prev_hash"] = state["last_hash"]
                event["event_hash"] = _event_digest(event)
                encoded = (
                    json.dumps(event, ensure_ascii=True, separators=(",", ":"), sort_keys=True)
                    + "\n"
                ).encode("utf-8")
                if len(encoded) > MAX_EVENT_LINE_BYTES or len(encoded) > MAX_JOURNAL_BYTES:
                    raise OSError("AUDIT_EVENT_TOO_LARGE")
                _rotate_if_needed(directory_fd, filename, len(encoded))
                _append_at(directory_fd, filename, encoded)
            finally:
                os.close(directory_fd)
        return {"ok": True, "event_id": event["event_id"]}
    except AuditJournalIntegrityError:
        return {"ok": False, "error": "AUDIT_CHAIN_BROKEN"}
    except Exception as exc:
        return {"ok": False, "error": type(exc).__name__}


def verify_action_audit(path: Optional[str] = None) -> dict:
    """Verify retained event hashes and links without returning event contents."""
    try:
        target = os.path.abspath(path or _DEFAULT_PATH)
        directory = os.path.dirname(target)
        filename = os.path.basename(target)
        with _LOCK:
            directory_fd = _open_private_directory(directory)
            try:
                state = _read_chain_at(directory_fd, filename)
            finally:
                os.close(directory_fd)
        if state["legacy"]:
            return {
                "ok": True,
                "verified": False,
                "legacy_unverified": True,
                "events": state["events"],
                "archives": state["archives"],
            }
        return {
            "ok": True,
            "verified": True,
            "legacy_unverified": False,
            "events": state["events"],
            "archives": state["archives"],
            "history_truncated": state["history_truncated"],
            "last_hash": state["last_hash"],
        }
    except AuditJournalIntegrityError:
        return {"ok": False, "verified": False, "error": "AUDIT_CHAIN_BROKEN"}
    except Exception as exc:
        return {"ok": False, "verified": False, "error": type(exc).__name__}
