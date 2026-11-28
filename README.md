# Rack Master v2.0 — Open-Core Edge AI & Mini-Rack OS

專為 **10 吋 / 19 吋迷你伺服器機櫃（Homelab / Edge AI Lab）** 打造的軟硬整合集中控制作業系統，結合 **GPIO 帶外實體電源控制（平價 IPMI）**、**異質邊緣 AI 叢集編排**、**PCIe NAS 與 SMART 健康告警**、**通用網通設備插件** 與 **夜間一鍵休眠省電精算**。

---

## 👑 Open-Core 商業授權分層（Community vs. Pro）

| 核心能力 | Community 社群開源版 (免費) | Pro 專業旗艦版 (商業授權) |
| :--- | :---: | :---: |
| **節點規模與機櫃分組** | 單一機櫃 / 最高 8 節點 | **無限節點 + 多機櫃分組 (Multi-Rack)** |
| **首次開機設定精靈 + AES 加密 SQLite 憑證庫** | ✅ 完整支援 | ✅ 完整支援 |
| **UDP 自動發現 + 新節點核准配對 (`X-Rack-Agent-Token`)** | ✅ 完整支援 | ✅ 完整支援 |
| **100% 斷網可用離線前端 (Vite + Vue 3 + xterm.js)** | ✅ 完整支援 | ✅ 完整支援 |
| **跨平台 Agent (x86 Mini PC / Proxmox / Jetson / RPi)** | ✅ 完整支援 | ✅ 完整支援 |
| **網通驅動插件 (CM754 / ASUS / SNMP v2c / OpenWrt)** | ✅ 基礎插件 | ✅ **解鎖 UniFi / MikroTik 進階驅動** |
| **一鍵邊緣 AI 應用市集 (Ollama / Open WebUI / OpenClaw)** | ✅ 基礎引擎與對話台 | ✅ **解鎖 OpenClaw 自動配對代理與語音模型** |
| **省電度數 (`kWh`) 與電費精算歷史報表** | 即時瓦數顯示 | ✅ **完整月度省電金額、減碳量與 90 天曲線** |
| **SMART 異常告警 & 全機櫃批量 OTA 更新** | 面板內告警 / 單機更新 | ✅ **Telegram/LINE/Discord 推播 + 一鍵批量 OTA 與 15s 自動回滾** |

---

## ⚡ 三種開箱即用部署方式

### 方式 A：預封裝 Raspberry Pi OS 映像檔（零指令、免接螢幕）
1. 執行 `sudo bash packaging/pi-image/build-img.sh` 產出 `RackMaster-OS-v2.0.0-arm64.img.xz`（或自 Releases 下載）。
2. 使用 **Raspberry Pi Imager** 燒錄至記憶卡並插電開機。
3. 瀏覽器直接開啟 **`http://rackmaster.local:8080`**，依 **4 步驟首次開機設定精靈** 完成管理員建立與區網節點配對！

### 方式 B：Linux / 樹莓派 / x86 Mini PC 一行指令安裝
```bash
# 1. 安裝主控中心 (Master Controller)
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash

# 2. 在任何受控節點 (x86 Mini PC / Proxmox / NVIDIA Jetson / 樹莓派) 安裝通用 Agent
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

### 方式 C：Docker Compose 一鍵啟動
```bash
docker compose up -d
```

---

## 🗂️ v2.0 模組化專案架構

```text
NAS/
├── VERSION                          # 語意化版本號 (2.0.0)
├── Dockerfile & docker-compose.yml  # 容器化 All-in-One 部署
├── frontend/                        # Vite + Vue 3 + Tailwind + xterm.js 100% 離線模組化原始碼
├── master/
│   ├── core/                        # SQLite WAL 資料庫、AES/Fernet 憑證加密庫、JWT、Open-Core 授權與無痛遷移
│   ├── plugins/                     # 通用網通插件總線 (SNMP v2c, OpenWrt, UniFi, MikroTik, CM754, ASUS)
│   ├── services/                    # AI 應用市集、省電電費精算、SMART 推播告警、批量 OTA 自動回滾、夜間休眠
│   └── static/                      # 本地編譯完成的零外部 CDN 靜態前端產物
├── agents/
│   ├── universal/                   # 跨平台 x86 Mini PC / Proxmox / RAPL 瓦數 / SMART 統一 Agent
│   ├── jetson/                      # NVIDIA Jetson AGX Xavier / Orin / Nano 專用 Agent
│   └── rpi_worker/                  # 樹莓派輕量運算節點 Agent
├── packaging/                       # Avahi mDNS (rackmaster.local) 與 Raspberry Pi .img.xz 映像檔封裝工具
└── tests/                           # 完整自動化回歸與 v2.0 資安/授權驗收測試套件
```
