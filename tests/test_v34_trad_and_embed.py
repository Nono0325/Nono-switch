"""
Rack Master v3.4 — Traditional Chinese Enforcement & Embedded Workspace Proxy Tests
驗證重點：
1. zh_traditional.to_traditional_tw 正確將簡體新聞轉為台灣繁體中文與慣用語，且不誤轉「通過」
2. NewsService 同步簡體 RSS 與讀取既有資料庫紀錄時全面強制繁體中文
3. /embed/openclaw 與 /embed/openwebui 受 JWT 保護 (未登入 401)，且 HTML/CSP 改寫與 base-path 注入正確
"""

import asyncio
import os
import sys
import tempfile
import unittest

from fastapi.testclient import TestClient

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from core.zh_traditional import to_traditional_tw
from services.news_service import NewsService
from routers.embed_proxy import rewrite_embedded_html, _relax_csp_for_iframe
from server import create_app


class TestV34TradAndEmbed(unittest.TestCase):
    def test_01_traditional_tw_news_conversion(self):
        """驗證簡體新聞與科技詞彙精準轉為台灣繁體中文"""
        src = "美国最高法院就枪支禁令争议产生分歧。特朗普提名获参议院通过，巴菲特创立的伯克希尔哈撒韦、英伟达芯片与人工智能网络安全新闻。"
        out = to_traditional_tw(src)
        self.assertIn("美國最高法院", out)
        self.assertIn("爭議產生分歧", out)
        self.assertIn("川普", out)
        self.assertIn("參議院通過", out)
        self.assertIn("波克夏海瑟威", out)
        self.assertIn("輝達晶片", out)
        self.assertIn("人工智慧網路安全", out)
        for bad in ["美国", "枪支", "争议", "参议院", "芯片", "网络安全", "特朗普"]:
            self.assertNotIn(bad, out)

    def test_02_news_service_normalizes_rss_and_db_to_traditional(self):
        """驗證 NewsService 同步與既有資料庫紀錄全面強制繁體中文"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            db = DatabaseManager(data_dir=td)
            ns = NewsService(db)
            sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
            <rss version="2.0"><channel><title>Test</title>
              <item>
                <title>美国科技巨头发布新一代人工智能芯片与软件更新</title>
                <link>https://example.com/news/1</link>
                <description>网络安全专家警告服务器漏洞需尽快更新。</description>
              </item>
            </channel></rss>"""
            asyncio.run(ns.sync_all_sources(mock_xml_by_source={"bbc_world": sample_xml}))
            arts = ns.list_articles(query="美國科技巨頭", limit=10)
            self.assertTrue(any("美國科技巨頭" in a["title"] and "人工智慧晶片與軟體更新" in a["title"] for a in arts))
            self.assertTrue(any("網路安全專家" in a["summary"] and "伺服器" in a["summary"] for a in arts))

            # 模擬資料庫中已存在舊版簡體晨報，驗證 normalize_stored_traditional 會修正回寫
            with db._lock, db._connect() as conn:
                conn.execute(
                    """INSERT INTO news_briefings (date_str, ts, engine, model_name, title, briefing_md, article_count, pushed)
                       VALUES ('2026-12-03', 1700000000, 'openclaw_ollama', 'qwen2.5:1.5b', '每日国际晨报', '美国参议院通过法案，英伟达人工智能芯片创新高。', 5, 0)"""
                )
            cnt = ns.normalize_stored_traditional()
            self.assertGreaterEqual(cnt, 1)
            briefs = ns.list_briefings(limit=5)
            self.assertIn("每日國際晨報", briefs[0]["title"])
            self.assertIn("美國參議院通過法案", briefs[0]["briefing_md"])
            self.assertIn("輝達人工智慧晶片", briefs[0]["briefing_md"])

    def test_03_embed_proxy_auth_and_html_csp_rewriting(self):
        """驗證工作台內嵌代理受 JWT 保護，並正確解除 X-Frame-Options/CSP 封鎖與改寫資源路徑"""
        raw_html = (
            '<!DOCTYPE html><html data-openclaw-control-ui-base-path="" lang="en">'
            '<head><script src="/assets/auto-token.js"></script>'
            '<script type="importmap">{"imports":{"/assets/a.js":"/assets/b.js"}}</script></head>'
            '<body>OK</body></html>'
        )
        rewritten = rewrite_embedded_html(raw_html, "openclaw", "/embed/openclaw")
        self.assertIn('data-openclaw-control-ui-base-path="/embed/openclaw"', rewritten)
        self.assertIn('src="/embed/openclaw/__rm_embed_shim.js"', rewritten)
        self.assertIn('"/embed/openclaw/assets/auto-token.js"', rewritten)
        self.assertIn('"/embed/openclaw/assets/b.js"', rewritten)

        relaxed_csp = _relax_csp_for_iframe("default-src 'self'; frame-ancestors 'none'; script-src 'self'")
        self.assertIn("frame-ancestors 'self'", relaxed_csp)
        self.assertNotIn("frame-ancestors 'none'", relaxed_csp)

        from listener import RackListener
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            listener = RackListener(config_path=os.path.join(td, "empty.yaml"), data_dir=td)
            app = create_app(listener)
            with TestClient(app) as client:
                # 未登入攔截 /embed/*
                r_unauth = client.get("/embed/openclaw/")
                self.assertEqual(r_unauth.status_code, 401)

                # 完成初始化登入後可讀取 embed-config 與 shim JS
                r_setup = client.post("/api/setup/complete", json={
                    "username": "admin",
                    "password": "password123",
                    "rack_name": "Test Rack",
                    "legal_accepted": True,
                })
                self.assertEqual(r_setup.status_code, 200)
                tok = r_setup.json()["access_token"]
                hdr = {"Authorization": f"Bearer {tok}"}

                r_cfg = client.get("/api/workspace/embed-config", headers=hdr)
                self.assertEqual(r_cfg.status_code, 200)
                cfg = r_cfg.json()
                # v11.0 去硬編碼規範：未設定 openclaw_gateway_token 時不得洩漏任何預設密碼
                self.assertEqual(cfg["openclaw"]["proxy_url"], "/embed/openclaw/")
                self.assertEqual(cfg["openwebui"]["proxy_url"], "/embed/openwebui/")

                # 設定加密之 openclaw_gateway_token 後應動態附加於 proxy_url
                enc_tok = listener.db.security.encrypt_secret("test-openclaw-tok-2026")
                listener.db.set_meta("openclaw_gateway_token", enc_tok)
                r_cfg2 = client.get("/api/workspace/embed-config", headers=hdr)
                self.assertEqual(r_cfg2.status_code, 200)
                self.assertEqual(r_cfg2.json()["openclaw"]["proxy_url"], "/embed/openclaw/#token=test-openclaw-tok-2026")

                r_shim = client.get("/embed/openclaw/__rm_embed_shim.js", headers=hdr)
                self.assertEqual(r_shim.status_code, 200)
                self.assertIn("openclaw.i18n.locale", r_shim.text)
                self.assertIn("zh-TW", r_shim.text)

                # 驗證 Open WebUI shim 在 SvelteKit 啟動前正規化 pathname（根治 404）並阻擋重複 SW 註冊
                r_ow_shim = client.get("/embed/openwebui/__rm_embed_shim.js", headers=hdr)
                self.assertEqual(r_ow_shim.status_code, 200)
                self.assertIn("history.replaceState", r_ow_shim.text)
                self.assertIn("serviceWorker.register", r_ow_shim.text)

                # 驗證代理標頭剝離表涵蓋 X-Forwarded-For / CF-Connecting-IP（根治 OpenClaw 403）
                from routers.embed_proxy import STRIP_REQUEST_HEADERS
                self.assertIn("x-forwarded-for", STRIP_REQUEST_HEADERS)
                self.assertIn("cf-connecting-ip", STRIP_REQUEST_HEADERS)
                self.assertIn("forwarded", STRIP_REQUEST_HEADERS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
