#!/usr/bin/env bash
# ==============================================================================
#  Rack Master (Nono-Switch) - 一行指令自動化安裝腳本
#  支援環境: Raspberry Pi OS / Debian / Ubuntu (Linux ARM64 / x86_64)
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
NC='\033[0m' # No Color

# 橫幅顯示
echo -e "${CYAN}${BOLD}"
echo "================================================================================"
echo "    ____             __      __  ___           __            "
echo "   / __ \____ ______/ /__   /  |/  /___ ______/ /____  _____"
echo "  / /_/ / __ \`/ ___/ //_/  / /|_/ / __ \`/ ___/ __/ _ \/ ___/"
echo " / _, _/ /_/ / /__/ ,<    / /  / / /_/ (__  ) /_/  __/ /    "
echo "/_/ |_|\__,_/\___/_/|_|  /_/  /_/\__,_/____/\__/\___/_/     "
echo "                                                            "
echo "        機架集中控制・PCIe NAS・交換機・智慧家庭 一鍵安裝程式        "
echo "================================================================================"
echo -e "${NC}"

REPO_URL="https://github.com/Nono0325/Nono-switch.git"
INSTALL_DIR="${HOME}/rack-master"
CURRENT_USER="$(whoami)"

echo -e "${BLUE}[1/5] 檢查系統環境與安裝基礎依賴套件...${NC}"
if [ "$EUID" -eq 0 ]; then
    SUDO_CMD=""
else
    if command -v sudo >/dev/null 2>&1; then
        SUDO_CMD="sudo"
    else
        echo -e "${RED}[錯誤] 系統未安裝 sudo，且目前非 root 使用者，無法繼續。${NC}"
        exit 1
    fi
fi

# 更新軟體源並安裝基本依賴
UPDATE_OUTPUT=$($SUDO_CMD apt-get update 2>&1 || true)
if echo "$UPDATE_OUTPUT" | grep -iq "splitting up.*into data and signature failed"; then
    echo -e "${YELLOW}  👉 檢測到系統 apt 快取清單損壞，正在自動修復 (清空 /var/lib/apt/lists/)...${NC}"
    $SUDO_CMD rm -rf /var/lib/apt/lists/*
    $SUDO_CMD mkdir -p /var/lib/apt/lists/partial
    $SUDO_CMD apt-get clean
    echo -e "${YELLOW}  👉 重新整理軟體源中...${NC}"
    $SUDO_CMD apt-get update -qq 2>/dev/null || true
    echo -e "${GREEN}✓ apt 損壞清單已自動修復完畢！${NC}"
fi

MISSING_PKGS=""
for pkg in git curl python3 python3-pip avahi-daemon; do
    if ! command -v "$pkg" >/dev/null 2>&1; then
        MISSING_PKGS="$MISSING_PKGS $pkg"
    fi
done

if [ -n "$MISSING_PKGS" ]; then
    echo -e "${YELLOW}  正在安裝必要系統套件: $MISSING_PKGS ...${NC}"
    $SUDO_CMD apt-get install -y --no-install-recommends $MISSING_PKGS 2>/dev/null || true
fi

if ! python3 -m venv --help >/dev/null 2>&1; then
    $SUDO_CMD apt-get install -y python3-venv 2>/dev/null || $SUDO_CMD apt-get install -y python3-virtualenv 2>/dev/null || true
fi
echo -e "${GREEN}✓ 系統依賴 (git, python3, venv, curl) 準備完成！${NC}"

echo -e "\n${BLUE}[2/5] 下載 / 部署專案程式碼至 ${INSTALL_DIR}...${NC}"
# 若已有舊設定檔，先安全備份
TEMP_CONFIG="/tmp/rack_master_config_backup_$$.yaml"
if [ -f "${INSTALL_DIR}/master/config.yaml" ]; then
    echo -e "${YELLOW}  發現現有設定檔，正在建立安全備份...${NC}"
    cp "${INSTALL_DIR}/master/config.yaml" "$TEMP_CONFIG"
fi

if [ -d "${INSTALL_DIR}/.git" ]; then
    echo -e "  目錄已存在 Git 倉庫，正在同步最新代碼..."
    cd "${INSTALL_DIR}"
    git fetch --all --prune
    git reset --hard origin/main
else
    if [ -d "${INSTALL_DIR}" ]; then
        echo -e "  目錄已存在但非 Git 倉庫，正在重構為 Git 追蹤目錄..."
        rm -rf "${INSTALL_DIR}.bak"
        mv "${INSTALL_DIR}" "${INSTALL_DIR}.bak"
    fi
    git clone "${REPO_URL}" "${INSTALL_DIR}"
fi

# 若有備份的設定檔，還原它；否則以乾淨範本初始化
if [ -f "$TEMP_CONFIG" ]; then
    echo -e "${GREEN}  已成功還原您的原有個性化設定 (config.yaml)！${NC}"
    cp "$TEMP_CONFIG" "${INSTALL_DIR}/master/config.yaml"
    rm -f "$TEMP_CONFIG"
elif [ ! -f "${INSTALL_DIR}/master/config.yaml" ] && [ -f "${INSTALL_DIR}/master/config.example.yaml" ]; then
    cp "${INSTALL_DIR}/master/config.example.yaml" "${INSTALL_DIR}/master/config.yaml"
    echo -e "${GREEN}  已由 config.example.yaml 建立全新零硬編碼設定檔！${NC}"
fi

echo -e "\n${BLUE}[3/5] 建立專屬 Python 虛擬環境 (venv) 並安裝套件...${NC}"
cd "${INSTALL_DIR}"
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r master/requirements.txt -q
echo -e "${GREEN}✓ Python 虛擬環境配置與依賴套件安裝成功！${NC}"

echo -e "\n${BLUE}[4/5] 配置 systemd 常駐系統服務 (開機自啟)...${NC}"
SERVICE_FILE="/etc/systemd/system/rack-master.service"

$SUDO_CMD bash -c "cat <<EOF > ${SERVICE_FILE}
[Unit]
Description=Rack Master - Home Server Rack Controller
After=network.target network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${CURRENT_USER}
WorkingDirectory=${INSTALL_DIR}/master
ExecStart=${INSTALL_DIR}/venv/bin/python main.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF"

$SUDO_CMD systemctl daemon-reload
$SUDO_CMD systemctl enable rack-master.service
$SUDO_CMD systemctl restart rack-master.service

if [ -d "/etc/avahi/services" ] && [ -f "${INSTALL_DIR}/packaging/avahi/rackmaster.service" ]; then
    $SUDO_CMD cp "${INSTALL_DIR}/packaging/avahi/rackmaster.service" /etc/avahi/services/rackmaster.service 2>/dev/null || true
    $SUDO_CMD systemctl restart avahi-daemon 2>/dev/null || true
fi
echo -e "${GREEN}✓ systemd 服務與 mDNS 廣播註冊成功！${NC}"

echo -e "\n${BLUE}[5/5] 檢查服務狀態與獲取訪問網址...${NC}"
sleep 2

# 獲取本機區網 IP
LAN_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{print $7}' | tr -d '\n')
if [ -z "$LAN_IP" ]; then
    LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}' | tr -d '\n')
fi
if [ -z "$LAN_IP" ]; then
    LAN_IP="127.0.0.1"
fi

if $SUDO_CMD systemctl is-active --quiet rack-master.service; then
    echo -e "\n${GREEN}${BOLD}================================================================================"
    echo -e "🎉 Rack Master 系統已成功安裝並啟動！"
    echo -e "================================================================================${NC}"
    echo -e "  💻 儀表板訪問網址 : ${CYAN}${BOLD}http://${LAN_IP}:8080/${NC}"
    echo -e "  📁 專案安裝路徑   : ${INSTALL_DIR}"
    echo -e "  ⚙️  服務狀態管理   : ${YELLOW}sudo systemctl status rack-master${NC}"
    echo -e "  🔄 後續一鍵更新   : ${YELLOW}curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash${NC}"
    echo -e "${GREEN}================================================================================${NC}\n"
else
    echo -e "${RED}[警告] 服務啟動狀態異常，請使用 journalctl -u rack-master.service 查看詳細日誌。${NC}"
fi
