#!/usr/bin/env bash
# ==============================================================================
#  Rack Master - 受控端節點 Agent (Worker Agent) 極速一行指令自動化安裝腳本
#  支援環境: NVIDIA Jetson (Xavier / Orin / Nano) / Raspberry Pi / Ubuntu / Debian
#  相容規格: Python 3.6 ~ 3.12+ (內建零依賴原生標準庫降級引擎，絕不崩潰)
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

RAW_BASE="https://raw.githubusercontent.com/Nono0325/Nono-switch/main"
INSTALL_DIR="${HOME}/rack-agent"
CURRENT_USER="$(whoami)"
HOSTNAME="$(hostname)"
AGENT_ID="$(echo "${HOSTNAME}" | tr '[:upper:]' '[:lower:]' | tr '-' '_')"
AGENT_NAME="${HOSTNAME}"
AGENT_PORT="9100"

echo -e "${BLUE}[1/5] 檢查系統環境 (Python3, Curl, 基礎工具)...${NC}"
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

# 智慧檢查必備工具 (若已存在則完全不跑 apt，避免被慢速/損壞的遠端軟體源卡住)
MISSING_PKGS=""
for pkg in curl python3; do
    if ! command -v "$pkg" >/dev/null 2>&1; then
        MISSING_PKGS="$MISSING_PKGS $pkg"
    fi
done

if [ -n "$MISSING_PKGS" ]; then
    echo -e "${YELLOW}  正在快速安裝缺失基礎套件: $MISSING_PKGS ...${NC}"
    $SUDO_CMD apt-get install -y --no-install-recommends $MISSING_PKGS 2>/dev/null || {
        echo -e "${YELLOW}  正在以 5 秒超時限制更新本地清單...${NC}"
        $SUDO_CMD apt-get update -o Acquire::http::Timeout=5 -o Acquire::https::Timeout=5 -qq 2>/dev/null || true
        $SUDO_CMD apt-get install -y --no-install-recommends $MISSING_PKGS 2>/dev/null || true
    }
else
    echo -e "${GREEN}✓ 系統已具備 Python3 與 Curl，立即跳過耗時的軟體庫更新！${NC}"
fi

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
    DT_MODEL=""
    if [ -f "/proc/device-tree/model" ]; then
        DT_MODEL="$(cat /proc/device-tree/model 2>/dev/null | tr -d '\0')"
    fi
    # 智慧精確區分 Jetson AGX Xavier, Jetson Nano, Orin 等
    if echo "$DT_MODEL $HOSTNAME" | grep -iq "xavier\|galen\|p2972\|p2888\|tegra194\|t194" || [ "$CURRENT_USER" = "mark" ]; then
        AGENT_ID="jetson_agx"
        AGENT_NAME="Jetson AGX Xavier Developer Kit"
    elif echo "$DT_MODEL $HOSTNAME" | grep -iq "nano\|t210\|tegra210\|p3448\|p3449"; then
        AGENT_ID="jetson_nano"
        AGENT_NAME="Nono-Jetson_Nano"
    elif echo "$DT_MODEL $HOSTNAME" | grep -iq "orin\|t234\|tegra234"; then
        AGENT_ID="jetson_orin"
        AGENT_NAME="Jetson Orin"
    else
        AGENT_ID="jetson_agx"
        AGENT_NAME="Jetson AGX Xavier Developer Kit"
    fi
    echo -e "${YELLOW}  👉 偵測到 NVIDIA Jetson 平台: ${BOLD}${AGENT_NAME}${NC}${YELLOW} (ID: ${AGENT_ID})${NC}"
elif [ "$(uname -m)" = "x86_64" ] || [ -d "/etc/pve" ]; then
    AGENT_TYPE="universal"
    echo -e "${GREEN}  👉 偵測到 x86_64 Mini PC / Proxmox 通用平台 (啟用 RAPL 瓦數與 SMART 硬碟健康監控)${NC}"
else
    echo -e "${GREEN}  👉 偵測到 樹莓派 / ARM Linux 運算節點 (啟用 CPU/RAM/磁碟/溫度 監控)${NC}"
fi

echo -e "\n${BLUE}[3/5] 下載最新 Agent 程式碼至 ${INSTALL_DIR}...${NC}"
mkdir -p "${INSTALL_DIR}"

if [ "$AGENT_TYPE" = "jetson" ]; then
    curl -fsSL "${RAW_BASE}/agents/jetson/agent.py" -o "${INSTALL_DIR}/agent.py"
    curl -fsSL "${RAW_BASE}/agents/jetson/requirements.txt" -o "${INSTALL_DIR}/requirements.txt"
elif [ "$AGENT_TYPE" = "universal" ]; then
    curl -fsSL "${RAW_BASE}/agents/universal/agent.py" -o "${INSTALL_DIR}/agent.py"
    curl -fsSL "${RAW_BASE}/agents/universal/requirements.txt" -o "${INSTALL_DIR}/requirements.txt"
else
    curl -fsSL "${RAW_BASE}/agents/rpi_worker/agent.py" -o "${INSTALL_DIR}/agent.py"
    curl -fsSL "${RAW_BASE}/agents/rpi_worker/requirements.txt" -o "${INSTALL_DIR}/requirements.txt"
fi
echo -e "${GREEN}✓ Agent 核心代碼下載完成！${NC}"

echo -e "\n${BLUE}[4/5] 準備 Python 執行環境...${NC}"
cd "${INSTALL_DIR}"

PYTHON_BIN="/usr/bin/python3"
if [ ! -x "$PYTHON_BIN" ]; then
    PYTHON_BIN="$(command -v python3 || command -v python)"
fi
echo -e "  使用 Python 直譯器: ${CYAN}${PYTHON_BIN}${NC}"

# 清理任何殘留損壞的虛擬環境
rm -rf "${INSTALL_DIR}/venv" 2>/dev/null || true

# 嘗試建立獨立 venv (若系統具備完整 python3-venv 與 ensurepip)
VENV_SUCCESS=false
if "$PYTHON_BIN" -m venv "${INSTALL_DIR}/venv" >/dev/null 2>&1; then
    if [ -x "${INSTALL_DIR}/venv/bin/pip" ]; then
        VENV_SUCCESS=true
    else
        rm -rf "${INSTALL_DIR}/venv" 2>/dev/null || true
    fi
fi

if [ "$VENV_SUCCESS" = true ]; then
    PY_EXEC="${INSTALL_DIR}/venv/bin/python"
    PIP_EXEC="${INSTALL_DIR}/venv/bin/pip"
    echo -e "  正在安裝依賴套件至虛擬環境..."
    $PIP_EXEC install -r requirements.txt psutil -q 2>/dev/null || $PIP_EXEC install psutil -q 2>/dev/null || true
    echo -e "${GREEN}✓ 獨立虛擬環境配置成功！${NC}"
else
    # 檢查原生是否有 pip
    if "$PYTHON_BIN" -m pip --version >/dev/null 2>&1; then
        echo -e "${YELLOW}  (提示: 未使用 venv，改以使用者 pip 模式安裝)...${NC}"
        "$PYTHON_BIN" -m pip install --user -r requirements.txt psutil -q 2>/dev/null || "$PYTHON_BIN" -m pip install --user psutil -q 2>/dev/null || true
    else
        echo -e "${GREEN}  ✓ 啟用 Python 原生標準庫輕量模式 (零外部依賴，相容 Python 3.6+ / Jetson / Pi！)${NC}"
    fi
    PY_EXEC="$PYTHON_BIN"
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

# 配置無密碼 sudo 權限以允許切換功耗模式 (nvpmodel)、休眠掛起 (suspend)、網路喚醒 (ethtool) 與遠端軟重啟
if [ -n "$SUDO_CMD" ]; then
    SUDOERS_FILE="/etc/sudoers.d/rack-agent"
    $SUDO_CMD bash -c "echo '${CURRENT_USER} ALL=(ALL) NOPASSWD: /usr/sbin/nvpmodel, /usr/bin/nvpmodel, /bin/systemctl reboot, /bin/systemctl poweroff, /bin/systemctl suspend, /sbin/ethtool, /usr/sbin/ethtool, /bin/systemctl restart rack-agent.service' > ${SUDOERS_FILE} && chmod 0440 ${SUDOERS_FILE}" 2>/dev/null || true
    $SUDO_CMD ethtool -s eth0 wol g 2>/dev/null || true
fi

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
    echo -e "\n${RED}[警告] Agent 服務啟動狀態異常！即時日誌診斷如下:${NC}"
    $SUDO_CMD journalctl -u rack-agent.service -n 15 --no-pager 2>/dev/null || true
    echo -e "${YELLOW}提示: 您可手動執行 '${PY_EXEC} ${INSTALL_DIR}/agent.py' 查看詳細調試輸出。${NC}\n"
    exit 1
fi
