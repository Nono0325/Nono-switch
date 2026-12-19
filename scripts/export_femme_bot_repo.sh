#!/usr/bin/env bash
# ==============================================================================
# Export standalone Femme Soule Discord Bot repository (Option A: Dual-Repo Split)
# Creates a clean, self-contained git repository with zero Rack Master coupling
# and zero third-party copyrighted GIFs, ready to push to its own GitHub repo.
#
# Usage:
#   bash scripts/export_femme_bot_repo.sh [TARGET_DIR]
#   Example: bash scripts/export_femme_bot_repo.sh ../femme-soule-bot
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_DIR="${REPO_ROOT}/bots/pandemonium_bot"
TARGET_DIR="${1:-${REPO_ROOT}/../femme-soule-bot}"

mkdir -p "${TARGET_DIR}"
echo "[1/3] Copying standalone Femme Soule Bot files to ${TARGET_DIR} ..."
rsync -a --delete \
  --exclude='.git/' \
  --exclude='__pycache__/' \
  --exclude='.env' \
  --exclude='venv/' \
  --exclude='data/' \
  --exclude='assets/moods/*.gif' \
  --exclude='assets/moods/*.jpg' \
  --exclude='assets/moods/*.png' \
  --exclude='assets/moods/custom/' \
  "${SRC_DIR}/" "${TARGET_DIR}/"

cp -f "${REPO_ROOT}/LICENSE" "${TARGET_DIR}/LICENSE"

echo "[2/3] Writing clean .gitignore for standalone repository ..."
cat > "${TARGET_DIR}/.gitignore" <<'EOF'
__pycache__/
*.py[cod]
.env
venv/
.venv/
data/
*.db
*.db-wal
*.db-shm
assets/moods/*.gif
assets/moods/*.png
assets/moods/*.jpg
assets/moods/*.jpeg
assets/moods/*.webp
assets/moods/custom/
.DS_Store
EOF

echo "[3/3] Initializing standalone git repository (if needed) ..."
if [ ! -d "${TARGET_DIR}/.git" ]; then
  git -C "${TARGET_DIR}" init -b main
fi
echo "DONE! Inspect ${TARGET_DIR}, then run:"
echo "  cd ${TARGET_DIR}"
echo "  git add -A && git commit -m 'feat: initial public release of Femme Soule Discord AI Companion'"
echo "  git remote add origin https://github.com/<your-user>/femme-soule-bot.git"
echo "  git push -u origin main"
