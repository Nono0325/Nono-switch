#!/usr/bin/env bash
# ==============================================================================
#  Rack Master v5.0 - 裸機災難一鍵還原腳本 (Bare-Metal Disaster Recovery)
#  用法：bash scripts/restore-master.sh /path/to/rackmaster_backup_xxxx.tar.gz|.rmbkp [passphrase]
# ==============================================================================
set -euo pipefail

BACKUP_FILE="${1:-}"
PASSPHRASE="${2:-}"
REPO_DIR="${RACKMASTER_DIR:-$HOME/rack-master}"
DATA_DIR="${REPO_DIR}/master/data"

if [[ -z "${BACKUP_FILE}" || ! -f "${BACKUP_FILE}" ]]; then
  echo "用法: bash scripts/restore-master.sh <備份檔路徑.tar.gz|.rmbkp> [若為加密檔請填密碼]" >&2
  exit 1
fi

echo "============================================================"
echo "  Rack Master v5.0 Bare-Metal Recovery"
echo "  備份檔案: ${BACKUP_FILE}"
echo "  目標路徑: ${DATA_DIR}"
echo "============================================================"

if [[ ! -d "${REPO_DIR}" ]]; then
  echo "[1/4] 下載 Rack Master 原始碼..."
  git clone -b product-v2 https://github.com/Nono0325/Nono-switch.git "${REPO_DIR}"
fi

if [[ ! -x "${REPO_DIR}/venv/bin/python" ]]; then
  echo "[2/4] 建立 Python 虛擬環境並安裝依賴..."
  python3 -m venv "${REPO_DIR}/venv"
  "${REPO_DIR}/venv/bin/pip" install -q -r "${REPO_DIR}/master/requirements.txt"
fi

echo "[3/4] 停止服務、驗證並原子還原資料庫與主金鑰..."
sudo systemctl stop rack-master.service 2>/dev/null || true
mkdir -p "${DATA_DIR}"

"${REPO_DIR}/venv/bin/python" - "${REPO_DIR}" "${DATA_DIR}" "${BACKUP_FILE}" "${PASSPHRASE}" <<'PYEOF'
import sys, os
repo_dir, data_dir, bkp_file, pw = sys.argv[1:5]
sys.path.insert(0, os.path.join(repo_dir, "master"))
from core.database import DatabaseManager
from services.backup_service import DisasterBackupService

db = DatabaseManager(data_dir)
svc = DisasterBackupService(db)
with open(bkp_file, "rb") as f:
    res = svc.restore_from_bytes(f.read(), source_label=os.path.basename(bkp_file), passphrase=pw or None)
print("Restore result:", res)
PYEOF

echo "[4/4] 重新啟動 rack-master.service..."
sudo systemctl start rack-master.service || true
sleep 3
systemctl is-active rack-master.service || true
echo "✓ 裸機災難還原完成！"
