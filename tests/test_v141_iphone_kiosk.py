import asyncio
import os
import re
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.iphone_kiosk_service import IPhoneKioskService, parse_ideviceinfo_kv


class _FakeHA:
    def __init__(self):
        self.calls = []

    async def toggle_entity(self, entity_id: str, state: str = "toggle"):
        self.calls.append((entity_id, state))
        return {"status": "success", "entity_id": entity_id, "state": state}


class TestV141IPhoneKiosk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)
        self.ha = _FakeHA()
        self.svc = IPhoneKioskService(self.db, ha_service=self.ha)

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_encrypted_ssh_password_and_config_bounds(self):
        saved = self.svc.save_config({
            "connection_mode": "usb",
            "host": "127.0.0.1",
            "port": 2222,
            "username": "root",
            "ssh_password": "my-secret-ios-password",
            "ha_charger_entity": "switch.iphone_charger",
            "battery_min": 40,
            "battery_max": 75,
            "battery_guard_enabled": True,
        })
        self.assertTrue(saved["has_ssh_password"])
        self.assertNotIn("ssh_password", saved)
        self.assertNotIn("ssh_password_enc", saved)
        self.assertTrue(saved["kiosk_url"].endswith("/kiosk"))

        raw = self.db.get_meta("rack_iphone_kiosk_cfg_v1")
        self.assertNotIn("my-secret-ios-password", raw)
        self.assertEqual(self.svc.get_config(include_secret=True)["ssh_password"], "my-secret-ios-password")

    def test_02_parse_ideviceinfo_and_battery_guard(self):
        kv = parse_ideviceinfo_kv("ProductType: iPhone7,2\nProductVersion: 12.5.7\nBatteryCurrentCapacity: 78\n")
        self.assertEqual(kv["ProductType"], "iPhone7,2")
        self.assertEqual(kv["ProductVersion"], "12.5.7")

        self.svc.save_config({
            "ha_charger_entity": "switch.iphone_charger",
            "battery_min": 40,
            "battery_max": 75,
            "battery_guard_enabled": True,
        })
        # 模擬 78% -> 自動斷電 (off)
        self.svc.get_full_status = lambda force=False: {"battery_pct": 78, "charging": True}
        r1 = asyncio.run(self.svc.evaluate_battery_guard_async(force=True))
        self.assertEqual(r1["action"], "turn_off")
        self.assertEqual(self.ha.calls[-1], ("switch.iphone_charger", "off"))

        # 模擬 38% -> 自動復電 (on)
        self.svc.get_full_status = lambda force=False: {"battery_pct": 38, "charging": False}
        r2 = asyncio.run(self.svc.evaluate_battery_guard_async(force=True))
        self.assertEqual(r2["action"], "turn_on")
        self.assertEqual(self.ha.calls[-1], ("switch.iphone_charger", "on"))

        # 模擬 60% -> 維持現狀 (hold)
        prev_len = len(self.ha.calls)
        self.svc.get_full_status = lambda force=False: {"battery_pct": 60, "charging": False}
        r3 = asyncio.run(self.svc.evaluate_battery_guard_async(force=True))
        self.assertEqual(r3["action"], "hold")
        self.assertEqual(len(self.ha.calls), prev_len)

    def test_03_kiosk_html_strict_es5_ios12_compatibility(self):
        kiosk_path = os.path.join(MASTER_DIR, "kiosk", "kiosk.html")
        self.assertTrue(os.path.exists(kiosk_path))
        with open(kiosk_path, "r", encoding="utf-8") as f:
            html = f.read()
        m = re.search(r"<script>([\s\S]*?)</script>", html)
        self.assertIsNotNone(m)
        js = m.group(1)
        for forbidden in ("const ", "let ", "=>", "?.", "??", "async "):
            self.assertNotIn(forbidden, js, f"iOS 12 ES5 不相容語法出現在 kiosk.html: {forbidden}")

    def test_04_kiosk_role_least_privilege_rbac(self):
        import server as srv
        self.assertIsNone(srv._check_rbac_permission("kiosk", "GET", "/api/kiosk/overview"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/action"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/music/search"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/music/prepare"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "DELETE", "/api/kiosk/music/favorites/dQw4w9WgXcQ"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "GET", "/api/kiosk/speakers"))
        self.assertIsNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/speakers/control"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "GET", "/api/system/users"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "POST", "/api/plugins"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/iphone/command"))

    def test_05_kiosk_music_validation_hmac_and_favorites(self):
        from urllib.parse import urlparse, parse_qs
        from services.kiosk_music_service import KioskMusicService

        ms = KioskMusicService(self.db, data_dir=self.tmp.name)
        # Video ID 與 URL 白名單驗證（防止指令注入與 SSRF）
        self.assertEqual(ms.validate_video_id("dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        with self.assertRaises(ValueError):
            ms.validate_video_id("../etc/passwd")
        self.assertTrue(ms.is_youtube_url("https://music.youtube.com/watch?v=dQw4w9WgXcQ"))
        self.assertFalse(ms.is_youtube_url("http://127.0.0.1:8080/api/status"))

        # HMAC 防盜鏈串流簽章驗證與防篡改
        url = ms.sign_stream_url("dQw4w9WgXcQ", ttl_secs=300)
        qs = parse_qs(urlparse(url).query)
        exp = int(qs["exp"][0])
        sig = qs["sig"][0]
        self.assertTrue(ms.verify_stream_signature("dQw4w9WgXcQ", exp, sig))
        self.assertFalse(ms.verify_stream_signature("aaaaaaaaaaa", exp, sig))
        self.assertFalse(ms.verify_stream_signature("dQw4w9WgXcQ", exp + 1, sig))
        self.assertFalse(ms.verify_stream_signature("dQw4w9WgXcQ", 1000, sig))

        # 收藏歌單 CRUD
        favs = ms.add_favorite({"id": "dQw4w9WgXcQ", "title": "Demo Song", "artist": "Artist", "duration_str": "3:32"})
        self.assertEqual(len(favs), 1)
        self.assertEqual(favs[0]["id"], "dQw4w9WgXcQ")
        after = ms.remove_favorite("dQw4w9WgXcQ")
        self.assertEqual(len(after), 0)

    def test_06_ytm_browser_curl_and_header_parser_and_rbac(self):
        import server as srv
        from services.kiosk_music_service import parse_ytm_browser_input

        # kiosk 角色不可覆蓋 YTM 認證，僅可讀取推薦
        self.assertIsNone(srv._check_rbac_permission("kiosk", "GET", "/api/kiosk/music/ytm/home"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/music/ytm/auth"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "DELETE", "/api/kiosk/music/ytm/auth"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/music/ytm/oauth/start"))
        self.assertIsNotNone(srv._check_rbac_permission("kiosk", "POST", "/api/kiosk/music/ytm/oauth/poll"))

        # 支援 Chrome Copy as cURL (bash)
        curl_bash = (
            "curl 'https://music.youtube.com/youtubei/v1/browse' \\\n"
            "  -H 'x-goog-authuser: 0' \\\n"
            "  -b 'SAPISID=abc123; __Secure-3PAPISID=xyz789; SID=s1'"
        )
        parsed = parse_ytm_browser_input(curl_bash)
        self.assertIn("cookie: SAPISID=abc123", parsed)
        self.assertIn("x-goog-authuser: 0", parsed)

        # 支援直接貼 Request Headers
        raw_hdr = "user-agent: Mozilla/5.0\ncookie: SAPISID=foo; SID=bar\nx-goog-authuser: 1\n"
        parsed2 = parse_ytm_browser_input(raw_hdr)
        self.assertIn("x-goog-authuser: 1", parsed2)

        # 無 Cookie 時應報錯
        with self.assertRaises(ValueError):
            parse_ytm_browser_input("user-agent: Mozilla/5.0")

    def test_07_synced_lyrics_lrc_parser_and_plugin_registration(self):
        from services.kiosk_music_service import parse_lrc_lyrics, clean_track_query
        from services.plugin_manager import PluginManager

        # LRC 時間軸解析
        lrc = "[00:12.50]第一句歌詞\n[00:18.00]第二句歌詞\n[01:02.345]第三句"
        parsed = parse_lrc_lyrics(lrc)
        self.assertEqual(len(parsed), 3)
        self.assertAlmostEqual(parsed[0]["time"], 12.5, places=2)
        self.assertEqual(parsed[0]["text"], "第一句歌詞")
        self.assertAlmostEqual(parsed[2]["time"], 62.34, places=2)

        # YouTube 雜訊標題清洗
        t, a = clean_track_query("YOASOBI「アイドル」 (Official Music Video) | 4K", "YOASOBI - Topic")
        self.assertEqual(t, "アイドル")
        self.assertEqual(a, "YOASOBI")

        # 驗證 addon_ytm_music 已註冊為可自由卸載之官方機櫃插件與首頁動態卡片
        pm = PluginManager(self.db)
        reg = pm.list_plugins()
        self.assertIn("ytm_music", reg["enabled_tabs"])
        widgets = pm.build_dashboard_widgets({})
        self.assertIn("ytm_music", {w["tab"] for w in widgets})
        pm.delete_plugin("addon_ytm_music")
        self.assertNotIn("ytm_music", pm.list_plugins()["enabled_tabs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
