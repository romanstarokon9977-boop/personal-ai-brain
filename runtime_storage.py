"""Private Termux runtime storage and verified legacy-data migration.

All persisted user data is kept below ~/.personal_ai_brain. Legacy Android
shared-storage files are copied into private storage, byte-verified, and only
then removed from shared storage. Conflicts and unsafe filesystem objects fail
closed; rerunning after interruption is safe.
"""
from __future__ import annotations

import hashlib
import os
import pathlib
import shutil
import stat
import tempfile

RUNTIME_ROOT = pathlib.Path.home() / ".personal_ai_brain"
MEMORY_DIR = RUNTIME_ROOT / "memory"
MEMORY_FILE = MEMORY_DIR / "brain_memory.json"
CANDIDATES_FILE = MEMORY_DIR / "brain_memory_candidates.json"
CHATS_DIR = RUNTIME_ROOT / "chats"
TASKS_FILE = RUNTIME_ROOT / "tasks.json"
MODULE_STATE_FILE = RUNTIME_ROOT / "module_state.json"
LEGACY_SHARED_ROOT = pathlib.Path("/storage/emulated/0/Documents/AI_Brain")


class RuntimeStorageError(RuntimeError):
    """Raised when private storage cannot be established safely."""


def _sha256_file(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(str(path), flags)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeStorageError("RUNTIME_SOURCE_NOT_REGULAR")
        if info.st_nlink != 1:
            raise RuntimeStorageError("RUNTIME_FILE_HARDLINK_UNSAFE")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    finally:
        if descriptor != -1:
            os.close(descriptor)
    return digest.hexdigest()


def _ensure_private_directory(path: pathlib.Path) -> None:
    if path.is_symlink():
        raise RuntimeStorageError("RUNTIME_DIRECTORY_SYMLINK")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise RuntimeStorageError("RUNTIME_DIRECTORY_UNSAFE")
    path.chmod(0o700)
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise RuntimeStorageError("RUNTIME_DIRECTORY_PERMISSIONS")


def _ensure_private_parent_chain(path: pathlib.Path, boundary: pathlib.Path) -> None:
    """Create and validate every destination directory below the private root."""
    path = pathlib.Path(os.path.abspath(path))
    boundary = pathlib.Path(os.path.abspath(boundary))
    if not path.is_relative_to(boundary):
        raise RuntimeStorageError("RUNTIME_TARGET_OUTSIDE_PRIVATE_ROOT")
    _ensure_private_directory(boundary)
    current = boundary
    for part in path.relative_to(boundary).parts:
        current = current / part
        _ensure_private_directory(current)


def _atomic_private_copy(source: pathlib.Path, target: pathlib.Path) -> None:
    if source.is_symlink():
        raise RuntimeStorageError("RUNTIME_SOURCE_SYMLINK")
    source_info = source.lstat()
    if not stat.S_ISREG(source_info.st_mode):
        raise RuntimeStorageError("RUNTIME_SOURCE_NOT_REGULAR")
    if source_info.st_nlink != 1:
        raise RuntimeStorageError("RUNTIME_FILE_HARDLINK_UNSAFE")
    if target.is_symlink():
        raise RuntimeStorageError("RUNTIME_TARGET_SYMLINK")
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _ensure_private_directory(target.parent)

    source_hash = _sha256_file(source)
    if target.exists():
        if not target.is_file() or _sha256_file(target) != source_hash:
            raise RuntimeStorageError("RUNTIME_MIGRATION_CONFLICT")
        target.chmod(0o600)
    else:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".runtime_migrate_", dir=str(target.parent)
        )
        temporary = pathlib.Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
            source_flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
            source_descriptor = os.open(str(source), source_flags)
            try:
                source_info = os.fstat(source_descriptor)
                if not stat.S_ISREG(source_info.st_mode):
                    raise RuntimeStorageError("RUNTIME_SOURCE_NOT_REGULAR")
                if (source_info.st_dev, source_info.st_ino) != (source.lstat().st_dev, source.lstat().st_ino):
                    raise RuntimeStorageError("RUNTIME_SOURCE_CHANGED")
                if source_info.st_nlink != 1:
                    raise RuntimeStorageError("RUNTIME_FILE_HARDLINK_UNSAFE")
                with os.fdopen(descriptor, "wb") as output, os.fdopen(source_descriptor, "rb") as input_file:
                    descriptor = -1
                    source_descriptor = -1
                    shutil.copyfileobj(input_file, output, length=1024 * 1024)
                    output.flush()
                    os.fsync(output.fileno())
            finally:
                if source_descriptor != -1:
                    os.close(source_descriptor)
            if _sha256_file(temporary) != source_hash:
                raise RuntimeStorageError("RUNTIME_MIGRATION_VERIFY_FAILED")
            os.replace(str(temporary), str(target))
            target.chmod(0o600)
            if _sha256_file(target) != source_hash:
                raise RuntimeStorageError("RUNTIME_MIGRATION_VERIFY_FAILED")
        except Exception:
            if descriptor != -1:
                try:
                    os.close(descriptor)
                except OSError:
                    pass
            try:
                temporary.unlink()
            except OSError:
                pass
            raise

    # The private copy is verified before the shared-storage source is removed.
    if _sha256_file(target) != source_hash:
        raise RuntimeStorageError("RUNTIME_MIGRATION_VERIFY_FAILED")
    current_info = source.lstat()
    if (current_info.st_dev, current_info.st_ino) != (source_info.st_dev, source_info.st_ino):
        raise RuntimeStorageError("RUNTIME_SOURCE_CHANGED")
    if _sha256_file(source) != source_hash:
        raise RuntimeStorageError("RUNTIME_SOURCE_CHANGED")
    source.unlink()


def _directory_files(source_root: pathlib.Path) -> list[pathlib.Path]:
    if source_root.is_symlink():
        raise RuntimeStorageError("RUNTIME_SOURCE_SYMLINK")
    if not source_root.exists():
        return []
    if not source_root.is_dir():
        raise RuntimeStorageError("RUNTIME_SOURCE_NOT_DIRECTORY")
    files: list[pathlib.Path] = []
    for current, dirs, names in os.walk(source_root, topdown=True, followlinks=False):
        current_path = pathlib.Path(current)
        for name in list(dirs):
            candidate = current_path / name
            if candidate.is_symlink():
                raise RuntimeStorageError("RUNTIME_SOURCE_SYMLINK")
            if not candidate.is_dir():
                raise RuntimeStorageError("RUNTIME_SOURCE_NOT_DIRECTORY")
        for name in names:
            candidate = current_path / name
            if candidate.is_symlink():
                raise RuntimeStorageError("RUNTIME_SOURCE_SYMLINK")
            if not candidate.is_file():
                raise RuntimeStorageError("RUNTIME_SOURCE_UNSAFE_ENTRY")
            files.append(candidate)
    return files


def _migrate_directory(source_root: pathlib.Path, target_root: pathlib.Path) -> int:
    files = _directory_files(source_root)
    if not files:
        if source_root.exists():
            for current, dirs, names in os.walk(source_root, topdown=False, followlinks=False):
                try:
                    pathlib.Path(current).rmdir()
                except OSError:
                    pass
        return 0

    # Preflight every target before changing either tree.
    plans = []
    for source in files:
        relative = source.relative_to(source_root)
        target = target_root / relative
        _ensure_private_parent_chain(target.parent, target_root)
        if target.is_symlink():
            raise RuntimeStorageError("RUNTIME_TARGET_SYMLINK")
        if target.exists():
            if not target.is_file() or _sha256_file(target) != _sha256_file(source):
                raise RuntimeStorageError("RUNTIME_MIGRATION_CONFLICT")
        plans.append((source, target))

    for source, target in plans:
        _atomic_private_copy(source, target)

    # Remove only empty legacy directories; never recursively delete unknown data.
    for current, dirs, names in os.walk(source_root, topdown=False, followlinks=False):
        path = pathlib.Path(current)
        if not names:
            try:
                path.rmdir()
            except OSError:
                pass
    return len(plans)


def _harden_private_file(path: pathlib.Path) -> None:
    if path.is_symlink():
        raise RuntimeStorageError("RUNTIME_TARGET_SYMLINK")
    if not path.exists():
        return
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise RuntimeStorageError("RUNTIME_TARGET_NOT_REGULAR")
    if info.st_nlink != 1:
        raise RuntimeStorageError("RUNTIME_FILE_HARDLINK_UNSAFE")
    path.chmod(0o600)


def _harden_private_chat_tree(chats_root: pathlib.Path) -> None:
    for current, dirs, names in os.walk(chats_root, topdown=True, followlinks=False):
        directory = pathlib.Path(current)
        _ensure_private_directory(directory)
        for name in dirs:
            candidate = directory / name
            if candidate.is_symlink():
                raise RuntimeStorageError("RUNTIME_TARGET_SYMLINK")
        for name in names:
            _harden_private_file(directory / name)


def migrate_legacy_runtime_data(
    *, runtime_root: pathlib.Path | str = RUNTIME_ROOT,
    project_root: pathlib.Path | str | None = None,
    legacy_root: pathlib.Path | str = LEGACY_SHARED_ROOT,
) -> dict:
    """Move known legacy stores to private storage, preserving fail-closed semantics."""
    root = pathlib.Path(runtime_root).expanduser()
    project = pathlib.Path(project_root).expanduser() if project_root else pathlib.Path(__file__).resolve().parent
    legacy = pathlib.Path(legacy_root)

    _ensure_private_directory(root)
    for name in ("memory", "chats", "audit", "restore_transactions"):
        _ensure_private_directory(root / name)

    moved_files = 0
    file_pairs = (
        (legacy / "brain_memory.json", root / "memory" / "brain_memory.json"),
        (legacy / "brain_memory_candidates.json", root / "memory" / "brain_memory_candidates.json"),
        (project / "tasks.json", root / "tasks.json"),
        (project / "module_state.json", root / "module_state.json"),
    )
    for source, target in file_pairs:
        if source.exists() or source.is_symlink():
            _atomic_private_copy(source, target)
            moved_files += 1

    moved_files += _migrate_directory(legacy / "chats", root / "chats")

    for target in (
        root / "memory" / "brain_memory.json",
        root / "memory" / "brain_memory_candidates.json",
        root / "tasks.json",
        root / "module_state.json",
    ):
        _harden_private_file(target)
    _harden_private_chat_tree(root / "chats")

    return {
        "ok": True,
        "runtime_root": str(root),
        "migrated_files": moved_files,
        "shared_legacy_remaining": any(
            (legacy / name).exists()
            for name in ("brain_memory.json", "brain_memory_candidates.json", "chats")
        ) or any(
            (project / name).exists() or (project / name).is_symlink()
            for name in ("tasks.json", "module_state.json")
        ),
    }


def ensure_private_runtime_storage(
    *, project_root: pathlib.Path | str | None = None,
) -> dict:
    """Prepare private directories and migrate known legacy data on Termux startup."""
    try:
        result = migrate_legacy_runtime_data(project_root=project_root)
        if result.get("shared_legacy_remaining"):
            raise RuntimeStorageError("RUNTIME_LEGACY_DATA_REMAINS")
        return result
    except RuntimeStorageError:
        raise
    except Exception as exc:
        raise RuntimeStorageError("RUNTIME_STORAGE_MIGRATION_FAILED") from exc
