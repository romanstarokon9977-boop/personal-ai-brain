#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "${PREFIX:-}" != *"/com.termux/files/usr" ]] || ! command -v pkg >/dev/null 2>&1; then
  printf '%s\n' "Run this installer inside the Termux app." >&2
  exit 1
fi

printf '%s\n' "[1/6] Updating package index and installing core runtime..."
pkg update -y
pkg install -y python git nodejs

printf '%s\n' "[2/6] Checking Python version..."
python - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Personal AI Brain requires Python 3.11 or newer.")
print("Python", sys.version.split()[0], "OK")
PY
node - <<'JS'
const major = Number(process.versions.node.split(".")[0]);
if (!Number.isInteger(major) || major < 20) {
  console.error("Personal AI Brain MCP filesystem server requires Node.js 20 or newer.");
  process.exit(1);
}
console.log("Node.js", process.versions.node, "OK");
JS

printf '%s\n' "[3/6] Installing core Python dependencies..."
python -m pip install --disable-pip-version-check -r "$ROOT/requirements.txt"

printf '%s\n' "[4/6] Installing pinned MCP filesystem dependencies..."
npm ci --prefix "$ROOT/mcp_servers/filesystem"
test -f "$ROOT/mcp_servers/filesystem/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js"

if [[ "${1:-}" == "--with-crypto" ]]; then
  printf '%s\n' "[5/6] Installing optional encrypted-backup support..."
  pkg install -y python-cryptography
  python - <<'PY'
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
print("AES-GCM support: OK")
PY
else
  printf '%s\n' "[5/6] Skipping optional encrypted-backup support."
  printf '%s\n' "Run again with --with-crypto to install Termux python-cryptography."
fi

printf '%s\n' "[6/6] Creating private runtime directories..."
for path in \
  "$HOME/.personal_ai_brain" \
  "$HOME/.personal_ai_brain/memory" \
  "$HOME/.personal_ai_brain/chats" \
  "$HOME/.personal_ai_brain/audit" \
  "$HOME/.personal_ai_brain/restore_transactions" \
  "$HOME/.personal_ai_brain/backups_memory"; do
  if [[ -L "$path" ]]; then
    printf 'Refusing symlinked private runtime path: %s\n' "$path" >&2
    exit 1
  fi
done
mkdir -p \
  "$HOME/.personal_ai_brain/memory" \
  "$HOME/.personal_ai_brain/chats" \
  "$HOME/.personal_ai_brain/audit" \
  "$HOME/.personal_ai_brain/restore_transactions" \
  "$HOME/.personal_ai_brain/backups_memory"
chmod 700 "$HOME/.personal_ai_brain"
for path in "$HOME/.personal_ai_brain"/*; do
  [[ -d "$path" ]] && chmod 700 "$path"
done

python -m py_compile \
  "$ROOT/runtime_storage.py" \
  "$ROOT/brain.py" \
  "$ROOT/mcp_bridge.py" \
  "$ROOT/module_manager.py" \
  "$ROOT/dashboard.py"

printf '\n%s\n' "Installation checks completed."
printf '%s\n' "Project files, existing memory, backups, model files and API credentials were not changed."
printf '%s\n' "Existing shared-storage user data is migrated safely on the next Brain startup."
printf '%s\n' "If shared storage is not available, run termux-setup-storage manually when needed."
printf '%s\n' "Run: python $ROOT/brain.py"
