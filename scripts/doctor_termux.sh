#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v python >/dev/null 2>&1; then
  printf '%s\n' "Python is not installed. Run scripts/install_termux.sh first." >&2
  exit 1
fi

python - "$ROOT" <<'PY'
import importlib.util
import os
import pathlib
import platform
import shutil
import socket
import stat
import sys

root = pathlib.Path(sys.argv[1])
print("Personal AI Brain — Termux diagnostics")
print("Python:", sys.version.split()[0], "OK" if sys.version_info >= (3, 11) else "TOO OLD")
print("Architecture:", platform.machine())
print("requests:", "available" if importlib.util.find_spec("requests") else "MISSING")
print("cryptography:", "available" if importlib.util.find_spec("cryptography") else "optional package not installed")
print("Node.js:", "available" if shutil.which("node") else "MISSING")
print("Git:", "available" if shutil.which("git") else "MISSING")
print("MCP filesystem server:", "available" if (root / "mcp_servers/filesystem/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js").is_file() else "MISSING")
print("OpenRouter key:", "configured" if os.environ.get("OPENROUTER_API_KEY") else "not set")
print("Gemini key:", "configured" if os.environ.get("GEMINI_API_KEY") else "not set")

for name in ("audit", "restore_transactions"):
    path = pathlib.Path.home() / ".personal_ai_brain" / name
    if path.is_symlink():
        print(f"{name}: WARNING: symlink")
        continue
    if not path.exists():
        print(f"{name}: not created")
        continue
    mode = stat.S_IMODE(path.stat().st_mode)
    print(f"{name} permissions:", oct(mode), "OK" if mode & 0o077 == 0 else "WARNING: too broad")

memory = pathlib.Path("/storage/emulated/0/Documents/AI_Brain/brain_memory.json")
print("Canonical memory file:", "present" if memory.is_file() else "not found")
if memory.exists():
    print("Canonical memory file readable:", "yes" if os.access(memory, os.R_OK) else "no")
    print("Storage privacy: WARNING — Android shared storage; other apps with broad or user-granted access may read it.")

for port in (8085, 8088, 8090):
    probe = socket.socket()
    probe.settimeout(0.25)
    try:
        active = probe.connect_ex(("127.0.0.1", port)) == 0
    finally:
        probe.close()
    print(f"Local port {port}:", "responding" if active else "not responding")

print("Project root:", "present" if (root / "brain.py").is_file() else "INVALID")
print("Diagnostics do not read or print memory contents, tokens, or API-key values.")
PY
