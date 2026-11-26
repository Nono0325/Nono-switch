#!/usr/bin/env bash
# ==============================================================================
#  Rack Master (Nono-Switch) - 一鍵快速更新腳本
#  GitHub: https://github.com/Nono0325/Nono-switch
# ==============================================================================

set -e

# 顏色定義
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${CYAN}${BOLD}"
echo "================================================================================"
echo "          🔄 Rack Master (Nono-Switch) 系統一鍵自動化更新程式          "
echo "================================================================================"
echo -e "${NC}"

# 自動判斷安裝路徑
if [ -f "master/main.py" ] && [ -d ".git" ]; then
    INSTALL_DIR="$(pwd)"
elif [ -d "${HOME}/rack-master/.git" ]; then
    INSTALL_DIR="${HOME}/rack-master"
else
    echo -e "${RED}[錯誤] 找不到已安裝的 Rack Master 專案目錄！請先執行 install.sh 安裝。${NC}"
    exit 1
fi

cd "${INSTALL_DIR}"

if [ "$EUID" -eq 0 ]; then
    SUDO_CMD=""
else
    SUDO_CMD="sudo"
fi

echo -e "${BLUE}[1/4] 備份現有設定檔與拉取 GitHub 最新程式碼...${NC}"
TEMP_CONFIG="/tmp/rack_master_update_cfg_$$.yaml"
if [ -f "master/config.yaml" ]; then
    cp "master/config.yaml" "$TEMP_CONFIG"
fi

# 同步最新代碼
git fetch --all --prune -q
git reset --hard origin/main -q

# 還原設定檔
if [ -f "$TEMP_CONFIG" ]; then
    cp "$TEMP_CONFIG" "master/config.yaml"
    rm -f "$TEMP_CONFIG"
    echo -e "${GREEN}✓ 已保留並還原您原有的設備設定檔 (config.yaml)${NC}"
fi

echo -e "\n${BLUE}[2/4] 更新 Python 依賴環境與套件庫...${NC}"
if [ -d "venv" ]; then
    venv/bin/pip install -r master/requirements.txt -q
else
    python3 -m venv venv
    venv/bin/pip install -r master/requirements.txt -q
fi
echo -e "${GREEN}✓ 核心依賴庫更新完成！${NC}"

echo -e "\n${BLUE}[3/4] 重啟系統服務 (rack-master.service)...${NC}"
$SUDO_CMD systemctl restart rack-master.service
sleep 2

echo -e "\n${BLUE}[4/4] 驗證服務狀態與版本資訊...${NC}"
LATEST_COMMIT=$(git log -1 --format="%h - %s (%cd)" --date=relative)

if $SUDO_CMD systemctl is-active --quiet rack-master.service; then
    echo -e "\n${GREEN}${BOLD}================================================================================"
    echo -e "🎉 Rack Master 系統已成功更新至最新版本並平滑重啟！"
    echo -e "================================================================================${NC}"
    echo -e "  📌 當前最新版本 : ${CYAN}${LATEST_COMMIT}${NC}"
    echo -e "  ⚙️  服務狀態     : ${GREEN}運行中 (active - running)${NC}"
    echo -e "  💻 儀表板網址   : 請直接重新整理瀏覽器網頁即可！"
    echo -e "${GREEN}================================================================================${NC}\n"
else
    echo -e "${RED}[警告] 服務啟動失敗，請執行: sudo journalctl -u rack-master.service -n 20${NC}"
    exit 1
fi
