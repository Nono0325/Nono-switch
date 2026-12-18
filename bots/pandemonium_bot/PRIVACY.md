# 隱私權政策 / Privacy Policy — Femme Soule Discord Bot

**最後更新日期 / Last Updated:** 2026-12-18  
**適用應用程式 / Application:** Femme Soule (`Pandemonium Bot`, Application ID `1583461986216181762`)

---

## 一、我們收集哪些資料（Data We Collect）
為提供連貫的 AI 角色陪聊與互動體驗，本機器人僅在您主動互動（`@提及`、回覆、私訊、使用斜線指令，或於管理員設定之專屬頻道發言）時處理並儲存以下最少必要資料：
1. **Discord 識別資訊**：您的 Discord User ID 與顯示暱稱（Display Name）。
2. **角色互動狀態**：虛擬的「好感度」「微醺值」「請酒杯數」與累計對話次數。
3. **短期對話記憶**：您與本機器人最近數輪（預設 10～12 輪）之對話文字，用於維持上下文連貫，超出上限之舊紀錄會自動覆蓋清除。
4. **專屬頻道設定**：當伺服器管理員執行 `/set-channel` 時，僅記錄該文字頻道之 Channel ID 與 Guild ID。

> 本機器人**不會**收集您的電子郵件、電話、密碼、付款資訊或未互動頻道的任何訊息。

## 二、資料如何使用與 AI 推論說明（How Data Is Used）
- 您的對話文字僅用於即時生成 Femme Soule 之角色回覆。
- **優先本地私有運算**：本服務預設使用維運者自架之本地 Ollama 私有模型進行推論，資料不離開私有主機。
- **選配雲端 AI 備援**：若維運者另行啟用第三方雲端 AI（如 Google Gemini 或 OpenAI 相容 API），僅當次對話上下文會傳送至該服務以生成回覆，並受該供應商之隱私權政策規範。
- 我們**絕不出售、出租或向第三方廣告商分享**您的任何個人資料。

## 三、資料保存與您的刪除權利（Data Retention & Deletion）
您對自己的對話資料保有完整控制權：
- **即時清除記憶**：隨時於 Discord 輸入 **`/forget`**，系統將立即永久刪除您在本機器人中的所有短期對話記憶。
- **取消專屬頻道**：伺服器管理員可隨時輸入 **`/unset-channel`** 立即刪除該頻道的綁定紀錄。
- **完整帳號資料刪除**：如需一併刪除您的 User ID、好感度與互動統計，請聯繫伺服器管理員或於專案 GitHub Issues（`https://github.com/Nono0325/Nono-switch/issues`）提出刪除請求，我們將於 7 個工作日內完成清除。

## 四、兒童隱私（Children's Privacy）
本服務遵循 Discord 平台之最低年齡規範，不針對未滿 Discord 法定使用年齡之兒童收集個人資料。

---

## English Summary (Privacy Policy)
1. **Data Collected:** Only minimal data required for AI companion chat: Discord User ID, display name, virtual affection/tipsiness stats, a short rolling window of recent chat turns (default 10–12 turns) when interacting with the bot, and Channel/Guild IDs explicitly registered via `/set-channel`.
2. **Processing & Local-First AI:** Messages are used solely to generate AI replies. By default, inference runs locally on the operator's self-hosted Ollama hardware. We never sell or share user data for advertising.
3. **Your Controls & Deletion:** Run `/forget` in Discord at any time to immediately erase your stored conversation history. Server admins may run `/unset-channel` to remove channel bindings. For full profile deletion, open a request via `https://github.com/Nono0325/Nono-switch/issues`.
