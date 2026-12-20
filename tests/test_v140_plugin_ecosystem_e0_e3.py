import asyncio
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from services.plugin_manager import PluginManager


class TestV140PluginEcosystemE0toE3(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)
        self.pm = PluginManager(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_01_e0_core_store_and_cross_device_ui_prefs_pruning(self):
        reg = self.pm.list_plugins()
        self.assertIn("store", reg["enabled_tabs"])
        with self.assertRaises(ValueError):
            self.pm.delete_plugin("core_store")

        # 釘選 courses 與 quant，接著刪除 addon_courses -> ui_prefs 必須自動濾除 courses
        saved = self.pm.save_ui_prefs({
            "pinned_tabs": ["rack", "courses", "quant", "nonexistent_tab"],
            "collapsed_groups": {"extras": True},
        })
        self.assertIn("courses", saved["pinned_tabs"])
        self.assertNotIn("nonexistent_tab", saved["pinned_tabs"])
        self.assertTrue(saved["collapsed_groups"]["extras"])

        self.pm.delete_plugin("addon_courses")
        after = self.pm.get_ui_prefs()
        self.assertNotIn("courses", after["pinned_tabs"])
        self.assertIn("quant", after["pinned_tabs"])
        self.assertIn("rack", after["pinned_tabs"])

    def test_02_e1_starter_bundles_and_p11_p12_docker_catalog(self):
        bundles = self.pm.list_bundles()
        self.assertGreaterEqual(len(bundles), 4)
        bundle_ids = {b["id"] for b in bundles}
        self.assertIn("minimal", bundle_ids)
        self.assertIn("finance_intel", bundle_ids)

        # Exclusive 模式：只保留套件包內 + 核心模組
        res = self.pm.apply_bundle("minimal", exclusive=True)
        self.assertEqual(res["status"], "applied")
        enabled_tabs = set(res["registry"]["enabled_tabs"])
        for core_tab in ("rack", "nas", "netsec", "energy", "settings", "store"):
            self.assertIn(core_tab, enabled_tabs)
        self.assertNotIn("courses", enabled_tabs)

        # P11 Paperless-ngx 與 P12 Beszel 皆存在於 Docker 目錄
        cat_ids = {c["id"] for c in self.pm.list_docker_catalog()}
        self.assertIn("docker_paperless", cat_ids)
        self.assertIn("docker_beszel", cat_ids)

    def test_03_e2_manifest_v2_validation_ssrf_and_inline_install(self):
        # SSRF 防護：禁止 localhost / 127.0.0.1 / 169.254 / 內網 IP
        for bad_url in (
            "http://127.0.0.1:8080/rack-plugin.json",
            "http://localhost/rack-plugin.json",
            "http://169.254.169.254/latest/meta-data",
            "http://192.168.50.1/rack-plugin.json",
            "file:///etc/passwd",
        ):
            with self.assertRaises(ValueError):
                PluginManager._normalize_manifest_urls(bad_url)

        # GitHub Repo URL 自動轉換為 raw rack-plugin.json 候選清單
        gh_urls = PluginManager._normalize_manifest_urls("https://github.com/nono/sample-plugin")
        self.assertEqual(
            gh_urls[0],
            "https://raw.githubusercontent.com/nono/sample-plugin/main/rack-plugin.json",
        )

        # Inline Manifest 預覽 + 安裝 + 升級更新
        manifest = {
            "id": "demo_grafana_dash",
            "name": "Grafana 儀表板",
            "icon": "📊",
            "version": "1.0.0",
            "author": "Nono",
            "type": "web_embed",
            "group": "ops",
            "embed_url": "https://grafana.example.com/d/rack",
            "permissions": ["ui_tab"],
        }
        prev = asyncio.run(self.pm.fetch_and_install_manifest(manifest_inline=manifest, preview_only=True))
        self.assertEqual(prev["status"], "preview")
        self.assertEqual(prev["manifest"]["id"], "demo_grafana_dash")

        inst = asyncio.run(self.pm.fetch_and_install_manifest(manifest_inline=manifest, preview_only=False))
        self.assertEqual(inst["status"], "installed")
        self.assertIn("plugin_demo_grafana_dash", inst["registry"]["enabled_tabs"])

        # 更新版本
        manifest_v2 = {**manifest, "version": "1.1.0", "name": "Grafana Pro"}
        upd = asyncio.run(self.pm.fetch_and_install_manifest(manifest_inline=manifest_v2, preview_only=False))
        self.assertEqual(upd["status"], "updated")
        self.assertEqual(upd["plugin"]["version"], "1.1.0")

        # 拒絕 javascript: 危險 embed_url
        with self.assertRaises(ValueError):
            PluginManager.validate_manifest_v2({"name": "XSS", "embed_url": "javascript:alert(1)"})

    def test_04_e3_profile_export_import_and_dynamic_widgets(self):
        # 刪除兩個官方插件並建立自訂插件
        self.pm.delete_plugin("addon_courses")
        self.pm.delete_plugin("addon_news")
        self.pm.install_plugin({
            "id": "custom_grafana",
            "name": "Grafana",
            "icon": "📈",
            "embed_url": "https://example.com/grafana",
        })
        self.pm.save_ui_prefs({"pinned_tabs": ["rack", "quant", "plugin_custom_grafana"]})

        # 驗證首頁動態 Widget 不含已刪除的 news，含自訂插件
        widgets = self.pm.build_dashboard_widgets({"homeassistant": {"online": True, "switches": [{"id": "s1"}]}})
        w_tabs = {w["tab"] for w in widgets}
        self.assertNotIn("news", w_tabs)
        self.assertIn("ha", w_tabs)
        self.assertIn("plugin_custom_grafana", w_tabs)

        # 匯出並匯入到全新資料庫（驗證刪除紀錄不會復活、自訂插件與釘選同步還原）
        exported = self.pm.export_profile()
        self.assertEqual(exported["schema"], "rack-master-plugins-v2")
        self.assertIn("addon_courses", exported["removed_official_ids"])
        self.assertIn("addon_news", exported["removed_official_ids"])

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp2:
            db2 = DatabaseManager(tmp2)
            pm2 = PluginManager(db2)
            res = pm2.import_profile(exported)
            self.assertEqual(res["status"], "imported")
            # 再重讀一次確認不會自動復活被刪除的官方插件
            pm2._list_cache = None
            reg2 = pm2.list_plugins()
            self.assertNotIn("courses", reg2["enabled_tabs"])
            self.assertNotIn("news", reg2["enabled_tabs"])
            self.assertIn("plugin_custom_grafana", reg2["enabled_tabs"])
            self.assertIn("plugin_custom_grafana", pm2.get_ui_prefs()["pinned_tabs"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
