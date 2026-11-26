#!/usr/bin/env bash
# ==============================================================================
#  Rack Master - 受控端節點 Agent (Worker Agent) 一行指令自動化安裝腳本
#  支援環境: NVIDIA Jetson (Xavier / Orin / Nano) / Raspberry Pi / Ubuntu / Debian
#  GitHub: https://github.com/Nono0325/Nono-switch
# ==============================================================================

set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo -e "${CYAN}${BOLD}"
echo "================================================================================"
echo "    ____             __      ___                    __  "
echo "   / __ \____ ______/ /__   /   | ____ ____  ____  / /_ "
echo "  / /_/ / __ \`/ ___/ //_/  / /| |/ __ \`/ _ \/ __ \/ __/ "
echo " / _, _/ /_/ / /__/ ,<    / ___ / /_/ /  __/ / / / /_   "
echo "/_/ |_|\__,_/\___/_/|_|  /_/  |_\__, /\___/_/ /_/\__/   "
echo "                               /____/                   "
echo "        受控運算節點 (Worker Agent) 一鍵自動化安裝程式        "
echo "================================================================================"
echo -e "${NC}"

REPO_URL="https://github.com/Nono0325/Nono-switch.git"
INSTALL_DIR="${HOME}/rack-agent"
CURRENT_USER="$(whoami)"
HOSTNAME="$(hostname)"
AGENT_ID="$(echo "${HOSTNAME}" | tr '[:upper:]' '[:lower:]' | tr '-' '_')"
AGENT_NAME="${HOSTNAME}"
AGENT_PORT="9100"

echo -e "${BLUE}[1/5] 檢查系統環境與安裝基本依賴...${NC}"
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

# 自動檢測並修復損壞的 apt lists 快取 (針對 Jetson 常見的 Splitting up into data and signature failed)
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

# 安裝基本工具 (若已存在則自動略過)
MISSING_PKGS=""
for pkg in git curl python3 python3-pip; do
    if ! command -v "$pkg" >/dev/null 2>&1; then
        MISSING_PKGS="$MISSING_PKGS $pkg"
    fi
done

if [ -n "$MISSING_PKGS" ]; then
    echo -e "${YELLOW}  正在安裝必要系統套件: $MISSING_PKGS ...${NC}"
    $SUDO_CMD apt-get install -y --no-install-recommends $MISSING_PKGS 2>/dev/null || true
fi

# 嘗試安裝 python3-venv 或 virtualenv
if ! python3 -m venv --help >/dev/null 2>&1; then
    $SUDO_CMD apt-get install -y python3-venv 2>/dev/null || $SUDO_CMD apt-get install -y python3-virtualenv 2>/dev/null || true
fi

echo -e "${GREEN}✓ 系統環境與基礎工具準備完成！${NC}"

echo -e "\n${BLUE}[2/5] 自動檢測硬體平台類型...${NC}"
AGENT_TYPE="rpi_worker"
IS_JETSON=false

if [ -f "/proc/device-tree/model" ]; then
    DT_MODEL="$(cat /proc/device-tree/model 2>/dev/null | tr -d '\0')"
    if echo "$DT_MODEL" | grep -iq "jetson\|tegra\|nvidia"; then
        IS_JETSON=true
    fi
fi

if [ -f "/etc/nv_tegra_release" ] || [ -d "/sys/devices/soc0/family" ]; then
    IS_JETSON=true
fi

if [ "$IS_JETSON" = true ]; then
    AGENT_TYPE="jetson"
    echo -e "${YELLOW}  👉 偵測到 NVIDIA Jetson 邊緣 AI 硬體平台 (啟用 GPU/PCIe NAS 監控)${NC}"
else
    echo -e "${GREEN}  👉 偵測到 樹莓派 / Linux 通用運算節點 (啟用 CPU/RAM/磁碟/溫度 監控)${NC}"
fi

echo -e "\n${BLUE}[3/5] 下載最新 Agent 程式碼至 ${INSTALL_DIR}...${NC}"
TEMP_CLONE="/tmp/rack_agent_clone_$$"
rm -rf "$TEMP_CLONE"
git clone --depth 1 "$REPO_URL" "$TEMP_CLONE" -q

mkdir -p "${INSTALL_DIR}"
if [ "$AGENT_TYPE" = "jetson" ]; then
    cp "$TEMP_CLONE/agents/jetson/agent.py" "${INSTALL_DIR}/agent.py"
    cp "$TEMP_CLONE/agents/jetson/requirements.txt" "${INSTALL_DIR}/requirements.txt"
else
    cp "$TEMP_CLONE/agents/rpi_worker/agent.py" "${INSTALL_DIR}/agent.py"
    cp "$TEMP_CLONE/agents/rpi_worker/requirements.txt" "${INSTALL_DIR}/requirements.txt"
fi
rm -rf "$TEMP_CLONE"

echo -e "\n${BLUE}[4/5] 建立專屬 Python 虛擬環境並安裝套件...${NC}"
cd "${INSTALL_DIR}"

# 優先使用系統 python3 避免 Conda 環境干擾
PYTHON_BIN="/usr/bin/python3"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(which python3 || which python)"
fi

VENV_SUCCESS=false
if "$PYTHON_BIN" -m venv venv 2>/dev/null; then
    VENV_SUCCESS=true
elif python3 -m virtualenv venv 2>/dev/null; then
    VENV_SUCCESS=true
elif virtualenv -p "$PYTHON_BIN" venv 2>/dev/null; then
    VENV_SUCCESS=true
fi

if [ "$VENV_SUCCESS" = true ]; then
    PIP_BIN="${INSTALL_DIR}/venv/bin/pip"
    PY_EXEC="${INSTALL_DIR}/venv/bin/python"
    $PIP_BIN install --upgrade pip -q 2>/dev/null || true
    $PIP_BIN install -r requirements.txt -q
    echo -e "${GREEN}✓ Agent 獨立虛擬環境與相依套件安裝完成！${NC}"
else
    echo -e "${YELLOW}  (提示: 虛擬環境建立受限，改以 Python 使用者模式安裝套件)${NC}"
    PY_EXEC="$PYTHON_BIN"
    "$PYTHON_BIN" -m pip install --user -r requirements.txt -q 2>/dev/null || "$PYTHON_BIN" -m pip install -r requirements.txt -q 2>/dev/null || true
fi

echo -e "\n${BLUE}[5/5] 配置 systemd 常駐系統服務 (開機自啟)...${NC}"
SERVICE_FILE="/etc/systemd/system/rack-agent.service"

$SUDO_CMD bash -c "cat <<EOF > ${SERVICE_FILE}
[Unit]
Description=Rack Master Worker Agent (${AGENT_NAME})
After=network.target network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${CURRENT_USER}
WorkingDirectory=${INSTALL_DIR}
Environment=AGENT_ID=${AGENT_ID}
Environment=AGENT_NAME=${AGENT_NAME}
Environment=AGENT_PORT=${AGENT_PORT}
ExecStart=${PY_EXEC} agent.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF"

$SUDO_CMD systemctl daemon-reload
$SUDO_CMD systemctl enable rack-agent.service
$SUDO_CMD systemctl restart rack-agent.service
sleep 2

LAN_IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{print $7}' | tr -d '\n')
if [ -z "$LAN_IP" ]; then
    LAN_IP=$(hostname -I 2>/dev/null | awk '{print $1}' | tr -d '\n')
fi

if $SUDO_CMD systemctl is-active --quiet rack-agent.service; then
    echo -e "\n${GREEN}${BOLD}================================================================================"
    echo -e "🎉 Rack Master 受控端 Agent 已成功安裝並在背景常駐運行！"
    echo -e "================================================================================${NC}"
    echo -e "  🛰️  節點識別碼 (ID) : ${CYAN}${AGENT_ID}${NC}"
    echo -e "  💻 節點名稱 (Name) : ${CYAN}${AGENT_NAME}${NC}"
    echo -e "  📡 Agent 監聽地址  : ${YELLOW}http://${LAN_IP}:${AGENT_PORT}/api/status${NC}"
    echo -e "  ⚙️  服務狀態管理   : ${YELLOW}sudo systemctl status rack-agent${NC}"
    echo -e "  🔄 自動局域網廣播 : 已啟用 UDP 9102 自動信標 (Beacon)，中控主機會自動發現本節點！"
    echo -e "${GREEN}================================================================================${NC}\n"
else
    echo -e "${RED}[警告] Agent 服務啟動狀態異常，請執行: sudo journalctl -u rack-agent.service -n 20${NC}"
    exit 1
fi
