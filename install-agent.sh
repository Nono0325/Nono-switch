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

$SUDO_CMD apt-get update -qq
$SUDO_CMD apt-get install -y -qq git python3 python3-pip python3-venv curl iproute2 >/dev/null 2>&1
echo -e "${GREEN}✓ 系統基礎套件安裝完成！${NC}"

echo -e "\n${BLUE}[2/5] 自動檢測硬體平台類型...${NC}"
AGENT_TYPE="rpi_worker"
IS_JETSON=false

if [ -f "/proc/device-tree/model" ]; then
    DT_MODEL="$(cat /proc/device-tree/model | tr -d '\0')"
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

echo -e "\n${BLUE}[4/5] 建立專屬 Python 虛擬環境 (venv) 並安裝依賴...${NC}"
cd "${INSTALL_DIR}"
if [ ! -d "venv" ]; then
    python3 -m venv venv
fi
venv/bin/pip install --upgrade pip -q
venv/bin/pip install -r requirements.txt -q
echo -e "${GREEN}✓ Agent 依賴套件安裝成功！${NC}"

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
ExecStart=${INSTALL_DIR}/venv/bin/python agent.py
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
