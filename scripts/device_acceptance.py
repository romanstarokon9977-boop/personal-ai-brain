#!/usr/bin/env python3
"""On-device acceptance checks; reads no memory content or credential values."""
from __future__ import annotations

import argparse
import hashlib
import tempfile
import importlib.util
import os
import pathlib
import platform
import socket
import stat
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RUNTIME_ROOT = pathlib.Path.home() / ".personal_ai_brain"
MEMORY_FILE = RUNTIME_ROOT / "memory" / "brain_memory.json"
LEGACY_SHARED_ROOT = pathlib.Path("/storage/emulated/0/Documents/AI_Brain")


def report(label: str, status: str, detail: str = "") -> bool:
    suffix = f" — {detail}" if detail else ""
    print(f"[{status}] {label}{suffix}")
    return status == "FAIL"


def check_dashboard_privacy() -> bool:
    try:
        from dashboard import build_dashboard_snapshot, render_dashboard

        snapshot = build_dashboard_snapshot(
            router_state={
                "active_model": "sk-or-v1-123456789012345678901234",
                "active_provider": "OpenRouter",
                "models": ["model-a"],
            },
            memory_status={
                "total": 1,
                "categories": {"facts": 1, "PRIVATE_PERSONAL_CATEGORY": 999},
            },
            tasks=[{"status": "pending", "priority": "normal", "title": "PRIVATE_TASK_TITLE"}],
            tools=["read_file"],
            enabled_tool_names={"read_file"},
            local_processes=["/storage/emulated/0/private/model.gguf", "qwen25_3b"],
            mcp_alive=True,
        )
        rendered = render_dashboard(snapshot)
        forbidden = (
            "sk-or-v1-", "PRIVATE_PERSONAL_CATEGORY", "PRIVATE_TASK_TITLE",
            "/storage/emulated/0",
        )
        if any(value in rendered for value in forbidden):
            return report("dashboard privacy sanitization", "FAIL", "private marker escaped")
        return report("dashboard privacy sanitization", "PASS")
    except Exception as exc:
        return report("dashboard privacy sanitization", "FAIL", type(exc).__name__)


def audit_fingerprint() -> dict:
    """Compare retained journal files without displaying their contents."""
    directory = RUNTIME_ROOT / "audit"
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(directory.glob("actions.jsonl*"))
        if path.is_file() and not path.is_symlink()
    }


def run_tests() -> bool:
    before = audit_fingerprint()
    # Redirect the default journal before importing any test modules.
    # Explicit temporary paths used by individual tests remain supported.
    runner = (
        "import sys, unittest, action_audit; "
        "action_audit._DEFAULT_PATH = sys.argv[1]; "
        "unittest.main(module=None, argv=['unittest', 'discover'])"
    )
    try:
        with tempfile.TemporaryDirectory(prefix="pab-acceptance-") as directory:
            result = subprocess.run(
                [sys.executable, "-c", runner, str(pathlib.Path(directory) / "actions.jsonl")],
                cwd=str(ROOT),
                text=True,
                capture_output=True,
                timeout=600,
            )
    finally:
        unchanged = before == audit_fingerprint()
        report("working audit unchanged by tests", "PASS" if unchanged else "FAIL")
    if not unchanged:
        return True
    if result.returncode == 0:
        tail = (result.stderr or result.stdout).strip().splitlines()
        summary = tail[-1] if tail else "suite passed"
        return report("unittest discovery", "PASS", summary)
    output = (result.stdout + "\n" + result.stderr).strip().splitlines()
    for line in output[-40:]:
        print(line)
    return report("unittest discovery", "FAIL", f"exit={result.returncode}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--require-main", action="store_true")
    args = parser.parse_args()

    failures = []
    print("Personal AI Brain — on-device acceptance")
    failures.append(report(
        "Python version",
        "PASS" if sys.version_info >= (3, 11) else "FAIL",
        sys.version.split()[0],
    ))
    failures.append(report(
        "Android architecture",
        "PASS" if platform.machine() in {"aarch64", "arm64"} else "WARN",
        platform.machine(),
    ))
    failures.append(report(
        "requests dependency",
        "PASS" if importlib.util.find_spec("requests") else "FAIL",
    ))
    failures.append(report(
        "MCP filesystem package",
        "PASS" if (ROOT / "mcp_servers/filesystem/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js").is_file() else "FAIL",
    ))
    failures.append(report(
        "cryptography",
        "PASS" if importlib.util.find_spec("cryptography") else "WARN",
        "optional encrypted backup support",
    ))

    for name in ("audit", "restore_transactions"):
        path = RUNTIME_ROOT / name
        if path.is_symlink():
            failures.append(report(name + " directory", "FAIL", "symlink"))
        elif path.exists():
            mode = stat.S_IMODE(path.stat().st_mode)
            failures.append(report(
                name + " permissions",
                "PASS" if mode & 0o077 == 0 else "FAIL",
                oct(mode),
            ))
        else:
            failures.append(report(name + " directory", "WARN", "not created"))

    if MEMORY_FILE.is_file() and not MEMORY_FILE.is_symlink():
        mode = stat.S_IMODE(MEMORY_FILE.stat().st_mode)
        failures.append(report(
            "private canonical memory file",
            "PASS" if os.access(MEMORY_FILE, os.R_OK) and mode & 0o077 == 0 else "FAIL",
            oct(mode),
        ))
        failures.append(report("memory storage isolation", "PASS", "stored under Termux private home"))
    else:
        failures.append(report("private canonical memory file", "WARN", "not created yet"))

    legacy_sensitive = (
        LEGACY_SHARED_ROOT / "brain_memory.json",
        LEGACY_SHARED_ROOT / "brain_memory_candidates.json",
        LEGACY_SHARED_ROOT / "chats",
        ROOT / "tasks.json",
        ROOT / "module_state.json",
    )
    legacy_remaining = any(path.exists() or path.is_symlink() for path in legacy_sensitive)
    failures.append(report(
        "shared-storage data migration",
        "FAIL" if legacy_remaining else "PASS",
        "legacy user data remains in shared storage" if legacy_remaining else "no legacy user stores found",
    ))

    print("[INFO] legacy embedding endpoint 8090 — deprecated; excluded from active-service acceptance")
    for port in (8085, 8088):
        probe = socket.socket()
        probe.settimeout(0.2)
        try:
            active = probe.connect_ex(("127.0.0.1", port)) == 0
        finally:
            probe.close()
        report(
            f"local service port {port}",
            "PASS" if active else "WARN",
            "responding" if active else "not responding",
        )

    for variable, label in (
        ("OPENROUTER_API_KEY", "OpenRouter credential"),
        ("GEMINI_API_KEY", "Gemini credential"),
    ):
        report(
            label,
            "PASS" if os.environ.get(variable) else "WARN",
            "configured; value not displayed" if os.environ.get(variable) else "not set in environment",
        )

    failures.append(check_dashboard_privacy())

    try:
        from action_audit import verify_action_audit
        audit = verify_action_audit()
        failures.append(report(
            "action audit integrity",
            "PASS" if audit.get("ok") and audit.get("verified") else "WARN" if audit.get("legacy_unverified") else "FAIL",
            f"events={audit.get('events', 0)}" if audit.get("ok") else audit.get("error", "invalid"),
        ))
    except Exception as exc:
        failures.append(report("action audit integrity", "FAIL", type(exc).__name__))

    if args.require_main:
        branch = subprocess.run(
            ["git", "branch", "--show-current"], cwd=str(ROOT),
            text=True, capture_output=True,
        )
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=str(ROOT),
            text=True, capture_output=True,
        )
        failures.append(report(
            "Git branch",
            "PASS" if branch.returncode == 0 and branch.stdout.strip() == "main" else "FAIL",
            branch.stdout.strip() or "unknown",
        ))
        failures.append(report(
            "Git working tree",
            "PASS" if status.returncode == 0 and not status.stdout.strip() else "FAIL",
            "clean" if status.returncode == 0 and not status.stdout.strip() else "changes present",
        ))

    if not args.skip_tests:
        failures.append(run_tests())

    failed = any(failures)
    print("\nRESULT:", "FAIL — fix the reported blockers" if failed else "PASS — review warnings before release")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
