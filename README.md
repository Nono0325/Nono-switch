# 機架集中管理與控制系統 (Rack Master)

專門為以下家庭機架/邊緣運算叢集設備量身打造的極輕量集中控制系統：

*   **主機 (Master 控制中心與網頁)**：**Raspberry Pi 4 (4GB)** (`Nono-PI4-4g-02` @ `192.168.50.105:8080`)
*   **受控節點 (Worker / Agent - 輕量化)**：
    *   **NVIDIA Jetson AGX Xavier** (高效能 AI 算力節點 + PCIe NVMe SSD / SATA HDD NAS 儲存)
    *   **NVIDIA Jetson Nano** (邊緣推論節點)
    *   **Raspberry Pi 4 (8GB)** (大記憶體運算節點)
    *   **綠聯 UGREEN CM754** (8×2.5G + 1×10G 輕網管交換機)

---

## ⚡ 快速安裝與一鍵更新

### 1. 💻 控制端 / 中控主機 (Master) 一行指令安裝
在樹莓派 4（或任何 Debian / Ubuntu 主機）終端機中執行以下指令，系統將全自動安裝主控端相依套件、建立 Python 虛擬環境、拉取最新代碼並註冊為開機自啟 `rack-master.service`：

```bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash
```

安裝完成後終端機將自動顯示區網訪問網址，例如：`http://192.168.50.105:8080/`

---

### 2. 🛰️ 受控端 / 運算節點 (Worker Agent) 一行指令安裝
在任何運算節點（**NVIDIA Jetson AGX Xavier / Nano** 或**樹莓派 Worker**）終端機中執行以下指令，程式會**自動檢測硬體平台型號**，自動適配安裝對應的輕量 Agent 並註冊為開機自啟 `rack-agent.service`（自動開啟 UDP 廣播，中控端將自動發現）：

```bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

---

### 3. 🔄 一鍵更新系統 (One-click Update)

#### 🔹 控制端 (Master) 更新：
- **終端機一行指令**（安全保留您原有的 `config.yaml` 設備設定）：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash
  ```
- **Web 儀表板一鍵線上更新**：進入網頁 `http://192.168.50.105:8080/` → 點選 `⚙️ 系統設定` → 點擊 `🚀 一鍵線上更新系統` 即可！

#### 🔹 受控端 (Agent) 更新：
在受控節點終端機輸入：
```bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update-agent.sh | bash
```

## 專案目錄與架構分層 (伺服器與監聽完全解耦)

系統核心已完整重構為**「伺服器端 (Server)」**與**「監聽端 (Listener / Agent)」**兩大獨立職責模組：

```text
NAS/
├── install.sh                   # [安裝程式] 一行指令自動化全新安裝腳本
├── update.sh                    # [更新程式] 一行指令自動備份與平滑更新腳本
├── master/                      # [主控中心 - 樹莓派 4]
│   ├── main.py                  # 🚀 統一主入口 (協同伺服器與監聽器一鍵啟動)
│   ├── server.py                # 🖥️ 【伺服器端】FastAPI Web API、WebSocket 推播、Web SSH 與靜態前端
│   ├── listener.py              # 📡 【監聽端】UDP 9102 自動發現、CM754交換機與叢集節點健康採集守護
│   ├── config.yaml              # 全設備動態註冊、Tailscale、Pi-hole、HA 與 GPIO 設定
│   ├── requirements.txt         # 主機相依套件
│   ├── services/
│   │   ├── collector.py         # 定時異步彙整全機架節點與 NAS 指標
│   │   ├── discovery.py         # UDP 廣播自適應動態設備發現與網段掃描
│   │   ├── gpio_controller.py   # GPIO 繼電器控制 (實體按鈕模擬)
│   │   ├── cm754_probe.py       # 綠聯 CM754 交換機探測模組
│   │   ├── pihole_service.py    # Pi-hole DNS 廣告防護與 Docker 管理
│   │   ├── tailscale_service.py # Tailscale 虛擬專網與 192.168.50.0/24 子網路由
│   │   ├── homeassistant_service.py # Home Assistant 智慧插座/排風扇聯動
│   │   └── ssh_bridge.py        # 瀏覽器內嵌 Web SSH 終端橋接
│   └── static/
│       └── index.html           # 1U 機架式視覺化 Web 儀表板 (Vue 3 + Tailwind + xterm.js)
│
└── agents/                      # 🛰️ 【受控端硬體監聽 Agent】(監聽 Port 9100)
    ├── jetson/                  # 適用於 Jetson Nano & Jetson AGX Xavier (jtop + PCIe NAS)
    │   ├── agent.py             # 輕量 Agent 監聽服務
    │   ├── jetson-rack-agent.service
    │   └── requirements.txt
    └── rpi_worker/              # 適用於樹莓派節點 (CPU/RAM/磁碟/溫度)
        ├── agent.py             # 輕量 Agent 監聽服務
        ├── rpi-worker-agent.service
        └── requirements.txt
```

---

## 靈活運行模式

您可以依需求選擇**整合運行**或**獨立運行**：

| 運行模式 | 執行指令 | 說明 |
| :--- | :--- | :--- |
| **整合模式 (預設)** | `python master/main.py` | 同時啟動 Web API 伺服器與背景監聽/採集任務（開機 systemd 服務使用此模式） |
| **獨立伺服器模式** | `python master/server.py` | 僅啟動 Web 伺服器、API 與前端頁面（提供 RESTful 端點與 WebSocket 轉發） |
| **獨立監聽模式** | `python master/listener.py` | 僅啟動 UDP 9102 廣播監聽與 CM754/節點健康採集背景守護行程 |
| **受控端節點監聽** | `python agents/jetson/agent.py` 或 `rpi_worker` | 部署於 Jetson / Pi 運算節點，監聽 9100 端口並匯報硬體指標 |

---

## 快速管理與啟動說明

### 1. 樹莓派 4 4G 主機系統服務 (已完成部署)
在樹莓派 `Nono-PI4-4g-02` 上已配置為 `systemd` 守護行程，開機自動常駐運行：
```bash
# 查看服務運行狀態
sudo systemctl status rack-master.service

# 重啟 / 停止主服務
sudo systemctl restart rack-master.service
sudo systemctl stop rack-master.service

# 查看即時日誌
journalctl -u rack-master.service -f
```
瀏覽器訪問控制中心儀表板：`http://192.168.50.105:8080/`

---

### 2. 受控端部署 (Jetson Nano / AGX Xavier)
```bash
cd /home/nono-pi4-4g-02/rack-master/agents/jetson
pip install -r requirements.txt
sudo cp jetson-rack-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now jetson-rack-agent
```

### 3. 受控端部署 (樹莓派運算節點)
```bash
cd /home/nono-pi4-4g-02/rack-master/agents/rpi_worker
pip install -r requirements.txt
sudo cp rpi-worker-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rpi-worker-agent
```
