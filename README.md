# Rack Master v11.1 — Modular Edge AI, Cloud NAS & Rack OS

專為 **異質多機迷你伺服器機櫃（Raspberry Pi + NVIDIA Jetson + Windows RTX PC + 網通設備）** 打造的軟硬整合集中控制作業系統，採用 **極簡主義（Minimalism）** 雙主題設計（**極簡曜石黑 Obsidian**／**瑞士極簡白 Swiss Light**，繁體中文／English／日本語 100% 離線零 CDN），整合 **微核心插件化市集（Plugin SDK v2）**、**Auto-OTA v2 自動滾動更新**、**獨立 Cloud NAS**、**本地 AI 彈性算力池** 與 **企業級資安加固**。

---

## 核心功能與微核心插件生態（v11.1）

| 類別 | 模組 / 插件 | 核心能力 |
| :--- | :--- | :--- |
| **核心 OS (受保護)** | 總覽 · Cloud NAS · 網安 · 能源 · 系統設定 | 全機櫃 8 節點即時卡片與專案進度、獨立 Cloud NAS (`:8090`, OTP/QR 分享/PCIe & USB 掛載)、雙層防火牆 + AdGuard + Canary 蜜罐、電費精算與夜間省電、AI 維運看門狗與 Kali SQLite 熱備援 |
| **原生輕量插件 (`P1`–`P4`)** | 🎙️ 語音轉文字 AI 筆記 · 📦 訂閱與保固管家 · 🔖 AI 網頁剪藏庫 · 📡 網路診斷工具箱 | 零額外容器常駐記憶體；支援音檔/逐字稿本地 AI 重點摘要、訂閱與硬體保固到期前 3 天推播、SSRF 防護離線網頁存檔、Ping / DNS AdGuard 驗證 / 埠口掃描 / 內網測速 / WoL |
| **容器插件商店 (`P5`–`P10`)** | 📄 Stirling-PDF · 🔐 Vaultwarden · 📸 Immich · 📥 AriaNg · 📚 Kavita · 🎬 Jellyfin | **Plugin SDK v2** 一鍵部署：安裝前自動檢查可用記憶體防 OOM、透過 SSH TOFU 安全部署、自動放行區網 UFW、自動註冊側邊欄、支援一鍵卸載（保留或清除資料夾） |
| **AI 與工作台外掛** | 🎓 課程講義秒查 · 🔥 模型雷達與算力池 · 🛠️ AI 開發工廠 · 💬 Open WebUI · 🤖 OpenClaw · 🐙 GitHub 熱門專案 · 📰 每日國際新聞 | 全機櫃本地模型自動搜尋、`auto:fast` / `auto:deep` 智慧雙機分流（RTX 4070 休眠自動 WoL 喚醒 + 遊戲自動讓出 GPU）、PPT/PDF 自動分類與 AI 秒查、每週 GitHub Trending 與自訂新聞晨報 |
| **實體硬體與智慧家庭** | 🖥️ 2.8 吋實體觸控螢幕 · 🏡 Home Assistant & Matter | ILI9341 SPI0 + XPT2046 觸控儀表板（遠端畫面/亮度/息屏控制 + 異常一鍵 AI 修復）、IPv6 Matter Bridge 直連 Google Home、GPIO 繼電器電源控制 |
| **自動維運 (Auto-OTA v2)** | 全機櫃節點版本自動更新 | Linux SSH + Windows HTTP Pull-OTA 雙模派送、版本 + `SHA256` + `Ed25519` 簽章校驗、每日維護窗金絲雀滾動升級、忙碌順延與 15 秒健康檢查自動回滾 |

> 所有非核心官方外掛與使用者自訂插件皆可在 **「系統設定與 OTA → 🧩 插件市集與模組」** 自由 **啟用／停用、修改名稱／圖示／分組／JSON 組態、刪除卸載、或一鍵重新安裝**。

---

## 企業級資安架構（詳見 [SECURITY.md](./SECURITY.md)）

- **非對稱 Ed25519 離線授權 (`RMPRO2-`) & OTA 程式碼簽章**：開源碼僅嵌入 Ed25519 公鑰，支援 `RACKMASTER_STRICT_ED25519=1` 商業嚴格模式。
- **SSH TOFU 主機金鑰指紋釘選 + 安全 Stdin Sudo**：全面淘汰 `AutoAddPolicy()` 與 `echo <pw> | sudo -S`，防範區網 MITM 與命令列密碼側錄。
- **零硬編碼去個人化設計**：所有網域、主金鑰與 Token 皆透過環境變數或 SQLite Fernet 加密庫載入。
- **OWASP Web 防護**：完整 `CSP`、`HSTS`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: SAMEORIGIN`、JWT `HttpOnly` Cookie、TOTP 2FA、RBAC 權限與 API 速率限制。

---

## 快速安裝與自動化測試

```bash
# Docker Compose 一鍵啟動（支援環境變數注入主金鑰、CORS 與 Ed25519 嚴格模式）
docker compose up -d
```

```bash
# Linux / 樹莓派 / Jetson 一鍵部署
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

Windows 工作站無黑窗開機自啟動（支援 Pull-OTA 與彈性 GPU 算力池）：
```powershell
powershell -ExecutionPolicy Bypass -File .\install-agent.ps1
```

執行自動化驗證與資安閘門測試：
```bash
python tests/test_v111_plugin_ecosystem.py
python tests/test_v110_product_security_plugins.py
python tests/test_v101_node_audit_ota.py
python tests/test_v10_upgrades.py
python tests/test_v33_i18n.py
```

---

## 法律聲明、免責條款與開源授權

- **開源授權**：本專案採用 **[MIT License](./LICENSE)** 釋出，100% 地端運行、零雲端遙測追蹤。
- **安全通報**：請參閱 **[SECURITY.md](./SECURITY.md)**。
- **免責聲明**：使用前請詳閱 **[DISCLAIMER.md](./DISCLAIMER.md)**（選裝量化模組僅供模擬研究與教學演練，不構成任何投資建議）。
