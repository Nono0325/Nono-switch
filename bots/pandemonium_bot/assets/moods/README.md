# Femme Soule 情緒貼圖與立繪槽位說明（公開版合規設計）

為尊重原作者與同人繪師版權，並保持 Git 倉庫輕量（`< 5 MB`），**公開發行版不包含第三方貼圖與遊戲素材檔案**。機器人在沒有貼圖時仍可正常進行純文字陪聊；只要放入您自己的原創插畫或經合法授權之貼圖，即會自動依對話語氣與醉意切換配圖！

## 支援的 8 種情緒槽位（支援多張防重複隨機輪播）

將 `.gif` / `.webp` / `.png` / `.jpg` 放入本資料夾（或 `custom/` 子資料夾，或透過 **Rack Master Web UI → Femme Soule 設定中心** 直接拖曳上傳）：

| 情緒 ID | 說明 | 命名範例（支援多張變體） |
| :--- | :--- | :--- |
| `smug` | 🍸 微醒魅惑 (微笑晃酒) | `smug.gif`, `smug_2.png`, `smug_3.gif` |
| `happy` | 🥂 開心乾杯 (舉杯甜笑) | `happy.gif`, `happy_2.gif` |
| `tipsy` | 🍷 微醺臉紅 (托腮撩人) | `tipsy.gif`, `tipsy_2.png` |
| `yandere` | 🖤 病嬌狂愛 (紅瞳凝視) | `yandere.gif`, `yandere_2.gif` |
| `drunk` | 💫 醉倒撒嬌 (迷糊趴吧台) | `drunk.gif`, `drunk_2.gif` |
| `pout` | 💢 鼓臉嬌嗔 (吃醋撒嬌) | `pout.gif`, `pout_2.png` |
| `gentle` | 🕯️ 溫柔關心 (暖心遞飲) | `gentle.gif`, `gentle_2.png` |
| `surprise` | ✨ 驚訝睜眼 (意外好奇) | `surprise.gif`, `surprise_2.gif` |

## 優先順序
1. `assets/moods/custom/<mood>*.{gif,webp,png,jpg}`（透過 Web UI 上傳的自訂圖片）
2. `assets/moods/<mood>*.{gif,webp,png,jpg}`（本機資料夾放置的圖片）
3. 若該情緒暫無圖片，自動嘗試 `smug`；若全部槽位皆空，則優雅降級為純文字回覆。
