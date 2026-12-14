"""
Rack Master v9.1 — Local Model Discovery, News Custom Needs & AI Watchdog Verification Suite
"""

import asyncio
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.local_model_registry import LocalModelRegistry
from services.news_service import NewsService
from services.ai_watchdog_service import AIWatchdogService, WHITELIST_CONTAINERS, WHITELIST_SERVICES


class TestV91Upgrade(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)

    def tearDown(self):
        self.db = None
        self.tmp.cleanup()

    def test_01_local_model_registry_resolution_and_fallback(self):
        reg = LocalModelRegistry(self.db)
        # 注入模擬跨節點探索結果（RTX 4070 + AGX Xavier）
        reg._cache_ts = 9999999999.0
        reg._cache = {
            "models": [
                {
                    "value": "pc_rtx4070::qwen2.5:14b",
                    "name": "qwen2.5:14b",
                    "node_id": "pc_rtx4070",
                    "node_name": "Nono RTX 4070 PC",
                    "role": "elastic_pc",
                    "priority": 100,
                    "ollama_url": "http://192.168.50.59:11434",
                    "size_gb": 9.0,
                    "loaded": True,
                    "yielding": False,
                },
                {
                    "value": "jetson_agx::qwen3:8b",
                    "name": "qwen3:8b",
                    "node_id": "jetson_agx",
                    "node_name": "Jetson AGX Xavier",
                    "role": "base_cluster",
                    "priority": 50,
                    "ollama_url": "http://192.168.50.253:11435",
                    "size_gb": 5.2,
                    "loaded": False,
                    "yielding": False,
                },
                {
                    "value": "jetson_agx::qwen2.5-coder:7b",
                    "name": "qwen2.5-coder:7b",
                    "node_id": "jetson_agx",
                    "node_name": "Jetson AGX Xavier",
                    "role": "base_cluster",
                    "priority": 50,
                    "ollama_url": "http://192.168.50.253:11435",
                    "size_gb": 4.7,
                    "loaded": False,
                    "yielding": False,
                },
            ]
        }

        # Auto 優先 RTX 4070
        url, model, node = asyncio.run(reg.resolve_model(""))
        self.assertEqual(model, "qwen2.5:14b")
        self.assertEqual(url, "http://192.168.50.59:11434")

        # 精準指定 AGX qwen3:8b
        url2, model2, node2 = asyncio.run(reg.resolve_model("jetson_agx::qwen3:8b"))
        self.assertEqual(model2, "qwen3:8b")
        self.assertEqual(url2, "http://192.168.50.253:11435")

        # 舊版不存在的 qwen2.5:1.5b 優雅降級至最佳在線模型
        url3, model3, _ = asyncio.run(reg.resolve_model("qwen2.5:1.5b"))
        self.assertEqual(model3, "qwen2.5:14b")

    def test_02_news_custom_needs_and_keyword_rss(self):
        svc = NewsService(self.db)
        svc.update_settings({
            "focus_keywords": "NVIDIA, 台積電",
            "exclude_keywords": "娛樂, 八卦",
            "custom_prompt": "請聚焦半導體與 AI 供應鏈",
        })

        # 關閉其餘外部來源，只測試 mock_xml 離線隔離行為
        for s in svc.list_sources():
            if s["id"] != "bbc_world":
                svc.toggle_source(s["id"], False)

        sample_rss = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Test</title>
          <item><title>NVIDIA launches next-gen Rubin GPU</title><link>https://example.com/1</link><description>AI chips boom</description></item>
          <item><title>某藝人娛樂八卦頭條</title><link>https://example.com/2</link><description>娛樂新聞</description></item>
          <item><title>Global market update</title><link>https://example.com/3</link><description>Stocks steady</description></item>
        </channel></rss>"""
        asyncio.run(svc.sync_all_sources(mock_xml_by_source={"bbc_world": sample_rss}))

        # 排除「娛樂」後剩 2 篇，且 NVIDIA 命中 focus
        arts = svc.list_articles()
        titles = [a["title"] for a in arts]
        self.assertFalse(any("娛樂" in t for t in titles))
        nv = next(a for a in arts if "NVIDIA" in a["title"])
        self.assertIn("nvidia", nv["matched_focus"])

        # 只看關注
        focus_arts = svc.list_articles(focus_only=True)
        self.assertEqual(len(focus_arts), 1)
        self.assertIn("NVIDIA", focus_arts[0]["title"])

        # 一鍵新增關鍵字新聞源
        kw_res = svc.add_keyword_source("台積電", category="tech", lang="zh-TW")
        self.assertEqual(kw_res["status"], "added")
        self.assertTrue(any("news.google.com/rss/search" in s["url"] for s in kw_res["sources"]))

    def test_03_ai_watchdog_whitelist_and_circuit_breaker(self):
        wd = AIWatchdogService(self.db)
        # 1. 非白名單動作或容器必須強制安全攔截
        ok, msg = wd._execute_whitelisted_action_sync("rpi_4g_ha", "rm_rf_root", "/")
        self.assertFalse(ok)
        self.assertIn("安全攔截", msg)

        ok2, msg2 = wd._execute_whitelisted_action_sync("rpi_4g_ha", "restart_container", "evil;rm -rf /")
        self.assertFalse(ok2)
        self.assertIn("安全攔截", msg2)

        # 2. 模擬服務離線事件（僅告警模式測試）
        wd.update_settings({"auto_heal_enabled": False})
        inc = asyncio.run(wd.handle_service_down(
            {"id": "matter_hub", "name": "Google Home Matter", "node_id": "rpi_4g_ha", "url": ""},
            {"note": "ConnectTimeout", "status_code": 0},
            force_manual=True,
            force_fallback=True,
        ))
        self.assertIsNotNone(inc)
        self.assertEqual(inc["status"], "open")
        self.assertFalse(inc["action_executed"])
        self.assertEqual(wd.get_overview()["open_count"], 1)

        # 標記已處理
        wd.resolve_incident(inc["id"])
        self.assertEqual(wd.get_overview()["open_count"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
