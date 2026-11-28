"""Crash-recoverable transactional restore for encrypted Brain backups.

A restore is opt-in, validates the complete authenticated archive before writes,
keeps rollback copies in a private local directory, and recovers interrupted
transactions before Brain loads its stores.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
from typing import Optional

from memory.encrypted_backup import (
    EncryptedBackupError,
    _MAX_BUNDLE_BYTES,
    _MAX_HEADER_BYTES,
    _decrypt,
    _read_source,
    _validate_archive,
)

_DEFAULT_TRANSACTION_ROOT = os.path.join(
    os.path.expanduser("~"), ".personal_ai_brain", "restore_transactions"
)
_MAX_JOURNAL_BYTES = 256 * 1024
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_TRANSACTION_ID_RE = re.compile(r"^[0-9a-f]{32}$")


class TransactionalRestoreError(EncryptedBackupError):
    """A coordinated restore was rejected, rolled back, or needs recovery."""


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_regular(path: str, *, missing_ok: bool = False, max_bytes: int = _MAX_BUNDLE_BYTES) -> Optional[bytes]:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = None
    try:
        descriptor = os.open(path, flags)
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > max_bytes:
            raise TransactionalRestoreError("RESTORE_FILE_UNSAFE")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = None
            raw = handle.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise TransactionalRestoreError("RESTORE_FILE_TOO_LARGE")
        return raw
    except FileNotFoundError:
        if missing_ok:
            return None
        raise TransactionalRestoreError("RESTORE_FILE_MISSING")
    except TransactionalRestoreError:
        raise
    except OSError as exc:
        raise TransactionalRestoreError("RESTORE_FILE_UNSAFE") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


_ANDROID_PATH_ALIASES = (
    ("/data/data/com.termux", "/data/user/0/com.termux"),
    ("/storage/emulated/0", "/mnt/runtime/default/emulated/0"),
    ("/storage/emulated/0", "/mnt/user/0/primary"),
)


def _normalize_known_android_path(path: os.PathLike | str) -> str:
    """Resolve only explicitly known Android aliases; reject arbitrary symlinks."""
    absolute = os.path.abspath(os.fspath(path))
    resolved = os.path.realpath(absolute)
    if resolved == absolute:
        return absolute

    for alias, canonical in _ANDROID_PATH_ALIASES:
        if absolute == alias or absolute.startswith(alias + os.sep):
            suffix = absolute[len(alias):]
            if resolved == canonical + suffix:
                return resolved

    raise TransactionalRestoreError("RESTORE_PATH_ALIAS_UNSAFE")


def _safe_target_path(path: os.PathLike | str) -> str:
    target = os.path.abspath(os.fspath(path))
    if os.path.islink(target):
        raise TransactionalRestoreError("RESTORE_TARGET_SYMLINK")
    try:
        parent = _normalize_known_android_path(os.path.dirname(target))
    except TransactionalRestoreError as exc:
        raise TransactionalRestoreError("RESTORE_TARGET_PARENT_UNSAFE") from exc
    if not os.path.isdir(parent):
        raise TransactionalRestoreError("RESTORE_TARGET_PARENT_UNSAFE")
    target = os.path.join(parent, os.path.basename(target))
    if os.path.islink(target):
        raise TransactionalRestoreError("RESTORE_TARGET_SYMLINK")
    return target


def _ensure_private_root(root: str) -> str:
    try:
        absolute = _normalize_known_android_path(root)
    except TransactionalRestoreError as exc:
        raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_UNSAFE") from exc
    parent = os.path.dirname(absolute)
    os.makedirs(parent, mode=0o700, exist_ok=True)
    if os.path.realpath(parent) != parent:
        raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_UNSAFE")
    if os.path.lexists(absolute) and os.path.islink(absolute):
        raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_SYMLINK")
    os.makedirs(absolute, mode=0o700, exist_ok=True)
    metadata = os.lstat(absolute)
    if not stat.S_ISDIR(metadata.st_mode):
        raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_UNSAFE")
    os.chmod(absolute, 0o700)
    return absolute


def _fsync_directory(directory: str) -> None:
    try:
        descriptor = os.open(
            directory,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    except OSError:
        # Some Android/shared filesystems do not support directory fsync.
        pass


def _write_private_file(path: str, raw: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("RESTORE_SHORT_WRITE")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_journal(transaction_dir: str, journal: dict) -> None:
    target = os.path.join(transaction_dir, "journal.json")
    descriptor, temporary = tempfile.mkstemp(prefix=".journal_", dir=transaction_dir)
    try:
        os.fchmod(descriptor, 0o600)
        raw = json.dumps(
            journal, ensure_ascii=True, separators=(",", ":"), sort_keys=True
        ).encode("utf-8")
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        _fsync_directory(transaction_dir)
    except Exception:
        if descriptor not in (-1, None):
            os.close(descriptor)
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _write_stage(path: str, raw: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        os.fchmod(descriptor, 0o600)
        view = memoryview(raw)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise OSError("RESTORE_STAGE_SHORT_WRITE")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _replace_stage(stage_path: str, target_path: str) -> None:
    os.replace(stage_path, target_path)
    _fsync_directory(os.path.dirname(target_path))


def _atomic_replace_target(target_path: str, raw: bytes) -> None:
    parent = os.path.dirname(target_path)
    descriptor, temporary = tempfile.mkstemp(prefix=".pab_restore_rollback_", dir=parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target_path)
        _fsync_directory(parent)
    except Exception:
        if descriptor not in (-1, None):
            os.close(descriptor)
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _remove_stage_if_present(stage_path: str) -> None:
    raw = _read_regular(stage_path, missing_ok=True)
    if raw is not None:
        os.unlink(stage_path)
        _fsync_directory(os.path.dirname(stage_path))


def _validate_journal(journal: object, transaction_id: str, expected_targets: dict) -> dict:
    if (
        not isinstance(journal, dict)
        or type(journal.get("schema_version")) is not int
        or journal.get("schema_version") != 1
        or journal.get("transaction_id") != transaction_id
        or journal.get("status") not in {
            "PREPARED", "APPLYING", "COMMITTED", "ROLLED_BACK", "ROLLBACK_REQUIRED"
        }
        or not isinstance(journal.get("targets"), list)
        or not 2 <= len(journal["targets"]) <= 3
    ):
        raise TransactionalRestoreError("RESTORE_JOURNAL_INVALID")

    seen = set()
    for entry in journal["targets"]:
        if not isinstance(entry, dict):
            raise TransactionalRestoreError("RESTORE_JOURNAL_INVALID")
        label = entry.get("label")
        if label not in expected_targets or label in seen:
            raise TransactionalRestoreError("RESTORE_JOURNAL_TARGET_INVALID")
        seen.add(label)
        target = _safe_target_path(expected_targets[label])
        if entry.get("path") != target or type(entry.get("existed")) is not bool:
            raise TransactionalRestoreError("RESTORE_JOURNAL_TARGET_INVALID")
        before_sha = entry.get("before_sha256")
        after_sha = entry.get("after_sha256")
        if not isinstance(after_sha, str) or not _HASH_RE.fullmatch(after_sha):
            raise TransactionalRestoreError("RESTORE_JOURNAL_HASH_INVALID")
        if entry["existed"]:
            if not isinstance(before_sha, str) or not _HASH_RE.fullmatch(before_sha):
                raise TransactionalRestoreError("RESTORE_JOURNAL_HASH_INVALID")
            before_file = entry.get("before_file")
            if (
                not isinstance(before_file, str)
                or os.path.basename(before_file) != before_file
                or not before_file.startswith("before_")
            ):
                raise TransactionalRestoreError("RESTORE_JOURNAL_BACKUP_INVALID")
        elif before_sha is not None or entry.get("before_file") is not None:
            raise TransactionalRestoreError("RESTORE_JOURNAL_BACKUP_INVALID")

        stage_path = entry.get("stage_path")
        if not isinstance(stage_path, str):
            raise TransactionalRestoreError("RESTORE_JOURNAL_STAGE_INVALID")
        stage_path = os.path.abspath(stage_path)
        if (
            os.path.dirname(stage_path) != os.path.dirname(target)
            or not os.path.basename(stage_path).startswith(
                ".pab_restore_" + transaction_id + "_"
            )
        ):
            raise TransactionalRestoreError("RESTORE_JOURNAL_STAGE_INVALID")
        entry["stage_path"] = stage_path

    return journal


def _load_journal(transaction_dir: str, transaction_id: str, expected_targets: dict) -> dict:
    raw = _read_regular(
        os.path.join(transaction_dir, "journal.json"),
        max_bytes=_MAX_JOURNAL_BYTES,
    )
    try:
        journal = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise TransactionalRestoreError("RESTORE_JOURNAL_INVALID") from exc
    return _validate_journal(journal, transaction_id, expected_targets)


def _remove_transaction_dir(transaction_dir: str, root: str) -> None:
    if (
        os.path.dirname(os.path.abspath(transaction_dir)) != root
        or os.path.islink(transaction_dir)
        or not os.path.isdir(transaction_dir)
    ):
        raise TransactionalRestoreError("RESTORE_TRANSACTION_DIRECTORY_UNSAFE")
    shutil.rmtree(transaction_dir)


def _cleanup_incomplete_transaction(transaction_dir: str, root: str) -> None:
    """Remove pre-journal work only when it cannot have modified live targets."""
    if (
        os.path.dirname(os.path.abspath(transaction_dir)) != root
        or os.path.islink(transaction_dir)
        or not os.path.isdir(transaction_dir)
    ):
        raise TransactionalRestoreError("RESTORE_TRANSACTION_DIRECTORY_UNSAFE")

    for name in os.listdir(transaction_dir):
        if not (
            (name.startswith("before_") and name.endswith(".bin"))
            or name.startswith(".journal_")
        ):
            raise TransactionalRestoreError("RESTORE_INCOMPLETE_TRANSACTION_UNSAFE")
        _read_regular(
            os.path.join(transaction_dir, name),
            max_bytes=_MAX_BUNDLE_BYTES,
        )

    # Live targets are not touched until after the durable journal is installed.
    _remove_transaction_dir(transaction_dir, root)


def _rollback_transaction(transaction_dir: str, journal: dict) -> None:
    for entry in reversed(journal["targets"]):
        target = entry["path"]
        current = _read_regular(target, missing_ok=True)
        current_hash = _sha256(current) if current is not None else None

        if entry["existed"]:
            before_hash = entry["before_sha256"]
            if current_hash == before_hash:
                pass
            elif current_hash == entry["after_sha256"]:
                backup_path = os.path.join(transaction_dir, entry["before_file"])
                backup = _read_regular(backup_path)
                if _sha256(backup) != before_hash:
                    raise TransactionalRestoreError("RESTORE_ROLLBACK_BACKUP_INVALID")
                _atomic_replace_target(target, backup)
            else:
                raise TransactionalRestoreError("RESTORE_ROLLBACK_CONFLICT")
        else:
            if current is None:
                pass
            elif current_hash == entry["after_sha256"]:
                os.unlink(target)
                _fsync_directory(os.path.dirname(target))
            else:
                raise TransactionalRestoreError("RESTORE_ROLLBACK_CONFLICT")

        _remove_stage_if_present(entry["stage_path"])

    journal["status"] = "ROLLED_BACK"
    _write_journal(transaction_dir, journal)


def _expected_targets(memory_file: str, task_file: str, module_state_file: Optional[str]) -> dict:
    result = {
        "memory.json": os.path.abspath(os.fspath(memory_file)),
        "tasks.json": os.path.abspath(os.fspath(task_file)),
    }
    if module_state_file:
        result["module_state.json"] = os.path.abspath(os.fspath(module_state_file))
    return result


def recover_interrupted_restore_transactions(
    memory_file: str,
    task_file: str,
    module_state_file: Optional[str] = None,
    *,
    transaction_root: Optional[str] = None,
) -> dict:
    """Roll back interrupted restores before Brain reads any live store."""
    root = _normalize_known_android_path(transaction_root or _DEFAULT_TRANSACTION_ROOT)
    if not os.path.lexists(root):
        return {"ok": True, "recovered": 0}
    try:
        if os.path.islink(root) or not os.path.isdir(root):
            raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_UNSAFE")
        if os.path.realpath(os.path.dirname(root)) != os.path.dirname(root):
            raise TransactionalRestoreError("RESTORE_TRANSACTION_ROOT_UNSAFE")
        os.chmod(root, 0o700)
        expected = _expected_targets(memory_file, task_file, module_state_file)
        recovered = 0
        for name in sorted(os.listdir(root)):
            if not _TRANSACTION_ID_RE.fullmatch(name):
                raise TransactionalRestoreError("RESTORE_TRANSACTION_ENTRY_INVALID")
            transaction_dir = os.path.join(root, name)
            if os.path.islink(transaction_dir) or not os.path.isdir(transaction_dir):
                raise TransactionalRestoreError("RESTORE_TRANSACTION_ENTRY_INVALID")
            journal_path = os.path.join(transaction_dir, "journal.json")
            if not os.path.lexists(journal_path):
                _cleanup_incomplete_transaction(transaction_dir, root)
                recovered += 1
                continue
            journal = _load_journal(transaction_dir, name, expected)
            status = journal["status"]
            if status in {"COMMITTED", "ROLLED_BACK"}:
                _remove_transaction_dir(transaction_dir, root)
                continue
            _rollback_transaction(transaction_dir, journal)
            _remove_transaction_dir(transaction_dir, root)
            recovered += 1
        return {"ok": True, "recovered": recovered}
    except Exception:
        return {"ok": False, "error": "RESTORE_RECOVERY_FAILED"}


def restore_encrypted_backup_transactionally(
    encrypted_file: str,
    passphrase: str,
    memory_file: str,
    task_file: str,
    module_state_file: Optional[str] = None,
    *,
    confirmed: bool = False,
    transaction_root: Optional[str] = None,
) -> dict:
    """Restore authenticated stores as one recoverable transaction."""
    if confirmed is not True:
        raise TransactionalRestoreError("RESTORE_CONFIRMATION_REQUIRED")

    expected = _expected_targets(memory_file, task_file, module_state_file)
    recovery = recover_interrupted_restore_transactions(
        memory_file, task_file, module_state_file, transaction_root=transaction_root
    )
    if not recovery.get("ok"):
        raise TransactionalRestoreError("RESTORE_RECOVERY_REQUIRED")

    encrypted = _read_source(
        encrypted_file,
        "ENCRYPTED_BACKUP",
        max_bytes=_MAX_BUNDLE_BYTES + _MAX_HEADER_BYTES + 32,
    )
    archive = _validate_archive(_decrypt(encrypted, passphrase))
    files = archive["files"]
    if "module_state.json" in files and not module_state_file:
        raise TransactionalRestoreError("MODULE_STATE_TARGET_REQUIRED")

    restore_files = {
        "memory.json": files["memory.json"],
        "tasks.json": files["tasks.json"],
    }
    if "module_state.json" in files:
        restore_files["module_state.json"] = files["module_state.json"]

    targets = {}
    for label in restore_files:
        targets[label] = _safe_target_path(expected[label])
    if len(set(targets.values())) != len(targets):
        raise TransactionalRestoreError("RESTORE_TARGET_COLLISION")

    root = _ensure_private_root(transaction_root or _DEFAULT_TRANSACTION_ROOT)
    transaction_id = uuid.uuid4().hex
    transaction_dir = os.path.join(root, transaction_id)
    os.mkdir(transaction_dir, 0o700)
    os.chmod(transaction_dir, 0o700)

    entries = []
    journal_written = False
    journal = {
        "schema_version": 1,
        "transaction_id": transaction_id,
        "status": "PREPARED",
        "applied": [],
        "targets": entries,
    }

    try:
        for label, target in targets.items():
            before = _read_regular(target, missing_ok=True)
            before_file = None
            before_hash = None
            if before is not None:
                before_file = "before_" + label.replace(".", "_") + ".bin"
                before_hash = _sha256(before)
                _write_private_file(os.path.join(transaction_dir, before_file), before)

            entry = {
                "label": label,
                "path": target,
                "existed": before is not None,
                "before_file": before_file,
                "before_sha256": before_hash,
                "after_sha256": _sha256(restore_files[label]),
                "stage_path": os.path.join(
                    os.path.dirname(target),
                    ".pab_restore_" + transaction_id + "_" + label.replace(".", "_") + ".tmp",
                ),
            }
            entries.append(entry)

        _write_journal(transaction_dir, journal)
        journal_written = True

        for entry in entries:
            _write_stage(entry["stage_path"], restore_files[entry["label"]])

        for entry in entries:
            _replace_stage(entry["stage_path"], entry["path"])
            restored = _read_regular(entry["path"])
            if _sha256(restored) != entry["after_sha256"]:
                raise TransactionalRestoreError("RESTORE_TARGET_VERIFY_FAILED")
            journal["status"] = "APPLYING"
            journal["applied"].append(entry["label"])
            _write_journal(transaction_dir, journal)

        journal["status"] = "COMMITTED"
        _write_journal(transaction_dir, journal)
    except Exception as exc:
        if journal_written:
            try:
                _rollback_transaction(transaction_dir, journal)
            except Exception as rollback_error:
                journal["status"] = "ROLLBACK_REQUIRED"
                try:
                    _write_journal(transaction_dir, journal)
                except Exception:
                    pass
                raise TransactionalRestoreError("RESTORE_ROLLBACK_REQUIRED") from rollback_error
            try:
                _remove_transaction_dir(transaction_dir, root)
            except Exception:
                pass
            raise TransactionalRestoreError("RESTORE_FAILED_ROLLED_BACK") from exc
        try:
            _remove_transaction_dir(transaction_dir, root)
        except Exception:
            pass
        raise TransactionalRestoreError("RESTORE_PREPARATION_FAILED") from exc

    try:
        _remove_transaction_dir(transaction_dir, root)
    except Exception:
        pass

    return {
        "ok": True,
        "restored_files": sorted(restore_files),
        "recovered_interrupted_transactions": recovery.get("recovered", 0),
        "live_stores_modified": True,
    }
