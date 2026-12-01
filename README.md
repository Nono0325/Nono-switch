# Rack Master v3.0 — Minimalist Edge AI, Quant & Rack OS

專為 **迷你伺服器機櫃（Homelab / Edge AI & Quant Lab）** 打造的軟硬整合集中控制作業系統，採用對標科技與金融精品的 **極簡主義（Minimalism）** 介面設計（支援 **極簡曜石黑 Obsidian** 與 **瑞士極簡白 Swiss Light** 一鍵切換），將全機櫃硬體遙測、各機即時專案進度、OKX 模擬盤自我學習量化、自然語言 AI 開發工廠、雙層防火牆與每日國際新聞收斂為 **5 大清晰領域**。

---

## 五大精簡功能領域

| 領域 | 包含模組 | 核心能力 |
| :--- | :--- | :--- |
| **總覽 (Overview)** | 機架與專案總覽、夜間省電、安全配對 | **每台機器即時執行的專案與進度條**、Xavier 算力佇列狀態、每台自訂睡眠策略、CM754 / ASUS 網路骨幹 |
| **工作台 (Workspace)** | AI 開發工廠 · 邊緣 AI 市集 · 國際新聞 | 自然語言多檔生成 + AST/防洩密安檢 + 隔離沙盒自動修復 + GitHub 安全推送；Ollama / OpenClaw / Open WebUI；8 源免費國際 RSS + 08:00 繁中 AI 晨報 |
| **量化金融 (Finance)** | OKX 量化模擬引擎與影子擂台 | 預設鎖死本地紙上模擬 / OKX 官方模擬盤（實體鎖防誤開實盤 + 禁提幣金鑰）、硬風控防火牆（-3% 日熔斷 / -8% 回撤 / 急停）、每週自動喚醒 Xavier Walk-Forward 自我學習與每日 AI 覆盤 |
| **安全與設施 (Infrastructure)** | 防火牆與網安 · 省電告警 · NAS · HA | 應用層 WAF 防爆破 + 7 項核心防鎖死規則 + UFW 30 秒自動回滾、電費精算與 SMART 推播、PCIe NAS、Home Assistant |
| **系統 (System)** | 設定、Open-Core 授權與批量 OTA | AES/Fernet SQLite 加密憑證庫、JWT 安全登入、節點一鍵批量 OTA 與自動回滾 |

---

## 底層架構與效能優化 (v3.0)

- **Xavier 算力互斥佇列 (`master/services/compute_queue.py`)**：序列化派往 Jetson AGX Xavier 的所有重度 AI/訓練任務，防止併發互搶逾時，並於機架總覽即時呈現排程進度。
- **全機櫃專案追蹤器 (`master/services/workload_tracker.py`)**：彙整 Pi 4 Master / Jetson Xavier / Jetson Nano / Pi 4 HA / Windows PC 上所有專案與完成百分比，搭配 **15 秒 TTL 背景快取** 零阻塞 2 秒 WebSocket 主迴圈。
- **100% 離線前端與統一測試總入口**：Vite + Vue 3 + Tailwind 零外部 CDN，一行執行全系統 5 大自動化回歸測試。

---

## 快速安裝與自動化測試

```bash
# 一鍵執行全系統 5 大自動化測試套件 (Core v2 + Quant Safety + Dev Studio + Firewall/News + Minimalist v3)
python tests/run_all_suites.py
```

```bash
# Linux / 樹莓派 / x86 Mini PC 一鍵部署
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

Windows 工作站無黑窗開機自啟動：
```powershell
powershell -ExecutionPolicy Bypass -File .\install-agent.ps1
```

---

## 專案目錄結構

```text
NAS/
├── VERSION                          # 語意化版本號 (3.0.0-rc1)
├── Dockerfile & docker-compose.yml  # 容器化 All-in-One 部署
├── frontend/                        # Vite + Vue 3 + Minimalist Design Tokens 100% 離線原始碼
├── master/
│   ├── core/                        # SQLite WAL 加密庫、JWT、Open-Core 授權與資料遷移
│   ├── plugins/                     # 網通插件總線 (CM754, ASUS, SNMP v2c, OpenWrt, UniFi, MikroTik)
│   ├── services/                    # compute_queue, workload_tracker, quant_*, dev_studio, firewall, news, night_mode, ai_marketplace
│   └── static/                      # 本地編譯零 CDN 靜態產物
├── agents/
│   ├── universal/                   # Windows / Linux x86 / Proxmox 通用 Agent
│   ├── jetson/                      # NVIDIA Jetson AGX Xavier / Nano Agent
│   ├── rpi_worker/                  # 樹莓派輕量運算節點 Agent
│   └── quant_trainer/               # Jetson Xavier Purged Walk-Forward GBDT 自我學習訓練器
├── packaging/                       # Avahi mDNS 與 Raspberry Pi 映像檔封裝工具
└── tests/                           # 5 大自動化安全與功能測試套件 + run_all_suites.py
```

---

## 法律聲明、免責條款與開源授權

- **開源授權**：本專案採用 **[MIT License](./LICENSE)** 釋出，按「現況」（AS IS）提供，不附帶任何明示或默示保證。
- **重要免責與風險聲明**：使用前請務必詳閱 **[DISCLAIMER.md](./DISCLAIMER.md)**，包含：
  1. **非投資建議**：量化模擬模組（Rack Quant）僅供個人研究與模擬盤演練，不構成投資建議或獲利保證；使用者若自行操作實盤須全權自負風險與法規責任。
  2. **硬體與 AI 安全責任**：GPIO 電源控制、AI 生成程式碼與防火牆規則皆須使用者自行審核並僅於合法授權之自有設備執行。
  3. **第三方版權與商標**：新聞 RSS 內容著作權歸原媒體所有（僅供個人內網閱讀）；提及之 OKX、NVIDIA、Raspberry Pi、Home Assistant、Google Home 等商標均屬各權利人所有，本專案與其無任何官方隸屬關係。

