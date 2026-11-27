#!/usr/bin/env bash
# ==============================================================================
#  Rack Master - 受控端節點 Agent (Worker Agent) 一鍵更新腳本
#  支援環境: NVIDIA Jetson / Raspberry Pi / Ubuntu / Debian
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
echo "          🔄 Rack Master 受控端 Agent 一鍵自動化更新程式          "
echo "================================================================================"
echo -e "${NC}"

INSTALL_DIR="${HOME}/rack-agent"
if [ ! -d "${INSTALL_DIR}" ]; then
    echo -e "${RED}[錯誤] 找不到受控端目錄 ${INSTALL_DIR}，請先執行 install-agent.sh 安裝。${NC}"
    exit 1
fi

if [ "$EUID" -eq 0 ]; then
    SUDO_CMD=""
else
    SUDO_CMD="sudo"
fi

echo -e "${BLUE}[1/3] 下載最新 Agent 模組...${NC}"
RAW_BASE="https://raw.githubusercontent.com/Nono0325/Nono-switch/main"

IS_JETSON=false
if [ -f "/proc/device-tree/model" ] && grep -iq "jetson\|tegra\|nvidia" /proc/device-tree/model; then
    IS_JETSON=true
fi
if [ -f "/etc/nv_tegra_release" ] || [ -d "/sys/devices/soc0/family" ]; then
    IS_JETSON=true
fi

if [ "$IS_JETSON" = true ]; then
    curl -fsSL "${RAW_BASE}/agents/jetson/agent.py" -o "${INSTALL_DIR}/agent.py"
    curl -fsSL "${RAW_BASE}/agents/jetson/requirements.txt" -o "${INSTALL_DIR}/requirements.txt"
else
    curl -fsSL "${RAW_BASE}/agents/rpi_worker/agent.py" -o "${INSTALL_DIR}/agent.py"
    curl -fsSL "${RAW_BASE}/agents/rpi_worker/requirements.txt" -o "${INSTALL_DIR}/requirements.txt"
fi
echo -e "${GREEN}✓ Agent 核心模組已更新至最新版本！${NC}"

echo -e "\n${BLUE}[2/3] 更新 Python 依賴環境...${NC}"
cd "${INSTALL_DIR}"
if [ -d "venv" ] && [ -x "venv/bin/pip" ]; then
    venv/bin/pip install -r requirements.txt psutil -q 2>/dev/null || true
fi

echo -e "\n${BLUE}[3/3] 平滑重啟 Agent 服務...${NC}"
CURRENT_USER="$(whoami)"
if [ -n "$SUDO_CMD" ]; then
    SUDOERS_FILE="/etc/sudoers.d/rack-agent"
    $SUDO_CMD bash -c "echo '${CURRENT_USER} ALL=(ALL) NOPASSWD: /usr/sbin/nvpmodel, /usr/bin/nvpmodel, /bin/systemctl reboot, /bin/systemctl poweroff, /bin/systemctl restart rack-agent.service' > ${SUDOERS_FILE} && chmod 0440 ${SUDOERS_FILE}" 2>/dev/null || true
fi
$SUDO_CMD systemctl daemon-reload 2>/dev/null || true
$SUDO_CMD systemctl restart rack-agent.service
sleep 2

if $SUDO_CMD systemctl is-active --quiet rack-agent.service; then
    echo -e "\n${GREEN}${BOLD}🎉 受控端 Agent 已成功更新並重新運行！${NC}\n"
else
    echo -e "\n${RED}[警告] Agent 重啟異常！即時日誌診斷如下:${NC}"
    $SUDO_CMD journalctl -u rack-agent.service -n 15 --no-pager 2>/dev/null || true
    exit 1
fi
