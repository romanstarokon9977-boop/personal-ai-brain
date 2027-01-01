"""Optional persisted public-prefix cache for managed Qwen3 (Termux).

Never accept messages, user memory, chat history or a live slot as seed input.
Build in a separate authenticated process; restore only from a sealed directory.
This is a performance cache, not a secret store or a defence against same-UID
code execution/root compromise. Any validation failure leaves normal LOCAL intact.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import stat
import subprocess
import tempfile
import time

import requests
import moral_core
import runtime_storage
import terminal_ui

SEED_PORT = 18085
SEED_URL = f"http://127.0.0.1:{SEED_PORT}"
LIVE_URL = "http://127.0.0.1:8085"
CACHE_NAME = "public_prefix.bin"
MANIFEST_NAME = "manifest.json"
MAX_CACHE_BYTES = 256 * 1024 * 1024
VERSION = 1


def public_seed_messages():
    """Only checked-in constants; do not add runtime/profile/owner data."""
    return [
        {"role": "system", "content": moral_core.local_public_prefix()},
        {"role": "user", "content": "Reply OK."},
    ]


def _digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("NOT_REGULAR")
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
        after = os.fstat(stream.fileno())
    signature = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if signature(before) != signature(after) or signature(after) != signature(os.stat(path)):
        raise ValueError("FILE_CHANGED")
    return h.hexdigest()


def _identity(cmd):
    """Hash full model/binary, adjacent shared libraries, config and seed."""
    binary = Path(cmd[0]).resolve(strict=True)
    model = Path(cmd[cmd.index("--model") + 1]).resolve(strict=True)
    libraries = {}
    for directory in (binary.parent, binary.parent.parent / "lib"):
        for item in sorted(directory.glob("lib*.so*")):
            if item.is_file():
                libraries[str(item)] = _digest(item)
    data = {"version": VERSION, "binary": _digest(binary), "model": _digest(model),
            "libraries": libraries, "args": list(cmd),
            "seed": public_seed_messages()}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _private_dir(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("UNSAFE_CACHE_ROOT")


def _sealed_file(path):
    info = path.lstat()
    return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o400)


def _verify(directory, identity):
    """Do not restore unknown, writable, linked, oversized or corrupt files."""
    try:
        info = directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o500):
            return None
        manifest = directory / MANIFEST_NAME
        cache = directory / CACHE_NAME
        if not _sealed_file(manifest) or not _sealed_file(cache):
            return None
        if manifest.stat().st_size > 4096:
            return None
        data = json.loads(manifest.read_text(encoding="utf-8"))
        size = cache.stat().st_size
        if (data.get("version") != VERSION or data.get("identity") != identity
                or not 0 < size <= MAX_CACHE_BYTES or data.get("bytes") != size
                or type(data.get("tokens")) is not int or not 0 < data["tokens"] <= 1024
                or data.get("sha256") != _digest(cache)):
            return None
        return {"directory": directory, "tokens": data["tokens"], "bytes": size}
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def _post(session, url, path, payload, timeout):
    response = session.post(url + path, json=payload, timeout=timeout,
                            allow_redirects=False)
    response.raise_for_status()
    if response.status_code != 200:
        raise ValueError("UNEXPECTED_HTTP")
    result = response.json()
    if not isinstance(result, dict):
        raise ValueError("INVALID_RESPONSE")
    return result


def _stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


def _seed(cmd, directory):
    """Generate in a dedicated process with no access to caller messages."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", SEED_PORT))
    key = secrets.token_hex(32)
    seed_cmd = list(cmd)
    seed_cmd[seed_cmd.index("--port") + 1] = str(SEED_PORT)
    seed_cmd += ["--api-key", key, "--slot-save-path", str(directory) + "/"]
    proc = subprocess.Popen(seed_cmd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                            close_fds=True, umask=0o077)
    try:
        with requests.Session() as session:
            session.trust_env = False
            session.headers["Authorization"] = "Bearer " + key
            for _ in range(120):
                if proc.poll() is not None:
                    raise ValueError("SEED_SERVER_EXITED")
                try:
                    health = session.get(SEED_URL + "/health", timeout=1,
                                         allow_redirects=False)
                    if health.status_code == 200 and health.json().get("status") == "ok":
                        break
                except (requests.RequestException, ValueError, AttributeError):
                    pass
                time.sleep(1)
            else:
                raise ValueError("SEED_HEALTH_TIMEOUT")
            # Require authentication on the generation endpoint before seeding.
            with requests.Session() as unauthenticated:
                unauthenticated.trust_env = False
                rejected = unauthenticated.post(
                    SEED_URL + "/v1/chat/completions",
                    json={"messages": public_seed_messages(), "max_tokens": 1},
                    timeout=5, allow_redirects=False)
                if rejected.status_code not in (401, 403):
                    raise ValueError("SEED_AUTH_NOT_ENFORCED")
            result = _post(session, SEED_URL, "/v1/chat/completions", {
                "messages": public_seed_messages(), "temperature": 0,
                "max_tokens": 1, "stream": False, "cache_prompt": True,
            }, 180)
            prompt_count = result.get("usage", {}).get("prompt_tokens")
            timings = result.get("timings", {})
            if (type(prompt_count) is not int or not 0 < prompt_count <= 1020
                    or timings.get("cache_n") != 0
                    or timings.get("prompt_n") != prompt_count):
                raise ValueError("SEED_PROMPT_NOT_VERIFIED")
            saved = _post(session, SEED_URL, "/slots/0?action=save",
                          {"filename": CACHE_NAME}, 15)
            tokens = saved.get("n_saved")
            size = saved.get("n_written")
            if (saved.get("id_slot") != 0 or saved.get("filename") != CACHE_NAME
                    or type(tokens) is not int or not prompt_count - 1 <= tokens <= prompt_count + 1
                    or type(size) is not int or not 0 < size <= MAX_CACHE_BYTES):
                raise ValueError("SEED_SAVE_NOT_VERIFIED")
            return tokens, size
    finally:
        _stop(proc)


def _create(root, target, identity, cmd):
    # A temporary directory never becomes a restore source until fully sealed.
    temporary = Path(tempfile.mkdtemp(prefix=".seed-", dir=root))
    try:
        tokens, size = _seed(cmd, temporary)
        cache = temporary / CACHE_NAME
        info = cache.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or info.st_size != size):
            raise ValueError("INVALID_SEED_FILE")
        cache.chmod(0o400)
        manifest = temporary / MANIFEST_NAME
        with manifest.open("x", encoding="utf-8") as stream:
            json.dump({"version": VERSION, "identity": identity,
                       "tokens": tokens, "bytes": size, "sha256": _digest(cache)}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        manifest.chmod(0o400)
        temporary.chmod(0o500)
        if _verify(temporary, identity) is None:
            raise ValueError("SEED_INTEGRITY_FAILED")
        # Do not replace a pre-existing path (including a suspicious symlink).
        if target.exists() or target.is_symlink():
            return _verify(target, identity)
        temporary.rename(target)
        return _verify(target, identity)
    finally:
        if temporary.exists():
            # Clean up only this process's own generated files. Never follow links.
            temporary.chmod(0o700)
            for name in (CACHE_NAME, MANIFEST_NAME):
                path = temporary / name
                if path.exists() or path.is_symlink():
                    path.unlink()
            try:
                temporary.rmdir()
            except OSError:
                pass


def prepare_public_cache(cmd):
    """Startup-only optional optimization. Never reads a live slot.

    Fail cold on unsupported options, unexpected environment, damaged cache,
    unsafe permissions, process failures or insufficient disk space.
    """
    if (os.environ.get("BRAIN_LOCAL_KV_CACHE", "1") == "0"
            or not os.environ.get("PREFIX", "").endswith("/com.termux/files/usr")
            or os.getuid() == 0
            or any(key.startswith("LLAMA_ARG_") for key in os.environ)):
        return None
    started = time.monotonic()
    try:
        if (cmd[cmd.index("--port") + 1] != "8085"
                or cmd[cmd.index("--host") + 1] != "127.0.0.1"
                or cmd[cmd.index("--parallel") + 1] != "1"
                or "--slot-save-path" in cmd or "--api-key" in cmd):
            raise ValueError("UNSUPPORTED_CONFIG")
        root = runtime_storage.RUNTIME_ROOT
        _private_dir(root)
        root = root / "local_kv_cache"
        root.mkdir(mode=0o700, exist_ok=True)
        _private_dir(root)
        identity = _identity(cmd)
        target = root / identity
        existing = target.exists() or target.is_symlink()
        if not existing:
            terminal_ui.diagnostic("  [LOCAL_KV] Building public-only seed (one-time computation)...", flush=True)
        result = _verify(target, identity) if existing else _create(root, target, identity, cmd)
        if result is None:
            raise ValueError("CACHE_VALIDATION_FAILED")
        terminal_ui.diagnostic(f"  [LOCAL_KV] {'HIT' if existing else 'BUILT'} tokens={result['tokens']} "
              f"bytes={result['bytes']} prepare_s={time.monotonic()-started:.2f}", flush=True)
        return result
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError,
            requests.RequestException, subprocess.SubprocessError) as error:
        terminal_ui.diagnostic(f"  [LOCAL_KV] SKIP ({type(error).__name__}); normal cold start.", flush=True)
        return None


def restore_public_cache(service, cache):
    """Only restore; the working server never calls save."""
    if service.get("url") != LIVE_URL:
        return False
    try:
        with requests.Session() as session:
            session.trust_env = False
            result = _post(session, LIVE_URL, "/slots/0?action=restore",
                           {"filename": CACHE_NAME}, 10)
        if (result.get("id_slot") != 0 or result.get("filename") != CACHE_NAME
                or result.get("n_restored") != cache["tokens"]
                or result.get("n_read") != cache["bytes"]):
            raise ValueError("RESTORE_NOT_VERIFIED")
        terminal_ui.diagnostic(f"  [LOCAL_KV] RESTORED tokens={result['n_restored']}", flush=True)
        return True
    except (requests.RequestException, OSError, ValueError, AttributeError, KeyError):
        terminal_ui.diagnostic("  [LOCAL_KV] RESTORE_FAILED; normal inference remains available.", flush=True)
        return False
