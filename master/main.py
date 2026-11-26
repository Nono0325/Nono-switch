# ==============================================================================
#  Rack Master - 統一主入口 (Unified Controller Entry Point)
#  架構說明:
#    本程式碼已將架構完全解耦為兩大獨立模組：
#      1. 伺服器模組 (server.py)   : 專責 HTTP API、WebSocket 即時推播、Web SSH 與靜態前端
#      2. 監聽器模組 (listener.py) : 專責 UDP 廣播監聽、CM754交換機/節點指標定時探測採集
#    main.py 負責協同整合兩者，支援一鍵同時啟動伺服器與監聽器。
# ==============================================================================

import os
import sys
import logging
import uvicorn

# 導入解耦後的伺服器與監聽核心
from listener import RackListener
from server import create_app

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("RackMaster.Main")

# 1. 實例化背景監聽與採集核心
listener = RackListener()

# 2. 實例化 Web 伺服器並注入監聽器
app = create_app(listener=listener)

# 3. 為了維持既有測試 (tests/test_all.py) 與擴充模組之 100% 相容性，導出核心參照
registry = listener.registry
discovery = listener.discovery
collector = listener.collector
gpio = listener.gpio
pihole = listener.pihole
tailscale = listener.tailscale
ha = listener.ha
config = listener.config

if __name__ == "__main__":
    server_conf = config.get("server", {})
    host = server_conf.get("host", "0.0.0.0")
    port = server_conf.get("port", 8080)
    print("=" * 70)
    print(f"🚀 啟動 Rack Master 全功能整合系統 (伺服器 + 監聽器)")
    print(f"   💻 Web 控制中心 : http://{host}:{port}")
    print(f"   📡 監聽與採集   : UDP 9102 發現 + CM754/節點健康輪詢")
    print("=" * 70)
    uvicorn.run(app, host=host, port=port, log_level="info")
