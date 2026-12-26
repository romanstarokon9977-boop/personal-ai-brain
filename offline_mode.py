"""Explicit session-scoped offline policy (application guard, not OS firewall)."""
import ipaddress
import os
import shutil
import sys
from urllib.parse import urlsplit

LOCAL_PORTS = frozenset({8085, 8088, 18085})
LOCAL_TOOLS = frozenset({
    "read_file", "write_file", "file_search", "directory_list", "read_pdf",
    "read_docx", "git_inspect", "memory_audit", "tool_catalog", "propose_tool",
    "self_improvement_report", "record_answer_feedback", "solution_library",
    "module_improvement", "self_inspection",
})
_enabled = False
_installed = False
_blocked = 0


class OfflineBlocked(PermissionError):
    pass


def is_enabled():
    return _enabled


def status():
    return {"enabled": _enabled, "blocked_operations": _blocked,
            "scope": "brain_application"}


def command_intent(text):
    # Exact direct-input commands, never a model-generated substring.
    text = " ".join(str(text).strip().lower().split()).rstrip(".!?")
    if text in {"offline on", "режим offline", "включи offline",
                "включи автономный режим", "включи режим offline",
                "включи офлайн режим", "включи офлайн-режим"}:
        return "on"
    if text in {"offline off", "выключи offline", "выключи автономный режим",
                "выключи режим offline", "выключи офлайн-режим", "режим online"}:
        return "off"
    if text in {"offline status", "статус offline", "статус автономного режима",
                "включён ли автономный режим", "включен ли автономный режим"}:
        return "status"
    return None


def _deny():
    global _blocked
    _blocked += 1
    raise OfflineBlocked("OFFLINE_NETWORK_OR_PROCESS_BLOCKED")


def _loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except (ValueError, TypeError):
        return False


def _local_address(address):
    return (isinstance(address, tuple) and len(address) >= 2
            and _loopback(address[0]) and address[1] in LOCAL_PORTS)


def local_url(url):
    try:
        parts = urlsplit(url)
        return (parts.scheme == "http" and _loopback(parts.hostname)
                and parts.port in LOCAL_PORTS and parts.username is None
                and parts.password is None)
    except (TypeError, ValueError):
        return False


def _same_executable(executable, expected):
    try:
        path = os.fsdecode(executable)
        resolved = path if os.path.isabs(path) else shutil.which(path)
        return bool(expected and resolved) and os.path.realpath(resolved) == os.path.realpath(expected)
    except (TypeError, ValueError, OSError):
        return False


def _allowed_child(executable, argv, env=None):
    if not isinstance(argv, (tuple, list)) or not argv:
        return False
    argv = list(argv)
    if _same_executable(executable, shutil.which("ps")):
        return argv in (["ps", "aux"], ["ps", "-ef"])
    if _same_executable(executable, shutil.which("git")):
        # Match the existing fixed read-only Git adapter, not arbitrary Git.
        import git_readonly
        prefix = ["git", "--no-pager", "--no-optional-locks", "-c",
                  "core.fsmonitor=false", "-C", os.path.realpath(git_readonly.REPO_ROOT)]
        # Even a read-only Git command can lazy-fetch objects in a partial clone.
        return (argv[:len(prefix)] == prefix
                and argv[len(prefix):] in list(git_readonly.COMMANDS.values())
                and isinstance(env, dict)
                and env.get("GIT_NO_LAZY_FETCH") == "1"
                and env.get("GIT_ALLOW_PROTOCOL") == "")
    llama = os.path.expanduser("~/llama.cpp/build/bin/llama-server")
    if not _same_executable(executable, llama) or len(argv) % 2 != 1:
        return False
    pairs = list(zip(argv[1::2], argv[2::2]))
    options = dict(pairs)
    allowed = {"--model", "--host", "--port", "--ctx-size", "--threads",
               "--parallel", "--flash-attn", "--n-gpu-layers", "--slot-save-path", "--api-key"}
    if len(options) != len(pairs) or not set(options) <= allowed:
        return False
    model = options.get("--model", "")
    return (isinstance(model, str) and os.path.isabs(model)
            and model.endswith(".gguf") and os.path.isfile(model)
            and options.get("--host") == "127.0.0.1"
            and options.get("--port") in {str(p) for p in LOCAL_PORTS}
            and options.get("--parallel") == "1"
            and options.get("--n-gpu-layers") == "0")


def _audit(event, args):
    if not _enabled:
        return
    if event in {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"}:
        if not _loopback(args[0]):
            _deny()
    elif event == "socket.getnameinfo":
        if not _local_address(args[0]):
            _deny()
    elif event in {"socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg"}:
        if not _local_address(args[1]):
            _deny()
    elif event == "subprocess.Popen":
        if not _allowed_child(args[0], args[1], args[3]):
            _deny()
    elif event in {"os.system", "os.exec", "os.posix_spawn", "os.spawn",
                   "os.fork", "os.forkpty"}:
        _deny()


def enable():
    global _enabled, _installed
    if not _installed:
        import requests
        original_send = requests.Session.send

        def guarded_send(session, request, **kwargs):
            if _enabled:
                if not local_url(request.url):
                    _deny()
                # No environment or caller proxy can carry LOCAL HTTP outward.
                kwargs["proxies"] = {}
            return original_send(session, request, **kwargs)

        sys.addaudithook(_audit)
        # CPython may silently decline registration if an existing hook rejects it.
        # Verify this hook using a synthetic audit event, without DNS/network I/O.
        _enabled = True
        try:
            sys.audit("socket.getaddrinfo", "offline-probe.invalid", 0, 0, 0, 0)
        except OfflineBlocked:
            global _blocked
            _blocked -= 1  # self-check is not a user operation
        else:
            _enabled = False
            raise RuntimeError("OFFLINE_AUDIT_HOOK_UNAVAILABLE")
        requests.Session.send = guarded_send
        _installed = True
    _enabled = True


def disable():
    global _enabled
    _enabled = False


def tool_allowed(name):
    return not _enabled or name in LOCAL_TOOLS
