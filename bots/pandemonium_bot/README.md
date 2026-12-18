# 🍸 Pandemonium Bot —《酒鬼女神的酒詭》病嬌酒鬼女神 AI 陪聊機器人

> **非官方粉絲二創（Unofficial Fan Bot）**，致敬原創獨立遊戲《酒鬼女神的酒詭（PUKEY GODDESS SHOT TRICK）》（WHO YOU / Alliance Arts）。本專案純為個人非商業社群陪聊機器人，嚴格遵循官方二創與直播規範。

## 功能一覽
- **自然零門檻陪聊**：支援 `@提及`、直接回覆她的訊息、私訊 DM、`/chat`，或由管理員以 `/set-channel` 指定專屬「群魔殿吧台」免 `@` 直接聊。
- **法姆・蘇爾四階段動態醉意人設**：`微醒魅惑 (0–29%)` → `微醺黏人 (30–69%)` → `爛醉病嬌 (70–94%)` → `醉倒撒嬌 (95–100%)`，會隨時間自然醒酒，深夜時段更黏人。
- **微醺互動指令**：`/toast` 請她喝特調升醉意與好感、`/sober` 遞醒酒水降醉意、`/profile` 查看關係階級、`/rank` 頭號達令榜、`/forget` 清除短期記憶。
- **機櫃免費 AI 混合路由（方案 A）**：預設優先串接機櫃本地 **Ollama 彈性算力池（RTX 4070 PC → Jetson AGX Xavier 自動切換）**，並預留 **Gemini / OpenAI API** 欄位隨時切換或備援。
- **官方二創與實況合規**：內建 `/guideline` 與 `/about`（特別提醒直播營利請從標題畫面開始、跳過開場影片以免 Content ID 限制）。

---

## 3 步取得 Discord Bot Token 並上線

1. 前往 [Discord Developer Portal](https://discord.com/developers/applications) → 點 **New Application** 建立機器人（例：`法姆・蘇爾`）。
2. 左側點 **Bot**：
   - 點 **Reset Token** 複製 Token。
   - 往下捲到 **Privileged Gateway Intents**，**務必開啟 `MESSAGE CONTENT INTENT`**（否則群組 `@提及` 與專屬頻道無法讀取對話）並點 **Save Changes**。
3. 左側點 **OAuth2 → URL Generator**：
   - Scopes 勾選：`bot`、`applications.commands`
   - Bot Permissions 勾選：`Send Messages`、`Read Message History`、`Embed Links`、`Add Reactions`
   - 複製產生的網址到瀏覽器，邀請機器人加入您的 Discord 伺服器！

---

## 啟動方式

### 方式一：於 Pi 4 Master（NVMe SSD）24/7 常駐運行（推薦）
```bash
cd /home/nono-pi4-4g-02/rack-master/bots/pandemonium_bot
cp .env.example .env
nano .env   # 填入 DISCORD_BOT_TOKEN=...
bash deploy/install-on-pi4.sh
```

### 方式二：於本機 Windows PC 測試啟動
```powershell
cd c:\Nono\NAS\bots\pandemonium_bot
copy .env.example .env
# 編輯 .env 填入 DISCORD_BOT_TOKEN 與 OLLAMA_ENDPOINTS=http://127.0.0.1:11434
pip install -r requirements.txt
python bot.py
```
