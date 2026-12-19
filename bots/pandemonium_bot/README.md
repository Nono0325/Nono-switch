# 🍷 Femme Soule (法姆・蘇爾) — Discord AI Companion Bot

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](../../LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](./requirements.txt)
[![Docker Multi-Arch](https://img.shields.io/badge/docker-amd64%20%7C%20arm64-brightgreen.svg)](./Dockerfile)

以獨立遊戲《酒鬼女神的酒詭》（*Pandemonium*）角色「群魔殿女酒保・法姆蘇爾」為靈感打造的 **100% 免費非官方粉絲二創 Discord AI 陪聊機器人**。

## ✨ 核心特色
- **四階段動態微醺人設**：依醉意（清醒 → 微醺 → 濃醉病嬌 → 醉倒撒嬌）與好感度即時切換語氣。
- **公開多伺服器資料隔離（Multi-Guild Isolation）**：SQLite WAL 以 `(guild_id, user_id)` 分區儲存好感度、醉意與對話記憶，`/rank` 排行榜嚴格限定於目前伺服器，零跨群資料外洩；支援 `AutoShardedBot` 與單人每分鐘防洗頻限流。
- **本地 + 雲端混合 AI 路由**：優先呼叫本地 Ollama（含 `keep_alive` 常駐 VRAM 暖機、`qwen3` 自動關閉思考塊、Discord 串流即時編輯），離線時可無縫切換 **Gemini** 或 **OpenAI**。
- **8 情緒防重複自動配圖（空白槽位合規版）**：公開版不含第三方版權圖片；可自由放入原創或合法授權貼圖至 `assets/moods/custom/`（或透過 Rack Master Web UI 上傳），未放圖時自動優雅降級為純文字陪聊。
- **內建官方二創與直播規範提醒**：`/guideline` 與 `/about` 指令隨時可查。

---

## 🚀 1 分鐘快速啟動

### 方式一：Docker Compose（推薦，支援 PC / VPS / 樹莓派）
```bash
cp .env.example .env
# 編輯 .env 填入 DISCORD_BOT_TOKEN（以及 OLLAMA_ENDPOINTS 或 GEMINI_API_KEY / OPENAI_API_KEY）
docker compose up -d
```

### 方式二：Linux / Raspberry Pi 原生 Systemd 服務
```bash
cp .env.example .env
nano .env
chmod 600 .env
bash deploy/install-on-pi4.sh
```

> **提示**：請至 Discord Developer Portal → Bot → 開啟 **Message Content Intent**，即可在 `/set-channel` 設定的專屬吧台頻道免 `@` 直接聊天。

---

## 💬 斜線指令一覽
| 指令 | 功能說明 |
| :--- | :--- |
| `/chat <訊息>` | 與法姆・蘇爾進行微醺 AI 陪聊（亦支援 `@提及`、回覆、私訊 DM） |
| `/toast <酒單>` | 請法姆喝特調酒（提升醉意與好感度，觸發四階段語氣變化） |
| `/sober` | 遞上醒酒水（降低 30% 醉意） |
| `/profile` | 查看自己在本伺服器的好感階級、醉意與累計陪聊次數 |
| `/rank` | 查看**本伺服器專屬**的「頭號達令」好感度排行榜 |
| `/forget` | 清除法姆在本伺服器對你的短期對話記憶（保留好感度） |
| `/set-channel` / `/unset-channel` | 【管理員】設定／取消免 `@` 自動陪聊的專屬吧台頻道 |
| `/ai-status` | 查看目前本地 Ollama 與雲端備援引擎延遲與健康狀態 |
| `/guideline` / `/about` | 查閱《酒鬼女神的酒詭》官方粉絲二創與實況營利提醒 |

---

## 📜 法律條款與二創聲明
- **服務條款**：[TERMS.md](./TERMS.md)
- **隱私權政策**：[PRIVACY.md](./PRIVACY.md)
- 本機器人為非官方免費開源粉絲衍生作品，不隸屬原著作權方，請勿將本機器人包裝上架至 Steam、Epic、主機商店或行動應用程式商店進行商業販售。
