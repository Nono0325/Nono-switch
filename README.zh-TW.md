# Rack Master OS v13.0 — 模組化邊緣 AI、Cloud NAS 與異質機櫃作業系統

[![CI & DevSecOps](https://github.com/Nono0325/Nono-switch/actions/workflows/ci.yml/badge.svg)](https://github.com/Nono0325/Nono-switch/actions/workflows/ci.yml)
[![Release](https://github.com/Nono0325/Nono-switch/actions/workflows/release.yml/badge.svg)](https://github.com/Nono0325/Nono-switch/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Arch: amd64 | arm64](https://img.shields.io/badge/arch-amd64%20%7C%20arm64-brightgreen.svg)](./Dockerfile)

**語言：** [English](./README.md) | **繁體中文**

**Rack Master OS** 是一套專為 **異質多機迷你伺服器機櫃（Raspberry Pi 4/5 + NVIDIA Jetson + Windows RTX GPU 主機 + 網管交換機／路由器）** 打造的 100% 地端運行集中控制作業系統。

採用 **極簡主義（Minimalism）** 雙主題設計（**極簡曜石黑 Obsidian**／**瑞士極簡白 Swiss Light**，繁體中文／English／日本語 100% 離線零 CDN），深度整合 **微核心插件市集（Plugin SDK v2）**、**本地 AI 彈性算力池**、**獨立 Cloud NAS**、**五層 NVMe SSD → microSD 自動容災**、**Auto-OTA v2 簽章滾動升級** 與 **企業級資安加固**。

---

## 30 秒零硬體即時試玩（Demo 沙盒模式）

手邊還沒有樹莓派或 Jetson？直接用一行 Docker 啟動內建 6 節點虛擬機櫃的互動展示環境：

```bash
docker run --rm -p 8080:8080 -e RACKMASTER_DEMO_MODE=1 ghcr.io/nono0325/rack-master:latest
```

開啟 `http://localhost:8080`，輸入預設帳號 `demo`／密碼 `rackmaster-demo` 即可體驗完整即時儀表板（所有關機／重啟控制均安全模擬）。

---

## 3 分鐘快速部署

### 方式一：Docker Compose（推薦，支援 `linux/amd64` & `linux/arm64`）

```bash
git clone https://github.com/Nono0325/Nono-switch.git rack-master
cd rack-master
docker compose up -d
```

搭配 **Caddy 自動 HTTPS**（支援內網 TLS 或公開 Let's Encrypt 憑證）：

```bash
RACK_DOMAIN=rackmaster.local docker compose -f docker-compose.https.yml up -d
```

### 方式二：Linux / 樹莓派 / Jetson 一鍵原生部署

```bash
# 安裝主控台 (Master)
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install.sh | bash

# 於工作節點 (Pi / Jetson) 安裝遙測代理 (Agent)
curl -fsSL https://raw.githubusercontent.com/Nono0325/Nono-switch/main/install-agent.sh | bash
```

Windows GPU 工作站無黑窗背景代理（支援 Pull-OTA、WoL 喚醒與遊戲自動讓出 GPU）：

```powershell
powershell -ExecutionPolicy Bypass -File .\install-agent.ps1
```

---

## 核心功能一覽（v13.0）

| 類別 | 模組 / 插件 | 核心能力 |
| :--- | :--- | :--- |
| **核心 OS（受保護）** | 總覽 · Cloud NAS · 網安 · 能源 · 系統設定 | 全機櫃即時節點卡片與任務進度、獨立 Cloud NAS (`:8090`，支援資料夾分享／QR Code／拖曳上傳)、雙層防火牆 + AdGuard + Canary 蜜罐、即時電費與夜間省電排程 |
| **五層雙碟容災（v12.2）** | NVMe SSD → microSD 自動切換與一鍵回切 | 硬體 Watchdog + 鎖記憶體 C 守護程式 (`rack_ssd_guard`) + 每日/每週線上 SQLite 一致性冷備份至備援 SD 卡 + 網頁一鍵回切 NVMe SSD |
| **本地 AI 與工作台** | 彈性算力池 · 模型雷達 · AI 離線修復看門狗 · 課程講義秒查 · GitHub 每週熱門 · 國際新聞晨報 | 全機櫃自動搜尋本地模型、RTX GPU 自動 WoL 與遊戲讓路、服務異常自動本地 AI 根因分析與白名單修復、PPT/PDF 自動分類與快速瀏覽 |
| **微核心插件生態** | 原生插件 (`P1`–`P11`) + 容器插件商店 (`P5`–`P10`) | 語音轉文字 AI 筆記、訂閱與保固管家、網頁剪藏、網路診斷工具、資工碩班二階書審顧問；以及防 OOM 一鍵部署 Stirling-PDF / Vaultwarden / Immich / Jellyfin / Kavita / AriaNg |
| **實體硬體與智慧家庭** | 2.8 吋觸控螢幕 · Home Assistant & Matter | SPI TFT 實體儀表板遠端換頁／調光／息屏、GPIO 繼電器電源控制、IPv6 Matter Bridge |
| **自動維運 (Auto-OTA v2)** | 全機櫃版本自動滾動升級 | Linux SSH TOFU + Windows Pull-OTA、`SHA256` + `Ed25519` 簽章校驗、金絲雀升級與 15 秒異常自動回滾 |

---

## 獨立同人專案：Femme Soule Discord AI 陪聊機器人

本專案另附完全解耦的免費非官方二創專案 **[Femme Soule Discord Bot](./bots/pandemonium_bot/README.md)**（支援多伺服器 SQLite 資料隔離、四階段微醺動態人設、本地 Ollama / Gemini / OpenAI 混合路由、獨立 `Dockerfile` 與空白情緒貼圖上傳槽位）。

如需將其獨立拆分為專屬公開倉庫（推薦與商業授權路線分離）：

```bash
bash scripts/export_femme_bot_repo.sh ../femme-soule-bot
```

---

## 資安架構與自動化驗證

完整資安政策與漏洞通報流程請參閱 **[SECURITY.md](./SECURITY.md)**。執行本機全套離線驗證與合規檢查：

```bash
python scripts/sync_version.py --check
python scripts/run_full_check.py --offline
python -m unittest bots.pandemonium_bot.tests.test_pandemonium_bot -v
```

---

## 授權與文件

- **開源授權**：[MIT License](./LICENSE)（100% 地端運行、零雲端追蹤）
- **變更日誌**：[CHANGELOG.md](./CHANGELOG.md)
- **貢獻指南**：[CONTRIBUTING.md](./CONTRIBUTING.md)
- **免責聲明**：[DISCLAIMER.md](./DISCLAIMER.md)
