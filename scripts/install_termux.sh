#!/data/data/com.termux/files/usr/bin/bash
set -Eeuo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

if [[ "\${PREFIX:-}" != *"/com.termux/files/usr" ]] || ! command -v pkg >/dev/null 2>&1; then
  printf '%s\n' "Run this installer inside the Termux app." >&2
  exit 1
fi

printf '%s\n' "[1/5] Updating package index and installing core runtime..."
pkg update -y
pkg install -y python git nodejs

printf '%s\n' "[2/5] Checking Python version..."
python - <<'PY'
import sys
if sys.version_info < (3, 11):
    raise SystemExit("Personal AI Brain requires Python 3.11 or newer.")
print("Python", sys.version.split()[0], "OK")
PY

printf '%s\n' "[3/5] Installing core Python dependencies..."
python -m pip install --disable-pip-version-check -r "$ROOT/requirements.txt"

if [[ "\${1:-}" == "--with-crypto" ]]; then
  printf '%s\n' "[4/5] Installing optional encrypted-backup build dependencies..."
  pkg install -y rust clang pkg-config openssl libffi
  python -m pip install --disable-pip-version-check -r "$ROOT/requirements-crypto.txt"
else
  printf '%s\n' "[4/5] Skipping optional cryptography build."
  printf '%s\n' "Run again with --with-crypto to enable encrypted backup/restore."
fi

printf '%s\n' "[5/5] Creating private runtime directories..."
for path in \
  "$HOME/.personal_ai_brain" \
  "$HOME/.personal_ai_brain/audit" \
  "$HOME/.personal_ai_brain/restore_transactions"; do
  if [[ -L "$path" ]]; then
    printf 'Refusing symlinked private runtime path: %s\n' "$path" >&2
    exit 1
  fi
done
mkdir -p "$HOME/.personal_ai_brain/audit" "$HOME/.personal_ai_brain/restore_transactions"
chmod 700 "$HOME/.personal_ai_brain"
chmod 700 "$HOME/.personal_ai_brain/audit"
chmod 700 "$HOME/.personal_ai_brain/restore_transactions"

python -m py_compile \
  "$ROOT/brain.py" \
  "$ROOT/mcp_bridge.py" \
  "$ROOT/module_manager.py" \
  "$ROOT/mobile_dashboard.py"

printf '\n%s\n' "Installation checks completed."
printf '%s\n' "Project files, memory, backups, model files and API credentials were not changed."
printf '%s\n' "If shared storage is not available, run termux-setup-storage manually when needed."
printf '%s\n' "Run: python $ROOT/brain.py"
