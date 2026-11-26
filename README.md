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

### 1. 一行指令全新安裝 (One-line Install)
在任何全新或乾淨的 Raspberry Pi / Debian / Ubuntu 終端機中執行以下指令，系統將全自動安裝相依套件、建立 Python 虛擬環境、拉取最新代碼並註冊為開機自啟 systemd 服務：

```bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash
```

安裝完成後終端機將自動顯示區網訪問網址，例如：`http://192.168.50.105:8080/`

---

### 2. 一鍵更新系統 (One-click Update)

#### 方式 A：終端機一行指令更新
在主機終端機中隨時執行以下指令，將**安全保留您原有的設備設定 (`config.yaml`)**，自動同步 GitHub 最新程式碼、更新依賴並平滑重啟服務：

```bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/update.sh | bash
```

或者進入專案目錄直接執行：
```bash
cd ~/rack-master && bash update.sh
```

#### 方式 B：Web 儀表板一鍵線上更新
1. 打開瀏覽器進入控制中心：`http://192.168.50.105:8080/`
2. 切換至頂部 **`⚙️ 系統設定`** 標籤頁。
3. 滾動至下方 **「🚀 系統維護、版本與一鍵線上更新」** 區塊。
4. 點擊 **`🚀 一鍵線上更新系統`** 按鈕，系統將自動從 GitHub 拉取最新版本、熱重啟服務並在倒數後自動重新整理頁面！

---

## 專案目錄結構

```text
NAS/
├── master/                      # [樹莓派 4 控制主機]
│   ├── config.yaml              # 全設備動態註冊、Tailscale、Pi-hole、HA 與 GPIO 設定
│   ├── main.py                  # FastAPI 主服務 (REST API + WebSocket + Web SSH + 前端託管)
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
└── agents/                      # [受控端輕量化 Agent]
    ├── jetson/                  # 適用於 Jetson Nano & Jetson AGX Xavier
    │   ├── agent.py             # 輕量 Agent (jtop、PCIe SSD/HDD 識別、nvpmodel切換)
    │   ├── jetson-rack-agent.service
    │   └── requirements.txt
    └── rpi_worker/              # 適用於樹莓派節點
        ├── agent.py             # 輕量 Agent (CPU/RAM/磁碟/溫度/重啟)
        ├── rpi-worker-agent.service
        └── requirements.txt
```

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
