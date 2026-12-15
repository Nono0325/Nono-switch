"""
Rack Master v11.0 - 產品商業化、Ed25519 資安加固、SSH TOFU 與可修改/可刪除插件化測試套件
"""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MASTER_DIR = os.path.join(ROOT, "master")
if MASTER_DIR not in sys.path:
    sys.path.insert(0, MASTER_DIR)

from core.database import DatabaseManager
from core.licensing import LicenseManager, OTASigningAuthority
from core.ssh_security import TOFUPolicy, SSHHostKeyMismatchError, list_pinned_hosts, reset_host_fingerprint
from services.plugin_manager import PluginManager


class _FakeHostKey:
    def __init__(self, raw: bytes, name: str = "ssh-ed25519"):
        self._raw = raw
        self._name = name

    def asbytes(self) -> bytes:
        return self._raw

    def get_name(self) -> str:
        return self._name


class TestV110ProductSecurityAndPlugins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = DatabaseManager(self.tmp.name)

    def tearDown(self):
        self.db = None
        self.tmp.cleanup()

    def test_01_ed25519_asymmetric_license_and_tamper_rejection(self):
        priv_b64, pub_b64 = LicenseManager.generate_ed25519_keypair()
        key = LicenseManager.generate_pro_license(
            holder="Commercial Studio",
            plan="pro_lifetime",
            private_key_b64=priv_b64,
        )
        self.assertTrue(key.startswith("RMPRO2-"))

        # 正確公鑰驗簽成功
        ok = LicenseManager.verify_license_key(key, public_key_b64=pub_b64)
        self.assertTrue(ok["valid"])
        self.assertEqual(ok["signature_scheme"], "ed25519_asymmetric")
        self.assertEqual(ok["holder"], "Commercial Studio")

        # 另一組公鑰必拒絕（防偽造）
        _, other_pub = LicenseManager.generate_ed25519_keypair()
        bad_pub = LicenseManager.verify_license_key(key, public_key_b64=other_pub)
        self.assertFalse(bad_pub["valid"])

        # 竄改 payload 必拒絕
        tampered = key[:-3] + ("AAA" if not key.endswith("AAA") else "BBB")
        bad_sig = LicenseManager.verify_license_key(tampered, public_key_b64=pub_b64)
        self.assertFalse(bad_sig["valid"])

    def test_02_ed25519_ota_bundle_signing(self):
        auth = OTASigningAuthority(self.tmp.name)
        payload = b"AGENT_VERSION = '2.2.0'\nprint('ok')\n"
        sig = auth.sign_bytes(payload)
        self.assertTrue(bool(sig))
        self.assertTrue(OTASigningAuthority.verify_bytes(payload, sig, auth.public_key_b64))
        self.assertFalse(OTASigningAuthority.verify_bytes(payload + b"#tamper", sig, auth.public_key_b64))

    def test_03_ssh_tofu_host_pinning_and_mitm_block(self):
        policy = TOFUPolicy(db=self.db)
        k1 = _FakeHostKey(b"host-key-material-v1-0001")
        k2 = _FakeHostKey(b"host-key-material-mitm-9999")

        # 首次連線自動釘選
        policy.missing_host_key(None, "10.0.0.12", k1)
        pins = list_pinned_hosts(self.db)
        self.assertEqual(len(pins), 1)
        self.assertEqual(pins[0]["host"], "10.0.0.12")

        # 同金鑰再次連線放行
        policy.missing_host_key(None, "10.0.0.12", k1)

        # 金鑰遭竄改（模擬 MITM）立即拋出 SSHHostKeyMismatchError
        with self.assertRaises(SSHHostKeyMismatchError):
            policy.missing_host_key(None, "10.0.0.12", k2)

        # 管理員重置後允許重新釘選新系統金鑰
        self.assertTrue(reset_host_fingerprint(self.db, "10.0.0.12"))
        policy.missing_host_key(None, "10.0.0.12", k2)

    def test_04_static_security_gate_zero_antipatterns(self):
        master_root = Path(MASTER_DIR)
        violations = []
        for p in master_root.rglob("*.py"):
            if p.name == "ssh_security.py":
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            for label, pat in (
                ("AutoAddPolicy", r"AutoAddPolicy\("),
                ("echo-sudo-S", r"echo\s+.*\|\s*sudo\s+-S"),
                ("hardcoded-pwd", r"50915133|ingrenn"),
            ):
                if re.search(pat, txt):
                    violations.append(f"{p.relative_to(master_root)}:{label}")
        self.assertEqual(violations, [], f"發現資安紅線違規: {violations}")

    def test_05_plugin_manager_full_crud_edit_and_delete(self):
        pm = PluginManager(self.db)
        initial = pm.list_plugins()
        self.assertGreaterEqual(initial["counts"]["installed"], 15)

        # 1. 核心模組受到保護：不可停用、不可刪除
        with self.assertRaises(ValueError):
            pm.toggle_plugin("core_rack", enabled=False)
        with self.assertRaises(ValueError):
            pm.delete_plugin("core_nas")

        # 2. 修改官方插件名稱、圖示與自訂 JSON 設定
        edited = pm.update_plugin("addon_quant", {
            "name": "我的量化實驗室",
            "icon": "💹",
            "config": {"paper_only": True, "max_risk_pct": 2},
        })
        self.assertEqual(edited["name"], "我的量化實驗室")
        self.assertEqual(edited["config"]["max_risk_pct"], 2)

        # 3. 停用官方插件 -> 從側邊欄 enabled_tabs 消失
        pm.toggle_plugin("addon_news", enabled=False)
        self.assertNotIn("news", pm.list_plugins()["enabled_tabs"])

        # 4. 徹底刪除官方插件 -> 移至可重裝目錄，且可一鍵重裝回來
        del_res = pm.delete_plugin("addon_quant")
        self.assertEqual(del_res["status"], "deleted")
        after_del = pm.list_plugins()
        self.assertNotIn("quant", after_del["enabled_tabs"])
        self.assertTrue(any(c["id"] == "addon_quant" for c in after_del["available_catalog"]))

        pm.install_plugin({"id": "addon_quant"})
        self.assertIn("quant", pm.list_plugins()["enabled_tabs"])

        # 5. 新增 -> 修改 -> 刪除自訂插件
        custom = pm.install_plugin({
            "id": "custom_grafana",
            "name": "Grafana 指標",
            "icon": "📊",
            "group": "ops",
            "embed_url": "http://192.168.1.50:3000",
            "config": {"refresh": "5s"},
        })
        self.assertEqual(custom["source"], "custom")
        self.assertTrue(any(c["plugin_id"] == "custom_grafana" for c in pm.list_plugins()["custom_nav"]))

        pm.update_plugin("custom_grafana", {"name": "Grafana Pro", "open_mode": "new_tab"})
        self.assertEqual(pm.list_plugins()["custom_nav"][0]["label"], "Grafana Pro")

        pm.delete_plugin("custom_grafana")
        self.assertEqual(pm.list_plugins()["custom_nav"], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
